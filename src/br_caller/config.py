"""Application configuration loaded from environment variables and `.env`."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_project_root() -> Path:
    """Resolve the repository root (contains pyproject.toml) or fall back to CWD."""
    here = Path(__file__).resolve()
    for candidate in (here.parent.parent.parent, Path.cwd()):
        if (candidate / "pyproject.toml").exists():
            return candidate
    return Path.cwd()


class Settings(BaseSettings):
    """Typed runtime configuration for br-caller."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- Server & Webhook ---
    app_persona: Literal["ponte", "brcaller"] = Field(default="ponte")
    host: str = Field(default="0.0.0.0")
    port: int = Field(default=8765, ge=1, le=65535)
    public_base_url: str = Field(default="")
    twilio_validate_signature: bool = Field(default=True)

    # --- Twilio ---
    twilio_account_sid: str = Field(default="")
    twilio_auth_token: str = Field(default="")
    twilio_from_number: str = Field(default="")
    twilio_call_timeout_seconds: int = Field(default=45, ge=10, le=600)
    twilio_record_call: bool = Field(default=True)

    # --- LLM ---
    llm_provider: Literal["openai", "anthropic", "gemini", "ollama"] = Field(default="ollama")
    llm_model: str = Field(default="qwen2.5:7b")
    llm_temperature: float = Field(default=0.35, ge=0.0, le=2.0)
    llm_max_tokens: int = Field(default=220, ge=32, le=2048)

    openai_api_key: str = Field(default="")
    openai_base_url: str = Field(default="https://api.openai.com/v1")
    anthropic_api_key: str = Field(default="")
    gemini_api_key: str = Field(default="")
    ollama_base_url: str = Field(default="http://127.0.0.1:11434/v1")

    # --- Universal Auto-Detected Cloud Realtime / Turbo S2S ---
    cloud_s2s_provider: str = Field(default="")
    cloud_s2s_transport: str = Field(default="")
    cloud_s2s_api_key: str = Field(default="")
    cloud_s2s_base_url: str = Field(default="")
    cloud_s2s_model: str = Field(default="")
    cloud_s2s_label: str = Field(default="")

    # --- Ultra-Low-Latency Streaming Specialists (Soniox S2T + Cartesia Sonic TTS + Local CT2) ---
    soniox_api_key: str = Field(default="")
    cartesia_api_key: str = Field(default="")
    cartesia_voice_id: str = Field(default="db6b0ed5-d5d3-463d-ae85-518a07d3c2b4")
    local_mt_engine: str = Field(default="ct2")

    # --- STT ---
    stt_provider: Literal["faster-whisper", "mlx-whisper"] = Field(default="faster-whisper")
    stt_model: str = Field(default="small")
    stt_device: str = Field(default="cpu")
    stt_compute_type: str = Field(default="int8")
    stt_language: str = Field(default="pt")

    # --- TTS ---
    tts_provider: Literal["kokoro", "chatterbox-mlx", "qwen3-mlx"] = Field(default="kokoro")
    kokoro_voice: str = Field(default="pm_alex")
    kokoro_lang: str = Field(default="pt-br")
    kokoro_speed: float = Field(default=1.0, ge=0.5, le=2.0)

    chatterbox_model: str = Field(default="mlx-community/chatterbox-multilingual-v3")
    chatterbox_lang: str = Field(default="pt")
    chatterbox_exaggeration: float = Field(default=0.35, ge=0.0, le=2.0)
    chatterbox_cfg_weight: float = Field(default=0.5, ge=0.0, le=2.0)
    chatterbox_temperature: float = Field(default=0.75, ge=0.05, le=2.0)
    chatterbox_ref_audio: str = Field(default="")

    qwen3_tts_model: str = Field(default="mlx-community/Qwen3-TTS-12Hz-1.7B-VoiceDesign-4bit")
    qwen3_tts_instruct: str = Field(
        default=(
            "A natural, warm, polite 32-year-old Brazilian man speaking Brazilian "
            "Portuguese in a clear, relaxed telephone voice at a normal conversational pace."
        )
    )

    # --- Persona ---
    caller_name: str = Field(default="Lucas")
    default_call_goal: str = Field(
        default=(
            "Confirmar se hoje há ultrassom com Doppler venoso de plantão no Pronto "
            "Atendimento para paciente particular, horário de atendimento, valor "
            "aproximado e se precisa de agendamento."
        )
    )

    # --- Silero VAD ---
    vad_confidence: float = Field(default=0.65, ge=0.1, le=1.0)
    vad_start_secs: float = Field(default=0.2, ge=0.05, le=2.0)
    vad_stop_secs: float = Field(default=0.65, ge=0.1, le=3.0)
    vad_min_volume: float = Field(default=0.5, ge=0.0, le=1.0)

    # --- Local Directories ---
    project_root: Path = Field(default_factory=_default_project_root)
    calls_dir: Path = Field(default=Path("calls"))
    samples_dir: Path = Field(default=Path("samples"))
    cache_dir: Path = Field(default=Path(".cache"))

    @field_validator("public_base_url")
    @classmethod
    def _strip_trailing_slash(cls, v: str) -> str:
        return v.strip().rstrip("/")

    def resolve_path(self, path: Path) -> Path:
        """Resolve relative paths against project_root."""
        if path.is_absolute():
            return path
        return (self.project_root / path).resolve()

    @property
    def resolved_calls_dir(self) -> Path:
        return self.resolve_path(self.calls_dir)

    @property
    def resolved_samples_dir(self) -> Path:
        return self.resolve_path(self.samples_dir)

    @property
    def resolved_cache_dir(self) -> Path:
        return self.resolve_path(self.cache_dir)

    @property
    def kokoro_cache_dir(self) -> Path:
        return self.resolved_cache_dir / "kokoro"

    @property
    def hf_cache_dir(self) -> Path:
        return self.resolved_cache_dir / "huggingface"

    @property
    def websocket_base_url(self) -> str:
        """Convert PUBLIC_BASE_URL (https://... or http://...) to wss://... or ws://..."""
        url = self.public_base_url
        if url.startswith("https://"):
            return "wss://" + url[len("https://") :]
        if url.startswith("http://"):
            return "ws://" + url[len("http://") :]
        return url

    def ensure_local_caches(self) -> None:
        """Configure Hugging Face & local model caches inside the project directory."""
        self.resolved_cache_dir.mkdir(parents=True, exist_ok=True)
        self.kokoro_cache_dir.mkdir(parents=True, exist_ok=True)
        self.hf_cache_dir.mkdir(parents=True, exist_ok=True)
        os.environ.setdefault("HF_HOME", str(self.hf_cache_dir))
        os.environ.setdefault("HUGGINGFACE_HUB_CACHE", str(self.hf_cache_dir / "hub"))

    def require_twilio_credentials(self) -> None:
        """Validate that Twilio credentials and public URL are present before dialing."""
        missing: list[str] = []
        if not self.twilio_account_sid or self.twilio_account_sid.startswith("ACxxxx"):
            missing.append("TWILIO_ACCOUNT_SID")
        if not self.twilio_auth_token or self.twilio_auth_token == "your_twilio_auth_token":
            missing.append("TWILIO_AUTH_TOKEN")
        if not self.twilio_from_number:
            missing.append("TWILIO_FROM_NUMBER")
        if not self.public_base_url or "your-tunnel-url" in self.public_base_url:
            missing.append("PUBLIC_BASE_URL")
        if missing:
            raise ValueError(
                "Missing required Twilio configuration in .env: "
                + ", ".join(missing)
                + ". See README.md for Twilio setup instructions."
            )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings singleton."""
    settings = Settings()
    settings.ensure_local_caches()
    return settings
