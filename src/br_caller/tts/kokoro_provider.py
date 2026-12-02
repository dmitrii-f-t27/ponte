"""Kokoro-82M TTS provider via kokoro-onnx with native Brazilian Portuguese male voice `pm_alex`."""

from __future__ import annotations

import subprocess
import tempfile
import threading
import time
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import numpy as np
import soundfile as sf
from loguru import logger

from br_caller.tts.base import SynthesisResult, TTSProvider, normalize_audio_float32

KOKORO_MODEL_URL = (
    "https://github.com/thewh1teagle/kokoro-onnx/releases/download/"
    "model-files-v1.0/kokoro-v1.0.onnx"
)
KOKORO_INT8_MODEL_URL = (
    "https://github.com/thewh1teagle/kokoro-onnx/releases/download/"
    "model-files-v1.0/kokoro-v1.0.int8.onnx"
)
KOKORO_VOICES_URL = (
    "https://github.com/thewh1teagle/kokoro-onnx/releases/download/"
    "model-files-v1.0/voices-v1.0.bin"
)

_SHARED_KOKORO_ENGINES: dict[tuple[str, str], object] = {}
_SHARED_KOKORO_LOCK = threading.Lock()


def _download_file(url: str, dest: Path) -> Path:
    """Download a model file atomically via a `.part` temporary file."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and dest.stat().st_size > 0:
        return dest

    tmp_path = dest.with_suffix(dest.suffix + ".part")
    logger.info(f"Downloading {dest.name} to {dest} ...")
    with httpx.stream("GET", url, follow_redirects=True, timeout=300.0) as resp:
        resp.raise_for_status()
        with tmp_path.open("wb") as fh:
            for chunk in resp.iter_bytes(chunk_size=1024 * 1024):
                fh.write(chunk)
    tmp_path.replace(dest)
    logger.info(f"Downloaded {dest.name} ({dest.stat().st_size / 1e6:.1f} MB)")
    return dest


class KokoroTTSProvider(TTSProvider):
    """Ultra-low-latency Kokoro-82M ONNX provider using `espeakng-loader` for `pt-br`."""

    name = "kokoro"
    sample_rate = 24000

    def __init__(
        self,
        *,
        cache_dir: Path,
        voice: str = "pm_alex",
        lang: str = "pt-br",
        speed: float = 1.0,
        model_path: Path | None = None,
        voices_path: Path | None = None,
    ) -> None:
        self.cache_dir = cache_dir
        self.voice = voice
        self.lang = lang
        self.speed = speed
        self.model_path = model_path or (cache_dir / "kokoro-v1.0.onnx")
        self.voices_path = voices_path or (cache_dir / "voices-v1.0.bin")
        self.voice_label = f"kokoro:{voice} ({lang})"
        self._kokoro = None
        self._lock = threading.Lock()

    def _ensure_loaded(self):
        if self._kokoro is not None:
            return self._kokoro
        with self._lock:
            if self._kokoro is not None:
                return self._kokoro

            shared_roots = [
                Path.home() / "Library" / "Application Support" / "PonteTranslator" / ".cache" / "kokoro",
                Path(__file__).resolve().parent.parent.parent.parent / ".cache" / "kokoro",
            ]
            int8_candidate = self.cache_dir / "kokoro-v1.0.int8.onnx"
            chosen_model = self.model_path
            if int8_candidate.exists() and int8_candidate.stat().st_size > 40_000_000:
                chosen_model = int8_candidate
            elif not chosen_model.exists() or chosen_model.stat().st_size == 0:
                reused = next(
                    (
                        r / "kokoro-v1.0.int8.onnx"
                        for r in shared_roots
                        if (r / "kokoro-v1.0.int8.onnx").exists() and (r / "kokoro-v1.0.int8.onnx").stat().st_size > 40_000_000
                    ),
                    None,
                )
                if reused is not None:
                    chosen_model = reused
                else:
                    _download_file(KOKORO_INT8_MODEL_URL, int8_candidate)
                    chosen_model = int8_candidate

            voices_file = self.voices_path
            if not voices_file.exists() or voices_file.stat().st_size == 0:
                reused_v = next(
                    (
                        r / "voices-v1.0.bin"
                        for r in shared_roots
                        if (r / "voices-v1.0.bin").exists() and (r / "voices-v1.0.bin").stat().st_size > 5_000_000
                    ),
                    None,
                )
                if reused_v is not None:
                    voices_file = reused_v
                else:
                    _download_file(KOKORO_VOICES_URL, voices_file)

            engine_key = (str(chosen_model.resolve()), str(voices_file.resolve()))
            with _SHARED_KOKORO_LOCK:
                kokoro = _SHARED_KOKORO_ENGINES.get(engine_key)
                if kokoro is None:
                    import onnxruntime as ort
                    from kokoro_onnx import Kokoro

                    logger.info(
                        f"Loading shared Kokoro-82M ONNX ({chosen_model.name}, ARM64 NEON fast session)"
                    )
                    sess_opts = ort.SessionOptions()
                    sess_opts.intra_op_num_threads = 6
                    sess_opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
                    ort_sess = ort.InferenceSession(
                        str(chosen_model),
                        sess_options=sess_opts,
                        providers=["CPUExecutionProvider"],
                    )
                    kokoro = Kokoro.from_session(ort_sess, str(voices_file))
                    _SHARED_KOKORO_ENGINES[engine_key] = kokoro

            available = set(kokoro.get_voices())  # type: ignore[attr-defined]
            if self.voice not in available:
                pt_voices = sorted(v for v in available if v.startswith(("pm_", "pf_")))
                raise ValueError(
                    f"Voice {self.voice!r} not found in Kokoro voices. "
                    f"Available Portuguese voices: {pt_voices}"
                )
            self._kokoro = kokoro
            return self._kokoro

    _cached_macos_ru_voice: str | None = None
    _macos_ru_voice_checked: bool = False

    @classmethod
    def _resolve_macos_russian_voice(cls) -> str | None:
        if cls._macos_ru_voice_checked:
            return cls._cached_macos_ru_voice
        cls._macos_ru_voice_checked = True
        say_bin = Path("/usr/bin/say")
        if not say_bin.is_file():
            return None
        try:
            voices_out = subprocess.run(
                [str(say_bin), "-v", "?"],
                capture_output=True,
                text=True,
                timeout=3,
            ).stdout
            # Prefer Premium / Enhanced neural macOS voices when installed before compact voices
            candidates = (
                "Yuri (Premium)",
                "Milena (Premium)",
                "Katya (Premium)",
                "Yuri (Enhanced)",
                "Milena (Enhanced)",
                "Katya (Enhanced)",
                "Yuri",
                "Katya",
                "Milena",
            )
            for cand in candidates:
                if cand in voices_out:
                    cls._cached_macos_ru_voice = cand
                    return cand
        except Exception as exc:
            logger.warning(f"macOS Russian voice probe failed: {exc}")
        return None

    def _synthesize_macos_russian(self, cleaned: str) -> SynthesisResult | None:
        """Use cached native macOS Russian voice (Enhanced/Premium preferred) when Kokoro lang='ru'."""
        ru_voice = self._resolve_macos_russian_voice()
        if not ru_voice:
            return None
        try:
            t0 = time.perf_counter()
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                wav_path = Path(tmp.name)
            try:
                rate_wpm = str(max(135, min(260, int(192 * self.speed))))
                subprocess.run(
                    [
                        "/usr/bin/say",
                        "-v",
                        ru_voice,
                        "-r",
                        rate_wpm,
                        "--file-format=WAVE",
                        "--data-format=LEI16@24000",
                        "-o",
                        str(wav_path),
                        cleaned,
                    ],
                    check=True,
                    capture_output=True,
                    timeout=20,
                )
                samples, sr = sf.read(str(wav_path), dtype="float32")
                if samples.ndim > 1:
                    samples = samples.mean(axis=1)
                elapsed = time.perf_counter() - t0
                audio = normalize_audio_float32(samples)
                duration = float(audio.size) / float(sr) if sr > 0 else 0.0
                rtf = elapsed / duration if duration > 0 else 0.0
                self.sample_rate = int(sr)
                return SynthesisResult(
                    audio=audio,
                    sample_rate=int(sr),
                    duration_s=duration,
                    elapsed_s=elapsed,
                    rtf=rtf,
                    provider=self.name,
                    voice=f"macos:{ru_voice} (ru_RU)",
                )
            finally:
                wav_path.unlink(missing_ok=True)
        except Exception as exc:
            logger.warning(f"macOS native Russian voice fallback failed: {exc}")
            return None

    def warmup(self) -> None:
        if self.lang == "ru":
            self._resolve_macos_russian_voice()
            return
        kokoro = self._ensure_loaded()
        try:
            kokoro.create("ok", voice=self.voice, speed=self.speed, lang=self.lang)
        except Exception:
            pass

    def available_portuguese_voices(self) -> list[str]:
        kokoro = self._ensure_loaded()
        return sorted(v for v in kokoro.get_voices() if v.startswith(("pm_", "pf_")))

    def synthesize(self, text: str) -> SynthesisResult:
        cleaned = text.strip()
        if not cleaned:
            return SynthesisResult(
                audio=np.zeros(0, dtype=np.float32),
                sample_rate=self.sample_rate,
                duration_s=0.0,
                elapsed_s=0.0,
                rtf=0.0,
                provider=self.name,
                voice=self.voice,
            )

        if self.lang == "ru":
            mac_ru = self._synthesize_macos_russian(cleaned)
            if mac_ru is not None:
                return mac_ru

        kokoro = self._ensure_loaded()
        t0 = time.perf_counter()
        samples, sr = kokoro.create(
            cleaned,
            voice=self.voice,
            speed=self.speed,
            lang=self.lang,
        )
        elapsed = time.perf_counter() - t0
        audio = normalize_audio_float32(samples)
        duration = float(audio.size) / float(sr) if sr > 0 else 0.0
        rtf = elapsed / duration if duration > 0 else 0.0
        self.sample_rate = int(sr)
        return SynthesisResult(
            audio=audio,
            sample_rate=int(sr),
            duration_s=duration,
            elapsed_s=elapsed,
            rtf=rtf,
            provider=self.name,
            voice=self.voice,
        )

    async def synthesize_stream(
        self,
        text: str,
        *,
        chunk_ms: int = 80,
    ) -> AsyncIterator[tuple[np.ndarray, int]]:
        """Stream synthesized audio directly from Kokoro ONNX sentence-by-sentence."""
        cleaned = text.strip()
        if not cleaned:
            return
        if self.lang == "ru":
            mac_ru = await asyncio.to_thread(self._synthesize_macos_russian, cleaned) if "asyncio" in globals() else self._synthesize_macos_russian(cleaned)
            if mac_ru is not None and mac_ru.audio.size > 0:
                yield mac_ru.audio, mac_ru.sample_rate
                return
        kokoro = self._ensure_loaded()
        stream = kokoro.create_stream(
            cleaned,
            voice=self.voice,
            speed=self.speed,
            lang=self.lang,
        )
        async for samples, sr in stream:
            audio = normalize_audio_float32(samples)
            self.sample_rate = int(sr)
            if audio.size > 0:
                yield audio, int(sr)
