"""Resemble AI Chatterbox Multilingual V3 TTS provider via MLX-Audio (Apple Silicon GPU)."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import os
import threading
import time
from pathlib import Path

import numpy as np
from loguru import logger

from br_caller.tts.base import SynthesisResult, TTSProvider, normalize_audio_float32, save_wav

# Dedicated single-thread executor for MLX GPU operations so mlx==0.32+ always
# executes load + generate on the same OS thread with a valid GPU stream.
_MLX_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="chatterbox-mlx")

# Short clean Brazilian Portuguese male phrase used to bootstrap a consistent male
# Brazilian Portuguese reference timbre when no custom CHATTERBOX_REF_AUDIO is given.
DEFAULT_BOOTSTRAP_REF_TEXT_PT_BR = (
    "Olá, tudo bem? Meu nome é Lucas, estou ligando para confirmar uma informação rápida."
)


def _ensure_mlx_gpu_stream() -> None:
    """Ensure current worker thread has a valid default MLX GPU stream on mlx>=0.32."""
    try:
        import mlx.core as mx

        mx.set_default_device(mx.gpu)
        try:
            _ = mx.default_stream(mx.gpu)
        except Exception:
            mx.set_default_stream(mx.new_stream(mx.gpu))
    except Exception as exc:
        logger.debug(f"MLX stream init note: {exc}")


class ChatterboxMlxTTSProvider(TTSProvider):
    """High-expressiveness multilingual TTS running Chatterbox Multilingual V3 natively on MLX."""

    name = "chatterbox-mlx"
    sample_rate = 24000

    def __init__(
        self,
        *,
        hf_cache_dir: Path,
        kokoro_cache_dir: Path,
        model_id: str = "mlx-community/chatterbox-multilingual-v3",
        lang_code: str = "pt",
        exaggeration: float = 0.35,
        cfg_weight: float = 0.5,
        temperature: float = 0.75,
        ref_audio: str = "",
        kokoro_ref_voice: str = "pm_alex",
        provider_alias: str | None = None,
    ) -> None:
        if provider_alias:
            self.name = provider_alias
        self.hf_cache_dir = hf_cache_dir
        self.kokoro_cache_dir = kokoro_cache_dir
        self.model_id = model_id
        self.lang_code = lang_code
        self.exaggeration = exaggeration
        self.cfg_weight = cfg_weight
        self.temperature = temperature
        self.ref_audio = ref_audio.strip()
        self.kokoro_ref_voice = kokoro_ref_voice
        self.voice_label = f"chatterbox-mlx:{model_id.split('/')[-1]} ({lang_code})"
        self._model = None
        self._resolved_ref_audio: Path | None = None
        self._lock = threading.Lock()

    def _ensure_ref_audio(self) -> Path:
        """Resolve user-supplied reference WAV or bootstrap one from Kokoro `pm_alex`."""
        if self._resolved_ref_audio is not None and self._resolved_ref_audio.exists():
            return self._resolved_ref_audio

        if self.ref_audio:
            candidate = Path(self.ref_audio).expanduser()
            if not candidate.exists():
                raise FileNotFoundError(
                    f"CHATTERBOX_REF_AUDIO file not found: {candidate}"
                )
            self._resolved_ref_audio = candidate
            return candidate

        bootstrap_wav = self.kokoro_cache_dir / f"chatterbox_ref_{self.kokoro_ref_voice}.wav"
        if not bootstrap_wav.exists() or bootstrap_wav.stat().st_size == 0:
            from br_caller.tts.kokoro_provider import KokoroTTSProvider

            logger.info(
                f"Generating clean pt-BR male reference audio via Kokoro ({self.kokoro_ref_voice}) -> {bootstrap_wav}"
            )
            kokoro = KokoroTTSProvider(
                cache_dir=self.kokoro_cache_dir,
                voice=self.kokoro_ref_voice,
                lang="pt-br",
                speed=0.98,
            )
            res = kokoro.synthesize(DEFAULT_BOOTSTRAP_REF_TEXT_PT_BR)
            save_wav(bootstrap_wav, res.audio, res.sample_rate)

        self._resolved_ref_audio = bootstrap_wav
        return bootstrap_wav

    def _ensure_loaded_on_worker(self):
        _ensure_mlx_gpu_stream()
        if self._model is not None:
            return self._model
        with self._lock:
            if self._model is not None:
                return self._model
            self.hf_cache_dir.mkdir(parents=True, exist_ok=True)
            os.environ.setdefault("HF_HOME", str(self.hf_cache_dir))
            os.environ.setdefault("HUGGINGFACE_HUB_CACHE", str(self.hf_cache_dir / "hub"))

            self._ensure_ref_audio()

            from mlx_audio.tts.utils import load_model

            logger.info(f"Loading Chatterbox Multilingual MLX model: {self.model_id}")
            self._model = load_model(self.model_id)
            sr = getattr(self._model, "sample_rate", None)
            if sr:
                self.sample_rate = int(sr)
            return self._model

    def warmup(self) -> None:
        _MLX_EXECUTOR.submit(self._ensure_loaded_on_worker).result()

    def _synthesize_on_worker(self, cleaned: str) -> SynthesisResult:
        _ensure_mlx_gpu_stream()
        model = self._ensure_loaded_on_worker()
        ref_path = self._ensure_ref_audio()

        t0 = time.perf_counter()
        chunks: list[np.ndarray] = []
        sr = self.sample_rate
        for result in model.generate(
            text=cleaned,
            ref_audio=str(ref_path),
            lang_code=self.lang_code,
            exaggeration=self.exaggeration,
            cfg_weight=self.cfg_weight,
            temperature=self.temperature,
            verbose=False,
        ):
            if result.audio is not None:
                chunks.append(normalize_audio_float32(np.array(result.audio)))
            if getattr(result, "sample_rate", None):
                sr = int(result.sample_rate)

        elapsed = time.perf_counter() - t0
        audio = np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)
        duration = float(audio.size) / float(sr) if sr > 0 else 0.0
        rtf = elapsed / duration if duration > 0 else 0.0
        self.sample_rate = sr

        try:
            import mlx.core as mx

            mx.clear_cache()
        except Exception:
            pass

        return SynthesisResult(
            audio=audio,
            sample_rate=sr,
            duration_s=duration,
            elapsed_s=elapsed,
            rtf=rtf,
            provider=self.name,
            voice=f"{self.model_id.split('/')[-1]}:{ref_path.stem}",
        )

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
                voice=self.voice_label,
            )
        return _MLX_EXECUTOR.submit(self._synthesize_on_worker, cleaned).result()

    async def synthesize_async(self, text: str) -> SynthesisResult:
        cleaned = text.strip()
        if not cleaned:
            return self.synthesize("")
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(_MLX_EXECUTOR, self._synthesize_on_worker, cleaned)
