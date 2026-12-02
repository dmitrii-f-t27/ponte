"""Soniox Real-Time Simultaneous Speech-to-Translation (`stt-rt-v6`) + Streaming Voice Session.

Single-pass simultaneous STT + translation in ~260 ms without any separate LLM hop:
- Connects to `wss://stt-rt.soniox.com/transcribe-websocket` (`Authorization: Bearer <key>`)
- Enables `translation: {"type": "one_way", "target_language": ...}` directly inside the ASR graph
- Emits translated tokens (`translation_status == "translation"`) mid-sentence while user is speaking
- Speaks each stabilized 2-3 word clause immediately via:
  1) Cartesia Sonic 3.6 WebSocket (~40-80 ms TTFB) if `cartesia_api_key` is configured, OR
  2) Soniox's own `tts-rt-v2` WebSocket (`wss://tts-rt.soniox.com/tts-websocket`), OR
  3) Local warm `Kokoro int8` (~180 ms, zero network hops) -> `BlackHoleStreamer`!
"""

from __future__ import annotations

import asyncio
import base64
from collections.abc import Awaitable, Callable
import json
import time
from typing import Any
import uuid

from loguru import logger
import numpy as np

from br_caller.config import Settings
from br_caller.languages import get_language_profile
from br_caller.ponte_hub import (
    PonteCopilotSession,
    PonteLiveCallMonitor,
    is_text_echo_match,
)

SONIOX_STT_WS_URL = "wss://stt-rt.soniox.com/transcribe-websocket"
SONIOX_TTS_WS_URL = "wss://tts-rt.soniox.com/tts-websocket"
END_TOKENS = {"<end>", "<fin>"}

_SONIOX_LANG_MAP: dict[str, str] = {
    "RU": "ru",
    "EN": "en",
    "PT-BR": "pt",
    "ES": "es",
}


async def probe_soniox_api_key(api_key: str, timeout_s: float = 5.5) -> str:
    """Verify a Soniox API key via live WebSocket handshake on `stt-rt.soniox.com`."""
    import websockets

    key = api_key.strip()
    ws = await asyncio.wait_for(
        websockets.connect(
            SONIOX_STT_WS_URL,
            additional_headers={"Authorization": f"Bearer {key}"},
            max_size=8 * 1024 * 1024,
        ),
        timeout=timeout_s,
    )
    try:
        cfg_msg = {
            "model": "stt-rt-v6",
            "audio_format": "pcm_s16le",
            "sample_rate": 16000,
            "num_channels": 1,
            "enable_endpoint_detection": True,
            "language_hints": ["ru", "en"],
            "translation": {
                "type": "one_way",
                "target_language": "en",
            },
        }
        await ws.send(json.dumps(cfg_msg))
        # Send silent 40ms PCM packet + empty end-of-audio string so server validates key & replies cleanly
        await ws.send(b"\x00" * 1280)
        await ws.send("")
        raw = await asyncio.wait_for(ws.recv(), timeout=timeout_s)
        msg = json.loads(raw)
        if msg.get("error_code") or msg.get("error_message"):
            raise ValueError(
                f"Soniox API ({msg.get('error_code')}): {msg.get('error_message')}"
            )
        return "stt-rt-v6"
    finally:
        try:
            await ws.close()
        except Exception:
            pass


