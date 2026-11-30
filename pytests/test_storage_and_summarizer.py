"""Tests for call storage, bilingual Russian/Portuguese summarizer, and local simulation."""

from __future__ import annotations

import json
import wave
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from br_caller.config import Settings
from br_caller.llm.chat_client import ChatTurnResult, ToolCall
from br_caller.simulator import run_local_simulation
from br_caller.storage import CallRecord, CallStorage, CallSummary, CallSummaryDetails
from br_caller.summarizer import summarize_call
from br_caller.tts.base import SynthesisResult, TTSProvider


class _StubChatClient:
    """Deterministic fake LLM client for offline unit/integration testing."""

    def __init__(self, responses: list[ChatTurnResult], raise_on_call: bool = False) -> None:
        self._responses = list(responses)
        self._raise = raise_on_call
        self.calls: list[dict[str, Any]] = []

    async def complete(self, messages: list[dict[str, Any]], **kwargs: Any) -> ChatTurnResult:
        self.calls.append({"messages": messages, "kwargs": kwargs})
        if self._raise:
            raise RuntimeError("Simulated offline LLM failure")
        return self._responses.pop(0)


class _StubTTSProvider(TTSProvider):
    """Fast synthetic sine-wave TTS stub for simulator integration tests."""

    name = "stub-tts"
    sample_rate = 24000
    voice_label = "stub:pt-br"

    def warmup(self) -> None:
        return None

    def synthesize(self, text: str) -> SynthesisResult:
        sr = self.sample_rate
        t = np.arange(int(sr * 0.25), dtype=np.float32) / float(sr)
        audio = (0.2 * np.sin(2.0 * np.pi * 130.0 * t)).astype(np.float32)
        return SynthesisResult(
            audio=audio,
            sample_rate=sr,
            duration_s=0.25,
            elapsed_s=0.005,
            rtf=0.02,
            provider=self.name,
            voice="stub_male",
        )


def test_call_storage_persists_wav_transcript_and_summary(tmp_path: Path) -> None:
    storage = CallStorage(tmp_path / "calls")
    record = CallRecord(
        call_id="call_20261129_test",
        to_number="+554832297777",
        goal="Confirmar Doppler venoso no domingo",
        dtmf_sent=["2"],
        status="completed",
    )
    record.add_entry("callee", "Para Pronto Atendimento, digite 2.")
    record.add_entry("dtmf", "[DTMF enviado: 2] (Pronto Atendimento)")
    record.add_entry("callee", "Pronto atendimento, bom dia!")
    record.add_entry("agent", "Olá, bom dia! Vocês têm ultrassom com Doppler venoso hoje?")
    record.add_entry("callee", "Sim, temos plantão até as 20h para particular, valor 420 reais.")
    record.summary = CallSummary(
        outcome="answered",
        answer_found=True,
        headline_ru="УЗИ с венозным допплером доступно сегодня дежурно до 20:00",
        summary_ru="В отделении неотложной помощи есть дежурное УЗИ с венозным допплером для частных пациентов.",
        details_ru=CallSummaryDetails(
            availability="Да, дежурный врач сегодня",
            hours="До 20:00",
            price="420 реалов (particular)",
        ),
        key_quotes_pt=["Sim, temos plantão até as 20h para particular, valor 420 reais."],
    )

    pcm = (np.zeros(8000, dtype=np.int16)).tobytes()
    wav_path = storage.save_recording_pcm16(record.call_id, pcm, sample_rate=16000, num_channels=2)
    record.recording_path = str(wav_path)
    written = storage.save_call(record)

    assert written["metadata"].exists()
    assert written["transcript_json"].exists()
    assert written["transcript_txt"].exists()
    assert written["summary_json"].exists()
    assert written["summary_md"].exists()

    with wave.open(str(wav_path), "rb") as wf:
        assert wf.getframerate() == 16000
        assert wf.getnchannels() == 2
        assert wf.getnframes() == 4000

    md = written["summary_md"].read_text(encoding="utf-8")
    assert "УЗИ с венозным допплером" in md
    assert "420 реалов" in md
    assert "Pronto atendimento, bom dia!" in md
    assert len(storage.list_calls()) == 1


