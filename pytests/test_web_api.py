"""Tests for the multilingual Web Studio REST API (EN, PT-BR, ES, RU) and SPA serving."""

from __future__ import annotations

from fastapi.testclient import TestClient

from br_caller.config import Settings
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

    # 1. Config endpoint lists all 4 languages + prebuilt samples
    cfg_resp = client.get("/api/config")
    assert cfg_resp.status_code == 200
    body = cfg_resp.json()
    codes = [item["code"] for item in body["languages"]]
    assert codes == ["EN", "PT-BR", "ES", "RU"]
    assert "kokoro" in body["tts_providers"]

    # 2. Synthesize short phrase in Spanish via /api/tts and fetch generated WAV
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

    # 3. Root `/` serves compiled React SPA
    root_resp = client.get("/")
    assert root_resp.status_code == 200
    assert "Ponte" in root_resp.text

    health_resp = client.get("/health")
    assert health_resp.status_code == 200
    assert health_resp.json()["app_name"] == "Ponte"
    assert health_resp.json()["version"] == "0.2.1"
    assert health_resp.json()["vendor"] == "Ternara Studio"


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


def test_ponte_status_greet_and_places_search_endpoints() -> None:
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

    places = client.get("/api/places/search", params={"query": "Hospital Doppler", "city": "Florianópolis"})
    assert places.status_code == 200
    plist = places.json()["places"]
    assert len(plist) >= 2
    assert any(p["phone"].startswith("+55") for p in plist)
