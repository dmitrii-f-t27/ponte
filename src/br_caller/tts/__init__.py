"""Pluggable TTS factory & registry supporting EN, PT-BR, ES, RU, and zero-shot user voice cloning."""

from __future__ import annotations

from br_caller.config import Settings
from br_caller.languages import get_language_profile
from br_caller.tts.base import SynthesisResult, TTSProvider, inspect_wav, save_wav
from br_caller.tts.chatterbox_provider import ChatterboxMlxTTSProvider
from br_caller.tts.kokoro_provider import KokoroTTSProvider
from br_caller.tts.qwen3_provider import Qwen3MlxTTSProvider
from br_caller.voice_clone import VoiceProfileStore

SUPPORTED_TTS_PROVIDERS = ("kokoro", "chatterbox-mlx", "qwen3-mlx", "my-voice")


def create_tts_provider(
    settings: Settings,
    *,
    provider: str | None = None,
    voice: str | None = None,
    language: str | None = None,
) -> TTSProvider:
    """Instantiate the configured local TTS provider (supports EN/PT-BR/ES/RU + 'my-voice' cloning)."""
    settings.ensure_local_caches()
    chosen = (provider or settings.tts_provider).strip().lower()
    profile = get_language_profile(language) if language else None

    if chosen == "my-voice":
        store = VoiceProfileStore(settings.resolved_samples_dir)
        status = store.get_status()
        if not status["exists"]:
            raise ValueError(
                "Ваш голосовой профиль ещё не записан. Запишите 10–15 секунд своего голоса в блоке «Мой голос»."
            )
        resolved_lang = profile.chatterbox_lang if profile else settings.chatterbox_lang
        return ChatterboxMlxTTSProvider(
            hf_cache_dir=settings.hf_cache_dir,
            kokoro_cache_dir=settings.kokoro_cache_dir,
            model_id=settings.chatterbox_model,
            lang_code=resolved_lang,
            exaggeration=settings.chatterbox_exaggeration,
            cfg_weight=settings.chatterbox_cfg_weight,
            temperature=settings.chatterbox_temperature,
            ref_audio=str(store.wav_path),
            provider_alias="my-voice",
        )

    if chosen == "kokoro":
        resolved_lang = profile.kokoro_lang if profile else settings.kokoro_lang
        resolved_voice = (
            voice
            or (profile.kokoro_male_voice if profile else None)
            or settings.kokoro_voice
        )
        return KokoroTTSProvider(
            cache_dir=settings.kokoro_cache_dir,
            voice=resolved_voice,
            lang=resolved_lang,
            speed=settings.kokoro_speed,
        )

    if chosen == "chatterbox-mlx":
        resolved_lang = profile.chatterbox_lang if profile else settings.chatterbox_lang
        resolved_ref_voice = (
            voice
            or (profile.kokoro_male_voice if profile else None)
            or settings.kokoro_voice
        )
        store = VoiceProfileStore(settings.resolved_samples_dir)
        owner_ref = store.active_ref_wav_path()
        effective_ref = settings.chatterbox_ref_audio or (str(owner_ref) if owner_ref else "")
        return ChatterboxMlxTTSProvider(
            hf_cache_dir=settings.hf_cache_dir,
            kokoro_cache_dir=settings.kokoro_cache_dir,
            model_id=settings.chatterbox_model,
            lang_code=resolved_lang,
            exaggeration=settings.chatterbox_exaggeration,
            cfg_weight=settings.chatterbox_cfg_weight,
            temperature=settings.chatterbox_temperature,
            ref_audio=effective_ref,
            kokoro_ref_voice=resolved_ref_voice,
        )

    if chosen == "qwen3-mlx":
        return Qwen3MlxTTSProvider(
            hf_cache_dir=settings.hf_cache_dir,
            model_id=settings.qwen3_tts_model,
            language=profile.qwen3_language if profile else "Portuguese",
            instruct=profile.qwen3_instruct if profile else settings.qwen3_tts_instruct,
        )

    raise ValueError(
        f"Unsupported TTS provider {chosen!r}. Supported: {', '.join(SUPPORTED_TTS_PROVIDERS)}"
    )


__all__ = [
    "SUPPORTED_TTS_PROVIDERS",
    "ChatterboxMlxTTSProvider",
    "KokoroTTSProvider",
    "Qwen3MlxTTSProvider",
    "SynthesisResult",
    "TTSProvider",
    "create_tts_provider",
    "inspect_wav",
    "save_wav",
]
