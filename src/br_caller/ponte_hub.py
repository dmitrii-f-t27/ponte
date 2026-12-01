"""Ponte Live Call Channel Engine (Core Audio Process Tap + BlackHole 2ch + Personal Output) & Places Search."""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import tempfile
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import numpy as np
from loguru import logger
from scipy.signal import resample_poly

from br_caller.config import Settings
from br_caller.languages import get_language_profile
from br_caller.llm.chat_client import UnifiedChatClient

PONTE_APP_PATH = Path("/Applications/Ponte.app")

# Known Whisper silence/noise hallucinations across PT/EN/ES/RU to ignore on quiet buffers
WHISPER_HALLUCINATION_PHRASES = {
    "obrigado",
    "obrigado.",
    "obrigada.",
    "legendas pela comunidade amara.org",
    "subtitles by the amara.org community",
    "thank you.",
    "thank you for watching.",
    "thanks for watching!",
    "gracias.",
    "subtítulos realizados por la comunidad de amara.org",
    "продолжение следует...",
    "субтитры сделал dimatorzok",
    "редактор субтитров а.семкин корректор а.егорова",
    "спасибо за просмотр!",
    "you",
    ".",
}


def resolve_audio_probe_binary() -> Path | None:
    """Locate the native PonteAudio `AudioProbe` binary for Core Audio Process Tap & HAL routing."""
    env_bin = os.environ.get("PONTE_AUDIO_PROBE", "").strip()
    here = Path(__file__).resolve()
    repo_root = here.parent.parent.parent
    candidates = [
        Path(env_bin) if env_bin else None,
        repo_root / "macos" / "bin" / "AudioProbe",
        Path("/Applications/Ponte.app/Contents/MacOS/AudioProbe"),
        Path("/Users/ssdm4/Desktop/Ponte.app/Contents/MacOS/AudioProbe"),
        Path("/Volumes/SSDD/PROGS/br-caller/macos/bin/AudioProbe"),
        Path("/Volumes/SSDD/Workspaces/M4/clodex/ponte/.build/out/Products/Release/AudioProbe"),
    ]
    for cand in candidates:
        if cand is not None and cand.is_file() and os.access(cand, os.X_OK):
            return cand
    return None


def _parse_audio_probe_devices(probe: Path) -> dict[str, Any]:
    """Run `AudioProbe devices` and parse input, output, BlackHole, and loudspeaker warning metadata."""
    res = subprocess.run(
        [str(probe), "devices"],
        capture_output=True,
        text=True,
        timeout=4,
    )
    out = res.stdout or ""
    listen_devices: list[dict[str, Any]] = []
    mic_devices: list[dict[str, Any]] = []
    blackhole_name: str | None = None
    suggested_mic: str | None = None
    suggested_listen: str | None = None
    default_output: str | None = None
    speaker_warning = False

    dev_re = re.compile(
        r"^\s*\[(\d+)\]\s+(.+?)\s+in=(\d+)\s+out=(\d+)\s+(\d+|\?)\s*Hz\s+kind=(.+?)\s+uid=(\S+)(?:\s+\((.+)\))?$"
    )
    for line in out.splitlines():
        m = dev_re.match(line)
        if m:
            dev_id = int(m.group(1))
            name = m.group(2).strip()
            in_ch = int(m.group(3))
            out_ch = int(m.group(4))
            sr = int(m.group(5)) if m.group(5).isdigit() else 48000
            kind = m.group(6).strip()
            uid = m.group(7).strip()
            marks = m.group(8) or ""
            is_bh = kind.lower() == "blackhole" or "blackhole" in name.lower()
            is_tap = "ponte tap" in kind.lower() or "aggregate" in kind.lower()

            if is_bh and out_ch > 0:
                blackhole_name = name

            if out_ch > 0 and not is_bh and not is_tap:
                is_default_out = "default output" in marks
                has_spk_warn = "loudspeaker" in marks
                if is_default_out and has_spk_warn:
                    speaker_warning = True
                listen_devices.append(
                    {
                        "id": dev_id,
                        "name": name,
                        "channels": out_ch,
                        "sample_rate": sr,
                        "kind": kind,
                        "uid": uid,
                        "is_default": is_default_out,
                        "is_loudspeaker": has_spk_warn,
                    }
                )

            if in_ch > 0 and not is_bh and not is_tap:
                mic_devices.append(
                    {
                        "id": dev_id,
                        "name": name,
                        "channels": in_ch,
                        "sample_rate": sr,
                        "kind": kind,
                        "uid": uid,
                        "is_default": "default input" in marks,
                    }
                )
            continue

        if line.startswith("default output:"):
            default_output = line.split(":", 1)[1].strip()
        elif line.startswith("suggested mic:"):
            parts = line.split(";")
            suggested_mic = parts[0].split(":", 1)[1].strip()
            if len(parts) > 1 and ":" in parts[1]:
                suggested_listen = parts[1].split(":", 1)[1].strip()
        elif line.startswith("BlackHole: found"):
            bh_part = line.replace("BlackHole: found", "").strip()
            blackhole_name = re.sub(r"\s*\[\d+\]\s*$", "", bh_part).strip() or blackhole_name

    if suggested_listen and "blackhole" in suggested_listen.lower():
        suggested_listen = None
    if not suggested_listen and listen_devices:
        suggested_listen = listen_devices[0]["name"]

    return {
        "blackhole_name": blackhole_name,
        "listen_devices": listen_devices,
        "mic_devices": mic_devices,
        "suggested_mic": suggested_mic,
        "suggested_listen": suggested_listen,
        "default_output": default_output,
        "speaker_warning": speaker_warning,
    }


