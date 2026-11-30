"""Unit tests for Settings and local cache configuration."""

from __future__ import annotations

from pathlib import Path

import pytest

from br_caller.config import Settings


def test_settings_defaults_and_websocket_url(tmp_path: Path) -> None:
    cfg = Settings(
        project_root=tmp_path,
        public_base_url="https://example.trycloudflare.com/",
        _env_file=None,
    )
    assert cfg.public_base_url == "https://example.trycloudflare.com"
    assert cfg.websocket_base_url == "wss://example.trycloudflare.com"
    assert cfg.tts_provider == "kokoro"
    assert cfg.kokoro_voice == "pm_alex"
    assert cfg.kokoro_lang == "pt-br"

    cfg_http = Settings(project_root=tmp_path, public_base_url="http://localhost:8765/", _env_file=None)
    assert cfg_http.websocket_base_url == "ws://localhost:8765"


def test_ensure_local_caches_creates_directories(tmp_path: Path) -> None:
    cfg = Settings(project_root=tmp_path, _env_file=None)
    cfg.ensure_local_caches()
    assert cfg.kokoro_cache_dir.is_dir()
    assert cfg.hf_cache_dir.is_dir()
    assert cfg.kokoro_cache_dir.parent == (tmp_path / ".cache").resolve()


def test_require_twilio_credentials_validation(tmp_path: Path) -> None:
    incomplete = Settings(
        project_root=tmp_path,
        twilio_account_sid="ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx",
        twilio_auth_token="your_twilio_auth_token",
        twilio_from_number="",
        public_base_url="https://your-tunnel-url.trycloudflare.com",
        _env_file=None,
    )
    with pytest.raises(ValueError) as exc_info:
        incomplete.require_twilio_credentials()
    msg = str(exc_info.value)
    assert "TWILIO_ACCOUNT_SID" in msg
    assert "TWILIO_AUTH_TOKEN" in msg
    assert "TWILIO_FROM_NUMBER" in msg
    assert "PUBLIC_BASE_URL" in msg

    valid = Settings(
        project_root=tmp_path,
        twilio_account_sid="AC_unit_test_fixture_sid_example",
        twilio_auth_token="super_secret_token_value",
        twilio_from_number="+15551234567",
        public_base_url="https://demo.trycloudflare.com",
        _env_file=None,
    )
    valid.require_twilio_credentials()
