"""Pluggable local TTS provider interface and audio utility helpers."""

from __future__ import annotations

import asyncio
import wave
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np


@dataclass(slots=True)
class SynthesisResult:
    """Output of a single TTS synthesis call with timing and quality metrics."""

    audio: np.ndarray  # mono float32 in [-1.0, 1.0]
    sample_rate: int
    duration_s: float
    elapsed_s: float
    rtf: float  # Real-Time Factor = elapsed_s / duration_s (<1.0 means faster than real time)
    provider: str
    voice: str

    def to_pcm16_bytes(self) -> bytes:
        return float32_to_pcm16_bytes(self.audio)

    def save_wav(self, path: Path) -> Path:
        return save_wav(path, self.audio, self.sample_rate)


def normalize_audio_float32(audio: Any) -> np.ndarray:
    """Convert numpy / MLX / list audio array into contiguous mono float32 in [-1, 1]."""
    arr = np.asarray(audio, dtype=np.float32)
    if arr.ndim > 1:
        arr = arr.reshape(-1)
    if arr.size == 0:
        return arr
    peak = float(np.max(np.abs(arr)))
    if peak > 1.0:
        arr = arr / peak
    return np.ascontiguousarray(arr, dtype=np.float32)


def float32_to_pcm16_bytes(audio: np.ndarray) -> bytes:
    """Convert mono float32 audio in [-1.0, 1.0] to 16-bit signed little-endian PCM bytes."""
    clipped = np.clip(audio, -1.0, 1.0)
    return (clipped * 32767.0).astype(np.int16).tobytes()


def save_wav(path: Path, audio: np.ndarray, sample_rate: int) -> Path:
    """Write mono float32 audio to a 16-bit PCM WAV file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm16 = float32_to_pcm16_bytes(audio)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(pcm16)
    return path


def inspect_wav(path: Path) -> dict[str, Any]:
    """Read WAV header and basic amplitude statistics using stdlib `wave` + `numpy`."""
    if not path.exists():
        raise FileNotFoundError(f"WAV file not found: {path}")
    size_bytes = path.stat().st_size
    with wave.open(str(path), "rb") as wf:
        channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        sample_rate = wf.getframerate()
        nframes = wf.getnframes()
        raw = wf.readframes(nframes)
    duration_s = nframes / float(sample_rate) if sample_rate > 0 else 0.0
    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    rms = float(np.sqrt(np.mean(samples**2))) if samples.size else 0.0
    peak = float(np.max(np.abs(samples))) if samples.size else 0.0
    return {
        "path": str(path),
        "size_bytes": size_bytes,
        "channels": channels,
        "sample_width_bytes": sampwidth,
        "sample_rate": sample_rate,
        "num_frames": nframes,
        "duration_s": round(duration_s, 3),
        "rms": round(rms, 4),
        "peak": round(peak, 4),
    }


class TTSProvider(ABC):
    """Abstract base class for pluggable local Brazilian Portuguese TTS engines."""

    name: str
    sample_rate: int
    voice_label: str

    @abstractmethod
    def warmup(self) -> None:
        """Load model weights into memory (downloading into local cache if missing)."""

    @abstractmethod
    def synthesize(self, text: str) -> SynthesisResult:
        """Synthesize full utterance synchronously and return audio + timing metrics."""

    async def synthesize_async(self, text: str) -> SynthesisResult:
        """Synthesize full utterance asynchronously without blocking the event loop."""
        return await asyncio.to_thread(self.synthesize, text)

    async def synthesize_stream(
        self,
        text: str,
        *,
        chunk_ms: int = 80,
    ) -> AsyncIterator[tuple[np.ndarray, int]]:
        """Yield (float32_audio_chunk, sample_rate) asynchronously for low-latency playback."""
        result = await self.synthesize_async(text)
        audio = result.audio
        sr = result.sample_rate
        if audio.size == 0:
            return
        chunk_len = max(1, int(sr * chunk_ms / 1000))
        for start in range(0, audio.size, chunk_len):
            yield audio[start : start + chunk_len], sr
            await asyncio.sleep(0)
