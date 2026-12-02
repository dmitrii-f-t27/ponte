"""Cartesia Sonic 3.6 Ultra-Low-Latency (~40-80 ms TTFB) WebSocket Streaming TTS Client.

Implements the official Cartesia `2026-03-01` WebSocket protocol:
- Persistent `wss://api.cartesia.ai/tts/websocket` connection
- Chunk-by-chunk immediate push into `BlackHoleStreamer` as base64 `pcm_s16le` packets arrive
  (first audio plays in ~50-90 ms, BEFORE the rest of the sentence finishes synthesizing!)
- Full PCM synthesis helper for personal headphone playback & fallback
"""

from __future__ import annotations

import asyncio
import base64
import json
import time
from typing import Any
import uuid

import httpx
from loguru import logger
import numpy as np

from br_caller.languages import get_language_profile

CARTESIA_API_VERSION = "2026-03-01"
CARTESIA_WS_URL = "wss://api.cartesia.ai/tts/websocket"
CARTESIA_VOICES_URL = "https://api.cartesia.ai/voices"
# Skylar — official stock multilingual Cartesia Sonic voice supporting EN, RU, PT, ES
DEFAULT_CARTESIA_VOICE_ID = "db6b0ed5-d5d3-463d-ae85-518a07d3c2b4"

_CARTESIA_LANG_MAP: dict[str, str] = {
    "EN": "en",
    "RU": "ru",
    "PT-BR": "pt",
    "ES": "es",
}


async def probe_cartesia_api_key(api_key: str, timeout_s: float = 5.5) -> tuple[str, str]:
    """Verify a Cartesia API key via `/voices` and return `(resolved_voice_id, model_id)`."""
    headers = {
        "X-API-Key": api_key,
        "Cartesia-Version": CARTESIA_API_VERSION,
    }
    async with httpx.AsyncClient(timeout=timeout_s) as client:
        resp = await client.get(CARTESIA_VOICES_URL, headers=headers)
        if resp.status_code in (401, 403):
            raise ValueError(f"Cartesia API: неверный ключ ({resp.status_code})")
        if resp.status_code != 200:
            raise ValueError(f"Cartesia API: ошибка проверки ({resp.status_code}: {resp.text[:160]})")

        payload = resp.json()
        voices = payload.get("data") if isinstance(payload, dict) else payload
        chosen_voice = DEFAULT_CARTESIA_VOICE_ID
        if isinstance(voices, list) and voices:
            ids = {str(v.get("id", "")) for v in voices if isinstance(v, dict) and v.get("id")}
            if DEFAULT_CARTESIA_VOICE_ID not in ids:
                first_id = next(iter(ids), "")
                if first_id:
                    chosen_voice = first_id
        return chosen_voice, "sonic-3.6"