def _parse_audio_probe_apps_and_inputs(probe: Path, target_bundle_id: str | None = None) -> dict[str, Any]:
    """Run `AudioProbe apps` and `AudioProbe inputs` to inspect call apps and BlackHole listener state."""
    apps_res = subprocess.run([str(probe), "apps"], capture_output=True, text=True, timeout=4)
    call_apps: list[dict[str, Any]] = []
    app_re = re.compile(r"^\s*(.+?)\s+\[([^\]]+)\]\s+pids=([0-9,]+)(?:\s+\((.+)\))?$")
    for line in (apps_res.stdout or "").splitlines():
        m = app_re.match(line)
        if not m:
            continue
        name = m.group(1).strip()
        bundle_id = m.group(2).strip()
        if bundle_id == "app.ponte.translator":
            continue
        marks = m.group(4) or ""
        is_call = "call app" in marks.lower() or any(
            k in name.lower() or k in bundle_id.lower()
            for k in ("meet", "chrome", "browser", "safari", "zoom", "telegram", "whatsapp", "teams", "facetime")
        )
        is_playing = "playing" in marks.lower()
        call_apps.append(
            {
                "name": name,
                "bundle_id": bundle_id,
                "pids": [int(x) for x in m.group(3).split(",") if x.isdigit()],
                "is_call_app": is_call,
                "is_playing": is_playing,
            }
        )

    call_apps.sort(key=lambda a: (not a["is_playing"], not a["is_call_app"], a["name"].lower()))

    inp_cmd = [str(probe), "inputs"]
    if target_bundle_id and target_bundle_id != "system":
        inp_cmd.extend(["--bundle", target_bundle_id])
    inp_res = subprocess.run(inp_cmd, capture_output=True, text=True, timeout=4)

    listener_status = "NOBODY"
    listener_detail = ""
    bh_input_running = False
    for line in (inp_res.stdout or "").splitlines():
        if line.startswith("Listener status:"):
            rest = line.split(":", 1)[1].strip()
            if "—" in rest:
                st, det = rest.split("—", 1)
                listener_status = st.strip()
                listener_detail = det.strip()
            else:
                listener_status = rest.strip()
        elif line.startswith("BlackHole input running somewhere"):
            bh_input_running = line.strip().endswith("yes")

    return {
        "call_apps": call_apps,
        "listener_status": listener_status,
        "listener_detail": listener_detail,
        "blackhole_input_running": bh_input_running,
    }


