"""Unit tests for DTMF normalization, Pipecat frames, and ITU-T Q.23 tone synthesis."""

from __future__ import annotations

import numpy as np
import pytest
from pipecat.frames.frames import KeypadEntry, OutputDTMFFrame, OutputDTMFUrgentFrame

from br_caller.dtmf import (
    build_dtmf_frames,
    extract_inline_tool_calls,
    normalize_dtmf_digits,
    parse_keypad_entries,
    synthesize_dtmf_pcm16,
)


def test_normalize_and_parse_dtmf_digits() -> None:
    assert normalize_dtmf_digits(" 1-2w3# ") == "12w3#"
    entries = parse_keypad_entries("1w2*#0")
    assert entries == [
        KeypadEntry.ONE,
        KeypadEntry.TWO,
        KeypadEntry.STAR,
        KeypadEntry.POUND,
        KeypadEntry.ZERO,
    ]


@pytest.mark.parametrize("bad", ["", "   ", "abc", "12a", "www"])
def test_normalize_dtmf_rejects_invalid(bad: str) -> None:
    with pytest.raises(ValueError):
        normalize_dtmf_digits(bad)


def test_build_dtmf_frames_urgent_and_standard() -> None:
    urgent_frames = build_dtmf_frames("2#", urgent=True)
    assert len(urgent_frames) == 2
    assert all(isinstance(f, OutputDTMFUrgentFrame) for f in urgent_frames)
    assert urgent_frames[0].buttons == [KeypadEntry.TWO]
    assert urgent_frames[1].buttons == [KeypadEntry.POUND]

    std_frames = build_dtmf_frames("1", urgent=False)
    assert len(std_frames) == 1
    assert isinstance(std_frames[0], OutputDTMFFrame)
    assert std_frames[0].buttons == [KeypadEntry.ONE]


def test_synthesize_dtmf_pcm16_contains_expected_itu_frequencies() -> None:
    sr = 8000
    pcm_bytes = synthesize_dtmf_pcm16("2", sample_rate=sr, tone_ms=200, gap_ms=0)
    samples = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0
    assert samples.size == int(sr * 0.2)
    assert np.max(np.abs(samples)) > 0.1

    # Digit '2' must have dominant spectral peaks at 697 Hz and 1336 Hz
    spectrum = np.abs(np.fft.rfft(samples))
    freqs = np.fft.rfftfreq(samples.size, d=1.0 / sr)

    low_band = (freqs >= 650) & (freqs <= 1000)
    high_band = (freqs >= 1150) & (freqs <= 1550)
    peak_low = freqs[low_band][int(np.argmax(spectrum[low_band]))]
    peak_high = freqs[high_band][int(np.argmax(spectrum[high_band]))]

    assert abs(peak_low - 697.0) < 15.0
    assert abs(peak_high - 1336.0) < 15.0


def test_extract_inline_tool_calls_from_small_llm_text() -> None:
    spoken, calls = extract_inline_tool_calls('press_dtmf(digits="2", reason="Pronto Atendimento")')
    assert spoken == ""
    assert calls == [("press_dtmf", {"digits": "2", "reason": "Pronto Atendimento"})]

    spoken2, calls2 = extract_inline_tool_calls(
        'Muito obrigado, tchau! end_call(reason="Confirmado")'
    )
    assert spoken2 == "Muito obrigado, tchau!"
    assert calls2 == [("end_call", {"reason": "Confirmado"})]
