"""TwiML generation for Twilio Media Streams and webhook signature verification."""

from __future__ import annotations

import re
from collections.abc import Mapping

from twilio.request_validator import RequestValidator
from twilio.twiml.voice_response import Connect, Stream, VoiceResponse

E164_REGEX = re.compile(r"^\+[1-9]\d{7,14}$")


def validate_e164_phone(number: str) -> str:
    """Validate and normalize an E.164 phone number (e.g. '+554832297777')."""
    cleaned = re.sub(r"[\s().-]+", "", number.strip())
    if not E164_REGEX.match(cleaned):
        raise ValueError(
            f"Invalid E.164 phone number {number!r}. Expected format like '+554832297777'."
        )
    return cleaned


def build_media_stream_twiml(
    *,
    websocket_url: str,
    call_id: str,
    custom_parameters: Mapping[str, str] | None = None,
) -> str:
    """Generate TwiML connecting an outbound/inbound Twilio call to our Media Streams WebSocket.

    Uses Twilio's official `VoiceResponse` builder so XML entities are properly escaped.
    """
    if not websocket_url.startswith(("wss://", "ws://")):
        raise ValueError(f"websocket_url must start with wss:// or ws://, got {websocket_url!r}")

    response = VoiceResponse()
    connect = Connect()
    stream = Stream(url=websocket_url)
    stream.parameter(name="call_id", value=call_id)
    if custom_parameters:
        for key, value in custom_parameters.items():
            if value is not None:
                stream.parameter(name=str(key), value=str(value))
    connect.append(stream)
    response.append(connect)
    return str(response)


def verify_twilio_signature(
    *,
    auth_token: str,
    url: str,
    params: Mapping[str, str],
    signature: str | None,
) -> bool:
    """Verify the `X-Twilio-Signature` header on incoming Twilio webhooks."""
    if not auth_token or not signature:
        return False
    validator = RequestValidator(auth_token)
    return bool(validator.validate(url, dict(params), signature))
