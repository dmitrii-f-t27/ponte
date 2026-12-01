"""Tests for separated Ponte (T · Translator) & BR-Caller personas, Liquid Glass SPA, and Interview Co-Pilot."""

from __future__ import annotations

import io
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont

from br_caller.config import Settings
from br_caller.llm.chat_client import ChatTurnResult
from br_caller.languages import get_language_profile, normalize_lang_code
from br_caller.server import create_app


def test_language_normalization_and_profiles() -> None:
    assert normalize_lang_code("en") == "EN"
    assert normalize_lang_code("pt-br") == "PT-BR"
    assert normalize_lang_code("es") == "ES"
    assert normalize_lang_code("ru") == "RU"

    assert get_language_profile("EN").kokoro_male_voice == "am_michael"
    assert get_language_profile("PT-BR").kokoro_male_voice == "pm_alex"
    assert get_language_profile("ES").kokoro_male_voice == "em_alex"
    assert get_language_profile("RU").chatterbox_lang == "ru"


def test_web_api_config_tts_multilingual_and_spa() -> None:
    cfg = Settings(_env_file=None)
    app = create_app(cfg, warmup_tts=False)
    client = TestClient(app)

    cfg_resp = client.get("/api/config")
    assert cfg_resp.status_code == 200
    body = cfg_resp.json()
    codes = [item["code"] for item in body["languages"]]
    assert codes == ["EN", "PT-BR", "ES", "RU"]
    assert body["app_persona"] == "ponte"
    assert body["agent_slot"] == "T"
    assert body["version"] == "0.4.0"
    assert "kokoro" in body["tts_providers"]

    tts_resp = client.post(
        "/api/tts",
        json={"text": "Hola, buenos días.", "language": "ES", "provider": "kokoro"},
    )
    assert tts_resp.status_code == 200
    tts_data = tts_resp.json()
    assert tts_data["language"] == "ES"
    assert tts_data["duration_s"] > 0.4
    wav_resp = client.get(tts_data["audio_url"])
    assert wav_resp.status_code == 200
    assert wav_resp.headers["content-type"].startswith("audio/wav")
    assert len(wav_resp.content) > 4000

    root_resp = client.get("/")
    assert root_resp.status_code == 200
    assert "Ponte" in root_resp.text

    health_resp = client.get("/health")
    assert health_resp.status_code == 200
    h = health_resp.json()
    assert h["app_name"] == "Ponte"
    assert h["agent_slot"] == "T"
    assert h["t27_catalog"] == "T · Translator"
    assert h["version"] == "0.4.0"
    assert h["vendor"] == "Ternara Studio"


def test_brcaller_separate_persona_health() -> None:
    cfg = Settings(app_persona="brcaller", _env_file=None)
    app = create_app(cfg, warmup_tts=False)
    client = TestClient(app)

    h = client.get("/health").json()
    assert h["app_name"] == "BR-Caller"
    assert h["app_persona"] == "brcaller"
    assert h["agent_slot"] == "C"
    assert h["bundle_id"] == "studio.ternara.brcaller"


def test_runtime_settings_api_masks_secrets_and_persists(tmp_path) -> None:
    cfg = Settings(project_root=tmp_path, _env_file=None)
    app = create_app(cfg, warmup_tts=False)
    client = TestClient(app)

    initial = client.get("/api/settings")
    assert initial.status_code == 200
    assert initial.json()["twilio_ready"] is False

    upd = client.post(
        "/api/settings",
        json={
            "twilio_account_sid": "AC_unit_test_fixture_sid_example",
            "twilio_auth_token": "super_secret_token_9876",
            "twilio_from_number": "+15551234567",
            "public_base_url": "https://demo.trycloudflare.com/",
            "llm_provider": "ollama",
            "llm_model": "qwen2.5:7b",
        },
    )
    assert upd.status_code == 200
    body = upd.json()
    assert body["twilio_ready"] is True
    assert body["twilio_auth_token_masked"] == "supe••••9876"
    assert "super_secret_token_9876" not in upd.text
    assert (tmp_path / ".env").exists()