def inspect_ponte_and_audio_devices(target_bundle_id: str | None = None) -> dict[str, Any]:
    """Inspect all Ponte audio channels: BlackHole 2ch, personal headphones/speakers, mic, and Meet apps."""
    ponte_installed = PONTE_APP_PATH.exists()
    ponte_running = False
    try:
        res = subprocess.run(["pgrep", "-x", "Ponte"], capture_output=True, text=True, timeout=2)
        ponte_running = res.returncode == 0
    except Exception:
        ponte_running = False

    blackhole_output_idx: int | None = None
    blackhole_input_idx: int | None = None
    blackhole_sr: int = 48000
    output_devices: list[dict[str, Any]] = []
    try:
        import sounddevice as sd

        for idx, dev in enumerate(sd.query_devices()):
            name = str(dev.get("name", ""))
            max_out = int(dev.get("max_output_channels", 0))
            max_in = int(dev.get("max_input_channels", 0))
            sr = int(float(dev.get("default_samplerate", 48000)))
            if max_out > 0:
                output_devices.append({"index": idx, "name": name, "channels": max_out, "sample_rate": sr})
            if "blackhole" in name.lower():
                blackhole_sr = sr
                if max_out > 0 and blackhole_output_idx is None:
                    blackhole_output_idx = idx
                if max_in > 0 and blackhole_input_idx is None:
                    blackhole_input_idx = idx
    except Exception as exc:
        logger.warning(f"sounddevice query failed: {exc}")

    probe = resolve_audio_probe_binary()
    probe_devs: dict[str, Any] = {}
    probe_apps: dict[str, Any] = {}
    if probe is not None:
        try:
            probe_devs = _parse_audio_probe_devices(probe)
            probe_apps = _parse_audio_probe_apps_and_inputs(probe, target_bundle_id=target_bundle_id)
        except Exception as exc:
            logger.warning(f"AudioProbe inspection failed: {exc}")

    bh_name = probe_devs.get("blackhole_name") or ("BlackHole 2ch" if blackhole_output_idx is not None else None)
    listen_devices = probe_devs.get("listen_devices") or [
        {"id": d["index"], "name": d["name"], "channels": d["channels"], "sample_rate": d["sample_rate"], "is_default": False}
        for d in output_devices
        if "blackhole" not in d["name"].lower()
    ]
    suggested_listen = probe_devs.get("suggested_listen") or (listen_devices[0]["name"] if listen_devices else None)

    return {
        "ponte_installed": ponte_installed,
        "ponte_app_path": str(PONTE_APP_PATH) if ponte_installed else None,
        "ponte_running": ponte_running,
        "audio_probe_available": probe is not None,
        "blackhole_available": bh_name is not None or blackhole_output_idx is not None,
        "blackhole_device_name": bh_name or "BlackHole 2ch",
        "blackhole_sample_rate": blackhole_sr,
        "blackhole_output_index": blackhole_output_idx,
        "blackhole_input_index": blackhole_input_idx,
        "output_devices": output_devices,
        "listen_devices": listen_devices,
        "suggested_listen_device": suggested_listen,
        "mic_devices": probe_devs.get("mic_devices") or [],
        "suggested_mic_device": probe_devs.get("suggested_mic"),
        "speaker_warning": bool(probe_devs.get("speaker_warning", False)),
        "call_apps": probe_apps.get("call_apps") or [],
        "listener_status": probe_apps.get("listener_status") or ("NOBODY" if bh_name else "NO BLACKHOLE"),
        "listener_detail": probe_apps.get("listener_detail") or "",
        "blackhole_input_running": bool(probe_apps.get("blackhole_input_running", False)),
    }


def launch_ponte_app() -> dict[str, Any]:
    """Open /Applications/Ponte.app on macOS."""
    if not PONTE_APP_PATH.exists():
        raise FileNotFoundError("Приложение /Applications/Ponte.app не найдено.")
    subprocess.run(["/usr/bin/open", str(PONTE_APP_PATH)], check=True, timeout=10)
    return inspect_ponte_and_audio_devices()


def _wav_duration_timeout(wav_path: Path, extra_seconds: float = 10.0) -> float:
    """Compute a bounded playback timeout from the WAV duration so hung devices fail fast."""
    try:
        import wave

        with wave.open(str(wav_path), "rb") as wf:
            frames = wf.getnframes()
            sr = wf.getframerate() or 24000
            dur = float(frames) / float(sr) if sr > 0 else 5.0
            return max(10.0, min(180.0, dur + extra_seconds))
    except Exception:
        return 30.0


def _play_float32_to_blackhole_sounddevice(audio: np.ndarray, sample_rate: int) -> bool:
    """Pure sounddevice fallback into BlackHole 2ch without ever invoking AudioProbe (no recursion)."""
    if audio.size == 0:
        return False
    info = inspect_ponte_and_audio_devices()
    bh_idx = info.get("blackhole_output_index")
    target_sr = int(info.get("blackhole_sample_rate") or 48000)
    if bh_idx is None:
        return False
    try:
        import sounddevice as sd

        mono = audio.astype(np.float32)
        if int(sample_rate) != target_sr and sample_rate > 0:
            mono = resample_poly(mono, target_sr, int(sample_rate)).astype(np.float32)
        stereo = np.column_stack([mono, mono]).astype(np.float32)
        sd.play(stereo, samplerate=target_sr, device=int(bh_idx))
        sd.wait()
        return True
    except Exception as exc:
        logger.warning(f"BlackHole sounddevice playback failed: {exc}")
        return False


def play_wav_to_call_channel(wav_path: Path, blackhole_name: str = "BlackHole 2ch") -> bool:
    """Play synthesized partner-language WAV strictly into BlackHole 2ch (into Google Meet / Zoom).

    Uses native PonteAudio `DeviceAudioPlayer` (`AudioProbe play --device "BlackHole 2ch"`) when available,
    so your translated voice goes ONLY into the call microphone and never plays in your own headphones.
    """
    probe = resolve_audio_probe_binary()
    if probe is not None and wav_path.is_file():
        timeout_s = _wav_duration_timeout(wav_path)
        try:
            res = subprocess.run(
                [str(probe), "play", "--device", blackhole_name, str(wav_path)],
                capture_output=True,
                text=True,
                timeout=timeout_s,
            )
            if res.returncode == 0:
                return True
            logger.warning(f"AudioProbe play to BlackHole returned {res.returncode}: {res.stderr or res.stdout}")
        except subprocess.TimeoutExpired:
            logger.warning(f"AudioProbe play to BlackHole timed out after {timeout_s:.1f}s — not replaying.")
            return False
        except Exception as exc:
            logger.warning(f"AudioProbe play to BlackHole failed: {exc}")

    # One-way fallback strictly via sounddevice (never calls back into play_wav_to_call_channel)
    try:
        import soundfile as sf

        data, sr = sf.read(str(wav_path), dtype="float32")
        if data.ndim > 1:
            data = data.mean(axis=1)
        return _play_float32_to_blackhole_sounddevice(data, int(sr))
    except Exception as exc:
        logger.warning(f"Fallback BlackHole WAV playback failed: {exc}")
        return False


