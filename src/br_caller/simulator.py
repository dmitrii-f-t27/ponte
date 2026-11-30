"""Local dry-run call simulator: text or mic input -> pt-BR LLM + tools -> local TTS audio."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
from rich.console import Console
from rich.panel import Panel

from br_caller.config import Settings
from br_caller.dtmf import (
    extract_inline_tool_calls,
    format_dtmf_log,
    normalize_dtmf_digits,
    synthesize_dtmf_pcm16,
)
from br_caller.llm.chat_client import ToolCall, UnifiedChatClient
from br_caller.prompts import build_caller_system_prompt
from br_caller.storage import CallRecord, CallStorage
from br_caller.stt.factory import LocalWhisperTranscriber
from br_caller.summarizer import summarize_call
from br_caller.telephony.call_registry import CallRegistry
from br_caller.tts import TTSProvider, create_tts_provider, save_wav

console = Console()


def _play_audio(audio: np.ndarray, sample_rate: int) -> None:
    """Play mono float32 audio on macOS speakers using sounddevice."""
    if audio.size == 0:
        return
    try:
        import sounddevice as sd

        sd.play(audio, samplerate=sample_rate)
        sd.wait()
    except Exception as exc:
        console.print(f"[yellow]Aviso: não foi possível reproduzir áudio ({exc})[/yellow]")


def _record_mic_utterance(seconds: float = 5.0, sample_rate: int = 16000) -> np.ndarray:
    """Record a fixed-duration mono snippet from the default microphone."""
    import sounddevice as sd

    console.print(f"[cyan]Gravando microfone por {seconds:.1f}s... fale agora![/cyan]")
    audio = sd.rec(
        int(seconds * sample_rate),
        samplerate=sample_rate,
        channels=1,
        dtype="float32",
    )
    sd.wait()
    return audio.reshape(-1)


async def run_local_simulation(
    settings: Settings,
    *,
    goal: str,
    caller_name: str | None = None,
    target_name: str | None = None,
    tts_provider_name: str | None = None,
    play_audio: bool = False,
    use_mic: bool = False,
    mic_seconds: float = 5.0,
    scripted_turns: list[str] | None = None,
    synthesize_audio: bool = True,
    chat_client: UnifiedChatClient | None = None,
    tts_provider: TTSProvider | None = None,
) -> tuple[CallRecord, dict[str, Path]]:
    """Run a local interactive or scripted simulation of a Brazilian Portuguese outbound call."""
    storage = CallStorage(settings.resolved_calls_dir)
    call_id = CallRegistry.generate_call_id("sim")
    name = caller_name or settings.caller_name

    provider: TTSProvider | None = tts_provider
    if synthesize_audio and provider is None:
        provider = create_tts_provider(settings, provider=tts_provider_name)
        console.print(f"[dim]Aquecendo TTS ({provider.voice_label})...[/dim]")
        await asyncio.to_thread(provider.warmup)

    client = chat_client or UnifiedChatClient(settings)
    transcriber = LocalWhisperTranscriber(settings) if use_mic else None

    record = CallRecord(
        call_id=call_id,
        mode="simulate",
        to_number="local-simulation",
        from_number="local-bot",
        goal=goal,
        caller_name=name,
        tts_provider=provider.name if provider else "disabled",
        stt_provider=settings.stt_provider if use_mic else "text-input",
        llm_provider=settings.llm_provider,
        llm_model=settings.llm_model,
        status="in-progress",
    )

    system_prompt = build_caller_system_prompt(
        goal=goal,
        caller_name=name,
        target_name=target_name,
    )
    messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]

    console.print(
        Panel.fit(
            f"[bold]Simulação local — {call_id}[/bold]\n"
            f"Objetivo: {goal}\n"
            f"LLM: {settings.llm_provider} / {settings.llm_model}\n"
            f"TTS: {provider.voice_label if provider else 'desativado'}\n"
            f"Digite o que o atendente ou a URA diz em português. Digite [bold]/sair[/bold] para encerrar.",
            border_style="green",
        )
    )

    combined_pcm: list[bytes] = []
    combined_sr = provider.sample_rate if provider else 24000
    turn_index = 0
    script_queue = list(scripted_turns or [])

    try:
        while True:
            if scripted_turns is not None:
                if not script_queue:
                    break
                callee_text = script_queue.pop(0).strip()
                console.print(f"\n[bold yellow]Atendente (script):[/bold yellow] {callee_text}")
            elif use_mic and transcriber is not None:
                input("\nPressione ENTER para gravar a fala do atendente (ou Ctrl+C para sair)...")
                mic_audio = await asyncio.to_thread(_record_mic_utterance, mic_seconds, 16000)
                callee_text = await asyncio.to_thread(transcriber.transcribe_array, mic_audio, 16000)
                console.print(f"[bold yellow]Atendente (STT):[/bold yellow] {callee_text or '(silêncio)'}")
                if not callee_text:
                    continue
            else:
                try:
                    callee_text = console.input("\n[bold yellow]Atendente/URA > [/bold yellow]").strip()
                except (EOFError, KeyboardInterrupt):
                    break

            if not callee_text or callee_text.lower() in ("/sair", "/quit", "/exit", "quit", "exit"):
                break

            record.add_entry("callee", callee_text)
            messages.append({"role": "user", "content": callee_text})

            reply = await client.complete(messages, use_caller_tools=True)

            # Defensively catch small local LLMs that print `press_dtmf(...)` as plain text
            spoken_text, inline_calls = extract_inline_tool_calls(reply.text)
            all_tool_calls = list(reply.tool_calls)
            for idx, (tc_name, tc_args) in enumerate(inline_calls):
                all_tool_calls.append(
                    ToolCall(id=f"inline_tc_{turn_index}_{idx}", name=tc_name, arguments=tc_args)
                )

            # Process spoken response if present
            if spoken_text:
                turn_index += 1
                record.add_entry("agent", spoken_text)
                console.print(f"[bold green]Agente ({name}):[/bold green] {spoken_text}")
                if provider is not None:
                    synth = await provider.synthesize_async(spoken_text)
                    turn_wav = storage.call_dir(call_id) / f"turn_{turn_index:02d}_agent.wav"
                    save_wav(turn_wav, synth.audio, synth.sample_rate)
                    combined_sr = synth.sample_rate
                    combined_pcm.append(synth.to_pcm16_bytes())
                    console.print(
                        f"[dim]  TTS: {synth.duration_s:.2f}s áudio em {synth.elapsed_s:.2f}s "
                        f"(RTF {synth.rtf:.2f}x) -> {turn_wav.name}[/dim]"
                    )
                    if play_audio:
                        await asyncio.to_thread(_play_audio, synth.audio, synth.sample_rate)

            # Record assistant message into LLM history
            assistant_msg: dict[str, Any] = {"role": "assistant", "content": spoken_text or ""}
            if reply.tool_calls:
                assistant_msg["tool_calls"] = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.name,
                            "arguments": json.dumps(tc.arguments, ensure_ascii=False),
                        },
                    }
                    for tc in reply.tool_calls
                ]
            messages.append(assistant_msg)

            should_end = False
            structured_ids = {tc.id for tc in reply.tool_calls}
            for tc in all_tool_calls:
                if tc.name == "press_dtmf":
                    raw_digits = str(tc.arguments.get("digits", "")).strip()
                    reason = str(tc.arguments.get("reason", "")).strip()
                    try:
                        normalized = normalize_dtmf_digits(raw_digits)
                        record.dtmf_sent.append(normalized)
                        log_line = format_dtmf_log(normalized, reason)
                        record.add_entry("dtmf", log_line, digits=normalized, reason=reason)
                        console.print(f"[bold magenta]{log_line}[/bold magenta]")
                        dtmf_pcm = synthesize_dtmf_pcm16(normalized, sample_rate=combined_sr)
                        combined_pcm.append(dtmf_pcm)
                        if play_audio:
                            dtmf_float = np.frombuffer(dtmf_pcm, dtype=np.int16).astype(np.float32) / 32768.0
                            await asyncio.to_thread(_play_audio, dtmf_float, combined_sr)
                        tool_result = {"status": "sent", "digits": normalized}
                    except ValueError as exc:
                        tool_result = {"status": "error", "message": str(exc)}
                    if tc.id in structured_ids:
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc.id,
                                "content": json.dumps(tool_result, ensure_ascii=False),
                            }
                        )

                elif tc.name == "end_call":
                    reason = str(tc.arguments.get("reason", "Ligação concluída")).strip()
                    record.end_reason = reason
                    record.add_entry("system", f"Encerramento pelo agente: {reason}")
                    console.print(f"[bold cyan][Ligação encerrada: {reason}][/bold cyan]")
                    if tc.id in structured_ids:
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc.id,
                                "content": json.dumps({"status": "ending"}, ensure_ascii=False),
                            }
                        )
                    should_end = True

            if should_end:
                break

        record.status = "completed"
    except KeyboardInterrupt:
        record.status = "completed"
    finally:
        if combined_pcm:
            rec_path = storage.save_recording_pcm16(
                call_id,
                b"".join(combined_pcm),
                sample_rate=combined_sr,
                num_channels=1,
            )
            record.recording_path = str(rec_path)

        record.ended_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        record.summary = await summarize_call(record, settings, chat_client=client)
        paths = storage.save_call(record)

    console.print(
        Panel(
            f"[bold]{record.summary.headline_ru}[/bold]\n\n"
            f"{record.summary.summary_ru}\n\n"
            f"[dim]Arquivos salvos em: {storage.call_dir(call_id)}[/dim]",
            title="Итоги симуляции (RU)",
            border_style="blue",
        )
    )
    return record, paths