class CartesiaRealtimeStreamer:
    """Persistent multiplexed Cartesia Sonic 3.6 WebSocket TTS client (~40-80 ms TTFB)."""

    def __init__(
        self,
        api_key: str,
        *,
        voice_id: str = DEFAULT_CARTESIA_VOICE_ID,
        model_id: str = "sonic-3.6",
    ) -> None:
        self.api_key = api_key.strip()
        self.voice_id = voice_id.strip() or DEFAULT_CARTESIA_VOICE_ID
        self.model_id = model_id.strip() or "sonic-3.6"
        self._ws: Any = None
        self._lock = asyncio.Lock()

    async def _ensure_ws(self):
        import websockets

        if self._ws is not None:
            try:
                state_name = getattr(getattr(self._ws, "state", None), "name", "OPEN")
                if state_name == "OPEN":
                    return self._ws
            except Exception:
                pass
            self._ws = None

        self._ws = await websockets.connect(
            CARTESIA_WS_URL,
            additional_headers={
                "X-API-Key": self.api_key,
                "Cartesia-Version": CARTESIA_API_VERSION,
            },
            max_size=16 * 1024 * 1024,
        )
        return self._ws

    async def synthesize_stream(
        self,
        text: str,
        *,
        lang_code: str,
        on_pcm_chunk: Any | None = None,
    ) -> tuple[np.ndarray, int, int | None]:
        """Stream `text` via Cartesia Sonic and invoke `on_pcm_chunk(arr_f32, 24000)` on every sub-100ms frame!

        Returns `(full_audio_f32, 24000, ttfb_ms)`.
        """
        clean = text.strip()
        if not clean:
            return np.zeros(0, dtype=np.float32), 24000, None

        prof = get_language_profile(lang_code)
        c_lang = _CARTESIA_LANG_MAP.get(prof.code, prof.code.split("-")[0].lower())

        async with self._lock:
            for model_cand in (self.model_id, "sonic-2"):
                ctx_id = f"ponte-{uuid.uuid4().hex[:12]}"
                req = {
                    "context_id": ctx_id,
                    "model_id": model_cand,
                    "transcript": clean,
                    "continue": False,
                    "voice": {"mode": "id", "id": self.voice_id},
                    "language": c_lang,
                    "output_format": {
                        "container": "raw",
                        "encoding": "pcm_s16le",
                        "sample_rate": 24000,
                    },
                    "max_buffer_delay_ms": 0,
                    "add_timestamps": False,
                }
                chunks: list[np.ndarray] = []
                t_send = time.monotonic()
                ttfb_ms: int | None = None
                try:
                    ws = await self._ensure_ws()
                    await ws.send(json.dumps(req))
                    while True:
                        raw = await asyncio.wait_for(ws.recv(), timeout=8.0)
                        msg = json.loads(raw)
                        if msg.get("context_id") and msg["context_id"] != ctx_id:
                            continue
                        mtype = msg.get("type")
                        if mtype == "chunk" and msg.get("data"):
                            pcm_b = base64.b64decode(msg["data"])
                            if pcm_b:
                                arr = np.frombuffer(pcm_b, dtype="<i2").astype(np.float32) / 32768.0
                                if ttfb_ms is None:
                                    ttfb_ms = int((time.monotonic() - t_send) * 1000)
                                chunks.append(arr)
                                if on_pcm_chunk is not None:
                                    res = on_pcm_chunk(arr, 24000)
                                    if asyncio.iscoroutine(res):
                                        await res
                        elif mtype == "done":
                            self.model_id = model_cand
                            full = np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)
                            return full, 24000, ttfb_ms
                        elif mtype == "error":
                            err_txt = str(msg.get("error") or msg.get("message") or msg)
                            if model_cand != "sonic-2" and "model" in err_txt.lower():
                                break
                            raise RuntimeError(f"Cartesia TTS error: {err_txt}")
                except Exception as exc:
                    try:
                        if self._ws is not None:
                            await self._ws.close()
                    except Exception:
                        pass
                    self._ws = None
                    if model_cand == "sonic-2":
                        raise RuntimeError(f"Cartesia Sonic сбой потока: {exc}") from exc
                    logger.debug(f"Cartesia retrying with sonic-2 after: {exc}")

        return np.zeros(0, dtype=np.float32), 24000, None

    async def close(self) -> None:
        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception:
                pass
            self._ws = None


_SHARED_CARTESIA_STREAMERS: dict[tuple[str, str], CartesiaRealtimeStreamer] = {}


def get_shared_cartesia_streamer(api_key: str, voice_id: str = "") -> CartesiaRealtimeStreamer:
    vid = voice_id.strip() or DEFAULT_CARTESIA_VOICE_ID
    key = (api_key.strip(), vid)
    st = _SHARED_CARTESIA_STREAMERS.get(key)
    if st is None:
        st = CartesiaRealtimeStreamer(api_key=api_key, voice_id=vid)
        _SHARED_CARTESIA_STREAMERS[key] = st
    return st
