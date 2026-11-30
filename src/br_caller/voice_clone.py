"""Zero-shot user voice profile conditioning, storage, and management."""

from __future__ import annotations

import io
import json
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

from br_caller.tts.base import inspect_wav, save_wav

MIN_VOICE_SECONDS = 3.0
RECOMMENDED_MIN_SECONDS = 10
RECOMMENDED_MAX_SECONDS = 15
MAX_VOICE_SECONDS = 22.0
TARGET_SAMPLE_RATE = 24000


def _decode_any_audio_bytes(raw_bytes: bytes, filename_hint: str = "upload.wav") -> tuple[np.ndarray, int]:
    """Decode WAV/FLAC/OGG via soundfile, falling back to ffmpeg for WebM/M4A/MP3."""
    try:
        data, sr = sf.read(io.BytesIO(raw_bytes), dtype="float32")
        if data.ndim > 1:
            data = data.mean(axis=1)
        return np.asarray(data, dtype=np.float32), int(sr)
    except Exception:
        suffix = Path(filename_hint).suffix or ".webm"
        with tempfile.TemporaryDirectory() as tmpdir:
            in_path = Path(tmpdir) / f"input{suffix}"
            out_path = Path(tmpdir) / "decoded.wav"
            in_path.write_bytes(raw_bytes)
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-v",
                    "error",
                    "-i",
                    str(in_path),
                    "-ac",
                    "1",
                    "-ar",
                    str(TARGET_SAMPLE_RATE),
                    "-f",
                    "wav",
                    str(out_path),
                ],
                check=True,
                timeout=30,
            )
            data, sr = sf.read(str(out_path), dtype="float32")
            if data.ndim > 1:
                data = data.mean(axis=1)
            return np.asarray(data, dtype=np.float32), int(sr)


def condition_reference_voice(
    audio: np.ndarray,
    sample_rate: int,
) -> tuple[np.ndarray, int]:
    """Resample to 24 kHz mono, trim dead leading/trailing silence, cap at 22s, normalize peak."""
    arr = np.asarray(audio, dtype=np.float32).reshape(-1)
    if arr.size == 0:
        raise ValueError("Запись пуста (нет аудиоданных).")

    if sample_rate != TARGET_SAMPLE_RATE:
        from math import gcd

        g = gcd(TARGET_SAMPLE_RATE, int(sample_rate))
        arr = resample_poly(arr, TARGET_SAMPLE_RATE // g, int(sample_rate) // g).astype(np.float32)

    # Remove DC offset
    arr = arr - float(np.mean(arr))

    # Trim leading/trailing silence using 25 ms RMS windows (-42 dBFS threshold)
    win = max(1, int(TARGET_SAMPLE_RATE * 0.025))
    if arr.size > win * 4:
        pad = (win - (arr.size % win)) % win
        padded = np.pad(arr, (0, pad))
        frames = padded.reshape(-1, win)
        rms_env = np.sqrt(np.mean(frames**2, axis=1))
        peak_rms = float(np.max(rms_env)) if rms_env.size else 0.0
        if peak_rms < 0.004:
            raise ValueError(
                "Слишком тихая запись (микрофон не уловил голос). Проверьте микрофон и запишите снова."
            )
        thresh = max(0.004, peak_rms * 0.06)
        voiced_idx = np.where(rms_env >= thresh)[0]
        if voiced_idx.size > 0:
            margin_frames = 6  # ~150 ms natural breath margin
            start_sample = max(0, (int(voiced_idx[0]) - margin_frames) * win)
            end_sample = min(arr.size, (int(voiced_idx[-1]) + margin_frames + 1) * win)
            arr = arr[start_sample:end_sample]

    duration_s = arr.size / float(TARGET_SAMPLE_RATE)
    if duration_s < MIN_VOICE_SECONDS:
        raise ValueError(
            f"Запись слишком короткая ({duration_s:.1f} сек). Запишите хотя бы 6–15 секунд чистой речи."
        )

    max_samples = int(MAX_VOICE_SECONDS * TARGET_SAMPLE_RATE)
    if arr.size > max_samples:
        arr = arr[:max_samples]

    # Peak-normalize to -1.5 dBFS (~0.84) for consistent cloning loudness
    peak = float(np.max(np.abs(arr)))
    if peak > 1e-5:
        arr = (arr / peak) * 0.84

    # Soft 15 ms fade-in / fade-out
    ramp = min(int(TARGET_SAMPLE_RATE * 0.015), arr.size // 8)
    if ramp > 0:
        arr[:ramp] *= np.linspace(0.0, 1.0, ramp, dtype=np.float32)
        arr[-ramp:] *= np.linspace(1.0, 0.0, ramp, dtype=np.float32)

    return np.ascontiguousarray(arr, dtype=np.float32), TARGET_SAMPLE_RATE


class VoiceProfileStore:
    """Manages the owner's cloned voice sample inside `samples/voices/`."""

    def __init__(self, samples_dir: Path) -> None:
        self.voices_dir = samples_dir / "voices"
        self.voices_dir.mkdir(parents=True, exist_ok=True)
        self.wav_path = self.voices_dir / "owner_voice.wav"
        self.meta_path = self.voices_dir / "owner_voice.json"

    def get_status(self) -> dict[str, Any]:
        if not self.wav_path.exists() or self.wav_path.stat().st_size <= 44:
            return {
                "exists": False,
                "active": False,
                "duration_s": 0.0,
                "sample_rate": TARGET_SAMPLE_RATE,
                "created_at": None,
                "audio_url": None,
                "recommended_min_s": RECOMMENDED_MIN_SECONDS,
                "recommended_max_s": RECOMMENDED_MAX_SECONDS,
            }

        info = inspect_wav(self.wav_path)
        meta: dict[str, Any] = {}
        if self.meta_path.exists():
            try:
                meta = json.loads(self.meta_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                meta = {}

        version_qs = int(self.wav_path.stat().st_mtime)
        return {
            "exists": True,
            "active": bool(meta.get("active", True)),
            "duration_s": info["duration_s"],
            "sample_rate": info["sample_rate"],
            "rms": info["rms"],
            "created_at": meta.get("created_at"),
            "audio_url": f"/api/audio/voices/owner_voice.wav?v={version_qs}",
            "recommended_min_s": RECOMMENDED_MIN_SECONDS,
            "recommended_max_s": RECOMMENDED_MAX_SECONDS,
        }

    def save_from_bytes(self, raw_bytes: bytes, *, filename_hint: str = "recording.wav") -> dict[str, Any]:
        decoded, sr = _decode_any_audio_bytes(raw_bytes, filename_hint=filename_hint)
        conditioned, cond_sr = condition_reference_voice(decoded, sr)
        save_wav(self.wav_path, conditioned, cond_sr)
        meta = {
            "active": True,
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "original_filename": filename_hint,
        }
        self.meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
        return self.get_status()

    def set_active(self, active: bool) -> dict[str, Any]:
        status = self.get_status()
        if not status["exists"]:
            raise ValueError("Сначала запишите или загрузите образец вашего голоса.")
        meta: dict[str, Any] = {}
        if self.meta_path.exists():
            try:
                meta = json.loads(self.meta_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                meta = {}
        meta["active"] = bool(active)
        self.meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
        return self.get_status()

    def delete(self) -> dict[str, Any]:
        if self.wav_path.exists():
            self.wav_path.unlink()
        if self.meta_path.exists():
            self.meta_path.unlink()
        return self.get_status()

    def active_ref_wav_path(self) -> Path | None:
        status = self.get_status()
        if status["exists"] and status["active"]:
            return self.wav_path
        return None
