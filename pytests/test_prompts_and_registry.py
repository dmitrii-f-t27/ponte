"""Tests for Brazilian Portuguese prompts, TTS factory, and Twilio outbound dialing."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from br_caller.config import Settings
from br_caller.prompts import build_caller_system_prompt, pt_br_greeting_for_hour
from br_caller.telephony.call_registry import CallRegistry
from br_caller.telephony.twilio_client import place_outbound_call
from br_caller.tts import (
    ChatterboxMlxTTSProvider,
    KokoroTTSProvider,
    Qwen3MlxTTSProvider,
    create_tts_provider,
)


def test_pt_br_greetings_and_caller_prompt() -> None:
    assert pt_br_greeting_for_hour(9) == "bom dia"
    assert pt_br_greeting_for_hour(15) == "boa tarde"
    assert pt_br_greeting_for_hour(21) == "boa noite"

    prompt = build_caller_system_prompt(
        goal="Confirmar Doppler venoso particular hoje",
        caller_name="Lucas",
        target_name="Hospital Baía Sul",
        greeting="bom dia",
    )
    assert "Lucas" in prompt
    assert "Hospital Baía Sul" in prompt
    assert "press_dtmf" in prompt
    assert "end_call" in prompt
    assert "português do Brasil" in prompt


def test_tts_provider_factory(tmp_path: Path) -> None:
    cfg = Settings(project_root=tmp_path, _env_file=None)
    assert isinstance(create_tts_provider(cfg, provider="kokoro"), KokoroTTSProvider)
    assert isinstance(create_tts_provider(cfg, provider="chatterbox-mlx"), ChatterboxMlxTTSProvider)
    assert isinstance(create_tts_provider(cfg, provider="qwen3-mlx"), Qwen3MlxTTSProvider)
    with pytest.raises(ValueError):
        create_tts_provider(cfg, provider="nonexistent-engine")


def test_place_outbound_call_registers_spec_and_invokes_twilio(tmp_path: Path) -> None:
    cfg = Settings(
        project_root=tmp_path,
        public_base_url="https://bot.trycloudflare.com",
        twilio_account_sid="AC_unit_test_fixture_sid_example",
        twilio_auth_token="secret_token_999",
        twilio_from_number="+15550001111",
        _env_file=None,
    )
    fake_client = MagicMock()
    fake_client.calls.create.return_value = SimpleNamespace(sid="CA9876543210", status="queued")

    result = place_outbound_call(
        cfg,
        to_number="+554832297777",
        goal="Confirmar Doppler venoso",
        target_name="Hospital Baía Sul",
        client=fake_client,
    )

    assert result.twilio_call_sid == "CA9876543210"
    assert result.to_number == "+554832297777"
    assert result.from_number == "+15550001111"
    assert "https://bot.trycloudflare.com/twilio/voice?call_id=" in result.twiml_url

    fake_client.calls.create.assert_called_once()
    call_kwargs = fake_client.calls.create.call_args.kwargs
    assert call_kwargs["to"] == "+554832297777"
    assert call_kwargs["from_"] == "+15550001111"
    assert call_kwargs["record"] is True

    reg = CallRegistry(cfg.resolved_calls_dir)
    saved = reg.get(result.call_id)
    assert saved is not None
    assert saved.twilio_call_sid == "CA9876543210"
    assert saved.goal == "Confirmar Doppler venoso"
