"""Ponte Live Call Channel Engine (Core Audio Process Tap + BlackHole 2ch + Personal Output) & Places Search."""

from __future__ import annotations

import asyncio
import atexit
import ctypes
import json
import os
import re
import signal
import subprocess
import tempfile
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
import threading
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
    blackhole_id: int | None = None
    suggested_mic: str | None = None
    suggested_listen: str | None = None
    default_input: str | None = None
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
                if in_ch > 0:
                    blackhole_id = dev_id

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
                is_continuity = "continuity" in kind.lower() or any(
                    x in name.lower() for x in ("iphone", "ipad")
                )
                mic_devices.append(
                    {
                        "id": dev_id,
                        "name": name,
                        "channels": in_ch,
                        "sample_rate": sr,
                        "kind": kind,
                        "uid": uid,
                        "is_default": "default input" in marks,
                        "is_continuity": is_continuity,
                    }
                )
            continue

        if line.startswith("default input:"):
            default_input = line.split(":", 1)[1].strip()
        elif line.startswith("default output:"):
            default_output = line.split(":", 1)[1].strip()
        elif line.startswith("suggested mic:"):
            parts = line.split(";")
            suggested_mic = parts[0].split(":", 1)[1].strip()
            if len(parts) > 1 and ":" in parts[1]:
                suggested_listen = parts[1].split(":", 1)[1].strip()
        elif line.startswith("BlackHole: found"):
            bh_part = line.replace("BlackHole: found", "").strip()
            id_match = re.search(r"\[(\d+)\]\s*$", bh_part)
            if id_match and blackhole_id is None:
                blackhole_id = int(id_match.group(1))
            blackhole_name = re.sub(r"\s*\[\d+\]\s*$", "", bh_part).strip() or blackhole_name

    mic_devices.sort(
        key=lambda d: (
            bool(d.get("is_continuity")),
            not bool(d.get("is_default")),
            "macbook" not in d["name"].lower(),
            d["name"].lower(),
        )
    )
    if not suggested_mic and mic_devices:
        suggested_mic = mic_devices[0]["name"]

    if suggested_listen and "blackhole" in suggested_listen.lower():
        suggested_listen = None
    if not suggested_listen and listen_devices:
        suggested_listen = listen_devices[0]["name"]

    return {
        "blackhole_name": blackhole_name,
        "blackhole_id": blackhole_id,
        "listen_devices": listen_devices,
        "mic_devices": mic_devices,
        "suggested_mic": suggested_mic,
        "suggested_listen": suggested_listen,
        "default_input": default_input,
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


_INSPECT_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_INSPECT_CACHE_TTL_S = 3.5


def inspect_ponte_and_audio_devices(target_bundle_id: str | None = None) -> dict[str, Any]:
    """Inspect all Ponte audio channels: BlackHole 2ch, personal headphones/speakers, mic, and Meet apps."""
    probe = resolve_audio_probe_binary()
    cache_key = f"{(target_bundle_id or 'system').strip()}:{probe}"
    now_mono = time.monotonic()
    cached = _INSPECT_CACHE.get(cache_key)
    if cached is not None and (now_mono - cached[0]) < _INSPECT_CACHE_TTL_S:
        return dict(cached[1])

    ponte_installed = PONTE_APP_PATH.exists()
    ponte_running = False
    try:
        res = subprocess.run(["pgrep", "-x", "Ponte"], capture_output=True, text=True, timeout=2)
        ponte_running = res.returncode == 0
    except Exception:
        ponte_running = False

    probe_devs: dict[str, Any] = {}
    probe_apps: dict[str, Any] = {}
    if probe is not None:
        try:
            probe_devs = _parse_audio_probe_devices(probe)
            probe_apps = _parse_audio_probe_apps_and_inputs(probe, target_bundle_id=target_bundle_id)
        except Exception as exc:
            logger.warning(f"AudioProbe inspection failed: {exc}")

    blackhole_output_idx: int | None = None
    blackhole_input_idx: int | None = None
    blackhole_sr: int = 48000
    output_devices: list[dict[str, Any]] = []

    # Only touch PortAudio (sounddevice) when native AudioProbe is unavailable, so Pa_Initialize()
    # never contends with Core Audio AggregateDevice creation inside coreaudiod!
    if probe is None:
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
    else:
        for d in probe_devs.get("listen_devices") or []:
            output_devices.append(
                {
                    "index": d["id"],
                    "name": d["name"],
                    "channels": d["channels"],
                    "sample_rate": d["sample_rate"],
                }
            )

    bh_name = probe_devs.get("blackhole_name") or ("BlackHole 2ch" if blackhole_output_idx is not None else None)
    listen_devices = probe_devs.get("listen_devices") or [
        {"id": d["index"], "name": d["name"], "channels": d["channels"], "sample_rate": d["sample_rate"], "is_default": False}
        for d in output_devices
        if "blackhole" not in d["name"].lower()
    ]
    suggested_listen = probe_devs.get("suggested_listen") or (listen_devices[0]["name"] if listen_devices else None)

    call_apps = probe_apps.get("call_apps") or []
    playing_call_app = next(
        (a for a in call_apps if a.get("is_call_app") and a.get("is_playing")),
        None,
    )
    recommended_source_bundle_id = playing_call_app["bundle_id"] if playing_call_app else "system"

    mic_devices = probe_devs.get("mic_devices") or []
    suggested_mic = probe_devs.get("suggested_mic") or (mic_devices[0]["name"] if mic_devices else None)

    result = {
        "ponte_installed": ponte_installed,
        "ponte_app_path": str(PONTE_APP_PATH) if ponte_installed else None,
        "ponte_running": ponte_running,
        "audio_probe_available": probe is not None,
        "blackhole_available": bh_name is not None or blackhole_output_idx is not None,
        "blackhole_device_name": bh_name or "BlackHole 2ch",
        "blackhole_device_id": probe_devs.get("blackhole_id"),
        "blackhole_sample_rate": blackhole_sr,
        "blackhole_output_index": blackhole_output_idx,
        "blackhole_input_index": blackhole_input_idx,
        "output_devices": output_devices,
        "listen_devices": listen_devices,
        "suggested_listen_device": suggested_listen,
        "mic_devices": mic_devices,
        "suggested_mic_device": suggested_mic,
        "default_input_device": probe_devs.get("default_input"),
        "default_output_device": probe_devs.get("default_output"),
        "recommended_source_bundle_id": recommended_source_bundle_id,
        "speaker_warning": bool(probe_devs.get("speaker_warning", False)),
        "call_apps": call_apps,
        "listener_status": probe_apps.get("listener_status") or ("NOBODY" if bh_name else "NO BLACKHOLE"),
        "listener_detail": probe_apps.get("listener_detail") or "",
        "blackhole_input_running": bool(probe_apps.get("blackhole_input_running", False)),
    }
    _INSPECT_CACHE[cache_key] = (now_mono, result)
    return dict(result)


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


class _CoreAudioPropertyAddress(ctypes.Structure):
    _fields_ = [
        ("mSelector", ctypes.c_uint32),
        ("mScope", ctypes.c_uint32),
        ("mElement", ctypes.c_uint32),
    ]


_SAVED_REAL_DEFAULT_INPUT_ID: int | None = None
_CA_LIB: Any = None


def _get_coreaudio_lib() -> Any:
    global _CA_LIB
    if _CA_LIB is None:
        try:
            _CA_LIB = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreAudio.framework/CoreAudio")
        except Exception:
            _CA_LIB = False
    return _CA_LIB if _CA_LIB is not False else None


def _coreaudio_get_default_input_id() -> int | None:
    ca = _get_coreaudio_lib()
    if ca is None:
        return None
    addr = _CoreAudioPropertyAddress(0x64496E20, 0x676C6F62, 0)  # 'dIn ', 'glob', main
    dev_id = ctypes.c_uint32(0)
    size = ctypes.c_uint32(ctypes.sizeof(dev_id))
    status = ca.AudioObjectGetPropertyData(
        ctypes.c_uint32(1),
        ctypes.byref(addr),
        ctypes.c_uint32(0),
        None,
        ctypes.byref(size),
        ctypes.byref(dev_id),
    )
    if status == 0 and dev_id.value != 0:
        return int(dev_id.value)
    return None


def _coreaudio_set_default_input_id(device_id: int) -> bool:
    ca = _get_coreaudio_lib()
    if ca is None or device_id <= 0:
        return False
    addr = _CoreAudioPropertyAddress(0x64496E20, 0x676C6F62, 0)  # 'dIn ', 'glob', main
    dev_id = ctypes.c_uint32(int(device_id))
    status = ca.AudioObjectSetPropertyData(
        ctypes.c_uint32(1),
        ctypes.byref(addr),
        ctypes.c_uint32(0),
        None,
        ctypes.c_uint32(ctypes.sizeof(dev_id)),
        ctypes.byref(dev_id),
    )
    if status == 0:
        _INSPECT_CACHE.clear()
        return True
    return False


def route_call_input_to_blackhole(source_bundle_id: str | None = None) -> dict[str, Any]:
    """Ensure the active call app (Google Meet / Zoom / Telegram) receives BlackHole 2ch.

    Most users leave Google Meet's Microphone on 'Default (По умолчанию)', which follows macOS
    `kAudioHardwarePropertyDefaultInputDevice`. Switching Default Input to `BlackHole 2ch` makes
    Google Meet (even in Picture-in-Picture mode!) immediately receive Ponte's translated speech,
    while Ponte itself continues reading the physical microphone directly by hardware deviceId.
    """
    global _SAVED_REAL_DEFAULT_INPUT_ID
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return {"ok": True, "changed": False, "detail": "pytest"}

    _INSPECT_CACHE.clear()
    info = inspect_ponte_and_audio_devices(source_bundle_id)
    bh_id = info.get("blackhole_device_id")
    if not bh_id:
        return {
            "ok": False,
            "changed": False,
            "detail": "Драйвер BlackHole 2ch не найден.",
            "info": info,
        }

    # If the user already explicitly pinned BlackHole 2ch inside Meet (`listener_status == "OK"`), nothing to change!
    if info.get("listener_status") == "OK":
        return {"ok": True, "changed": False, "detail": "Звонок уже слушает BlackHole 2ch напрямую.", "info": info}

    cur_in = _coreaudio_get_default_input_id()
    if cur_in is not None and cur_in != int(bh_id):
        # Save the user's real microphone ID so we restore it cleanly on exit
        mic_ids = {int(m["id"]) for m in (info.get("mic_devices") or []) if m.get("id")}
        if cur_in in mic_ids or _SAVED_REAL_DEFAULT_INPUT_ID is None:
            _SAVED_REAL_DEFAULT_INPUT_ID = cur_in

    if cur_in == int(bh_id):
        return {"ok": True, "changed": False, "detail": "BlackHole 2ch уже подключён ко входу звонка.", "info": info}

    switched = _coreaudio_set_default_input_id(int(bh_id))
    if switched:
        time.sleep(0.28)
        _INSPECT_CACHE.clear()
        info = inspect_ponte_and_audio_devices(source_bundle_id)
    return {
        "ok": switched,
        "changed": switched,
        "detail": (
            "Вход звонка переключён на BlackHole 2ch — собеседник теперь слышит ваш перевод!"
            if switched
            else "Не удалось переключить вход на BlackHole 2ch."
        ),
        "info": info,
    }


def restore_default_input_from_blackhole() -> bool:
    """Restore macOS Default Input back to the user's physical microphone when Ponte stops or exits."""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return False
    try:
        _INSPECT_CACHE.clear()
        info = inspect_ponte_and_audio_devices()
        bh_id = info.get("blackhole_device_id")
        cur_in = _coreaudio_get_default_input_id()
        if bh_id and cur_in != int(bh_id):
            return False

        target_id = _SAVED_REAL_DEFAULT_INPUT_ID
        mic_devs = [m for m in (info.get("mic_devices") or []) if not m.get("is_continuity")]
        valid_ids = {int(m["id"]) for m in mic_devs if m.get("id")}
        if not target_id or (valid_ids and target_id not in valid_ids):
            builtin = next((m for m in mic_devs if "macbook" in str(m.get("name", "")).lower()), None)
            chosen = builtin or (mic_devs[0] if mic_devs else None)
            target_id = int(chosen["id"]) if chosen and chosen.get("id") else None

        if target_id and target_id != bh_id:
            return _coreaudio_set_default_input_id(int(target_id))
    except Exception as exc:
        logger.debug(f"restore_default_input_from_blackhole skipped: {exc}")
    return False


atexit.register(restore_default_input_from_blackhole)


def prepare_outgoing_call_audio(audio: np.ndarray, sample_rate: int) -> tuple[np.ndarray, int]:
    """Normalize speech level and add a gentle WebRTC wakeup pad so Google Meet never clips the first syllable."""
    mono = np.asarray(audio, dtype=np.float32)
    if mono.ndim > 1:
        mono = mono.mean(axis=1)
    if mono.size == 0 or sample_rate <= 0:
        return mono, sample_rate

    peak = float(np.max(np.abs(mono)))
    if 0.01 < peak < 0.88:
        mono = (mono * (0.90 / peak)).astype(np.float32)
    mono = np.clip(mono, -0.96, 0.96).astype(np.float32)

    lead_samples = int(sample_rate * 0.14)
    tail_samples = int(sample_rate * 0.08)
    rng = np.random.default_rng(2026)
    lead = rng.uniform(-1.5e-4, 1.5e-4, size=lead_samples).astype(np.float32)
    tail = np.zeros(tail_samples, dtype=np.float32)
    return np.concatenate([lead, mono, tail]), sample_rate


def play_wav_to_call_channel(wav_path: Path, blackhole_name: str = "BlackHole 2ch") -> bool:
    """Play synthesized partner-language WAV strictly into BlackHole 2ch (into Google Meet / Zoom).

    Automatically ensures macOS Default Input routes to BlackHole 2ch when the call app is still on 'Default',
    and uses native PonteAudio `DeviceAudioPlayer` (`AudioProbe play --device "BlackHole 2ch"`) when available.
    """
    if not os.environ.get("PYTEST_CURRENT_TEST"):
        try:
            route_call_input_to_blackhole()
        except Exception as exc:
            logger.debug(f"Auto-route to BlackHole skipped: {exc}")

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
    stripped = re.sub(r"^[\W_]+|[\W_]+$", "", cleaned)
    if not stripped or len(stripped) < 2:
        return True
    if cleaned in WHISPER_HALLUCINATION_PHRASES or stripped in {
        "obrigado",
        "obrigada",
        "thank you",
        "thank you for watching",
        "thanks for watching",
        "gracias",
        "продолжение следует",
        "спасибо за просмотр",
        "спасибо за внимание",
        "субтитры",
        "you",
    }:
        return True
    if any(
        h in cleaned
        for h in (
            "amara.org",
            "dimatorzok",
            "субтитры сделал",
            "редактор субтитров",
            "продолжение следует",
            "подписывайтесь на канал",
            "thank you for watching",
        )
    ):
        return True
    return False


def _word_tokens(text: str) -> list[str]:
    return re.findall(r"[a-zA-Zа-яА-ЯёЁáàâãéêíóôõúüçñ0-9]+", text.lower())


def is_text_echo_match(candidate: str, recent_phrases: list[str], threshold: float = 0.44) -> bool:
    """Detect whether transcribed speech is acoustic loudspeaker bleed of a phrase Ponte just played."""
    cand_norm = " ".join(_word_tokens(candidate))
    if not cand_norm:
        return False
    cand_set = {w for w in cand_norm.split() if len(w) >= 2}
    for ref in recent_phrases:
        ref_norm = " ".join(_word_tokens(ref))
        if not ref_norm:
            continue
        if len(cand_norm) >= 6 and (cand_norm in ref_norm or ref_norm in cand_norm):
            return True
        ref_set = {w for w in ref_norm.split() if len(w) >= 2}
        if cand_set and ref_set:
            inter = len(cand_set & ref_set)
            union = len(cand_set | ref_set)
            if union > 0 and (inter / union) >= threshold:
                return True
            if len(cand_set) >= 2 and (inter / len(cand_set)) >= 0.72:
                return True
    return False


def has_expected_language_script(text: str, lang_code: str) -> bool:
    """Verify alphabet consistency in hands-free mode so a Russian mic ignores adjacent English speakers & vice versa."""
    letters = [ch for ch in text if ch.isalpha()]
    if not letters:
        return False
    cyrillic = sum(1 for ch in letters if "\u0400" <= ch <= "\u04ff")
    ratio = cyrillic / len(letters)
    if lang_code.upper() == "RU":
        return ratio >= 0.45
    return ratio <= 0.35


SELFTEST_HEADPHONES_PHRASES: dict[str, str] = {
    "RU": "Проверка связи Ponte. Канал ваших наушников работает чисто.",
    "EN": "Ponte audio check. Your personal headphones channel is crystal clear.",
    "PT-BR": "Teste de áudio do Ponte. O canal dos seus fones está funcionando perfeitamente.",
    "ES": "Prueba de audio de Ponte. El canal de tus auriculares funciona con claridad.",
}

SELFTEST_BLACKHOLE_PHRASES: dict[str, str] = {
    "EN": "Hello! Audio channel from Ponte into Google Meet through BlackHole is working clearly.",
    "PT-BR": "Olá! O canal de áudio do Ponte para o Google Meet via BlackHole está funcionando perfeitamente.",
    "ES": "¡Hola! El canal de audio de Ponte hacia Google Meet por BlackHole funciona claramente.",
    "RU": "Проверка канала Ponte. Передача голоса через виртуальный микрофон BlackHole работает.",
}


def check_native_mic_permission() -> str:
    """Inspect macOS Microphone TCC state via `AudioProbe permissions`."""
    probe = resolve_audio_probe_binary()
    if probe is None:
        return "unknown"
    try:
        res = subprocess.run([str(probe), "permissions"], capture_output=True, text=True, timeout=3)
        out = (res.stdout or "").lower()
        if "microphone: granted" in out:
            return "granted"
        if "microphone: denied" in out or "microphone: restricted" in out:
            return "denied"
        if "microphone: not decided" in out:
            return "not_asked"
    except Exception as exc:
        logger.debug(f"AudioProbe permissions check failed: {exc}")
    return "unknown"


async def run_browser_audio_capture_selftest() -> dict[str, Any]:
    """Run a live 1.6s Core Audio Process Tap self-test with an automatic verification chime.

    1. Triggers macOS's native 'System Audio Recording' permission prompt on first run.
    2. Plays a gentle 0.45s verification chime from a separate `/usr/bin/afplay` process so
       `AudioProbe tap --system` (`systemExceptSelf`) receives non-zero audio even when no
       browser video is currently playing!
    3. Distinguishes granted permission (`peak > 0`) vs missing TCC permission (`every sample is 0`).
    """
    probe = resolve_audio_probe_binary()
    if probe is None:
        return {
            "ok": False,
            "permission_granted": False,
            "rms": 0.0,
            "peak": 0.0,
            "detail": "Нативный модуль AudioProbe не найден в пакете приложения.",
        }

    sr = 48000
    dur = 0.48
    t = np.linspace(0.0, dur, int(sr * dur), endpoint=False, dtype=np.float32)
    half = t.size // 2
    tone = np.zeros_like(t)
    tone[:half] = np.sin(2.0 * np.pi * 523.25 * t[:half])
    tone[half:] = np.sin(2.0 * np.pi * 659.25 * t[half:])
    env = np.maximum(0.0, np.sin(np.pi * np.linspace(0.0, 1.0, t.size, dtype=np.float32))) ** 0.6
    chime = (0.14 * tone * env).astype(np.float32)

    with (
        tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as chime_tmp,
        tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as cap_tmp,
    ):
        chime_path = Path(chime_tmp.name)
        cap_path = Path(cap_tmp.name)

    try:
        import wave

        pcm16 = (np.clip(chime, -1.0, 1.0) * 32767.0).astype(np.int16).tobytes()
        with wave.open(str(chime_path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(pcm16)

        tap_proc = await asyncio.create_subprocess_exec(
            str(probe),
            "tap",
            "--system",
            "--seconds",
            "1.6",
            "--out",
            str(cap_path),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        async def _play_chime() -> None:
            await asyncio.sleep(0.32)
            if Path("/usr/bin/afplay").exists():
                p = await asyncio.create_subprocess_exec(
                    "/usr/bin/afplay",
                    "-v",
                    "0.35",
                    str(chime_path),
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                )
                try:
                    await asyncio.wait_for(p.wait(), timeout=2.5)
                except asyncio.TimeoutError:
                    p.kill()

        chime_task = asyncio.create_task(_play_chime())
        try:
            stdout_b, stderr_b = await asyncio.wait_for(tap_proc.communicate(), timeout=8.0)
        except asyncio.TimeoutError:
            try:
                tap_proc.kill()
            except Exception:
                pass
            return {
                "ok": False,
                "permission_granted": False,
                "rms": 0.0,
                "peak": 0.0,
                "detail": (
                    "Ожидание ответа macOS на захват звука истекло. Если на экране появился запрос "
                    "разрешения — нажмите «Разрешить», затем нажмите «Проверить снова»."
                ),
            }
        finally:
            if not chime_task.done():
                chime_task.cancel()

        out_text = (stdout_b or b"").decode("utf-8", errors="ignore")
        err_text = (stderr_b or b"").decode("utf-8", errors="ignore")
        rms = 0.0
        peak = 0.0
        m_tot = re.search(r"total:.*rms=([0-9.]+).*peak=([0-9.]+)", out_text)
        if m_tot:
            rms = float(m_tot.group(1))
            peak = float(m_tot.group(2))

        all_zeros = "NOTE: every sample is exactly 0" in out_text
        if tap_proc.returncode == 0 and not all_zeros and peak >= 0.0005:
            return {
                "ok": True,
                "permission_granted": True,
                "rms": round(rms, 5),
                "peak": round(peak, 5),
                "detail": f"Захват звука из браузеров (Google Meet / Chrome / BrowserOS) разрешён и работает (пик сигнала {peak:.3f}).",
            }

        if all_zeros or peak == 0.0:
            return {
                "ok": False,
                "permission_granted": False,
                "rms": 0.0,
                "peak": 0.0,
                "detail": (
                    "macOS пока не передаёт системный звук в Ponte (приходят нули). Откройте «Системные настройки → "
                    "Конфиденциальность и безопасность → Запись экрана и системного звука», включите тумблер Ponte "
                    "(или добавьте Ponte кнопкой «+» внизу в блоке «Только запись системного звука») и нажмите «Проверить снова»."
                ),
            }

        return {
            "ok": False,
            "permission_granted": False,
            "rms": round(rms, 5),
            "peak": round(peak, 5),
            "detail": f"Не удалось проверить захват звука: {(err_text or out_text).strip()[:200]}",
        }
    finally:
        chime_path.unlink(missing_ok=True)
        cap_path.unlink(missing_ok=True)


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
    recent_outgoing_partner: deque[tuple[float, str]] = field(default_factory=lambda: deque(maxlen=8))
    recent_incoming_native: deque[tuple[float, str]] = field(default_factory=lambda: deque(maxlen=8))
    recent_incoming_original: deque[tuple[float, str]] = field(default_factory=lambda: deque(maxlen=8))


def _resolve_best_mic_sounddevice_index(preferred_name: str | None = None) -> tuple[int | None, str | None]:
    """Choose a real Mac microphone for outgoing speech (avoiding BlackHole & idle Continuity mics)."""
    try:
        import sounddevice as sd

        devices = list(enumerate(sd.query_devices()))
    except Exception as exc:
        logger.warning(f"Cannot enumerate input microphones via sounddevice: {exc}")
        return None, None

    candidates: list[tuple[int, str, bool, bool]] = []
    pref_norm = (preferred_name or "").strip().lower()
    for idx, dev in devices:
        max_in = int(dev.get("max_input_channels", 0))
        if max_in <= 0:
            continue
        name = str(dev.get("name", "")).strip()
        low = name.lower()
        if "blackhole" in low or "ponte tap" in low or "aggregate" in low:
            continue
        if pref_norm and pref_norm in low:
            return idx, name
        is_builtin = "macbook" in low or "built-in" in low or "imac" in low or "mac mini" in low or "mac studio" in low
        is_continuity = any(k in low for k in ("continuity", "iphone", "ipad")) or low.startswith("ssd")
        candidates.append((idx, name, is_builtin, is_continuity))

    if not candidates:
        return None, None

    # Prefer built-in Mac mic first so Bluetooth AirPods stay in high-definition stereo A2DP output!
    candidates.sort(key=lambda item: (item[3], not item[2], item[1].lower()))
    return candidates[0][0], candidates[0][1]


class PonteLiveCallMonitor:
    """Full-duplex Live Call Engine: Core Audio Process Tap (incoming) + Real-Time Mic VAD (outgoing)."""

    def __init__(self) -> None:
        self.running: bool = False
        self.session_id: str | None = None
        self.source_bundle_id: str = "system"
        self.source_label: str = "Весь звук Мака (Google Meet / Zoom)"
        self.my_lang: str = "RU"
        self.partner_lang: str = "EN"
        self.tts_provider: str = "kokoro"
        self.listen_device: str | None = None
        self.mic_device: str | None = None
        self.auto_mic: bool = True
        self.speak_incoming: bool = True
        self.mute_original: bool = False
        self.interview_mode: bool = False
        self.interview_focus: str = "asic_fpga"
        self.chunk_seconds: float = 1.8
        self.last_rms: float = 0.0
        self.last_peak: float = 0.0
        self.mic_rms: float = 0.0
        self.mic_peak: float = 0.0
        self.mic_speaking: bool = False
        self.last_error: str | None = None
        self.silence_warning: bool = False
        self.chunks_captured: int = 0
        self.phrases_translated: int = 0
        self.outgoing_phrases: int = 0
        self.outgoing_busy_until: float = 0.0
        self.personal_busy_until: float = 0.0
        self.incoming_busy_until: float = 0.0
        self._task: asyncio.Task[None] | None = None
        self._mic_task: asyncio.Task[None] | None = None

    def mark_outgoing_speech(self, duration_s: float) -> None:
        """Suppress incoming tap echo while Ponte is speaking into BlackHole (+ 1.3s room/network guard)."""
        self.outgoing_busy_until = max(
            self.outgoing_busy_until,
            time.monotonic() + max(0.5, float(duration_s)) + 1.3,
        )

    def mark_personal_speech(self, duration_s: float) -> None:
        """Suppress speaker-to-mic bleed while Russian translation plays on built-in loudspeakers (+ 1.15s tail)."""
        self.personal_busy_until = max(
            self.personal_busy_until,
            time.monotonic() + max(0.35, float(duration_s)) + 1.15,
        )

    def mark_incoming_activity(self, duration_s: float = 1.1) -> None:
        """Suppress auto-mic pickup while partner's voice is playing out of loudspeakers."""
        self.incoming_busy_until = max(
            self.incoming_busy_until,
            time.monotonic() + float(duration_s),
        )

    def is_speaker_busy(self) -> bool:
        now = time.monotonic()
        return now < self.personal_busy_until or now < self.incoming_busy_until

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
            "mic_device": self.mic_device,
            "auto_mic": self.auto_mic,
            "speak_incoming": self.speak_incoming,
            "mute_original": self.mute_original,
            "interview_mode": self.interview_mode,
            "interview_focus": self.interview_focus,
            "chunk_seconds": round(self.chunk_seconds, 2),
            "last_rms": round(self.last_rms, 5),
            "last_peak": round(self.last_peak, 5),
            "mic_rms": round(self.mic_rms, 5),
            "mic_peak": round(self.mic_peak, 5),
            "mic_speaking": self.mic_speaking,
            "speaker_busy": self.is_speaker_busy(),
            "last_error": self.last_error,
            "silence_warning": self.silence_warning,
            "chunks_captured": self.chunks_captured,
            "phrases_translated": self.phrases_translated,
            "outgoing_phrases": self.outgoing_phrases,
        }

    async def stop(self) -> dict[str, Any]:
        self.running = False
        self.mic_speaking = False
        # CRITICAL: Never kill a running `AudioProbe tap` mid-chunk! Let it reach `source.stop()`
        # naturally (~0.1–2.5s) so Core Audio destroys the private AggregateDevice & ProcessTap cleanly.
        if self._task is not None and not self._task.done():
            try:
                await asyncio.wait_for(asyncio.shield(self._task), timeout=7.5)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                self._task.cancel()
                try:
                    await self._task
                except asyncio.CancelledError:
                    pass
        if self._mic_task is not None and not self._mic_task.done():
            self._mic_task.cancel()
            try:
                await self._mic_task
            except asyncio.CancelledError:
                pass
        self._task = None
        self._mic_task = None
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
        chunk_seconds: float = 1.8,
        auto_mic: bool = True,
        mic_device: str | None = None,
        on_captured_wav: Callable[[Path], Awaitable[bool]],
        on_captured_mic_audio: Callable[[np.ndarray, int], Awaitable[bool]] | None = None,
    ) -> dict[str, Any]:
        await self.stop()
        probe = resolve_audio_probe_binary()
        if probe is None:
            raise RuntimeError("Нативный модуль захвата звука AudioProbe не найден.")

        # If caller sent an idle non-playing app bundle while another call app is actively playing, auto-bind to the playing call app!
        chosen_bundle = source_bundle_id or "system"
        chosen_label = source_label or chosen_bundle
        if chosen_bundle != "system":
            try:
                apps_snapshot = _parse_audio_probe_apps_and_inputs(probe, chosen_bundle)
                all_apps = apps_snapshot.get("call_apps") or []
                picked_app = next((a for a in all_apps if a["bundle_id"] == chosen_bundle), None)
                playing_call = next((a for a in all_apps if a["is_call_app"] and a["is_playing"]), None)
                if (picked_app is None or not picked_app["is_playing"]) and playing_call is not None:
                    logger.info(
                        f"Auto-switching call tap from idle '{chosen_bundle}' to active '{playing_call['bundle_id']}' ({playing_call['name']})"
                    )
                    chosen_bundle = playing_call["bundle_id"]
                    chosen_label = playing_call["name"]
            except Exception as exc:
                logger.debug(f"Initial call app check skipped: {exc}")

        self.running = True
        self.session_id = session_id
        self.source_bundle_id = chosen_bundle
        self.source_label = chosen_label
        self.my_lang = my_lang
        self.partner_lang = partner_lang
        self.tts_provider = tts_provider
        self.listen_device = listen_device
        self.mic_device = mic_device
        self.auto_mic = auto_mic
        self.speak_incoming = speak_incoming
        self.mute_original = mute_original
        self.interview_mode = interview_mode
        self.interview_focus = interview_focus or "asic_fpga"
        self.chunk_seconds = max(1.3, min(6.0, float(chunk_seconds)))
        self.last_error = None
        self.silence_warning = False
        self.chunks_captured = 0
        self.mic_rms = 0.0
        self.mic_peak = 0.0
        self.mic_speaking = False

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
            zero_digital_streak = 0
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
                        if self.mute_original and self.source_bundle_id != "system":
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
                            try:
                                proc.send_signal(signal.SIGINT)
                                await asyncio.wait_for(proc.wait(), timeout=0.8)
                            except Exception:
                                try:
                                    proc.kill()
                                except Exception:
                                    pass
                            wav_path.unlink(missing_ok=True)
                            active_proc = None
                            active_wav = None
                            continue
                        active_proc = None

                        out_text = (stdout_b or b"").decode("utf-8", errors="ignore")
                        m_tot = re.search(r"total:.*rms=([0-9.]+).*peak=([0-9.]+)", out_text)
                        if m_tot:
                            self.last_rms = float(m_tot.group(1))
                            self.last_peak = float(m_tot.group(2))

                        is_all_zeros = "NOTE: every sample is exactly 0" in out_text
                        if is_all_zeros or (self.source_bundle_id != "system" and self.last_peak == 0.0):
                            zero_digital_streak += 1
                            if zero_digital_streak >= 4:
                                if self.source_bundle_id != "system":
                                    try:
                                        snap = await asyncio.to_thread(
                                            _parse_audio_probe_apps_and_inputs, probe, None
                                        )
                                        all_apps = snap.get("call_apps") or []
                                        cur_app = next(
                                            (a for a in all_apps if a["bundle_id"] == self.source_bundle_id),
                                            None,
                                        )
                                        active_call = next(
                                            (
                                                a
                                                for a in all_apps
                                                if a["is_call_app"]
                                                and a["is_playing"]
                                                and a["bundle_id"] != self.source_bundle_id
                                            ),
                                            None,
                                        )
                                        if (cur_app is None or not cur_app["is_playing"]) and active_call is not None:
                                            logger.info(
                                                f"Tap auto-heal: switching from idle '{self.source_bundle_id}' to '{active_call['bundle_id']}'"
                                            )
                                            self.source_bundle_id = active_call["bundle_id"]
                                            self.source_label = active_call["name"]
                                            zero_digital_streak = 0
                                    except Exception:
                                        pass
                                elif is_all_zeros:
                                    self.silence_warning = True
                        else:
                            zero_digital_streak = 0
                            self.silence_warning = False

                        self.chunks_captured += 1
                        if self.last_peak >= 0.008 and self.last_rms >= 0.0016:
                            self.mark_incoming_activity(1.15)

                        if (
                            wav_path.is_file()
                            and wav_path.stat().st_size > 4000
                            and self.last_peak >= 0.008
                            and self.last_rms >= 0.0016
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
                                active_proc.send_signal(signal.SIGINT)
                                await asyncio.wait_for(active_proc.wait(), timeout=0.8)
                            except Exception:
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

        async def _mic_loop() -> None:
            if on_captured_mic_audio is None:
                return
            mic_idx, mic_name = await asyncio.to_thread(
                _resolve_best_mic_sounddevice_index, self.mic_device
            )
            if mic_idx is None:
                logger.warning("No suitable physical microphone found for auto-mic outgoing lane.")
                return
            self.mic_device = mic_name
            logger.info(f"Live outgoing mic VAD listening on [{mic_idx}] {mic_name} (16 kHz mono)")

            loop = asyncio.get_running_loop()
            frame_q: asyncio.Queue[np.ndarray] = asyncio.Queue(maxsize=120)
            utterance_q: asyncio.Queue[np.ndarray] = asyncio.Queue(maxsize=4)
            stop_evt = threading.Event()

            def _reader_thread() -> None:
                try:
                    import sounddevice as sd

                    with sd.InputStream(
                        samplerate=16000,
                        blocksize=1600,
                        device=mic_idx,
                        channels=1,
                        dtype="float32",
                    ) as stream:
                        while not stop_evt.is_set() and self.running:
                            data, _overflow = stream.read(1600)
                            if stop_evt.is_set() or not self.running:
                                break
                            mono = np.asarray(data[:, 0], dtype=np.float32).copy()

                            def _push(chunk: np.ndarray = mono) -> None:
                                if not frame_q.full():
                                    frame_q.put_nowait(chunk)

                            loop.call_soon_threadsafe(_push)
                except Exception as exc:
                    logger.warning(f"Live outgoing mic reader stopped: {exc}")

            async def _utterance_worker() -> None:
                while self.running:
                    utt = await utterance_q.get()
                    try:
                        handled = await on_captured_mic_audio(utt, 16000)
                        if handled:
                            self.outgoing_phrases += 1
                    except asyncio.CancelledError:
                        break
                    except Exception as exc:
                        logger.warning(f"Outgoing mic translation error: {exc}")
                    finally:
                        utterance_q.task_done()

            reader = threading.Thread(target=_reader_thread, name="ponte-mic-vad", daemon=True)
            reader.start()
            utt_worker = asyncio.create_task(_utterance_worker())

            pre_roll: deque[np.ndarray] = deque(maxlen=3)
            voiced_buf: list[np.ndarray] = []
            voiced_frames = 0
            quiet_frames = 0

            try:
                while self.running:
                    frame = await frame_q.get()
                    if not self.auto_mic:
                        self.mic_rms = 0.0
                        self.mic_peak = 0.0
                        self.mic_speaking = False
                        voiced_buf.clear()
                        voiced_frames = 0
                        quiet_frames = 0
                        continue

                    listen_low = (self.listen_device or "").lower()
                    on_loudspeaker = not listen_low or any(
                        k in listen_low for k in ("speaker", "динамик", "macbook", "imac", "display")
                    )
                    if on_loudspeaker and time.monotonic() < self.personal_busy_until:
                        voiced_buf.clear()
                        voiced_frames = 0
                        quiet_frames = 0
                        self.mic_speaking = False
                        continue

                    f_rms = float(np.sqrt(np.mean(frame * frame))) if frame.size else 0.0
                    f_peak = float(np.max(np.abs(frame))) if frame.size else 0.0
                    self.mic_rms = f_rms
                    self.mic_peak = f_peak

                    is_speech = f_rms >= 0.0085 or f_peak >= 0.042
                    if not voiced_buf:
                        if is_speech:
                            voiced_buf.extend(pre_roll)
                            voiced_buf.append(frame)
                            voiced_frames = 1
                            quiet_frames = 0
                            self.mic_speaking = True
                        else:
                            pre_roll.append(frame)
                    else:
                        voiced_buf.append(frame)
                        if is_speech:
                            voiced_frames += 1
                            quiet_frames = 0
                        else:
                            quiet_frames += 1

                        # End of phrase after 0.8s of silence, or max 10.0s chunk
                        if quiet_frames >= 8 or len(voiced_buf) >= 100:
                            self.mic_speaking = False
                            if voiced_frames >= 4 and not utterance_q.full():
                                full_audio = np.concatenate(voiced_buf).astype(np.float32)
                                await utterance_q.put(full_audio)
                            voiced_buf.clear()
                            pre_roll.clear()
                            voiced_frames = 0
                            quiet_frames = 0
            except asyncio.CancelledError:
                pass
            finally:
                stop_evt.set()
                self.mic_speaking = False
                utt_worker.cancel()

        self._task = asyncio.create_task(_loop())
        if on_captured_mic_audio is not None:
            self._mic_task = asyncio.create_task(_mic_loop())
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
    from br_caller.cloud_autodetect import cloud_fast_translate_text, resolve_effective_cloud_translator

    FAST_CLOUD_PROVIDERS = {"groq", "cerebras", "deepl", "openai", "gemini"}
    eff_cloud = resolve_effective_cloud_translator(settings)
    if eff_cloud is not None and eff_cloud.provider in FAST_CLOUD_PROVIDERS:
        try:
            cloud_out = await cloud_fast_translate_text(
                eff_cloud,
                text=user_thought.strip(),
                source_lang="RU" if profile.code != "RU" else "EN",
                target_lang=target_lang,
                system_prompt=sys_prompt if eff_cloud.provider != "deepl" else None,
                user_prompt=user_msg if eff_cloud.provider != "deepl" else None,
                max_tokens=180,
            )
            if cloud_out.strip():
                return cloud_out.strip().strip('"«»')
        except Exception as exc:
            logger.warning(f"Cloud outgoing translation fallback ({eff_cloud.provider}): {exc}")

    use_ct2 = (
        (settings.local_mt_engine == "ct2" and not os.environ.get("PYTEST_CURRENT_TEST"))
        or settings.local_mt_engine == "ct2_force"
    )
    if use_ct2:
        from br_caller.local_ct2_mt import is_ct2_pair_cached, translate_ct2_sync

        src_guess = "RU" if profile.code != "RU" else "EN"
        if is_ct2_pair_cached(src_guess, target_lang):
            try:
                ct2_out = await asyncio.to_thread(
                    translate_ct2_sync,
                    user_thought.strip(),
                    source_lang=src_guess,
                    target_lang=target_lang,
                )
                if ct2_out.strip():
                    return ct2_out.strip()
            except Exception as exc:
                logger.warning(f"Local CTranslate2 outgoing fallback to LLM: {exc}")
        else:
            asyncio.create_task(
                asyncio.to_thread(translate_ct2_sync, "ok", source_lang=src_guess, target_lang=target_lang)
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


async def fast_translate_incoming(
    settings: Settings,
    *,
    partner_text: str,
    partner_lang: str,
    my_lang: str,
) -> dict[str, Any]:
    """Ultra-low-latency (~0.1-0.25s) direct incoming speech translation via Cloud / Local CTranslate2 int8."""
    partner_prof = get_language_profile(partner_lang)
    my_prof = get_language_profile(my_lang)
    sys_prompt = (
        f"You are a simultaneous call interpreter from {partner_prof.native_name} ({partner_prof.code}) "
        f"into {my_prof.native_name} ({my_prof.code}).\n"
        f"Output ONLY the natural, accurate {my_prof.native_name} translation of the speaker's phrase. "
        f"NO quotes, NO explanations, NO answers to questions."
    )
    from br_caller.cloud_autodetect import cloud_fast_translate_text, resolve_effective_cloud_translator

    FAST_CLOUD_PROVIDERS = {"groq", "cerebras", "deepl", "openai", "gemini"}
    eff_cloud = resolve_effective_cloud_translator(settings)
    if eff_cloud is not None and eff_cloud.provider in FAST_CLOUD_PROVIDERS:
        try:
            cloud_txt = await cloud_fast_translate_text(
                eff_cloud,
                text=partner_text.strip(),
                source_lang=partner_lang,
                target_lang=my_lang,
                system_prompt=sys_prompt,
                user_prompt=partner_text.strip(),
                max_tokens=120,
            )
            if cloud_txt.strip():
                return {"degraded": False, "llm_error": None, "translation": cloud_txt.strip()}
        except Exception as exc:
            logger.warning(f"Cloud incoming translation fallback ({eff_cloud.provider}): {exc}")

    use_ct2 = (
        (settings.local_mt_engine == "ct2" and not os.environ.get("PYTEST_CURRENT_TEST"))
        or settings.local_mt_engine == "ct2_force"
    )
    if use_ct2:
        from br_caller.local_ct2_mt import is_ct2_pair_cached, translate_ct2_sync

        if is_ct2_pair_cached(partner_lang, my_lang):
            try:
                ct2_txt = await asyncio.to_thread(
                    translate_ct2_sync,
                    partner_text.strip(),
                    source_lang=partner_lang,
                    target_lang=my_lang,
                )
                if ct2_txt.strip():
                    return {"degraded": False, "llm_error": None, "translation": ct2_txt.strip()}
            except Exception as exc:
                logger.warning(f"Local CTranslate2 incoming fallback to LLM: {exc}")
        else:
            asyncio.create_task(
                asyncio.to_thread(translate_ct2_sync, "ok", source_lang=partner_lang, target_lang=my_lang)
            )

    client = UnifiedChatClient(settings)
    try:
        res = await client.complete(
            messages=[
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": partner_text.strip()},
            ],
            temperature=0.15,
            max_tokens=120,
            json_mode=False,
        )
        txt = res.text.strip().strip('"«»')
        return {"degraded": False, "llm_error": None, "translation": txt or partner_text}
    except Exception as exc:
        logger.warning(f"Fast incoming translation failed: {exc}")
        return {
            "degraded": True,
            "llm_error": f"LLM-модель недоступна ({exc})",
            "translation": f"[{partner_prof.code}] {partner_text}",
        }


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
  "translation": "Точный естественный перевод последней фразы собеседника на родной язык пользователя ({my_prof.native_name})",
  "camera_cue_partner": "ВАШ ОТВЕТ собеседнику от первого лица на {partner_prof.native_name} (1–2 предложения). КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО повторять или перефразировать вопрос собеседника — напишите именно ответ на него!",
  "camera_cue_native": "Перевод вашего ответа (camera_cue_partner) на {my_prof.native_name}",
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
            max_tokens=290,
            json_mode=False,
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
        cue_partner = str(parsed.get("camera_cue_partner") or "").strip()
        if cue_partner and is_text_echo_match(cue_partner, [partner_text], threshold=0.58):
            cue_partner = ""
            cue_native = ""
        return {
            "degraded": False,
            "llm_error": None,
            "translation": str(parsed.get("translation") or partner_text),
            "camera_cue_partner": cue_partner,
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