def play_audio_to_blackhole(audio: np.ndarray, sample_rate: int) -> bool:
    """Route mono float32 synthesized speech directly into the BlackHole 2ch virtual mic."""
    if audio.size == 0:
        return False
    probe = resolve_audio_probe_binary()
    if probe is not None:
        try:
            import soundfile as sf

            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                tmp_path = Path(tmp.name)
            try:
                sf.write(str(tmp_path), audio.astype(np.float32), int(sample_rate), subtype="PCM_16")
                return play_wav_to_call_channel(tmp_path)
            finally:
                tmp_path.unlink(missing_ok=True)
        except Exception as exc:
            logger.warning(f"Temp WAV AudioProbe BlackHole route failed: {exc}")

    return _play_float32_to_blackhole_sounddevice(audio, sample_rate)


def play_wav_to_personal_output(wav_path: Path, listen_device: str | None = None) -> tuple[bool, str]:
    """Play translated native-language WAV ONLY into the user's headphones/speakers — NEVER into BlackHole!"""
    info = inspect_ponte_and_audio_devices()
    chosen = (listen_device or "").strip()
    if not chosen or "blackhole" in chosen.lower():
        chosen = str(info.get("suggested_listen_device") or "").strip()

    if not chosen or "blackhole" in chosen.lower():
        return False, "Не найдено личное устройство вывода (наушники/динамики)"

    probe = resolve_audio_probe_binary()
    if probe is not None and wav_path.is_file():
        timeout_s = _wav_duration_timeout(wav_path)
        try:
            res = subprocess.run(
                [str(probe), "play", "--device", chosen, str(wav_path)],
                capture_output=True,
                text=True,
                timeout=timeout_s,
            )
            if res.returncode == 0:
                return True, chosen
            logger.warning(f"AudioProbe personal output play failed ({chosen}): {res.stderr or res.stdout}")
        except subprocess.TimeoutExpired:
            logger.warning(f"AudioProbe personal output timed out after {timeout_s:.1f}s ({chosen})")
            return False, chosen
        except Exception as exc:
            logger.warning(f"AudioProbe personal output exception ({chosen}): {exc}")

    # Fallback via sounddevice pinned to the non-BlackHole output index
    try:
        import sounddevice as sd
        import soundfile as sf

        out_idx: int | None = None
        out_sr = 48000
        for d in info.get("output_devices") or []:
            if chosen.lower() in d["name"].lower() and "blackhole" not in d["name"].lower():
                out_idx = int(d["index"])
                out_sr = int(d.get("sample_rate") or 48000)
                break
        if out_idx is None:
            return False, chosen

        data, sr = sf.read(str(wav_path), dtype="float32")
        if data.ndim > 1:
            data = data.mean(axis=1)
        if int(sr) != out_sr and sr > 0:
            data = resample_poly(data, out_sr, int(sr)).astype(np.float32)
        stereo = np.column_stack([data, data]).astype(np.float32)
        sd.play(stereo, samplerate=out_sr, device=out_idx)
        sd.wait()
        return True, chosen
    except Exception as exc:
        logger.warning(f"Fallback personal output playback failed: {exc}")
        return False, chosen


def is_likely_whisper_hallucination(text: str) -> bool:
    """Filter out standard Whisper hallucinations produced on near-silent call audio."""
    cleaned = re.sub(r"\s+", " ", text.strip()).lower()
    if not cleaned or len(cleaned) < 2:
        return True
    if cleaned in WHISPER_HALLUCINATION_PHRASES:
        return True
    if any(h in cleaned for h in ("amara.org", "dimatorzok", "субтитры сделал", "редактор субтитров")):
        return True
    return False