@pytest.mark.asyncio
async def test_summarizer_parses_llm_json_and_falls_back(tmp_path: Path) -> None:
    cfg = Settings(project_root=tmp_path, _env_file=None)
    record = CallRecord(call_id="c_sum", goal="Doppler venoso")
    record.add_entry("callee", "Sim, temos Doppler venoso hoje até 19h.")

    fenced_json = (
        "```json\n"
        + json.dumps(
            {
                "outcome": "answered",
                "answer_found": True,
                "headline_ru": "Допплер доступен сегодня до 19:00",
                "summary_ru": "Подтвердили наличие венозного допплера сегодня до 19:00.",
                "details_ru": {"availability": "Да", "hours": "До 19:00"},
                "key_quotes_pt": ["Sim, temos Doppler venoso hoje até 19h."],
            },
            ensure_ascii=False,
        )
        + "\n```"
    )
    ok_summary = await summarize_call(
        record,
        cfg,
        chat_client=_StubChatClient([ChatTurnResult(text=fenced_json)]),
    )
    assert ok_summary.outcome == "answered"
    assert ok_summary.answer_found is True
    assert "19:00" in ok_summary.headline_ru

    fallback = await summarize_call(
        record,
        cfg,
        chat_client=_StubChatClient([], raise_on_call=True),
    )
    assert fallback.outcome == "partial"
    assert fallback.key_quotes_pt == ["Sim, temos Doppler venoso hoje até 19h."]


@pytest.mark.asyncio
async def test_local_simulation_handles_ivr_dtmf_and_end_call(tmp_path: Path) -> None:
    cfg = Settings(project_root=tmp_path, _env_file=None)
    summary_json = json.dumps(
        {
            "outcome": "answered",
            "answer_found": True,
            "headline_ru": "УЗИ с допплером доступно до 18:00",
            "summary_ru": "После выбора пункта 2 в меню подтвердили дежурный допплер до 18:00.",
            "details_ru": {"availability": "Да", "hours": "До 18:00", "price": "380 реалов"},
            "key_quotes_pt": ["Sim, atendemos particular até as 18h, custa 380 reais."],
        },
        ensure_ascii=False,
    )
    stub_llm = _StubChatClient(
        [
            ChatTurnResult(
                text="",
                tool_calls=[
                    ToolCall(
                        id="tc_1",
                        name="press_dtmf",
                        arguments={"digits": "2", "reason": "Pronto Atendimento"},
                    )
                ],
            ),
            ChatTurnResult(
                text="Olá, bom dia! Vocês têm ultrassom com Doppler venoso particular hoje?",
            ),
            ChatTurnResult(
                text="Perfeito, muito obrigado pela informação! Tenha um ótimo domingo, tchau!",
                tool_calls=[
                    ToolCall(id="tc_2", name="end_call", arguments={"reason": "Confirmado"})
                ],
            ),
            ChatTurnResult(text=summary_json),
        ]
    )

    record, paths = await run_local_simulation(
        cfg,
        goal="Confirmar Doppler venoso no Pronto Atendimento para particular",
        scripted_turns=[
            "Hospital Santa Catarina. Para Pronto Atendimento, digite 2.",
            "Pronto atendimento, bom dia, em que posso ajudar?",
            "Sim, atendemos particular até as 18h, custa 380 reais.",
        ],
        chat_client=stub_llm,
        tts_provider=_StubTTSProvider(),
        play_audio=False,
    )

    assert record.status == "completed"
    assert record.dtmf_sent == ["2"]
    assert record.end_reason == "Confirmado"
    assert record.recording_path is not None
    assert Path(record.recording_path).exists()
    assert paths["summary_md"].exists()
    assert record.summary is not None
    assert record.summary.answer_found is True
