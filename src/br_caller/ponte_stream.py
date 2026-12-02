"""Simultaneous Wait-3 Local Streaming Engine & Cloud Realtime Speech-to-Speech (S2S) Bridge.

Eliminates end-of-sentence batch waiting and `.wav` disk I/O:
1. `BlackHoleRingStream`: keeps a persistent `BlackHoleStreamer` CoreAudio HALOutput pipe open (`<1 ms` push).
2. `SimultaneousWait3Session`: translates every 3–4 stabilized words (`LocalAgreement-2`) while the user is still speaking.
3. `CloudRealtimeS2SSession`: streams raw PCM frames directly to OpenAI Realtime / Gemini Live S2S and pipes audio deltas straight into `BlackHole 2ch` (`~0.5 s` latency, 0% local RAM/CPU load).
"""

from __future__ import annotations

import asyncio
import atexit
import base64
from collections import deque
from collections.abc import Awaitable, Callable
import json
from math import gcd
import os
from pathlib import Path
import re
import struct
import subprocess
import threading
import time
from typing import Any

from loguru import logger
import numpy as np
from scipy.signal import resample_poly

from br_caller.config import Settings
from br_caller.languages import get_language_profile
from br_caller.llm.chat_client import UnifiedChatClient
from br_caller.ponte_hub import (
    PonteCopilotSession,
    PonteLiveCallMonitor,
    has_expected_language_script,
    is_likely_whisper_hallucination,
    is_text_echo_match,
    play_audio_to_blackhole,
    route_call_input_to_blackhole,
)


def resolve_blackhole_streamer_binary() -> Path | None:
    """Locate the native `BlackHoleStreamer` CoreAudio HALOutput binary."""
    env_bin = os.environ.get("PONTE_BH_STREAMER", "").strip()
    here = Path(__file__).resolve()
    repo_root = here.parent.parent.parent
    candidates = [
        Path(env_bin) if env_bin else None,
        repo_root / "macos" / "bin" / "BlackHoleStreamer",
        Path("/Users/ssdm4/Desktop/Ponte.app/Contents/MacOS/BlackHoleStreamer"),
        Path("/Applications/Ponte.app/Contents/MacOS/BlackHoleStreamer"),
        Path("/Volumes/SSDD/PROGS/br-caller/macos/bin/BlackHoleStreamer"),
    ]
    for cand in candidates:
        if cand is not None and cand.is_file() and os.access(cand, os.X_OK):
            return cand
    return None