GREETINGS_BY_LANG: dict[str, str] = {
    "PT-BR": (
        "Olá! Prazer em falar com você! Estou usando meu assistente de voz para conversar "
        "com você em português com clareza. Como você está?"
    ),
    "EN": (
        "Hi there! Great to meet you! I'm using my live voice assistant so we can speak "
        "smoothly and clearly in English. How are you doing today?"
    ),
    "ES": (
        "¡Hola! ¡Mucho gusto saludarte! Estoy usando mi asistente de voz para conversar "
        "contigo con total claridad en español. ¿Qué tal estás?"
    ),
    "RU": (
        "Здравствуйте! Рад вас слышать! Я подключил голосового помощника для удобного "
        "разговора. Как ваши дела?"
    ),
}


@dataclass
class PonteCopilotSession:
    """Rolling state of a live video/audio call with Ponte Co-Pilot."""

    session_id: str
    partner_lang: str = "EN"
    my_lang: str = "RU"
    interview_mode: bool = False
    interview_focus: str = "asic_fpga"
    turns: list[dict[str, Any]] = field(default_factory=list)
    essence_bullets: list[str] = field(default_factory=list)
    suggested_replies: list[dict[str, str]] = field(default_factory=list)
    camera_cue_partner: str = ""
    camera_cue_native: str = ""
    latest_copilot_card: dict[str, Any] | None = None


class PonteLiveCallMonitor:
    """Background Core Audio Process Tap loop capturing incoming call audio (Google Meet / Zoom / Telegram)."""

    def __init__(self) -> None:
        self.running: bool = False
        self.session_id: str | None = None
        self.source_bundle_id: str = "system"
        self.source_label: str = "Весь звук Мака (Google Meet / Zoom)"
        self.my_lang: str = "RU"
        self.partner_lang: str = "EN"
        self.tts_provider: str = "kokoro"
        self.listen_device: str | None = None
        self.speak_incoming: bool = True
        self.mute_original: bool = False
        self.interview_mode: bool = False
        self.interview_focus: str = "asic_fpga"
        self.chunk_seconds: float = 2.6
        self.last_rms: float = 0.0
        self.last_peak: float = 0.0
        self.last_error: str | None = None
        self.silence_warning: bool = False
        self.chunks_captured: int = 0
        self.phrases_translated: int = 0
        self.outgoing_busy_until: float = 0.0
        self._task: asyncio.Task[None] | None = None

    def mark_outgoing_speech(self, duration_s: float) -> None:
        """Suppress incoming tap echo while Ponte is speaking into BlackHole (+ 0.7s guard)."""
        self.outgoing_busy_until = max(
            self.outgoing_busy_until,
            time.monotonic() + max(0.5, float(duration_s)) + 0.7,
        )

    def get_state(self) -> dict[str, Any]:
        return {
            "running": self.running,
            "session_id": self.session_id,
            "source_bundle_id": self.source_bundle_id,
            "source_label": self.source_label,
            "my_lang": self.my_lang,
            "partner_lang": self.partner_lang,
            "tts_provider": self.tts_provider,
            "listen_device": self.listen_device,
            "speak_incoming": self.speak_incoming,
            "mute_original": self.mute_original,
            "interview_mode": self.interview_mode,
            "interview_focus": self.interview_focus,
            "chunk_seconds": round(self.chunk_seconds, 2),
            "last_rms": round(self.last_rms, 5),
            "last_peak": round(self.last_peak, 5),
            "last_error": self.last_error,
            "silence_warning": self.silence_warning,
            "chunks_captured": self.chunks_captured,
            "phrases_translated": self.phrases_translated,
        }

    async def stop(self) -> dict[str, Any]:
        self.running = False
        if self._task is not None and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None
        return self.get_state()

    async def start(
        self,
        *,
        session_id: str,
        source_bundle_id: str,
        source_label: str,
        my_lang: str,
        partner_lang: str,
        tts_provider: str,
        listen_device: str | None,
        speak_incoming: bool,
        mute_original: bool,
        interview_mode: bool = False,
        interview_focus: str = "asic_fpga",
        chunk_seconds: float = 2.6,
        on_captured_wav: Callable[[Path], Awaitable[bool]],
    ) -> dict[str, Any]:
        await self.stop()
        probe = resolve_audio_probe_binary()
        if probe is None:
            raise RuntimeError("Нативный модуль захвата звука AudioProbe не найден.")

        self.running = True
        self.session_id = session_id
        self.source_bundle_id = source_bundle_id or "system"
        self.source_label = source_label or self.source_bundle_id
        self.my_lang = my_lang
        self.partner_lang = partner_lang
        self.tts_provider = tts_provider
        self.listen_device = listen_device
        self.speak_incoming = speak_incoming
        self.mute_original = mute_original
        self.interview_mode = interview_mode
        self.interview_focus = interview_focus or "asic_fpga"
        self.chunk_seconds = max(1.8, min(6.0, float(chunk_seconds)))
        self.last_error = None
        self.silence_warning = False
        self.chunks_captured = 0

        async def _worker(q: asyncio.Queue[Path]) -> None:
            while self.running:
                wav_item = await q.get()
                try:
                    if time.monotonic() < self.outgoing_busy_until:
                        continue
                    handled = await on_captured_wav(wav_item)
                    if handled:
                        self.phrases_translated += 1
                except asyncio.CancelledError:
                    break
                except Exception as exc:
                    self.last_error = str(exc)
                    logger.warning(f"Live call worker error: {exc}")
                finally:
                    wav_item.unlink(missing_ok=True)
                    q.task_done()

        async def _loop() -> None:
            wav_queue: asyncio.Queue[Path] = asyncio.Queue(maxsize=8)
            worker_task = asyncio.create_task(_worker(wav_queue))
            zero_Digital_streak = 0
            active_proc: asyncio.subprocess.Process | None = None
            active_wav: Path | None = None
            try:
                while self.running:
                    try:
                        if time.monotonic() < self.outgoing_busy_until:
                            await asyncio.sleep(0.35)
                            continue

                        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                            wav_path = Path(tmp.name)
                        active_wav = wav_path

                        cmd = [str(probe), "tap"]
                        if self.source_bundle_id and self.source_bundle_id != "system":
                            cmd.extend(["--bundle", self.source_bundle_id])
                        else:
                            cmd.append("--system")
                        cmd.extend(["--seconds", f"{self.chunk_seconds:.1f}", "--out", str(wav_path)])
                        if self.mute_original:
                            cmd.append("--mute")

                        proc = await asyncio.create_subprocess_exec(
                            *cmd,
                            stdout=asyncio.subprocess.PIPE,
                            stderr=asyncio.subprocess.PIPE,
                        )
                        active_proc = proc
                        try:
                            stdout_b, _ = await asyncio.wait_for(
                                proc.communicate(),
                                timeout=self.chunk_seconds + 5.0,
                            )
                        except asyncio.TimeoutError:
                            proc.kill()
                            wav_path.unlink(missing_ok=True)
                            active_proc = None
                            active_wav = None
                            continue
                        active_proc = None

                        out_text = (stdout_b or b"").decode("utf-8", errors="ignore")
                        if "NOTE: every sample is exactly 0" in out_text:
                            zero_Digital_streak += 1
                            if zero_Digital_streak >= 2:
                                self.silence_warning = True
                        else:
                            zero_Digital_streak = 0
                            self.silence_warning = False

                        m_tot = re.search(r"total:.*rms=([0-9.]+).*peak=([0-9.]+)", out_text)
                        if m_tot:
                            self.last_rms = float(m_tot.group(1))
                            self.last_peak = float(m_tot.group(2))

                        self.chunks_captured += 1

                        if (
                            wav_path.is_file()
                            and wav_path.stat().st_size > 4000
                            and self.last_peak >= 0.015
                            and self.last_rms >= 0.0028
                            and time.monotonic() >= self.outgoing_busy_until
                            and not wav_queue.full()
                        ):
                            active_wav = None
                            await wav_queue.put(wav_path)
                        else:
                            wav_path.unlink(missing_ok=True)
                            active_wav = None
                    except asyncio.CancelledError:
                        if active_proc is not None and active_proc.returncode is None:
                            try:
                                active_proc.kill()
                            except Exception:
                                pass
                        if active_wav is not None:
                            active_wav.unlink(missing_ok=True)
                        break
                    except Exception as exc:
                        if active_wav is not None:
                            active_wav.unlink(missing_ok=True)
                            active_wav = None
                        self.last_error = str(exc)
                        logger.warning(f"Live call tap iteration error: {exc}")
                        await asyncio.sleep(1.0)
            finally:
                worker_task.cancel()
                while not wav_queue.empty():
                    try:
                        leftover = wav_queue.get_nowait()
                        leftover.unlink(missing_ok=True)
                    except Exception:
                        break

        self._task = asyncio.create_task(_loop())
        return self.get_state()


