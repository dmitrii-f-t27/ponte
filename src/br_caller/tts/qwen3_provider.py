"""Qwen3-TTS VoiceDesign provider via MLX-Audio (Apple Silicon GPU, native Portuguese)."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import numpy as np
from loguru import logger

from br_caller.tts.base import SynthesisResult, TTSProvider, normalize_audio_float32


class Qwen3MlxTTSProvider(TTSProvider):
    """High-expressiveness Qwen3-TTS VoiceDesign running natively on Apple Silicon via MLX."""

    name = "qwen3-mlx"
    sample_rate = 24000

    def __init__(
        self,
        *,
        hf_cache_dir: Path,
        model_id: str = "mlx-community/Qwen3-TTS-12Hz-1.7B-VoiceDesign-4bit",
        language: str = "Portuguese",
        instruct: str = (
            "A natural, warm, polite 32-year-old Brazilian man speaking Brazilian "
            "Portuguese in a clear, relaxed telephone voice at a normal conversational pace."
        ),
        temperature: float = 0.7,
    ) -> None:
        self.hf_cache_dir = hf_cache_dir
        self.model_id = model_id
        self.language = language
        self.instruct = instruct
        self.temperature = temperature
        self.voice_label = f"qwen3-mlx:{model_id.split('/')[-1]} ({language})"
        self._model = None
        self._lock = threading.Lock()

    def _ensure_loaded(self):
        if self._model is not None:
            return self._model
        with self._lock:
            if self._model is not None:
                return self._model
            self.hf_cache_dir.mkdir(parents=True, exist_ok=True)
            os.environ.setdefault("HF_HOME", str(self.hf_cache_dir))
            os.environ.setdefault("HUGGINGFACE_HUB_CACHE", str(self.hf_cache_dir / "hub"))

            from mlx_audio.tts.utils import load_model

            logger.info(f"Loading Qwen3-TTS MLX model: {self.model_id}")
            self._model = load_model(self.model_id)
            sr = getattr(self._model, "sample_rate", None)
            if sr:
                self.sample_rate = int(sr)
            return self._model

    def warmup(self) -> None:
        self._ensure_loaded()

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

        model = self._ensure_loaded()
        t0 = time.perf_counter()
        chunks: list[np.ndarray] = []
        sr = self.sample_rate

        generator = (
            model.generate_voice_design(
                text=cleaned,
                instruct=self.instruct,
                language=self.language,
                temperature=self.temperature,
                verbose=False,
            )
            if hasattr(model, "generate_voice_design")
            else model.generate(
                text=cleaned,
                instruct=self.instruct,
                lang_code=self.language,
                temperature=self.temperature,
                verbose=False,
            )
        )

        for result in generator:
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
            voice=f"{self.model_id.split('/')[-1]}:voice-design-pt-BR",
        )