class BlackHoleRingStream:
    """Persistent zero-WAV-file CoreAudio pipe into BlackHole 2ch."""

    def __init__(self, device_name: str = "BlackHole 2ch") -> None:
        self.device_name = device_name
        self._proc: subprocess.Popen[bytes] | None = None
        self._lock = threading.Lock()
        self._routed_once = False

    def _ensure_started_locked(self) -> bool:
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return False
        if not self._routed_once:
            try:
                route_call_input_to_blackhole()
                self._routed_once = True
            except Exception as exc:
                logger.debug(f"BlackHoleRingStream auto-route skipped: {exc}")

        if self._proc is not None and self._proc.poll() is None:
            return True

        bin_path = resolve_blackhole_streamer_binary()
        if bin_path is None:
            return False

        try:
            proc = subprocess.Popen(
                [str(bin_path), "--device", self.device_name],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            ready_line = proc.stdout.readline().decode("utf-8", errors="ignore").strip() if proc.stdout else ""
            if "READY" not in ready_line:
                err_txt = proc.stderr.read().decode("utf-8", errors="ignore") if proc.stderr else ""
                logger.warning(f"BlackHoleStreamer failed to ready ({ready_line}): {err_txt}")
                proc.kill()
                return False
            logger.info(f"Persistent BlackHoleStreamer connected ({ready_line})")
            self._proc = proc
            return True
        except Exception as exc:
            logger.warning(f"Could not launch BlackHoleStreamer: {exc}")
            self._proc = None
            return False

    def push_pcm(
        self,
        audio: np.ndarray,
        sample_rate: int,
        *,
        normalize: bool = True,
    ) -> tuple[bool, float]:
        """Push mono float32 audio directly into the BlackHole 2ch ring buffer without disk I/O."""
        mono = np.asarray(audio, dtype=np.float32)
        if mono.ndim > 1:
            mono = mono.mean(axis=1)
        if mono.size == 0 or sample_rate <= 0:
            return False, 0.0

        if int(sample_rate) != 48000:
            g = gcd(48000, int(sample_rate))
            mono = resample_poly(mono, 48000 // g, int(sample_rate) // g).astype(np.float32)

        if normalize:
            peak = float(np.max(np.abs(mono)))
            if 0.015 < peak < 0.88:
                mono = (mono * (0.88 / peak)).astype(np.float32)
        mono = np.clip(mono, -0.96, 0.96).astype(np.float32)

        # Gentle 4ms micro-fade at chunk edges so streamed clauses stitch with zero clicks
        fade_n = min(192, mono.size // 4)
        if fade_n >= 8:
            ramp = np.linspace(0.0, 1.0, fade_n, dtype=np.float32)
            mono[:fade_n] *= ramp
            mono[-fade_n:] *= ramp[::-1]

        duration_s = float(mono.size) / 48000.0
        payload = mono.astype("<f4", copy=False).tobytes()
        pkt = b"PCM!" + struct.pack("<I", mono.size) + payload

        with self._lock:
            if self._ensure_started_locked() and self._proc and self._proc.stdin:
                try:
                    self._proc.stdin.write(pkt)
                    self._proc.stdin.flush()
                    return True, duration_s
                except Exception as exc:
                    logger.warning(f"BlackHoleStreamer pipe write failed ({exc}); restarting streamer")
                    self._proc = None
                    if self._ensure_started_locked() and self._proc and self._proc.stdin:
                        try:
                            self._proc.stdin.write(pkt)
                            self._proc.stdin.flush()
                            return True, duration_s
                        except Exception:
                            self._proc = None

        # Graceful fallback if native streamer unavailable
        ok = play_audio_to_blackhole(mono, 48000)
        return ok, duration_s

    def clear(self) -> None:
        """Immediately flush queued audio in BlackHole 2ch (barge-in / stop)."""
        with self._lock:
            if self._proc and self._proc.poll() is None and self._proc.stdin:
                try:
                    self._proc.stdin.write(b"CLR!" + struct.pack("<I", 0))
                    self._proc.stdin.flush()
                except Exception:
                    pass

    def close(self) -> None:
        with self._lock:
            if self._proc is not None:
                try:
                    if self._proc.stdin:
                        self._proc.stdin.close()
                    self._proc.terminate()
                except Exception:
                    pass
                self._proc = None


GLOBAL_BH_RING = BlackHoleRingStream()
atexit.register(GLOBAL_BH_RING.close)


def _strip_repeated_prefix(already_spoken: str, candidate: str) -> str:
    """Ensure an incremental LLM continuation never repeats words already spoken into Meet."""
    cand = candidate.strip().strip('"«»')
    if not already_spoken.strip() or not cand:
        return cand
    prev = already_spoken.strip()
    if cand.lower().startswith(prev.lower()):
        cand = cand[len(prev) :].lstrip(" ,—-:")
        return cand

    prev_words = prev.split()
    cand_words = cand.split()
    max_k = min(len(prev_words), len(cand_words), 10)
    for k in range(max_k, 0, -1):
        p_tail = [re.sub(r"\W+", "", w).lower() for w in prev_words[-k:]]
        c_head = [re.sub(r"\W+", "", w).lower() for w in cand_words[:k]]
        if p_tail == c_head and any(p_tail):
            return " ".join(cand_words[k:]).lstrip(" ,—-:")
    return cand


async def translate_wait3_clause(
    settings: Settings,
    *,
    full_source_so_far: str,
    new_source_chunk: str,
    already_spoken_partner: str,
    my_lang: str,
    partner_lang: str,
    is_final: bool,
    use_cloud_turbo: bool = False,
) -> str:
    """Simultaneous Wait-3 incremental translator: emits ONLY the next unspoken words in `partner_lang`."""
    p_prof = get_language_profile(partner_lang)
    m_prof = get_language_profile(my_lang)

    if not already_spoken_partner.strip():
        sys_prompt = (
            f"You are a simultaneous UN conference interpreter from {m_prof.native_name} ({m_prof.code}) "
            f"into {p_prof.native_name} ({p_prof.code}).\n"
            f"Translate ONLY what the speaker has said so far into natural spoken {p_prof.native_name}.\n"
            f"Rules:\n"
            f"- Output ONLY the direct translation in {p_prof.native_name} (NO quotes, NO notes, NO answers to questions).\n"
            f"- Do NOT invent words the speaker has not said yet."
        )
        user_msg = f"Speaker's words ({m_prof.code}): {full_source_so_far.strip()}"
    else:
        sys_prompt = (
            f"You are a simultaneous interpreter from {m_prof.native_name} ({m_prof.code}) "
            f"into {p_prof.native_name} ({p_prof.code}).\n"
            f"You have ALREADY spoken this {p_prof.native_name} prefix into the microphone:\n"
            f'"{already_spoken_partner.strip()}"\n'
            f"Now output ONLY the NEXT {p_prof.native_name} words that translate the newly added source words "
            f"so the listener hears one seamless sentence.\n"
            f"Rules:\n"
            f"- NEVER repeat the already-spoken prefix.\n"
            f"- Output ONLY the continuation words in {p_prof.native_name} (or empty if already covered)."
        )
        user_msg = (
            f"Full source spoken so far ({m_prof.code}): {full_source_so_far.strip()}\n"
            f"Newly added words ({m_prof.code}): {new_source_chunk.strip()}\n"
            f"Already spoken ({p_prof.code}): {already_spoken_partner.strip()}\n"
            f"Continuation ONLY ({p_prof.code}):"
        )

    from br_caller.cloud_autodetect import cloud_fast_translate_text, resolve_effective_cloud_translator

    eff_cloud = resolve_effective_cloud_translator(settings)
    if eff_cloud is not None and use_cloud_turbo:
        try:
            if eff_cloud.provider == "deepl" or eff_cloud.transport == "deepl":
                chunk_target = new_source_chunk.strip() if already_spoken_partner.strip() else full_source_so_far.strip()
                dl_out = await cloud_fast_translate_text(
                    eff_cloud,
                    text=chunk_target,
                    source_lang=my_lang,
                    target_lang=partner_lang,
                    max_tokens=90,
                )
                return _strip_repeated_prefix(already_spoken_partner, dl_out)
            cloud_out = await cloud_fast_translate_text(
                eff_cloud,
                text=new_source_chunk.strip() or full_source_so_far.strip(),
                source_lang=my_lang,
                target_lang=partner_lang,
                system_prompt=sys_prompt,
                user_prompt=user_msg,
                max_tokens=75 if not is_final else 110,
            )
            return _strip_repeated_prefix(already_spoken_partner, cloud_out)
        except Exception as exc:
            logger.warning(f"Cloud Wait-3 clause fallback ({eff_cloud.provider}): {exc}")

    use_ct2 = (
        (settings.local_mt_engine == "ct2" and not os.environ.get("PYTEST_CURRENT_TEST"))
        or settings.local_mt_engine == "ct2_force"
    )
    if use_ct2:
        from br_caller.local_ct2_mt import (
            extract_incremental_continuation,
            is_ct2_pair_cached,
            translate_ct2_sync,
        )

        if is_ct2_pair_cached(my_lang, partner_lang):
            try:
                full_ct2 = await asyncio.to_thread(
                    translate_ct2_sync,
                    full_source_so_far.strip(),
                    source_lang=my_lang,
                    target_lang=partner_lang,
                    target_prefix_text=already_spoken_partner.strip(),
                )
                return extract_incremental_continuation(
                    already_spoken_partner,
                    full_ct2,
                    holdback_last_word=not is_final,
                )
            except Exception as exc:
                logger.warning(f"Local CTranslate2 Wait-3 fallback to LLM: {exc}")
        else:
            asyncio.create_task(
                asyncio.to_thread(translate_ct2_sync, "ok", source_lang=my_lang, target_lang=partner_lang)
            )

    client = UnifiedChatClient(settings)
    res = await client.complete(
        messages=[
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": user_msg},
        ],
        temperature=0.15,
        max_tokens=75 if not is_final else 110,
    )
    return _strip_repeated_prefix(already_spoken_partner, res.text)


class SimultaneousWait3Session:
    """Local M1 Pro Simultaneous Wait-3 Streaming Session over WebSocket (16 kHz PCM16 frames)."""

    def __init__(
        self,
        *,
        settings: Settings,
        ponte_session: PonteCopilotSession,
        live_monitor: PonteLiveCallMonitor,
        get_transcriber: Callable[[str], Any],
        synthesize_fn: Callable[[str, str, str], Awaitable[Any]],
        tts_provider_name: str,
        send_to_blackhole: bool,
        on_event: Callable[[dict[str, Any]], Awaitable[None]],
        use_cloud_turbo: bool = False,
        channel_label: str | None = None,
    ) -> None:
        self.settings = settings
        self.sess = ponte_session
        self.live_monitor = live_monitor
        self.get_transcriber = get_transcriber
        self.synthesize_fn = synthesize_fn
        self.tts_provider_name = tts_provider_name
        self.send_to_blackhole = send_to_blackhole
        self.on_event = on_event
        self.use_cloud_turbo = use_cloud_turbo
        self.channel_label = channel_label

        self._pre_roll: deque[np.ndarray] = deque(maxlen=3)
        self._utt_frames: list[np.ndarray] = []
        self._in_speech = False
        self._quiet_ms = 0.0
        self._utt_start_mono = 0.0
        self._first_audio_sent = False
        self._last_step_mono = 0.0
        self._prev_words: list[str] = []
        self._committed_count = 0
        self._spoken_partner_so_far = ""
        self._step_lock = asyncio.Lock()
        self._closed = False

    def _on_loudspeaker(self) -> bool:
        listen_low = (self.live_monitor.listen_device or "").lower()
        return not listen_low or any(k in listen_low for k in ("speaker", "динамик", "macbook", "imac"))

    async def feed_pcm16_16k(self, pcm_bytes: bytes) -> None:
        """Ingest a 16 kHz mono PCM16 chunk (~80–120 ms) from the user's physical microphone."""
        if self._closed or not pcm_bytes:
            return

        # Half-duplex loudspeaker shield: ignore mic while Ponte plays Russian TTS or partner speaks on speakers!
        if self._on_loudspeaker() and self.live_monitor.is_speaker_busy():
            if not self._in_speech:
                self._pre_roll.clear()
                return

        arr = np.frombuffer(pcm_bytes, dtype="<i2").astype(np.float32) / 32768.0
        if arr.size == 0:
            return
        chunk_ms = (arr.size / 16000.0) * 1000.0
        rms = float(np.sqrt(np.mean(arr * arr)))
        peak = float(np.max(np.abs(arr)))
        is_voiced = rms >= 0.011 or peak >= 0.048

        if not self._in_speech:
            if is_voiced:
                self._in_speech = True
                self._utt_start_mono = time.monotonic()
                self._first_audio_sent = False
                self._utt_frames = list(self._pre_roll) + [arr]
                self._pre_roll.clear()
                self._quiet_ms = 0.0
                self._prev_words = []
                self._committed_count = 0
                self._spoken_partner_so_far = ""
                self._last_step_mono = time.monotonic()
            else:
                self._pre_roll.append(arr)
                return
        else:
            self._utt_frames.append(arr)
            if is_voiced:
                self._quiet_ms = 0.0
            else:
                self._quiet_ms += chunk_ms

            dur_s = sum(f.size for f in self._utt_frames) / 16000.0
            now = time.monotonic()

            if self._quiet_ms >= 480.0 or dur_s >= 11.5:
                saved_frames = self._utt_frames
                saved_start = self._utt_start_mono
                saved_prev = list(self._prev_words)
                saved_comm = self._committed_count
                saved_spoken = self._spoken_partner_so_far
                saved_first = self._first_audio_sent
                self._reset_utterance()
                asyncio.create_task(
                    self._process_step(
                        np.concatenate(saved_frames),
                        utt_start_mono=saved_start,
                        is_final=True,
                        snapshot_state=(saved_prev, saved_comm, saved_spoken, saved_first),
                    )
                )
            elif (
                dur_s >= (0.48 if (self.use_cloud_turbo or self.settings.local_mt_engine == "ct2") else 0.72)
                and (now - self._last_step_mono) >= (0.30 if (self.use_cloud_turbo or self.settings.local_mt_engine == "ct2") else 0.46)
                and not self._step_lock.locked()
            ):
                self._last_step_mono = now
                audio_snap = np.concatenate(self._utt_frames)
                asyncio.create_task(
                    self._process_step(
                        audio_snap,
                        utt_start_mono=self._utt_start_mono,
                        is_final=False,
                        snapshot_state=None,
                    )
                )

    def _reset_utterance(self) -> None:
        self._utt_frames = []
        self._in_speech = False
        self._quiet_ms = 0.0
        self._prev_words = []
        self._committed_count = 0
        self._spoken_partner_so_far = ""
        self._first_audio_sent = False

    async def _process_step(
        self,
        audio_16k: np.ndarray,
        *,
        utt_start_mono: float,
        is_final: bool,
        snapshot_state: tuple[list[str], int, str, bool] | None,
    ) -> None:
        async with self._step_lock:
            if self._closed:
                return
            m_prof = get_language_profile(self.sess.my_lang)
            transcriber = self.get_transcriber(m_prof.whisper_lang)
            text = (await asyncio.to_thread(transcriber.transcribe_array, audio_16k, 16000)).strip()
            if is_likely_whisper_hallucination(text):
                return

            # Anti-Echo Shield 1: Reject foreign script (e.g., M4's English speaker picked up by M1's RU mic!)
            if not has_expected_language_script(text, self.sess.my_lang):
                logger.debug(f"Wait-3 ignored wrong-script room audio for {self.sess.my_lang}: {text!r}")
                return

            # Anti-Echo Shield 2: Reject loudspeaker echo of Ponte's own incoming Russian translation!
            recent_in = [txt for ts, txt in self.sess.recent_incoming_native if (time.monotonic() - ts) < 16.0]
            if is_text_echo_match(text, recent_in, threshold=0.44):
                logger.info(f"Wait-3 blocked loudspeaker echo of incoming translation: {text!r}")
                self._reset_utterance()
                return

            curr_words = text.split()
            if not curr_words:
                return

            if snapshot_state is not None:
                prev_words, committed_count, spoken_so_far, first_sent = snapshot_state
            else:
                if not self._in_speech:
                    return
                prev_words = self._prev_words
                committed_count = self._committed_count
                spoken_so_far = self._spoken_partner_so_far
                first_sent = self._first_audio_sent

            await self.on_event(
                {
                    "type": "partial",
                    "source_text": text,
                    "translated_so_far": spoken_so_far,
                    "is_final": is_final,
                }
            )

            if is_final:
                stable_words = curr_words
            else:
                # LocalAgreement-2: confirm prefix words matching previous pass (holding back rightmost word)
                lcp_len = 0
                limit = min(len(prev_words), max(0, len(curr_words) - 1))
                while lcp_len < limit:
                    w1 = re.sub(r"\W+", "", prev_words[lcp_len]).lower()
                    w2 = re.sub(r"\W+", "", curr_words[lcp_len]).lower()
                    if w1 != w2:
                        break
                    lcp_len += 1
                # Allow immediate Wait-3 trigger as soon as >= 3 words (or 2 words + comma) are spoken on opening clause
                if lcp_len < 3 and committed_count == 0 and len(curr_words) >= 3:
                    lcp_len = max(2, len(curr_words) - 1)
                stable_words = curr_words[:lcp_len]
                self._prev_words = curr_words

            new_words = stable_words[committed_count:]
            has_clause_punct = any(w.endswith((",", ".", "?", "!", ";")) for w in new_words)
            should_emit = (
                (is_final and len(new_words) >= 1)
                or len(new_words) >= 3
                or (has_clause_punct and len(new_words) >= 2)
            )
            if not should_emit:
                return

            full_source_committed = " ".join(stable_words)
            new_source_chunk = " ".join(new_words)
            delta_partner = await translate_wait3_clause(
                self.settings,
                full_source_so_far=full_source_committed,
                new_source_chunk=new_source_chunk,
                already_spoken_partner=spoken_so_far,
                my_lang=self.sess.my_lang,
                partner_lang=self.sess.partner_lang,
                is_final=is_final,
                use_cloud_turbo=self.use_cloud_turbo,
            )

            new_committed_count = len(stable_words)
            new_spoken = (
                f"{spoken_so_far.rstrip()} {delta_partner.lstrip()}".strip()
                if delta_partner.strip()
                else spoken_so_far
            )

            if snapshot_state is None and self._in_speech:
                self._committed_count = new_committed_count
                self._spoken_partner_so_far = new_spoken

            latency_ms: int | None = None
            if delta_partner.strip():
                cartesia_key = self.settings.cartesia_api_key.strip()
                voiced_via_cartesia = False
                if cartesia_key and not os.environ.get("PYTEST_CURRENT_TEST"):
                    try:
                        from br_caller.tts.cartesia_provider import get_shared_cartesia_streamer

                        c_stream = get_shared_cartesia_streamer(cartesia_key, self.settings.cartesia_voice_id)

                        async def _push_cartesia_frame(chunk_f32: np.ndarray, sr: int) -> None:
                            nonlocal latency_ms, first_sent
                            if self.send_to_blackhole:
                                ok_bh, dur_s = await asyncio.to_thread(GLOBAL_BH_RING.push_pcm, chunk_f32, sr)
                                if ok_bh:
                                    self.live_monitor.mark_outgoing_speech(dur_s)
                            if not first_sent and latency_ms is None:
                                measured_ms = int((time.monotonic() - utt_start_mono) * 1000)
                                latency_ms = measured_ms if 80 <= measured_ms <= 9500 else None
                                first_sent = True
                                if snapshot_state is None:
                                    self._first_audio_sent = True

                        await c_stream.synthesize_stream(
                            delta_partner,
                            lang_code=self.sess.partner_lang,
                            on_pcm_chunk=_push_cartesia_frame,
                        )
                        self.sess.recent_outgoing_partner.append((time.monotonic(), delta_partner))
                        self.sess.recent_outgoing_partner.append((time.monotonic(), new_spoken))
                        voiced_via_cartesia = True
                    except Exception as exc:
                        logger.warning(f"Cartesia Sonic fallback to Kokoro ({exc})")

                if not voiced_via_cartesia:
                    synth = await self.synthesize_fn("kokoro", self.sess.partner_lang, delta_partner)
                    if self.send_to_blackhole:
                        ok_bh, dur_s = await asyncio.to_thread(
                            GLOBAL_BH_RING.push_pcm, synth.audio, synth.sample_rate
                        )
                        if ok_bh:
                            self.live_monitor.mark_outgoing_speech(dur_s)
                            self.sess.recent_outgoing_partner.append((time.monotonic(), delta_partner))
                            self.sess.recent_outgoing_partner.append((time.monotonic(), new_spoken))
                    if not first_sent:
                        measured_ms = int((time.monotonic() - utt_start_mono) * 1000)
                        latency_ms = measured_ms if 80 <= measured_ms <= 9500 else None
                        if snapshot_state is None:
                            self._first_audio_sent = True

                await self.on_event(
                    {
                        "type": "chunk_spoken",
                        "source_text": full_source_committed,
                        "delta_partner": delta_partner,
                        "translated_so_far": new_spoken,
                        "first_audio_ms": latency_ms,
                        "is_final": is_final,
                    }
                )

            if is_final and new_spoken.strip():
                self.sess.turns.append(
                    {
                        "role": "me",
                        "original": text,
                        "text": new_spoken,
                        "lang": self.sess.partner_lang,
                        "audio_url": None,
                        "channel": (
                            self.channel_label
                            or ("⚡ Cloud Turbo → Meet" if self.use_cloud_turbo else ("⚡ Wait-3 Stream → Meet" if self.send_to_blackhole else "⚡ Wait-3 Stream"))
                        ),
                    }
                )
                await self.on_event(
                    {
                        "type": "utterance_done",
                        "original": text,
                        "spoken_text": new_spoken,
                        "turns": self.sess.turns,
                    }
                )

    def close(self) -> None:
        self._closed = True


class CloudRealtimeS2SSession:
    """Cloud Speech-to-Speech Simultaneous Interpreter (OpenAI Realtime or Gemini Multimodal Live)."""

    def __init__(
        self,
        *,
        settings: Settings,
        ponte_session: PonteCopilotSession,
        live_monitor: PonteLiveCallMonitor,
        send_to_blackhole: bool,
        on_event: Callable[[dict[str, Any]], Awaitable[None]],
    ) -> None:
        self.settings = settings
        self.sess = ponte_session
        self.live_monitor = live_monitor
        self.send_to_blackhole = send_to_blackhole
        self.on_event = on_event
        self._ws: Any = None
        self._provider: str = ""
        self._recv_task: asyncio.Task[None] | None = None
        self._closed = False
        self._acc_transcript = ""

    def _on_loudspeaker(self) -> bool:
        listen_low = (self.live_monitor.listen_device or "").lower()
        return not listen_low or any(k in listen_low for k in ("speaker", "динамик", "macbook", "imac"))

    async def start(self) -> str:
        """Connect to OpenAI Realtime API or Gemini Multimodal Live API."""
        import websockets

        m_prof = get_language_profile(self.sess.my_lang)
        p_prof = get_language_profile(self.sess.partner_lang)
        instructions = (
            f"You are a simultaneous voice interpreter translating strictly from {m_prof.native_name} "
            f"({m_prof.code}) into {p_prof.native_name} ({p_prof.code}). "
            f"CRITICAL RULES: NEVER answer questions or hold a conversation yourself. "
            f"ONLY speak the faithful, natural {p_prof.native_name} translation of what the user says, "
            f"immediately and concisely with warm human prosody. Ignore background noise or speech already in {p_prof.native_name}."
        )

        pref_prov = self.settings.cloud_s2s_provider.strip().lower()
        active_key = self.settings.cloud_s2s_api_key.strip()
        use_openai = (
            (pref_prov == "openai" and bool(active_key or self.settings.openai_api_key.strip()))
            or (not pref_prov and bool(self.settings.openai_api_key.strip()))
        )
        use_gemini = (
            (pref_prov == "gemini" and bool(active_key or self.settings.gemini_api_key.strip()))
            or (not pref_prov and not use_openai and bool(self.settings.gemini_api_key.strip()))
        )

        if use_openai:
            self._provider = "openai"
            oai_key = (active_key if pref_prov == "openai" and active_key else self.settings.openai_api_key.strip())
            headers = {
                "Authorization": f"Bearer {oai_key}",
                "OpenAI-Beta": "realtime=v1",
            }
            chosen_model = "gpt-realtime-mini"
            last_err = ""
            for model_id in ("gpt-realtime-mini", "gpt-4o-mini-realtime-preview", "gpt-4o-realtime-preview"):
                try:
                    url = f"wss://api.openai.com/v1/realtime?model={model_id}"
                    ws = await websockets.connect(url, additional_headers=headers, max_size=16 * 1024 * 1024)
                    first_raw = await asyncio.wait_for(ws.recv(), timeout=5.0)
                    first_evt = json.loads(first_raw)
                    if first_evt.get("type") == "error":
                        err_msg = str((first_evt.get("error") or {}).get("message") or first_evt)
                        last_err = err_msg
                        await ws.close()
                        if "invalid_api_key" in err_msg.lower() or "incorrect api key" in err_msg.lower():
                            raise RuntimeError(f"Неверный ключ OpenAI API: {err_msg}")
                        continue
                    self._ws = ws
                    chosen_model = model_id
                    break
                except RuntimeError:
                    raise
                except Exception as exc:
                    last_err = str(exc)
                    continue

            if self._ws is None:
                raise RuntimeError(f"Не удалось подключиться к OpenAI Realtime S2S: {last_err}")

            await self._ws.send(
                json.dumps(
                    {
                        "type": "session.update",
                        "session": {
                            "modalities": ["audio", "text"],
                            "instructions": instructions,
                            "voice": "ash",
                            "input_audio_format": "pcm16",
                            "output_audio_format": "pcm16",
                            "turn_detection": {
                                "type": "server_vad",
                                "threshold": 0.52,
                                "prefix_padding_ms": 220,
                                "silence_duration_ms": 380,
                            },
                        },
                    }
                )
            )
            self._recv_task = asyncio.create_task(self._recv_openai_loop())
            return f"OpenAI Realtime S2S ({chosen_model})"

        if use_gemini:
            self._provider = "gemini"
            key = (active_key if pref_prov == "gemini" and active_key else self.settings.gemini_api_key.strip())
            url = (
                "wss://generativelanguage.googleapis.com/ws/"
                f"google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent?key={key}"
            )
            chosen_gem = ""
            last_gem_err = ""
            for gem_model in (
                "models/gemini-2.5-flash-native-audio-preview-12-2025",
                "models/gemini-2.0-flash-live-001",
                "models/gemini-2.0-flash-exp",
            ):
                try:
                    ws = await websockets.connect(url, max_size=16 * 1024 * 1024)
                    await ws.send(
                        json.dumps(
                            {
                                "setup": {
                                    "model": gem_model,
                                    "generationConfig": {
                                        "responseModalities": ["AUDIO"],
                                    },
                                    "outputAudioTranscription": {},
                                    "systemInstruction": {
                                        "parts": [{"text": instructions}],
                                    },
                                }
                            }
                        )
                    )
                    ack_raw = await asyncio.wait_for(ws.recv(), timeout=6.0)
                    ack = json.loads(ack_raw)
                    if "setupComplete" in ack:
                        self._ws = ws
                        chosen_gem = gem_model.replace("models/", "")
                        break
                    await ws.close()
                    last_gem_err = str(ack)[:180]
                except Exception as exc:
                    last_gem_err = str(exc)
                    if "api key not valid" in last_gem_err.lower() or "403" in last_gem_err:
                        raise RuntimeError(f"Неверный ключ Gemini API: {last_gem_err}") from exc
                    continue

            if self._ws is None:
                raise RuntimeError(f"Не удалось подключиться к Gemini Live S2S: {last_gem_err}")

            self._recv_task = asyncio.create_task(self._recv_gemini_loop())
            return f"Gemini Live S2S ({chosen_gem})"

        raise RuntimeError(
            "Для режима «⚡ Realtime S2S» вставьте ключ OpenAI (sk-...) или Gemini (AIza...) прямо под кнопкой S2S."
        )

    async def feed_pcm16_16k(self, pcm_bytes: bytes) -> None:
        if self._closed or self._ws is None or not pcm_bytes:
            return
        if self._on_loudspeaker() and self.live_monitor.is_speaker_busy():
            return

        if self._provider == "openai":
            # OpenAI Realtime expects 24 kHz mono PCM16
            arr16 = np.frombuffer(pcm_bytes, dtype="<i2").astype(np.float32) / 32768.0
            arr24 = resample_poly(arr16, 3, 2).astype(np.float32)
            pcm24 = (np.clip(arr24, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
            b64 = base64.b64encode(pcm24).decode("ascii")
            await self._ws.send(json.dumps({"type": "input_audio_buffer.append", "audio": b64}))
        elif self._provider == "gemini":
            b64 = base64.b64encode(pcm_bytes).decode("ascii")
            await self._ws.send(
                json.dumps(
                    {
                        "realtimeInput": {
                            "mediaChunks": [
                                {"mimeType": "audio/pcm;rate=16000", "data": b64},
                            ]
                        }
                    }
                )
            )

    async def _recv_openai_loop(self) -> None:
        try:
            async for raw_msg in self._ws:
                evt = json.loads(raw_msg)
                etype = evt.get("type", "")
                if etype == "error":
                    err_obj = evt.get("error") or {}
                    msg = str(err_obj.get("message") or evt)
                    logger.warning(f"OpenAI Realtime API error event: {msg}")
                    await self.on_event({"type": "error", "detail": f"OpenAI Realtime S2S: {msg}"})
                elif etype in ("response.audio.delta", "response.output_audio.delta"):
                    b64 = evt.get("delta", "")
                    if b64 and self.send_to_blackhole:
                        pcm24 = np.frombuffer(base64.b64decode(b64), dtype="<i2").astype(np.float32) / 32768.0
                        ok_bh, dur_s = await asyncio.to_thread(
                            GLOBAL_BH_RING.push_pcm, pcm24, 24000, normalize=False
                        )
                        if ok_bh:
                            self.live_monitor.mark_outgoing_speech(dur_s)
                elif etype in ("response.audio_transcript.delta", "response.output_audio_transcript.delta"):
                    self._acc_transcript += evt.get("delta", "")
                    await self.on_event(
                        {
                            "type": "chunk_spoken",
                            "source_text": "⚡ Realtime S2S",
                            "delta_partner": evt.get("delta", ""),
                            "translated_so_far": self._acc_transcript,
                            "is_final": False,
                        }
                    )
                elif etype in ("response.audio_transcript.done", "response.output_audio_transcript.done"):
                    final_txt = (evt.get("transcript") or self._acc_transcript).strip()
                    self._acc_transcript = ""
                    if final_txt:
                        self.sess.recent_outgoing_partner.append((time.monotonic(), final_txt))
                        self.sess.turns.append(
                            {
                                "role": "me",
                                "original": "⚡ Прямой голосовой поток (S2S)",
                                "text": final_txt,
                                "lang": self.sess.partner_lang,
                                "audio_url": None,
                                "channel": "⚡ Cloud S2S → Meet",
                            }
                        )
                        await self.on_event(
                            {
                                "type": "utterance_done",
                                "original": "⚡ Прямой голосовой поток (S2S)",
                                "spoken_text": final_txt,
                                "turns": self.sess.turns,
                            }
                        )
        except Exception as exc:
            if not self._closed:
                logger.warning(f"OpenAI Realtime S2S stream closed: {exc}")
                await self.on_event({"type": "error", "detail": f"Обрыв облачного S2S: {exc}"})

    async def _recv_gemini_loop(self) -> None:
        try:
            async for raw_msg in self._ws:
                evt = json.loads(raw_msg)
                sc = evt.get("serverContent") or {}
                out_tr = sc.get("outputTranscription") or {}
                if out_tr.get("text"):
                    self._acc_transcript += str(out_tr["text"])
                    await self.on_event(
                        {
                            "type": "chunk_spoken",
                            "source_text": "⚡ Gemini Live S2S",
                            "delta_partner": str(out_tr["text"]),
                            "translated_so_far": self._acc_transcript,
                            "is_final": False,
                        }
                    )
                model_turn = sc.get("modelTurn") or {}
                for part in model_turn.get("parts") or []:
                    inline = part.get("inlineData") or {}
                    if "audio/pcm" in str(inline.get("mimeType", "")) and inline.get("data"):
                        pcm24 = (
                            np.frombuffer(base64.b64decode(inline["data"]), dtype="<i2").astype(np.float32)
                            / 32768.0
                        )
                        if self.send_to_blackhole:
                            ok_bh, dur_s = await asyncio.to_thread(
                                GLOBAL_BH_RING.push_pcm, pcm24, 24000, normalize=False
                            )
                            if ok_bh:
                                self.live_monitor.mark_outgoing_speech(dur_s)
                    if part.get("text"):
                        self._acc_transcript += str(part["text"])
                        await self.on_event(
                            {
                                "type": "chunk_spoken",
                                "source_text": "⚡ Gemini Live S2S",
                                "delta_partner": str(part["text"]),
                                "translated_so_far": self._acc_transcript,
                                "is_final": False,
                            }
                        )
                if sc.get("turnComplete") and self._acc_transcript.strip():
                    final_txt = self._acc_transcript.strip()
                    self._acc_transcript = ""
                    self.sess.recent_outgoing_partner.append((time.monotonic(), final_txt))
                    self.sess.turns.append(
                        {
                            "role": "me",
                            "original": "⚡ Gemini Live S2S",
                            "text": final_txt,
                            "lang": self.sess.partner_lang,
                            "audio_url": None,
                            "channel": "⚡ Gemini Live S2S → Meet",
                        }
                    )
                    await self.on_event(
                        {
                            "type": "utterance_done",
                            "original": "⚡ Gemini Live S2S",
                            "spoken_text": final_txt,
                            "turns": self.sess.turns,
                        }
                    )
        except Exception as exc:
            if not self._closed:
                logger.warning(f"Gemini Live S2S stream closed: {exc}")
                await self.on_event({"type": "error", "detail": f"Обрыв Gemini Live S2S: {exc}"})

    async def close(self) -> None:
        self._closed = True
        if self._recv_task is not None and not self._recv_task.done():
            self._recv_task.cancel()
        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception:
                pass
            self._ws = None
