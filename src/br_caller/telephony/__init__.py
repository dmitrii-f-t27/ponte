"""Twilio telephony integration (TwiML, REST dialing, call context registry)."""

from br_caller.telephony.call_registry import CallContextSpec, CallRegistry
from br_caller.telephony.twiml import (
    build_media_stream_twiml,
    validate_e164_phone,
    verify_twilio_signature,
)
from br_caller.telephony.twilio_client import OutboundCallResult, place_outbound_call

__all__ = [
    "CallContextSpec",
    "CallRegistry",
    "OutboundCallResult",
    "build_media_stream_twiml",
    "place_outbound_call",
    "validate_e164_phone",
    "verify_twilio_signature",
]