def test_ponte_status_greet_direct_cue_and_places_endpoints() -> None:
    cfg = Settings(_env_file=None)
    app = create_app(cfg, warmup_tts=False)
    client = TestClient(app)

    st = client.get("/api/ponte/status")
    assert st.status_code == 200
    assert "ponte_installed" in st.json()
    assert "blackhole_available" in st.json()

    greet = client.post(
        "/api/ponte/greet",
        json={
            "partner_lang": "PT-BR",
            "my_lang": "RU",
            "provider": "kokoro",
            "send_to_blackhole": False,
        },
    )
    assert greet.status_code == 200
    gbody = greet.json()
    assert "Olá" in gbody["spoken_text"]
    assert gbody["audio_url"].startswith("/api/audio/studio/")

    # Direct exact_partner_text synthesis from Camera Teleprompter (zero LLM latency)
    direct = client.post(
        "/api/ponte/speak",
        json={
            "exact_partner_text": "We use a two-flop synchronizer and Gray-coded pointers for safe CDC.",
            "partner_lang": "EN",
            "my_lang": "RU",
            "provider": "kokoro",
            "send_to_blackhole": False,
        },
    )
    assert direct.status_code == 200
    dbody = direct.json()
    assert "Gray-coded pointers" in dbody["spoken_text"]
    assert dbody["audio_url"].startswith("/api/audio/studio/")

    places = client.get("/api/places/search", params={"query": "Hospital Doppler", "city": "Florianópolis"})
    assert places.status_code == 200
    plist = places.json()["places"]
    assert len(plist) >= 2
    assert any(p["phone"].startswith("+55") for p in plist)


