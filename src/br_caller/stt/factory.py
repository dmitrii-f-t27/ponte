"""Pluggable Brazilian Portuguese STT factory (faster-whisper / mlx-whisper)."""

from __future__ import annotations

from pathlib import Path
import threading
from typing import Any

import numpy as np
from loguru import logger
from pipecat.services.whisper.stt import (
    WhisperMLXSTTSettings,
    WhisperSTTService,
    WhisperSTTServiceMLX,
    WhisperSTTSettings,
)
from pipecat.transcriptions.language import Language
from scipy.signal import resample_poly

from br_caller.config import Settings
from br_caller.prompts import PT_BR_TELEPHONY_STT_PROMPT


def _resolve_whisper_language(lang_code: str) -> Language:
    code = lang_code.strip().lower()
    if code in ("pt", "pt-br", "pt_br", "portuguese"):
        return Language.PT
    try:
        return Language(code)
    except ValueError:
        return Language.PT


def create_pipecat_stt_service(settings: Settings):
    """Create the configured Pipecat Whisper STT service for pt-BR telephony audio."""
    settings.ensure_local_caches()
    lang = _resolve_whisper_language(settings.stt_language)

    if settings.stt_provider == "mlx-whisper":
        model_id = settings.stt_model
        if "/" not in model_id:
            model_id = f"mlx-community/whisper-{model_id}-mlx"
        logger.info(f"Initializing Pipecat WhisperSTTServiceMLX (model={model_id}, lang={lang})")
        return WhisperSTTServiceMLX(
            settings=WhisperMLXSTTSettings(
                model=model_id,
                language=lang,
                no_speech_prob=0.5,
                temperature=0.0,
            ),
        )

    if settings.stt_provider == "faster-whisper":
        logger.info(
            f"Initializing Pipecat WhisperSTTService (faster-whisper model={settings.stt_model}, "
            f"device={settings.stt_device}, compute_type={settings.stt_compute_type}, lang={lang})"
        )
        return WhisperSTTService(
            device=settings.stt_device,
            compute_type=settings.stt_compute_type,
            settings=WhisperSTTSettings(
                model=settings.stt_model,
                language=lang,
                no_speech_prob=0.5,
                initial_prompt=PT_BR_TELEPHONY_STT_PROMPT,
            ),
        )

    raise ValueError(f"Unsupported STT provider: {settings.stt_provider!r}")


_SHARED_FW_MODELS: dict[tuple[str, str, str], Any] = {}
_FW_INFER_LOCK = threading.Lock()


class LocalWhisperTranscriber:
    """Standalone faster-whisper / mlx-whisper transcriber for local mic simulation & QA."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.settings.ensure_local_caches()
        self._fw_model: Any = None

    def _ensure_faster_whisper(self):
        if self._fw_model is None:
            key = (
                self.settings.stt_model,
                self.settings.stt_device,
                self.settings.stt_compute_type,
            )
            if key not in _SHARED_FW_MODELS:
                from faster_whisper import WhisperModel

                _SHARED_FW_MODELS[key] = WhisperModel(
                    self.settings.stt_model,
                    device=self.settings.stt_device,
                    compute_type=self.settings.stt_compute_type,
                    download_root=str(self.settings.hf_cache_dir / "faster-whisper"),
                )
            self._fw_model = _SHARED_FW_MODELS[key]
        return self._fw_model

    def transcribe_array(self, audio: np.ndarray, sample_rate: int) -> str:
        """Transcribe mono float32 audio (automatically resampling 8kHz/24kHz -> 16kHz)."""
        arr = np.asarray(audio, dtype=np.float32).reshape(-1)
        if arr.size == 0:
            return ""
        if sample_rate != 16000:
            from math import gcd

            g = gcd(16000, int(sample_rate))
            arr = resample_poly(arr, 16000 // g, int(sample_rate) // g).astype(np.float32)

        lang = "pt" if self.settings.stt_language.lower().startswith("pt") else self.settings.stt_language
        prompt = PT_BR_TELEPHONY_STT_PROMPT if lang == "pt" else None

        if self.settings.stt_provider == "mlx-whisper":
            import mlx_whisper

            model_id = self.settings.stt_model
            if "/" not in model_id:
                model_id = f"mlx-community/whisper-{model_id}-mlx"
            res = mlx_whisper.transcribe(
                arr,
                path_or_hf_repo=model_id,
                language=lang,
                initial_prompt=prompt,
            )
            return str(res.get("text", "")).strip()

        model = self._ensure_faster_whisper()
        with _FW_INFER_LOCK:
            segments, _ = model.transcribe(
                arr,
                language=lang,
                initial_prompt=prompt,
                beam_size=1,
                best_of=1,
                temperature=0.0,
                condition_on_previous_text=False,
                no_speech_threshold=0.58,
                vad_filter=True,
                vad_parameters={"min_silence_duration_ms": 220},
            )
            return " ".join(seg.text.strip() for seg in segments if seg.text.strip()).strip()

    def transcribe_file(self, audio_path: Path) -> str:
        """Transcribe a WAV/audio file from disk."""
        import soundfile as sf

        data, sr = sf.read(str(audio_path), dtype="float32")
        if data.ndim > 1:
            data = data.mean(axis=1)
        return self.transcribe_array(data, int(sr))