async def synthesize_soniox_tts_stream(
    api_key: str,
    text: str,
    *,
    lang_code: str,
    on_pcm_chunk: Callable[[np.ndarray, int], Any] | None = None,
) -> tuple[np.ndarray, int]:
    """Synthesize streaming audio via Soniox `tts-rt-v2` WebSocket (`24000 Hz` `pcm_s16le`)."""
    import websockets

    clean = text.strip()
    if not clean:
        return np.zeros(0, dtype=np.float32), 24000

    prof = get_language_profile(lang_code)
    s_lang = _SONIOX_LANG_MAP.get(prof.code, prof.code.split("-")[0].lower())
    stream_id = f"sxt-{uuid.uuid4().hex[:10]}"

    ws = await asyncio.wait_for(
        websockets.connect(
            SONIOX_TTS_WS_URL,
            additional_headers={"Authorization": f"Bearer {api_key.strip()}"},
            max_size=16 * 1024 * 1024,
        ),
        timeout=5.0,
    )
    chunks: list[np.ndarray] = []
    try:
        await ws.send(
            json.dumps(
                {
                    "stream_id": stream_id,
                    "model": "tts-rt-v2",
                    "voice": "Bryce",
                    "language": s_lang,
                    "audio_format": "pcm_s16le",
                    "sample_rate": 24000,
                    "reduce_silence": True,
                }
            )
        )
        await ws.send(json.dumps({"stream_id": stream_id, "text": clean, "text_end": True}))
        while True:
            raw = await asyncio.wait_for(ws.recv(), timeout=7.5)
            msg = json.loads(raw)
            if msg.get("error_code") is not None:
                raise RuntimeError(f"Soniox TTS {msg.get('error_code')}: {msg.get('error_message')}")
            audio_b64 = msg.get("audio")
            if audio_b64:
                pcm_b = base64.b64decode(audio_b64)
                if pcm_b:
                    arr = np.frombuffer(pcm_b, dtype="<i2").astype(np.float32) / 32768.0
                    chunks.append(arr)
                    if on_pcm_chunk is not None:
                        res = on_pcm_chunk(arr, 24000)
                        if asyncio.iscoroutine(res):
                            await res
            if msg.get("terminated"):
                break
    finally:
        try:
            await ws.close()
        except Exception:
            pass
    return (np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)), 24000