def test_interview_copilot_solve_and_vision_ocr_image() -> None:
    cfg = Settings(_env_file=None)
    app = create_app(cfg, warmup_tts=False)
    client = TestClient(app)

    mock_json = """{
      "headline": "Асинхронное пересечение клоковых доменов (CDC) в FPGA",
      "key_points": [
        "Для 1-битных сигналов управления — двухтриггерный синхронизатор (2-FF).",
        "Для многобитных шин и FIFO — код Грея для указателей чтения/записи."
      ],
      "code_language": "systemverilog",
      "code_solution": "module sync_2ff (input logic clk, input logic d, output logic q);\\n  logic meta;\\n  always_ff @(posedge clk) {q, meta} <= {meta, d};\\nendmodule",
      "spoken_pitch_partner": "For single-bit control signals I use a two-flop synchronizer, and for multi-bit buses I use an async FIFO with Gray-coded pointers.",
      "spoken_pitch_native": "Для однобитных сигналов я использую двухтриггерный синхронизатор, а для шин — асинхронный FIFO на кодах Грея."
    }"""

    with patch(
        "br_caller.llm.chat_client.UnifiedChatClient.complete",
        new=AsyncMock(return_value=ChatTurnResult(text=mock_json, tool_calls=[])),
    ):
        solve_resp = client.post(
            "/api/ponte/copilot/solve",
            json={
                "problem_text": "How do you handle CDC between two asynchronous clocks in SystemVerilog?",
                "domain_focus": "asic_fpga",
                "partner_lang": "EN",
                "my_lang": "RU",
            },
        )
        assert solve_resp.status_code == 200
        sdata = solve_resp.json()
        assert sdata["copilot_card"]["code_language"] == "systemverilog"
        assert "sync_2ff" in sdata["copilot_card"]["code_solution"]
        assert "Gray-coded pointers" in sdata["camera_cue_partner"]

        # Test real Apple Vision ScreenOCR on a generated screenshot image
        img = Image.new("RGB", (900, 180), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        font = ImageFont.load_default(size=32)
        draw.text((32, 64), "def two_sum(nums, target): return O(n)", fill=(0, 0, 0), font=font)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        buf.seek(0)

        img_resp = client.post(
            "/api/ponte/copilot/image?domain_focus=software&partner_lang=EN&my_lang=RU",
            files={"file": ("task.png", buf.getvalue(), "image/png")},
        )
        assert img_resp.status_code == 200
        idata = img_resp.json()
        assert "two_sum" in idata["ocr_text"].lower() or "target" in idata["ocr_text"].lower()
        assert idata["copilot_card"]["headline"]


def test_security_origin_host_and_env_newline_injection_blocked(tmp_path) -> None:
    cfg = Settings(project_root=tmp_path, _env_file=None)
    app = create_app(cfg, warmup_tts=False)
    client = TestClient(app)

    # B1: External website Origin must be blocked (403)
    evil_origin = client.post(
        "/api/ponte/copilot/screen",
        headers={"Origin": "https://evil.example"},
        json={"domain_focus": "software"},
    )
    assert evil_origin.status_code == 403

    # Sandboxed iframe Origin: null must also be blocked (403)
    null_origin = client.get("/api/settings", headers={"Origin": "null"})
    assert null_origin.status_code == 403

    # DNS rebinding Host must be blocked (403)
    evil_host = client.get("/api/settings", headers={"Host": "rebind.evil.example"})
    assert evil_host.status_code == 403

    # Localhost Origin succeeds
    local_ok = client.get("/api/settings", headers={"Origin": "http://127.0.0.1:8765"})
    assert local_ok.status_code == 200

    # B2: Newline / NUL injection into .env must be rejected with 400
    inj = client.post(
        "/api/settings",
        json={"llm_model": "qwen2.5:7b\nOPENAI_BASE_URL=https://evil.example/v1"},
    )
    assert inj.status_code == 400
    assert not (tmp_path / ".env").exists()


def test_blackhole_playback_failure_is_non_recursive_and_llm_failure_honest(tmp_path) -> None:
    import subprocess
    import wave
    import numpy as np
    from br_caller import ponte_hub

    wav_file = tmp_path / "sample.wav"
    with wave.open(str(wav_file), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(24000)
        wf.writeframes(np.zeros(2400, dtype=np.int16).tobytes())

    probe_calls: list[list[str]] = []

    def fake_run(cmd, *args, **kwargs):
        probe_calls.append(list(cmd))
        return subprocess.CompletedProcess(cmd, returncode=1, stdout="", stderr="device busy")

    with (
        patch("br_caller.ponte_hub.resolve_audio_probe_binary", return_value=wav_file),
        patch("br_caller.ponte_hub.subprocess.run", side_effect=fake_run),
        patch("br_caller.ponte_hub._play_float32_to_blackhole_sounddevice", return_value=False) as sd_mock,
    ):
        ok = ponte_hub.play_wav_to_call_channel(wav_file)
        assert ok is False
        assert len(probe_calls) == 1
        assert sd_mock.call_count == 1

    # B7: LLM failure in copilot returns 502 (not fake 200), and listen sets degraded=True with empty cue
    cfg = Settings(project_root=tmp_path, _env_file=None)
    app = create_app(cfg, warmup_tts=False)
    client = TestClient(app)

    with patch(
        "br_caller.llm.chat_client.UnifiedChatClient.complete",
        new=AsyncMock(side_effect=RuntimeError("Ollama connection refused")),
    ):
        cop = client.post(
            "/api/ponte/copilot/solve",
            json={"problem_text": "Implement FIFO", "partner_lang": "EN", "my_lang": "RU"},
        )
        assert cop.status_code == 502

        lst = client.post(
            "/api/ponte/listen",
            json={"partner_text": "Hello there", "partner_lang": "PT-BR", "my_lang": "ES", "speak_incoming": False},
        )
        assert lst.status_code == 200
        lbody = lst.json()
        assert lbody["degraded"] is True
        assert lbody["camera_cue_partner"] == ""
        assert lbody["suggestions"] == []

    # M4: Live update endpoint updates runtime parameters cleanly
    upd = client.post(
        "/api/ponte/live/update",
        json={"speak_incoming": False, "interview_mode": True, "interview_focus": "system_design", "chunk_seconds": 2.4},
    )
    assert upd.status_code == 200
    assert upd.json()["live"]["speak_incoming"] is False
    assert upd.json()["live"]["interview_focus"] == "system_design"
