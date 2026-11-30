"""Outbound dialing client built on the official Twilio Python SDK."""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlencode

from twilio.rest import Client

from br_caller.config import Settings
from br_caller.languages import get_language_profile
from br_caller.telephony.call_registry import CallContextSpec, CallRegistry
from br_caller.telephony.twiml import validate_e164_phone


@dataclass(slots=True)
class OutboundCallResult:
    """Result returned when an outbound Twilio call is queued."""

    call_id: str
    twilio_call_sid: str
    to_number: str
    from_number: str
    twiml_url: str
    status: str


def place_outbound_call(
    settings: Settings,
    *,
    to_number: str,
    goal: str,
    language: str = "PT-BR",
    tts_provider: str | None = None,
    caller_name: str | None = None,
    target_name: str | None = None,
    extra_context: str | None = None,
    client: Client | None = None,
) -> OutboundCallResult:
    """Register call metadata locally and initiate an outbound call via Twilio REST API."""
    settings.require_twilio_credentials()

    normalized_to = validate_e164_phone(to_number)
    normalized_from = validate_e164_phone(settings.twilio_from_number)
    profile = get_language_profile(language)

    registry = CallRegistry(settings.resolved_calls_dir)
    call_id = registry.generate_call_id("call")
    spec = CallContextSpec(
        call_id=call_id,
        to_number=normalized_to,
        goal=goal.strip(),
        language=profile.code,
        tts_provider=tts_provider,
        caller_name=caller_name or (
            settings.caller_name if profile.code == "PT-BR" else profile.default_caller_name
        ),
        target_name=target_name,
        extra_context=extra_context,
    )
    registry.save(spec)

    query = urlencode({"call_id": call_id})
    twiml_url = f"{settings.public_base_url}/twilio/voice?{query}"
    status_url = f"{settings.public_base_url}/twilio/status?{query}"

    twilio_client = client or Client(settings.twilio_account_sid, settings.twilio_auth_token)
    call = twilio_client.calls.create(
        to=normalized_to,
        from_=normalized_from,
        url=twiml_url,
        method="POST",
        status_callback=status_url,
        status_callback_method="POST",
        status_callback_event=["initiated", "ringing", "answered", "completed"],
        timeout=settings.twilio_call_timeout_seconds,
        record=settings.twilio_record_call,
    )

    registry.update_twilio_sid(call_id, call.sid)

    return OutboundCallResult(
        call_id=call_id,
        twilio_call_sid=call.sid,
        to_number=normalized_to,
        from_number=normalized_from,
        twiml_url=twiml_url,
        status=str(getattr(call, "status", "queued")),
    )