def _extract_json_dict(raw: str) -> dict[str, Any]:
    cleaned = raw.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, flags=re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    else:
        s = cleaned.find("{")
        e = cleaned.rfind("}")
        if s != -1 and e != -1 and e > s:
            cleaned = cleaned[s : e + 1]
    return json.loads(cleaned)


async def humanize_and_translate_outgoing(
    settings: Settings,
    *,
    user_thought: str,
    target_lang: str,
    history: list[dict[str, Any]],
) -> str:
    """Turn user's native-language speech/thought into natural 1st-person speech in target_lang."""
    profile = get_language_profile(target_lang)
    recent = "\n".join(f"{t['role']}: {t['text']}" for t in history[-6:])
    sys_prompt = (
        f"You are a live call speech interpreter helping the user speak {profile.native_name} ({profile.code}).\n"
        f"Convert the user's message or instruction into natural, warm, polite, conversational "
        f"FIRST-PERSON human speech in {profile.native_name}.\n"
        f"Rules:\n"
        f"- Output ONLY the exact spoken phrase in {profile.native_name}, with NO quotes, NO explanations, NO markdown.\n"
        f"- Keep it concise and natural (1–2 sentences), exactly how a native speaker talks on Google Meet."
    )
    user_msg = (
        (f"Recent call context:\n{recent}\n\n" if recent else "")
        + f"User's message in their native language to convey in {profile.native_name}:\n{user_thought.strip()}"
    )
    client = UnifiedChatClient(settings)
    res = await client.complete(
        messages=[
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": user_msg},
        ],
        temperature=0.3,
        max_tokens=180,
    )
    return res.text.strip().strip('"«»')


