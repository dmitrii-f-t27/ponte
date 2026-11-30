"""Persistent call storage: recordings, Portuguese transcripts, and Russian/Portuguese summaries."""

from __future__ import annotations

import json
import re
import wave
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field


class TranscriptEntry(BaseModel):
    """Single chronological event or spoken turn in a call."""

    timestamp: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds")
    )
    role: Literal["agent", "callee", "dtmf", "system"]
    text: str
    meta: dict[str, Any] = Field(default_factory=dict)


class CallSummaryDetails(BaseModel):
    """Structured practical details extracted from a call (in Russian)."""

    availability: str | None = None
    hours: str | None = None
    price: str | None = None
    requirements: str | None = None
    address_or_entrance: str | None = None
    next_steps: str | None = None


class CallSummary(BaseModel):
    """Bilingual post-call summary (structured Russian summary + Portuguese quotes)."""

    outcome: Literal["answered", "partial", "unavailable", "voicemail", "no_answer", "failed"] = (
        "partial"
    )
    answer_found: bool = False
    headline_ru: str = "Разговор завершён"
    summary_ru: str = ""
    details_ru: CallSummaryDetails = Field(default_factory=CallSummaryDetails)
    key_quotes_pt: list[str] = Field(default_factory=list)


class CallRecord(BaseModel):
    """Full metadata and transcript state for a single outbound or simulated call."""

    call_id: str
    mode: Literal["twilio", "simulate"] = "twilio"
    to_number: str = ""
    from_number: str = ""
    twilio_call_sid: str | None = None
    twilio_stream_sid: str | None = None
    goal: str
    caller_name: str = "Lucas"
    tts_provider: str = "kokoro"
    stt_provider: str = "faster-whisper"
    llm_provider: str = "ollama"
    llm_model: str = ""
    started_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds")
    )
    ended_at: str | None = None
    status: str = "created"
    end_reason: str | None = None
    dtmf_sent: list[str] = Field(default_factory=list)
    transcript: list[TranscriptEntry] = Field(default_factory=list)
    summary: CallSummary | None = None
    recording_path: str | None = None

    def add_entry(
        self,
        role: Literal["agent", "callee", "dtmf", "system"],
        text: str,
        **meta: Any,
    ) -> TranscriptEntry:
        entry = TranscriptEntry(role=role, text=text.strip(), meta=meta)
        self.transcript.append(entry)
        return entry

    def format_transcript_pt(self) -> str:
        """Render the call transcript as clean human-readable Portuguese lines."""
        role_labels = {
            "agent": f"Agente ({self.caller_name})",
            "callee": "Atendente",
            "dtmf": "Teclado DTMF",
            "system": "Sistema",
        }
        lines: list[str] = []
        for entry in self.transcript:
            label = role_labels.get(entry.role, entry.role)
            lines.append(f"[{entry.timestamp}] {label}: {entry.text}")
        return "\n".join(lines)


def sanitize_call_id(raw: str) -> str:
    """Ensure call directory names are safe filesystem segments."""
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "_", raw).strip("_")
    return cleaned or datetime.now(timezone.utc).strftime("call_%Y%m%d_%H%M%S")


