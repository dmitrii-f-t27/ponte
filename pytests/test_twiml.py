"""Unit and FastAPI integration tests for TwiML generation and webhook security."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from twilio.request_validator import RequestValidator

from br_caller.config import Settings
from br_caller.server import create_app
from br_caller.telephony.call_registry import CallContextSpec, CallRegistry
from br_caller.telephony.twiml import (
    build_media_stream_twiml,
    validate_e164_phone,
    verify_twilio_signature,
)


def test_validate_e164_phone() -> None:
    assert validate_e164_phone("+554832297777") == "+554832297777"
    assert validate_e164_phone("+55 (48) 3229-7777") == "+554832297777"
    with pytest.raises(ValueError):
        validate_e164_phone("4832297777")
    with pytest.raises(ValueError):
        validate_e164_phone("+0123456789")


def test_build_media_stream_twiml_escapes_xml() -> None:
    xml_str = build_media_stream_twiml(
        websocket_url="wss://voice.example.com/ws/call_42",
        call_id="call_42",
        custom_parameters={"target_name": "Hospital & Clínica <Sul>"},
    )
    root = ET.fromstring(xml_str)
    assert root.tag == "Response"
    stream = root.find("./Connect/Stream")
    assert stream is not None
    assert stream.attrib["url"] == "wss://voice.example.com/ws/call_42"
    params = {p.attrib["name"]: p.attrib["value"] for p in stream.findall("Parameter")}
    assert params["call_id"] == "call_42"
    assert params["target_name"] == "Hospital & Clínica <Sul>"

    with pytest.raises(ValueError):
        build_media_stream_twiml(websocket_url="https://not-ws.example.com", call_id="c1")


def test_verify_twilio_signature() -> None:
    token = "test_auth_token_12345"
    url = "https://demo.trycloudflare.com/twilio/voice?call_id=call_01"
    params = {"CallSid": "CA1234567890", "From": "+15551234567"}
    sig = RequestValidator(token).compute_signature(url, params)

    assert verify_twilio_signature(auth_token=token, url=url, params=params, signature=sig) is True
    assert verify_twilio_signature(auth_token=token, url=url, params=params, signature="bad") is False
    assert (
        verify_twilio_signature(
            auth_token=token,
            url=url,
            params={"CallSid": "CA9999999999"},
            signature=sig,
        )
        is False
    )


def test_fastapi_server_webhooks_and_signature_enforcement(tmp_path: Path) -> None:
    token = "webhook_secret_token"
    cfg = Settings(
        project_root=tmp_path,
        public_base_url="https://demo.trycloudflare.com",
        twilio_auth_token=token,
        twilio_validate_signature=True,
        _env_file=None,
    )
    registry = CallRegistry(cfg.resolved_calls_dir)
    registry.save(
        CallContextSpec(
            call_id="call_hosp_01",
            to_number="+554832297777",
            goal="Confirmar Doppler venoso hoje",
            target_name="Hospital Caridade",
        )
    )

    app = create_app(cfg, warmup_tts=False)
    client = TestClient(app)

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    # Missing signature must be rejected when TWILIO_VALIDATE_SIGNATURE=true
    rejected = client.post("/twilio/voice?call_id=call_hosp_01", data={"CallSid": "CA111"})
    assert rejected.status_code == 403

    # Valid signature succeeds and returns TwiML XML pointing to wss://.../ws/call_hosp_01
    webhook_url = "https://demo.trycloudflare.com/twilio/voice?call_id=call_hosp_01"
    form_data = {"CallSid": "CA111", "Direction": "outbound-api"}
    sig = RequestValidator(token).compute_signature(webhook_url, form_data)
    ok = client.post(
        "/twilio/voice?call_id=call_hosp_01",
        data=form_data,
        headers={"X-Twilio-Signature": sig},
    )
    assert ok.status_code == 200
    assert "application/xml" in ok.headers["content-type"]
    root = ET.fromstring(ok.text)
    stream = root.find("./Connect/Stream")
    assert stream is not None
    assert stream.attrib["url"] == "wss://demo.trycloudflare.com/ws/call_hosp_01"
    params = {p.attrib["name"]: p.attrib["value"] for p in stream.findall("Parameter")}
    assert params["call_id"] == "call_hosp_01"
    assert params["target_name"] == "Hospital Caridade"

    # Status callback with valid signature succeeds
    status_url = "https://demo.trycloudflare.com/twilio/status?call_id=call_hosp_01"
    status_data = {"CallSid": "CA111", "CallStatus": "completed"}
    status_sig = RequestValidator(token).compute_signature(status_url, status_data)
    st = client.post(
        "/twilio/status?call_id=call_hosp_01",
        data=status_data,
        headers={"X-Twilio-Signature": status_sig},
    )
    assert st.status_code == 200
    assert st.json()["status"] == "received"
