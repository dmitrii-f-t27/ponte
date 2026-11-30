"""DTMF keypad parsing, Pipecat frame construction, and ITU-T Q.23 tone synthesis."""

from __future__ import annotations

import re
from typing import Iterable

import numpy as np
from pipecat.frames.frames import KeypadEntry, OutputDTMFFrame, OutputDTMFUrgentFrame

# Standard ITU-T Q.23 DTMF frequency matrix (row_hz, col_hz)
DTMF_FREQUENCIES: dict[str, tuple[float, float]] = {
    "1": (697.0, 1209.0),
    "2": (697.0, 1336.0),
    "3": (697.0, 1477.0),
    "4": (770.0, 1209.0),
    "5": (770.0, 1336.0),
    "6": (770.0, 1477.0),
    "7": (852.0, 1209.0),
    "8": (852.0, 1336.0),
    "9": (852.0, 1477.0),
    "*": (941.0, 1209.0),
    "0": (941.0, 1336.0),
    "#": (941.0, 1477.0),
}

CHAR_TO_KEYPAD: dict[str, KeypadEntry] = {
    "0": KeypadEntry.ZERO,
    "1": KeypadEntry.ONE,
    "2": KeypadEntry.TWO,
    "3": KeypadEntry.THREE,
    "4": KeypadEntry.FOUR,
    "5": KeypadEntry.FIVE,
    "6": KeypadEntry.SIX,
    "7": KeypadEntry.SEVEN,
    "8": KeypadEntry.EIGHT,
    "9": KeypadEntry.NINE,
    "*": KeypadEntry.STAR,
    "#": KeypadEntry.POUND,
}

VALID_DTMF_PATTERN = re.compile(r"^[0-9*#wW\s-]+$")


def normalize_dtmf_digits(digits: str) -> str:
    """Validate and normalize a DTMF digit sequence (e.g. '1', '2#', '1w3').

    Strips whitespace and dashes; supports '0'-'9', '*', '#', and 'w' (0.5s pause).
    Raises ValueError if empty or contains invalid characters.
    """
    if not digits or not digits.strip():
        raise ValueError("DTMF digit sequence cannot be empty.")
    if not VALID_DTMF_PATTERN.match(digits):
        raise ValueError(
            f"Invalid DTMF sequence {digits!r}. Allowed characters: 0-9, *, #, w (pause)."
        )
    cleaned = re.sub(r"[\s-]+", "", digits).lower()
    if not any(ch in CHAR_TO_KEYPAD for ch in cleaned):
        raise ValueError(f"DTMF sequence {digits!r} contains no playable digits.")
    return cleaned


def parse_keypad_entries(digits: str) -> list[KeypadEntry]:
    """Parse playable KeypadEntry buttons from a DTMF sequence (ignoring 'w' pauses)."""
    normalized = normalize_dtmf_digits(digits)
    return [CHAR_TO_KEYPAD[ch] for ch in normalized if ch in CHAR_TO_KEYPAD]


def build_dtmf_frames(
    digits: str,
    *,
    urgent: bool = True,
) -> list[OutputDTMFFrame | OutputDTMFUrgentFrame]:
    """Build Pipecat DTMF output frames for a digit sequence."""
    entries = parse_keypad_entries(digits)
    frame_cls = OutputDTMFUrgentFrame if urgent else OutputDTMFFrame
    return [frame_cls(buttons=[entry]) for entry in entries]


def synthesize_dtmf_pcm16(
    digits: str,
    *,
    sample_rate: int = 8000,
    tone_ms: int = 160,
    gap_ms: int = 80,
    pause_ms: int = 500,
    amplitude: float = 0.35,
) -> bytes:
    """Synthesize ITU-T Q.23 compliant 16-bit mono PCM audio for a DTMF sequence.

    Useful both for local simulation playback and as a verified fallback when an
    output transport streams raw telephony PCM.
    """
    normalized = normalize_dtmf_digits(digits)
    tone_samples = max(1, int(sample_rate * tone_ms / 1000))
    gap_samples = max(0, int(sample_rate * gap_ms / 1000))
    pause_samples = max(1, int(sample_rate * pause_ms / 1000))

    # Gentle 5 ms fade-in / fade-out envelope to prevent clicks
    ramp = min(int(sample_rate * 0.005), tone_samples // 4)
    envelope = np.ones(tone_samples, dtype=np.float32)
    if ramp > 0:
        envelope[:ramp] = np.linspace(0.0, 1.0, ramp, dtype=np.float32)
        envelope[-ramp:] = np.linspace(1.0, 0.0, ramp, dtype=np.float32)

    chunks: list[np.ndarray] = []
    t = np.arange(tone_samples, dtype=np.float32) / float(sample_rate)

    for ch in normalized:
        if ch == "w":
            chunks.append(np.zeros(pause_samples, dtype=np.float32))
            continue
        f_low, f_high = DTMF_FREQUENCIES[ch]
        wave = (
            0.5
            * amplitude
            * (np.sin(2.0 * np.pi * f_low * t) + np.sin(2.0 * np.pi * f_high * t))
            * envelope
        )
        chunks.append(wave.astype(np.float32))
        if gap_samples > 0:
            chunks.append(np.zeros(gap_samples, dtype=np.float32))

    combined = np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)
    pcm16 = np.clip(combined * 32767.0, -32768.0, 32767.0).astype(np.int16)
    return pcm16.tobytes()


def format_dtmf_log(digits: str, reason: str = "") -> str:
    """Human-readable log entry for DTMF actions in transcripts."""
    suffix = f" ({reason})" if reason else ""
    return f"[DTMF enviado: {digits}]{suffix}"


def extract_digits_list(entries: Iterable[KeypadEntry]) -> str:
    """Convert an iterable of KeypadEntry items back into a string."""
    return "".join(e.value for e in entries)


_INLINE_PRESS_DTMF_RE = re.compile(
    r"""press_dtmf\s*\(\s*(?:digits\s*=\s*)?["']([0-9*#wW\s-]+)["'](?:\s*,\s*(?:reason\s*=\s*)?["']([^"']*)["'])?\s*\)""",
    flags=re.IGNORECASE,
)
_INLINE_END_CALL_RE = re.compile(
    r"""end_call\s*\(\s*(?:(?:reason\s*=\s*)?["']([^"']*)["'])?\s*\)""",
    flags=re.IGNORECASE,
)


def extract_inline_tool_calls(text: str) -> tuple[str, list[tuple[str, dict[str, str]]]]:
    """Defensively recover `press_dtmf(...)` / `end_call(...)` emitted as plain text by small LLMs.

    Returns `(cleaned_spoken_text, extracted_tool_calls)` so TTS never reads tool
    syntax aloud and IVR digits are still pressed reliably.
    """
    extracted: list[tuple[str, dict[str, str]]] = []
    cleaned = text

    for match in _INLINE_PRESS_DTMF_RE.finditer(text):
        digits = match.group(1)
        reason = (match.group(2) or "").strip()
        args = {"digits": digits}
        if reason:
            args["reason"] = reason
        extracted.append(("press_dtmf", args))

    cleaned = _INLINE_PRESS_DTMF_RE.sub("", cleaned)

    for match in _INLINE_END_CALL_RE.finditer(text):
        reason = (match.group(1) or "Ligação concluída").strip()
        extracted.append(("end_call", {"reason": reason}))

    cleaned = _INLINE_END_CALL_RE.sub("", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" \t\n\r`")
    return cleaned, extracted