async def translate_incoming_and_suggest_replies(
    settings: Settings,
    *,
    partner_text: str,
    partner_lang: str,
    my_lang: str,
    history: list[dict[str, Any]],
    interview_mode: bool = False,
    interview_focus: str = "asic_fpga",
) -> dict[str, Any]:
    """Translate partner's speech into user's native language, generate eye-level camera cue, and suggest 3 replies."""
    partner_prof = get_language_profile(partner_lang)
    my_prof = get_language_profile(my_lang)
    recent = "\n".join(f"{t['role']}: {t['text']}" for t in history[-8:])

    interview_addon = ""
    if interview_mode:
        interview_addon = (
            f"\nРЕЖИМ СОБЕСЕДОВАНИЯ АКТИВЕН (профиль кандидата: {interview_focus}). "
            f"Если собеседник задаёт технический вопрос (по коду, архитектуре, ASIC/FPGA, опыту), "
            f"в поле \"essence_bullets\" дайте 2–3 точных экспертных тезиса/шпаргалки для ответа, "
            f"а в \"camera_cue_partner\" сформулируйте сильный профессиональный ответ от первого лица на {partner_prof.native_name}."
        )

    sys_prompt = f"""Вы — интеллектуальный синхронный переводчик и суфлёр звонка Ponte (слот T · Translator).
Собеседник в звонке говорит на языке {partner_prof.native_name} ({partner_prof.code}), а родной язык пользователя — {my_prof.native_name} ({my_prof.code}).{interview_addon}

Верните ТОЛЬКО валидный JSON строго по схеме:
{{
  "translation": "Естественный живой перевод последней фразы собеседника на родной язык пользователя ({my_prof.native_name})",
  "camera_cue_partner": "Лучший готовый ответ от первого лица сразу на языке собеседника ({partner_prof.native_name}, 1–2 предложения) для чтения с суфлёра под веб-камерой",
  "camera_cue_native": "Перевод этого ответа (camera_cue_partner) на {my_prof.native_name}",
  "essence_bullets": [
    "2–3 коротких тезиса или технических подсказки на {my_prof.native_name}"
  ],
  "suggestions": [
    {{
      "label": "Подтвердить / Ответить по сути",
      "my_text": "Естественный полный ответ от первого лица на {my_prof.native_name}"
    }},
    {{
      "label": "Уточнить детали",
      "my_text": "Естественный уточняющий вопрос от первого лица на {my_prof.native_name}"
    }},
    {{
      "label": "Предложить следующий шаг",
      "my_text": "Вежливый конструктивный ответ от первого лица на {my_prof.native_name}"
    }}
  ]
}}
Поле "label" должно описывать смысл конкретного ответа (2–4 слова, НЕ пишите слова «вариант ответа»). Никогда не используйте китайские иероглифы."""

    payload = (
        (f"Предыдущий контекст звонка:\n{recent}\n\n" if recent else "")
        + f"Новая реплика собеседника из Google Meet ({partner_prof.code}):\n{partner_text.strip()}"
    )

    client = UnifiedChatClient(settings)
    try:
        res = await client.complete(
            messages=[
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": payload},
            ],
            temperature=0.22,
            max_tokens=520,
            json_mode=True,
        )
        parsed = _extract_json_dict(res.text)
        suggestions = [
            {
                "label": (
                    str(s.get("my_text") or "Ответить")[:36]
                    if "вариант ответа" in str(s.get("label") or "").lower()
                    else str(s.get("label") or s.get("my_text") or "Ответить")
                ),
                "my_text": str(s.get("my_text") or s.get("label") or ""),
            }
            for s in (parsed.get("suggestions") or [])[:3]
            if isinstance(s, dict)
        ]
        cue_native = str(parsed.get("camera_cue_native") or (suggestions[0]["my_text"] if suggestions else ""))
        raw_bullets = parsed.get("essence_bullets")
        bullets = (
            [str(x) for x in raw_bullets if str(x).strip()][:5]
            if isinstance(raw_bullets, list)
            else ([str(raw_bullets)] if raw_bullets else [])
        )
        return {
            "degraded": False,
            "llm_error": None,
            "translation": str(parsed.get("translation") or partner_text),
            "camera_cue_partner": str(parsed.get("camera_cue_partner") or ""),
            "camera_cue_native": cue_native,
            "essence_bullets": bullets,
            "suggestions": suggestions,
        }
    except Exception as exc:
        logger.warning(f"Co-pilot LLM unavailable or invalid JSON: {exc}")
        return {
            "degraded": True,
            "llm_error": f"LLM-модель недоступна ({exc})",
            "translation": f"[{partner_prof.code}] {partner_text}",
            "camera_cue_partner": "",
            "camera_cue_native": "",
            "essence_bullets": [],
            "suggestions": [],
        }