class SonioxRealtimeSession:
    """True mid-sentence simultaneous interpreter powered by Soniox `stt-rt-v6` + Cartesia/Kokoro TTS."""

    def __init__(
        self,
        *,
        api_key: str,
        settings: Settings,
        ponte_session: PonteCopilotSession,
        live_monitor: PonteLiveCallMonitor,
        synthesize_fn: Callable[[str, str, str], Awaitable[Any]],
        send_to_blackhole: bool,
        on_event: Callable[[dict[str, Any]], Awaitable[None]],
    ) -> None:
        self.api_key = api_key.strip()
        self.settings = settings
        self.sess = ponte_session
        self.live_monitor = live_monitor
        self.synthesize_fn = synthesize_fn
        self.send_to_blackhole = send_to_blackhole
        self.on_event = on_event

        self._ws: Any = None
        self._recv_task: asyncio.Task[None] | None = None
        self._keepalive_task: asyncio.Task[None] | None = None
        self._tts_queue: asyncio.Queue[tuple[str, str, bool, float]] = asyncio.Queue()
        self._tts_worker_task: asyncio.Task[None] | None = None
        self._closed = False

        self._final_orig_tokens: list[str] = []
        self._final_trans_tokens: list[str] = []
        self._spoken_trans_char_idx: int = 0
        self._utt_start_mono: float = 0.0
        self._first_audio_sent: bool = False

    def _on_loudspeaker(self) -> bool:
        listen_low = (self.live_monitor.listen_device or "").lower()
        return not listen_low or any(k in listen_low for k in ("speaker", "динамик", "macbook", "imac"))

    async def start(self) -> str:
        import websockets

        m_prof = get_language_profile(self.sess.my_lang)
        p_prof = get_language_profile(self.sess.partner_lang)
        src_lang = _SONIOX_LANG_MAP.get(m_prof.code, m_prof.code.split("-")[0].lower())
        tgt_lang = _SONIOX_LANG_MAP.get(p_prof.code, p_prof.code.split("-")[0].lower())

        last_err = ""
        for model_cand in ("stt-rt-v6", "stt-rt-preview"):
            try:
                ws = await websockets.connect(
                    SONIOX_STT_WS_URL,
                    additional_headers={"Authorization": f"Bearer {self.api_key}"},
                    max_size=16 * 1024 * 1024,
                )
                cfg = {
                    "model": model_cand,
                    "audio_format": "pcm_s16le",
                    "sample_rate": 16000,
                    "num_channels": 1,
                    "enable_endpoint_detection": True,
                    "max_endpoint_delay_ms": 650,
                    "language_hints": [src_lang],
                    "language_hints_strict": True,
                    "translation": {
                        "type": "one_way",
                        "target_language": tgt_lang,
                    },
                }
                await ws.send(json.dumps(cfg))
                self._ws = ws
                break
            except Exception as exc:
                last_err = str(exc)
                continue

        if self._ws is None:
            raise RuntimeError(f"Не удалось подключиться к Soniox RT: {last_err}")

        self._recv_task = asyncio.create_task(self._recv_loop())
        self._keepalive_task = asyncio.create_task(self._keepalive_loop())
        self._tts_worker_task = asyncio.create_task(self._tts_worker())
        has_cartesia = bool(self.settings.cartesia_api_key.strip())
        return (
            "Soniox RT + Cartesia Sonic (~0.25 с)"
            if has_cartesia
            else "Soniox Real-Time (~0.30 с)"
        )

    async def feed_pcm16_16k(self, pcm_bytes: bytes) -> None:
        if self._closed or self._ws is None or not pcm_bytes:
            return
        if self._on_loudspeaker() and self.live_monitor.is_speaker_busy():
            return

        arr = np.frombuffer(pcm_bytes, dtype="<i2").astype(np.float32) / 32768.0
        if arr.size > 0 and self._utt_start_mono == 0.0:
            rms = float(np.sqrt(np.mean(arr * arr)))
            if rms >= 0.011:
                self._utt_start_mono = time.monotonic()
                self._first_audio_sent = False

        try:
            await self._ws.send(pcm_bytes)
        except Exception as exc:
            logger.debug(f"Soniox audio send stopped: {exc}")

    async def _keepalive_loop(self) -> None:
        while not self._closed and self._ws is not None:
            await asyncio.sleep(7.5)
            if self._closed or self._ws is None:
                break
            try:
                await self._ws.send('{"type": "keepalive"}')
            except Exception:
                break

    def _flush_ready_clause(self, *, force_all: bool) -> None:
        full_orig = "".join(self._final_orig_tokens).strip()
        full_trans = "".join(self._final_trans_tokens)
        unspoken = full_trans[self._spoken_trans_char_idx :].strip()
        if not unspoken:
            return

        # Anti-echo check against recent incoming translation on loudspeakers
        recent_in = [txt for ts, txt in self.sess.recent_incoming_native if (time.monotonic() - ts) < 16.0]
        if full_orig and is_text_echo_match(full_orig, recent_in, threshold=0.44):
            self._spoken_trans_char_idx = len(full_trans)
            return

        words = unspoken.split()
        has_punct = any(w.endswith((",", ".", "?", "!", ";", ":")) for w in words)
        if force_all or len(words) >= 3 or (has_punct and len(words) >= 2):
            self._spoken_trans_char_idx = len(full_trans)
            start_ts = self._utt_start_mono or time.monotonic()
            self._tts_queue.put_nowait((full_orig, unspoken, force_all, start_ts))

    async def _recv_loop(self) -> None:
        try:
            async for raw in self._ws:
                if self._closed:
                    break
                msg = json.loads(raw)
                if msg.get("error_code") or msg.get("error_message"):
                    err_txt = f"Soniox ({msg.get('error_code')}): {msg.get('error_message')}"
                    logger.warning(err_txt)
                    await self.on_event({"type": "error", "detail": err_txt})
                    break

                tokens = msg.get("tokens") or []
                prov_orig: list[str] = []
                prov_trans: list[str] = []
                saw_endpoint = False

                for tok in tokens:
                    txt = str(tok.get("text", ""))
                    if txt in END_TOKENS:
                        if tok.get("is_final"):
                            saw_endpoint = True
                        continue
                    is_trans = tok.get("translation_status") == "translation"
                    if tok.get("is_final"):
                        if is_trans:
                            self._final_trans_tokens.append(txt)
                        else:
                            self._final_orig_tokens.append(txt)
                    else:
                        if is_trans:
                            prov_trans.append(txt)
                        else:
                            prov_orig.append(txt)

                live_orig = ("".join(self._final_orig_tokens) + "".join(prov_orig)).strip()
                live_trans = ("".join(self._final_trans_tokens) + "".join(prov_trans)).strip()

                if live_orig or live_trans:
                    await self.on_event(
                        {
                            "type": "partial",
                            "source_text": live_orig,
                            "translated_so_far": live_trans,
                            "is_final": saw_endpoint,
                        }
                    )

                self._flush_ready_clause(force_all=saw_endpoint)

                if saw_endpoint:
                    final_orig = "".join(self._final_orig_tokens).strip()
                    final_trans = "".join(self._final_trans_tokens).strip()
                    self._final_orig_tokens = []
                    self._final_trans_tokens = []
                    self._spoken_trans_char_idx = 0
                    self._utt_start_mono = 0.0
                    self._first_audio_sent = False
                    if final_trans:
                        has_cart = bool(self.settings.cartesia_api_key.strip())
                        chan = (
                            "⚡ Soniox + Cartesia → Meet"
                            if has_cart
                            else "⚡ Soniox RT → Meet"
                        )
                        self.sess.turns.append(
                            {
                                "role": "me",
                                "original": final_orig or "🎙 Поток микрофона (Soniox)",
                                "text": final_trans,
                                "lang": self.sess.partner_lang,
                                "audio_url": None,
                                "channel": chan if self.send_to_blackhole else "⚡ Soniox RT",
                            }
                        )
                        await self.on_event(
                            {
                                "type": "utterance_done",
                                "original": final_orig,
                                "spoken_text": final_trans,
                                "turns": self.sess.turns,
                            }
                        )
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            if not self._closed:
                logger.warning(f"Soniox receive loop ended: {exc}")

    async def _tts_worker(self) -> None:
        from br_caller.ponte_stream import GLOBAL_BH_RING
        from br_caller.tts.cartesia_provider import get_shared_cartesia_streamer

        while not self._closed:
            try:
                orig_txt, delta_partner, is_final, utt_start = await self._tts_queue.get()
            except asyncio.CancelledError:
                break
            try:
                if not delta_partner.strip():
                    continue
                first_ms: int | None = None
                cartesia_key = self.settings.cartesia_api_key.strip()
                voiced_via_stream = False

                if cartesia_key:
                    try:
                        c_stream = get_shared_cartesia_streamer(
                            cartesia_key,
                            self.settings.cartesia_voice_id,
                        )

                        async def _push_c_chunk(chunk_f32: np.ndarray, sr: int) -> None:
                            nonlocal first_ms
                            if self.send_to_blackhole:
                                ok_bh, dur_s = await asyncio.to_thread(GLOBAL_BH_RING.push_pcm, chunk_f32, sr)
                                if ok_bh:
                                    self.live_monitor.mark_outgoing_speech(dur_s)
                            if not self._first_audio_sent and first_ms is None:
                                m = int((time.monotonic() - utt_start) * 1000)
                                first_ms = m if 80 <= m <= 9500 else None
                                self._first_audio_sent = True

                        await c_stream.synthesize_stream(
                            delta_partner,
                            lang_code=self.sess.partner_lang,
                            on_pcm_chunk=_push_c_chunk,
                        )
                        voiced_via_stream = True
                    except Exception as exc:
                        logger.warning(f"Cartesia TTS fallback to Kokoro ({exc})")

                if not voiced_via_stream:
                    synth = await self.synthesize_fn("kokoro", self.sess.partner_lang, delta_partner)
                    if self.send_to_blackhole:
                        ok_bh, dur_s = await asyncio.to_thread(
                            GLOBAL_BH_RING.push_pcm,
                            synth.audio,
                            synth.sample_rate,
                        )
                        if ok_bh:
                            self.live_monitor.mark_outgoing_speech(dur_s)
                    if not self._first_audio_sent:
                        m = int((time.monotonic() - utt_start) * 1000)
                        first_ms = m if 80 <= m <= 9500 else None
                        self._first_audio_sent = True

                self.sess.recent_outgoing_partner.append((time.monotonic(), delta_partner))
                await self.on_event(
                    {
                        "type": "chunk_spoken",
                        "source_text": orig_txt,
                        "delta_partner": delta_partner,
                        "translated_so_far": delta_partner,
                        "first_audio_ms": first_ms,
                        "is_final": is_final,
                    }
                )
            except Exception as exc:
                logger.warning(f"Soniox TTS worker error: {exc}")
            finally:
                self._tts_queue.task_done()

    async def close(self) -> None:
        self._closed = True
        for t in (self._keepalive_task, self._recv_task, self._tts_worker_task):
            if t is not None and not t.done():
                t.cancel()
        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception:
                pass
            self._ws = None
