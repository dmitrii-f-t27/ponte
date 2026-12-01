"""CLI entrypoints for br-caller: demo-voice, simulate, serve, and call."""

from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from br_caller.config import Settings
from br_caller.prompts import DEMO_VOICE_TEXT_PT_BR
from br_caller.tts import SUPPORTED_TTS_PROVIDERS, create_tts_provider, inspect_wav

app = typer.Typer(
    name="br-caller",
    help="Brazilian Portuguese (pt-BR) outbound AI phone-calling voice bot.",
    no_args_is_help=True,
)
console = Console()


def _ffprobe_duration(path: Path) -> float | None:
    """Verify audio duration independently using `ffprobe` if installed."""
    try:
        out = subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(path),
            ],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=10,
        ).strip()
        return round(float(out), 3)
    except Exception:
        return None


@app.command("demo-voice")
def demo_voice(
    providers: list[str] = typer.Option(
        ["kokoro", "chatterbox-mlx"],
        "--provider",
        "-p",
        help="TTS provider(s) to benchmark (kokoro, chatterbox-mlx, qwen3-mlx). Repeatable.",
    ),
    text: str = typer.Option(
        DEMO_VOICE_TEXT_PT_BR,
        "--text",
        "-t",
        help="Portuguese text to synthesize.",
    ),
    kokoro_voice: str = typer.Option(
        "pm_alex",
        "--kokoro-voice",
        help="Kokoro Portuguese male voice ID (pm_alex or pm_santa).",
    ),
    output_dir: Optional[Path] = typer.Option(
        None,
        "--output-dir",
        "-o",
        help="Directory to write generated WAV samples (defaults to ./samples).",
    ),
    play: bool = typer.Option(
        False,
        "--play",
        help="Play generated audio samples aloud after synthesis.",
    ),
) -> None:
    """Generate realistic male Brazilian Portuguese (pt-BR) voice samples and print benchmarks."""
    settings = Settings(kokoro_voice=kokoro_voice)
    settings.ensure_local_caches()
    out_dir = output_dir.resolve() if output_dir else settings.resolved_samples_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    console.print(
        Panel.fit(
            f"[bold]Texto pt-BR:[/bold]\n\"{text}\"\n\n"
            f"[bold]Diretório de saída:[/bold] {out_dir}",
            title="br-caller demo-voice",
            border_style="cyan",
        )
    )

    table = Table(title="Brazilian Portuguese Male TTS Benchmark")
    table.add_column("Provider", style="bold cyan")
    table.add_column("Voice / Model")
    table.add_column("Output WAV")
    table.add_column("Duration (s)", justify="right")
    table.add_column("Synth Time (s)", justify="right")
    table.add_column("RTF", justify="right")
    table.add_column("Sample Rate", justify="right")
    table.add_column("Size (KB)", justify="right")

    results_manifest: list[dict] = []

    for prov_name in providers:
        prov_key = prov_name.strip().lower()
        if prov_key not in SUPPORTED_TTS_PROVIDERS:
            console.print(
                f"[red]Unsupported provider '{prov_key}'. Choose from: {', '.join(SUPPORTED_TTS_PROVIDERS)}[/red]"
            )
            raise typer.Exit(code=2)

        console.print(f"\n[bold]>>> Running TTS provider: {prov_key}[/bold]")
        provider = create_tts_provider(settings, provider=prov_key, voice=kokoro_voice)
        provider.warmup()
        synth = provider.synthesize(text)

        if prov_key == "kokoro":
            filename = f"sample_kokoro_{kokoro_voice}_pt_br.wav"
        elif prov_key == "chatterbox-mlx":
            filename = "sample_chatterbox_multilingual_pt_br.wav"
        else:
            filename = "sample_qwen3_voicedesign_pt_br.wav"

        wav_path = out_dir / filename
        synth.save_wav(wav_path)
        wav_info = inspect_wav(wav_path)
        ffprobe_dur = _ffprobe_duration(wav_path)

        if wav_info["size_bytes"] <= 44 or wav_info["duration_s"] <= 0.1:
            raise RuntimeError(f"Generated sample {wav_path} appears invalid or empty: {wav_info}")

        entry = {
            "provider": prov_key,
            "voice": synth.voice,
            "file": str(wav_path),
            "filename": filename,
            "sample_rate": wav_info["sample_rate"],
            "channels": wav_info["channels"],
            "duration_wave_s": wav_info["duration_s"],
            "duration_ffprobe_s": ffprobe_dur,
            "synthesis_time_s": round(synth.elapsed_s, 3),
            "rtf": round(synth.rtf, 3),
            "size_bytes": wav_info["size_bytes"],
            "rms": wav_info["rms"],
            "peak": wav_info["peak"],
            "text": text,
        }
        results_manifest.append(entry)

        table.add_row(
            prov_key,
            synth.voice,
            filename,
            f"{wav_info['duration_s']:.2f}s",
            f"{synth.elapsed_s:.2f}s",
            f"{synth.rtf:.3f}x",
            f"{wav_info['sample_rate']} Hz",
            f"{wav_info['size_bytes'] / 1024:.1f}",
        )

        if play:
            import sounddevice as sd

            sd.play(synth.audio, samplerate=synth.sample_rate)
            sd.wait()

    manifest_path = out_dir / "benchmarks.json"
    manifest_path.write_text(json.dumps(results_manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    console.print()
    console.print(table)
    console.print("\n[bold green]Reproduzir no macOS:[/bold green]")
    for item in results_manifest:
        console.print(f"  afplay {item['file']}")


@app.command("simulate")
def simulate(
    goal: str = typer.Option(
        ...,
        "--goal",
        "-g",
        help="Objetivo da ligação em português ou russo.",
    ),
    tts: Optional[str] = typer.Option(
        None,
        "--tts",
        help="Override TTS provider (kokoro, chatterbox-mlx, qwen3-mlx).",
    ),
    llm_provider: Optional[str] = typer.Option(
        None,
        "--llm-provider",
        help="Override LLM provider (ollama, openai, anthropic, gemini).",
    ),
    llm_model: Optional[str] = typer.Option(
        None,
        "--llm-model",
        help="Override LLM model name.",
    ),
    caller_name: Optional[str] = typer.Option(
        None,
        "--caller-name",
        help="Nome do chamador brasileiro (padrão: Lucas).",
    ),
    target_name: Optional[str] = typer.Option(
        None,
        "--target-name",
        help="Nome da clínica/hospital de destino.",
    ),
    play: bool = typer.Option(
        False,
        "--play/--no-play",
        help="Reproduzir as respostas do agente em áudio no alto-falante.",
    ),
    mic: bool = typer.Option(
        False,
        "--mic",
        help="Usar microfone local + Whisper STT em vez de digitar texto.",
    ),
    mic_seconds: float = typer.Option(
        5.0,
        "--mic-seconds",
        help="Duração da gravação de microfone por turno quando --mic está ativo.",
    ),
    no_audio: bool = typer.Option(
        False,
        "--no-audio",
        help="Desativar síntese TTS (apenas texto + ferramentas DTMF/end_call).",
    ),
    turn: Optional[list[str]] = typer.Option(
        None,
        "--turn",
        help="Turno pré-gravado do atendente/URA para teste automatizado (repetível).",
    ),
) -> None:
    """Run a local dry-run test of the Brazilian Portuguese caller without Twilio."""
    overrides: dict = {}
    if tts:
        overrides["tts_provider"] = tts
    if llm_provider:
        overrides["llm_provider"] = llm_provider
    if llm_model:
        overrides["llm_model"] = llm_model
    if caller_name:
        overrides["caller_name"] = caller_name

    settings = Settings(**overrides)
    settings.ensure_local_caches()
    from br_caller.simulator import run_local_simulation

    asyncio.run(
        run_local_simulation(
            settings,
            goal=goal,
            caller_name=caller_name,
            target_name=target_name,
            tts_provider_name=tts,
            play_audio=play,
            use_mic=mic,
            mic_seconds=mic_seconds,
            scripted_turns=turn,
            synthesize_audio=not no_audio,
        )
    )


@app.command("serve")
def serve(
    host: Optional[str] = typer.Option(None, "--host", help="Bind host (default from .env)."),
    port: Optional[int] = typer.Option(None, "--port", help="Bind port (default from .env)."),
    no_warmup: bool = typer.Option(
        False,
        "--no-warmup",
        help="Skip TTS model warmup on startup.",
    ),
) -> None:
    """Start the FastAPI + Twilio Media Streams WebSocket server."""
    import uvicorn

    settings = Settings()
    settings.ensure_local_caches()
    bind_host = host or settings.host
    bind_port = port or settings.port

    from br_caller.server import create_app

    fastapi_app = create_app(settings, warmup_tts=not no_warmup)
    console.print(
        Panel.fit(
            f"[bold green]br-caller server[/bold green]\n"
            f"Listening: http://{bind_host}:{bind_port}\n"
            f"Public URL: {settings.public_base_url or '(set PUBLIC_BASE_URL in .env)'}\n"
            f"TwiML Webhook: /twilio/voice\n"
            f"Media Stream WS: /ws/{{call_id}}\n"
            f"TTS: {settings.tts_provider} | STT: {settings.stt_provider} | "
            f"LLM: {settings.llm_provider}/{settings.llm_model}",
            border_style="green",
        )
    )
    uvicorn.run(fastapi_app, host=bind_host, port=bind_port, log_level="info")


@app.command("ui")
def ui_cmd(
    host: str = typer.Option("127.0.0.1", "--host", help="Bind host for the local web app."),
    port: int = typer.Option(8765, "--port", help="Bind port for the local web app."),
    persona: str = typer.Option(
        "ponte",
        "--persona",
        help="Single-purpose app persona: 'ponte' (Translator & Interview Co-Pilot) or 'brcaller' (Outbound Phone Caller).",
    ),
    open_browser: bool = typer.Option(
        True,
        "--open/--no-open",
        help="Automatically open the web application in the default browser.",
    ),
    no_warmup: bool = typer.Option(
        False,
        "--no-warmup",
        help="Skip TTS model warmup on startup.",
    ),
) -> None:
    """Launch Ponte (Translator) or BR-Caller (Outbound Phone Agent) as a dedicated single-purpose app."""
    import threading
    import webbrowser

    import uvicorn

    chosen_persona = "brcaller" if persona.strip().lower() == "brcaller" else "ponte"
    settings = Settings(app_persona=chosen_persona)
    settings.ensure_local_caches()
    from br_caller.server import create_app

    suffix = "/?app=brcaller" if chosen_persona == "brcaller" else "/"
    url = f"http://{host}:{port}{suffix}"
    title_str = (
        "BR-Caller — Outbound AI Phone Agent"
        if chosen_persona == "brcaller"
        else "Ponte (T · Translator) — Live Call & Interview Co-Pilot"
    )
    fastapi_app = create_app(settings, warmup_tts=not no_warmup)
    console.print(
        Panel.fit(
            f"[bold green]{title_str}[/bold green]\n"
            f"URL: [bold underline]{url}[/bold underline]\n"
            f"TTS: {settings.tts_provider} | LLM: {settings.llm_provider}/{settings.llm_model}",
            border_style="cyan",
        )
    )
    if open_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    uvicorn.run(fastapi_app, host=host, port=port, log_level="info")


@app.command("call")
def call_cmd(
    to: str = typer.Option(
        ...,
        "--to",
        help="Número de destino em formato E.164 (ex.: +554832297777).",
    ),
    goal: str = typer.Option(
        ...,
        "--goal",
        "-g",
        help="Objetivo da ligação (ex.: confirmar ultrassom com Doppler venoso particular hoje).",
    ),
    target_name: Optional[str] = typer.Option(
        None,
        "--target-name",
        help="Nome do hospital ou clínica (opcional).",
    ),
    caller_name: Optional[str] = typer.Option(
        None,
        "--caller-name",
        help="Nome do chamador (padrão do .env: Lucas).",
    ),
    extra_context: Optional[str] = typer.Option(
        None,
        "--extra-context",
        help="Informações adicionais úteis para a ligação.",
    ),
) -> None:
    """Launch an outbound Brazilian Portuguese AI phone call via Twilio REST API."""
    settings = Settings()
    settings.ensure_local_caches()
    from br_caller.telephony.twilio_client import place_outbound_call

    try:
        result = place_outbound_call(
            settings,
            to_number=to,
            goal=goal,
            caller_name=caller_name,
            target_name=target_name,
            extra_context=extra_context,
        )
    except ValueError as exc:
        console.print(f"[bold red]Erro de configuração:[/bold red] {exc}")
        raise typer.Exit(code=2)

    console.print(
        Panel.fit(
            f"[bold green]Ligação iniciada via Twilio![/bold green]\n"
            f"Call ID local: {result.call_id}\n"
            f"Twilio Call SID: {result.twilio_call_sid}\n"
            f"De: {result.from_number}  →  Para: {result.to_number}\n"
            f"Status: {result.status}\n"
            f"TwiML Webhook: {result.twiml_url}\n\n"
            f"[dim]Certifique-se de que `br-caller serve` e o túnel (cloudflared/ngrok) "
            f"estão ativos.\n"
            f"Gravação, transcrição PT-BR e resumo RU serão salvos em: "
            f"{settings.resolved_calls_dir / result.call_id}[/dim]",
            border_style="green",
        )
    )


def main() -> None:
    app()


if __name__ == "__main__":
    main()