CURATED_PLACES_FALLBACK: list[dict[str, str]] = [
    {
        "name": "Hospital Baía Sul — Pronto Atendimento 24h",
        "category": "Hospital / Doppler & Imagem",
        "address": "Rua Menino Deus, 376 — Centro, Florianópolis - SC",
        "phone": "+554832297777",
        "hours": "24 horas",
    },
    {
        "name": "Hospital SOS Cárdio — Emergência & Diagnóstico",
        "category": "Hospital / Cardiologia & Vascular",
        "address": "Rod. SC-401, 121 — Itacorubi, Florianópolis - SC",
        "phone": "+554832125000",
        "hours": "24 horas",
    },
    {
        "name": "Clínica Imagem — Centro de Diagnóstico",
        "category": "Clínica de Ultrassom & Ressonância",
        "address": "Rua Menino Deus, 63 — Centro, Florianópolis - SC",
        "phone": "+554832296000",
        "hours": "Seg–Sáb 07:00–19:00",
    },
    {
        "name": "Clínica Kozma / Sonitec Diagnósticos",
        "category": "Ultrassonografia & Doppler",
        "address": "Av. Rio Branco, 404 — Centro, Florianópolis - SC",
        "phone": "+554830286060",
        "hours": "Seg–Sex 07:30–18:30",
    },
]


def _normalize_br_phone(raw: str) -> str:
    digits = re.sub(r"\D+", "", raw)
    if not digits:
        return ""
    if digits.startswith("55") and len(digits) >= 12:
        return f"+{digits}"
    if len(digits) in (10, 11):
        return f"+55{digits}"
    return f"+{digits}" if not raw.strip().startswith("+") else raw.strip()


async def search_places_with_phones(query: str, city: str = "Florianópolis") -> list[dict[str, str]]:
    """Search clinics, hospitals, or shops via OpenStreetMap Nominatim/Overpass with phone numbers."""
    q = query.strip()
    city_clean = city.strip() or "Florianópolis"
    results: list[dict[str, str]] = []

    try:
        async with httpx.AsyncClient(
            timeout=8.0,
            headers={"User-Agent": "Ponte/0.3 (Ternara Studio; macOS Apple Silicon)"},
        ) as client:
            resp = await client.get(
                "https://nominatim.openstreetmap.org/search",
                params={
                    "q": f"{q} {city_clean}",
                    "format": "jsonv2",
                    "addressdetails": 1,
                    "extratags": 1,
                    "limit": 12,
                },
            )
            if resp.status_code == 200:
                for item in resp.json():
                    extratags = item.get("extratags") or {}
                    raw_phone = (
                        extratags.get("phone")
                        or extratags.get("contact:phone")
                        or extratags.get("contact:whatsapp")
                        or ""
                    )
                    phone = _normalize_br_phone(str(raw_phone).split(";")[0])
                    name = str(item.get("name") or "").strip()
                    if not name:
                        continue
                    addr = item.get("address") or {}
                    road = addr.get("road") or ""
                    num = addr.get("house_number") or ""
                    suburb = addr.get("suburb") or addr.get("city_district") or ""
                    town = addr.get("city") or addr.get("town") or city_clean
                    short_addr = ", ".join(p for p in [f"{road} {num}".strip(), suburb, town] if p)
                    results.append(
                        {
                            "name": name,
                            "category": str(item.get("type") or item.get("category") or "place"),
                            "address": short_addr or str(item.get("display_name", ""))[:90],
                            "phone": phone,
                            "hours": str(extratags.get("opening_hours") or "Уточнить по звонку"),
                        }
                    )
    except Exception as exc:
        logger.warning(f"Live OSM search fallback triggered: {exc}")

    with_phone = [r for r in results if r["phone"]]
    without_phone = [r for r in results if not r["phone"]]
    merged = with_phone + without_phone

    if len(with_phone) < 2 and any(
        kw in (q + " " + city_clean).lower()
        for kw in ("florian", "hospital", "clínica", "clinica", "клиник", "узи", "doppler", "врач", "больниц")
    ):
        existing_names = {r["name"].lower() for r in merged}
        for item in CURATED_PLACES_FALLBACK:
            if item["name"].lower() not in existing_names:
                merged.insert(0, dict(item))

    return merged[:8]