class CallStorage:
    """Manages per-call directories and artifacts inside `calls/`."""

    def __init__(self, calls_dir: Path) -> None:
        self.calls_dir = calls_dir
        self.calls_dir.mkdir(parents=True, exist_ok=True)

    def call_dir(self, call_id: str) -> Path:
        path = self.calls_dir / sanitize_call_id(call_id)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def save_recording_pcm16(
        self,
        call_id: str,
        pcm16_bytes: bytes,
        *,
        sample_rate: int,
        num_channels: int = 1,
        filename: str = "recording.wav",
    ) -> Path:
        """Write raw 16-bit PCM bytes to a WAV file inside the call folder."""
        out_path = self.call_dir(call_id) / filename
        with wave.open(str(out_path), "wb") as wf:
            wf.setnchannels(num_channels)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(pcm16_bytes)
        return out_path

    def save_call(self, record: CallRecord) -> dict[str, Path]:
        """Persist metadata, Portuguese transcript, and Russian/Portuguese summary."""
        cdir = self.call_dir(record.call_id)
        written: dict[str, Path] = {}

        meta_path = cdir / "metadata.json"
        meta_path.write_text(
            record.model_dump_json(indent=2, exclude={"transcript", "summary"}),
            encoding="utf-8",
        )
        written["metadata"] = meta_path

        transcript_json = cdir / "transcript.json"
        transcript_json.write_text(
            json.dumps(
                [e.model_dump() for e in record.transcript],
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        written["transcript_json"] = transcript_json

        transcript_txt = cdir / "transcript.txt"
        transcript_txt.write_text(record.format_transcript_pt() + "\n", encoding="utf-8")
        written["transcript_txt"] = transcript_txt

        if record.summary is not None:
            summary_json = cdir / "summary.json"
            summary_json.write_text(
                record.summary.model_dump_json(indent=2),
                encoding="utf-8",
            )
            written["summary_json"] = summary_json

            summary_md = cdir / "summary.md"
            summary_md.write_text(render_summary_markdown(record), encoding="utf-8")
            written["summary_md"] = summary_md

        return written

    def load_metadata(self, call_id: str) -> dict[str, Any] | None:
        meta_path = self.calls_dir / sanitize_call_id(call_id) / "metadata.json"
        if not meta_path.exists():
            return None
        return json.loads(meta_path.read_text(encoding="utf-8"))

    def list_calls(self, limit: int = 20) -> list[dict[str, Any]]:
        """Return recent saved call metadata sorted newest first."""
        items: list[dict[str, Any]] = []
        for child in sorted(self.calls_dir.iterdir(), reverse=True):
            if not child.is_dir():
                continue
            meta_file = child / "metadata.json"
            if meta_file.exists():
                try:
                    items.append(json.loads(meta_file.read_text(encoding="utf-8")))
                except json.JSONDecodeError:
                    continue
            if len(items) >= limit:
                break
        return items


def render_summary_markdown(record: CallRecord) -> str:
    """Format a clean Russian + Portuguese call report in Markdown."""
    summary = record.summary or CallSummary()
    d = summary.details_ru
    lines = [
        f"# Итоги звонка / Resumo da Ligação — `{record.call_id}`",
        "",
        f"- **Статус / Outcome:** `{summary.outcome}` (ответ получен: `{'да' if summary.answer_found else 'нет'}`)",
        f"- **Режим:** `{record.mode}`",
        f"- **Номер:** `{record.to_number or 'local simulation'}`",
        f"- **Цель (PT):** {record.goal}",
        f"- **Время:** {record.started_at} → {record.ended_at or 'in progress'}",
        f"- **DTMF отправлено:** {', '.join(record.dtmf_sent) if record.dtmf_sent else 'нет'}",
        f"- **Запись:** `{record.recording_path or 'n/a'}`",
        "",
        f"## Главный вывод (RU)",
        f"**{summary.headline_ru}**",
        "",
        summary.summary_ru or "_Нет резюме._",
        "",
        "## Подтверждённые детали (RU)",
        f"- **Наличие / дежурство:** {d.availability or 'не уточнено'}",
        f"- **Часы работы:** {d.hours or 'не уточнено'}",
        f"- **Стоимость (particular):** {d.price or 'не уточнено'}",
        f"- **Условия / направление:** {d.requirements or 'не уточнено'}",
        f"- **Адрес / вход:** {d.address_or_entrance or 'не уточнено'}",
        f"- **Следующие шаги:** {d.next_steps or 'не уточнено'}",
        "",
    ]
    if summary.key_quotes_pt:
        lines.append("## Ключевые фразы собеседника (PT-BR)")
        for quote in summary.key_quotes_pt:
            lines.append(f'> "{quote}"')
        lines.append("")

    lines.append("## Полная расшифровка разговора (PT-BR)")
    lines.append("```text")
    lines.append(record.format_transcript_pt() or "(vazio)")
    lines.append("```")
    lines.append("")
    return "\n".join(lines)
