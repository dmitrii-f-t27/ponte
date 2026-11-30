"""Unit and API tests for zero-shot user voice profile conditioning and persistence."""

from __future__ import annotations

import io
import wave
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from br_caller.config import Settings
from br_caller.server import create_app
from br_caller.tts import ChatterboxMlxTTSProvider, create_tts_provider
from br_caller.voice_clone import VoiceProfileStore, condition_reference_voice


def _make_wav_bytes(duration_s: float = 8.0, sr: int = 16000, amplitude: float = 0.25) -> bytes:
    t = np.arange(int(duration_s * sr), dtype=np.float32) / float(sr)
    # Leading 0.5s silence + voiced 130 Hz tone + trailing 0.5s silence
    sig = (amplitude * np.sin(2.0 * np.pi * 130.0 * t)).astype(np.float32)
    if duration_s > 2.0:
        sig[: int(0.5 * sr)] = 0.0
        sig[-int(0.5 * sr) :] = 0.0
    pcm16 = np.clip(sig * 32767.0, -32768.0, 32767.0).astype(np.int16).tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm16)
    return buf.getvalue()


def test_condition_reference_voice_trims_resamples_and_normalizes() -> None:
    raw_t = np.arange(int(10.0 * 16000), dtype=np.float32) / 16000.0
    sig = 0.2 * np.sin(2.0 * np.pi * 125.0 * raw_t)
    sig[:16000] = 0.0  # 1s leading silence
    sig[-16000:] = 0.0  # 1s trailing silence

    out, sr = condition_reference_voice(sig, 16000)
    assert sr == 24000
    dur = out.size / float(sr)
    # Trimmed from 10s down to ~8.3s (8s voiced + 2*150ms margins)
    assert 7.8 <= dur <= 8.6
    assert abs(float(np.max(np.abs(out))) - 0.84) < 0.03

    # Rejects silent input
    with pytest.raises(ValueError):
        condition_reference_voice(np.zeros(24000 * 6, dtype=np.float32), 24000)

    # Rejects too-short input (< 3s)
    short = 0.3 * np.sin(2.0 * np.pi * 120.0 * (np.arange(24000, dtype=np.float32) / 24000.0))
    with pytest.raises(ValueError):
        condition_reference_voice(short, 24000)


def test_voice_profile_api_lifecycle_and_my_voice_provider(tmp_path: Path) -> None:
    cfg = Settings(project_root=tmp_path, _env_file=None)
    app = create_app(cfg, warmup_tts=False)
    client = TestClient(app)

    # Initially empty
    init = client.get("/api/voice-profile")
    assert init.status_code == 200
    assert init.json()["exists"] is False

    # Upload a valid 8s voice sample
    wav_bytes = _make_wav_bytes(duration_s=8.0, sr=16000)
    up = client.post(
        "/api/voice-profile",
        files={"file": ("my_sample.wav", wav_bytes, "audio/wav")},
    )
    assert up.status_code == 200
    body = up.json()
    assert body["exists"] is True
    assert body["active"] is True
    assert body["sample_rate"] == 24000
    assert body["duration_s"] > 6.5

    # Audio playback endpoint serves the saved conditioned WAV
    audio_resp = client.get(body["audio_url"])
    assert audio_resp.status_code == 200
    assert audio_resp.headers["content-type"].startswith("audio/wav")

    # /api/config now defaults to `my-voice`
    cfg_resp = client.get("/api/config")
    assert cfg_resp.json()["default_tts_provider"] == "my-voice"

    # TTS factory creates ChatterboxMlxTTSProvider bound to owner_voice.wav
    prov = create_tts_provider(cfg, provider="my-voice", language="PT-BR")
    assert isinstance(prov, ChatterboxMlxTTSProvider)
    assert prov.name == "my-voice"
    assert Path(prov.ref_audio).name == "owner_voice.wav"

    # Toggle off & delete
    tog = client.post("/api/voice-profile/toggle", json={"active": False})
    assert tog.status_code == 200
    assert tog.json()["active"] is False

    deleted = client.delete("/api/voice-profile")
    assert deleted.status_code == 200
    assert deleted.json()["exists"] is False
    assert VoiceProfileStore(cfg.resolved_samples_dir).active_ref_wav_path() is None
