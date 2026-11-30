"""Smoke tests for real local Kokoro-82M Brazilian Portuguese male TTS & Pipecat adapter."""

from __future__ import annotations

from pathlib import Path

import pytest
from pipecat.frames.frames import TTSAudioRawFrame

from br_caller.config import Settings
from br_caller.tts import create_tts_provider, inspect_wav
from br_caller.tts.pipecat_adapter import PluggablePipecatTTSService


def test_kokoro_pm_alex_pt_br_sample_generation_smoke(tmp_path: Path) -> None:
    cfg = Settings(_env_file=None)
    cfg.ensure_local_caches()
    provider = create_tts_provider(cfg, provider="kokoro", voice="pm_alex")
    provider.warmup()

    result = provider.synthesize("Olá, bom dia! Tudo bem? Queria confirmar uma informação.")
    assert result.sample_rate == 24000
    assert result.duration_s > 1.5
    assert result.audio.size > 24000
    assert result.rtf < 2.0

    out_wav = tmp_path / "smoke_pm_alex.wav"
    result.save_wav(out_wav)
    info = inspect_wav(out_wav)
    assert info["size_bytes"] > 10000
    assert info["sample_rate"] == 24000
    assert info["channels"] == 1
    assert info["duration_s"] > 1.5
    assert info["rms"] > 0.01


@pytest.mark.asyncio
async def test_pipecat_tts_adapter_streams_audio_frames() -> None:
    cfg = Settings(_env_file=None)
    cfg.ensure_local_caches()
    provider = create_tts_provider(cfg, provider="kokoro", voice="pm_alex")
    provider.warmup()

    service = PluggablePipecatTTSService(provider)
    frames = []
    async for frame in service.run_tts("Perfeito, muito obrigado!", context_id="ctx-1"):
        frames.append(frame)

    audio_frames = [f for f in frames if isinstance(f, TTSAudioRawFrame)]
    assert len(audio_frames) >= 1
    total_bytes = sum(len(f.audio) for f in audio_frames)
    assert total_bytes > 10000
    assert all(f.sample_rate == 24000 for f in audio_frames)
