"""FastAPI server: Twilio Media Streams webhooks + multilingual Web UI REST API + SPA."""

from __future__ import annotations

import asyncio
import json
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import (
    FastAPI,
    File,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from loguru import logger
from pydantic import BaseModel, Field

from br_caller.config import Settings, get_settings
from br_caller.dtmf import (
    extract_inline_tool_calls,
    format_dtmf_log,
    normalize_dtmf_digits,
    synthesize_dtmf_pcm16,
)
from br_caller.languages import (
    LANGUAGE_PROFILES,
    build_multilingual_caller_prompt,
    get_language_profile,
)
from br_caller.llm.chat_client import ToolCall, UnifiedChatClient
from br_caller.ponte_hub import (
    GREETINGS_BY_LANG,
    PonteCopilotSession,
    PonteLiveCallMonitor,
    humanize_and_translate_outgoing,
    inspect_ponte_and_audio_devices,
    is_likely_whisper_hallucination,
    launch_ponte_app,
    play_wav_to_call_channel,
    play_wav_to_personal_output,
    search_places_with_phones,
    translate_incoming_and_suggest_replies,
)
from br_caller.storage import CallRecord, CallStorage, sanitize_call_id
from br_caller.summarizer import summarize_call
from br_caller.telephony.call_registry import CallRegistry
from br_caller.telephony.twilio_client import place_outbound_call
from br_caller.telephony.twiml import build_media_stream_twiml, verify_twilio_signature
from br_caller.tts import (
    SUPPORTED_TTS_PROVIDERS,
    TTSProvider,
    create_tts_provider,
    inspect_wav,
    save_wav,
)
from br_caller.voice_clone import VoiceProfileStore


class TTSRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=2000)
    language: str = Field(default="PT-BR")
    provider: str = Field(default="kokoro")


class SimTurnRequest(BaseModel):
    session_id: str | None = None
    language: str = Field(default="PT-BR")
    provider: str = Field(default="kokoro")
    goal: str = Field(..., min_length=3, max_length=1500)
    target_name: str | None = None
    callee_text: str = Field(..., min_length=1, max_length=1500)


class SimFinishRequest(BaseModel):
    session_id: str


class VoiceProfileToggleRequest(BaseModel):
    active: bool


class RuntimeSettingsUpdateRequest(BaseModel):
    twilio_account_sid: str | None = None
    twilio_auth_token: str | None = None
    twilio_from_number: str | None = None
    public_base_url: str | None = None
    llm_provider: str | None = None
    llm_model: str | None = None
    openai_api_key: str | None = None
    anthropic_api_key: str | None = None
    gemini_api_key: str | None = None


class OutboundCallRequest(BaseModel):
    to_number: str
    goal: str = Field(..., min_length=3, max_length=2000)
    language: str = Field(default="PT-BR")
    provider: str = Field(default="kokoro")
    target_name: str | None = None
    caller_name: str | None = None
    extra_context: str | None = None


class PonteGreetRequest(BaseModel):
    session_id: str | None = None
    partner_lang: str = Field(default="PT-BR")
    my_lang: str = Field(default="RU")
    provider: str = Field(default="kokoro")
    send_to_blackhole: bool = Field(default=False)


class PonteSpeakRequest(BaseModel):
    session_id: str | None = None
    user_thought: str = Field(..., min_length=1, max_length=1500)
    partner_lang: str = Field(default="PT-BR")
    my_lang: str = Field(default="RU")
    provider: str = Field(default="kokoro")
    send_to_blackhole: bool = Field(default=False)


class PonteListenRequest(BaseModel):
    session_id: str | None = None
    partner_text: str = Field(..., min_length=1, max_length=2000)
    partner_lang: str = Field(default="PT-BR")
    my_lang: str = Field(default="RU")
    speak_incoming: bool = Field(default=False)
    listen_device: str | None = None
    provider: str = Field(default="kokoro")


class PonteLiveStartRequest(BaseModel):
    session_id: str | None = None
    source_bundle_id: str = Field(default="system")
    source_label: str = Field(default="Весь звук Мака (Google Meet / Zoom)")
    my_lang: str = Field(default="RU")
    partner_lang: str = Field(default="PT-BR")
    provider: str = Field(default="kokoro")
    listen_device: str | None = None
    speak_incoming: bool = Field(default=True)
    mute_original: bool = Field(default=False)


@dataclass
class _ActiveSimSession:
    record: CallRecord
    language: str
    provider_name: str
    messages: list[dict[str, Any]] = field(default_factory=list)
    combined_pcm: list[bytes] = field(default_factory=list)
    sample_rate: int = 24000
    turn_index: int = 0


def _safe_child_path(base_dir: Path, *parts: str) -> Path:
    resolved_base = base_dir.resolve()
    candidate = resolved_base.joinpath(*parts).resolve()
    if not candidate.is_relative_to(resolved_base):
        raise HTTPException(status_code=400, detail="Invalid path")
    return candidate


def create_app(
    settings: Settings | None = None,
    *,
    warmup_tts: bool = True,
) -> FastAPI:
    """Build the FastAPI application for Twilio Media Streams + Web UI."""
    cfg = settings or get_settings()
    storage = CallStorage(cfg.resolved_calls_dir)
    registry = CallRegistry(cfg.resolved_calls_dir)
    voice_store = VoiceProfileStore(cfg.resolved_samples_dir)
    tts_cache: dict[tuple[str, str], TTSProvider] = {}
    tts_lock = asyncio.Lock()
    stt_holder: dict[str, Any] = {}
    warmup_state: dict[str, Any] = {"warming": False, "error": None}
    sim_sessions: dict[str, _ActiveSimSession] = {}
    ponte_sessions: dict[str, PonteCopilotSession] = {}
    live_monitor = PonteLiveCallMonitor()

    def _invalidate_cloned_tts_cache() -> None:
        for k in list(tts_cache.keys()):
            if k[0] in ("my-voice", "chatterbox-mlx"):
                tts_cache.pop(k, None)

    async def get_cached_tts(provider_name: str, lang_code: str) -> TTSProvider:
        profile = get_language_profile(lang_code)
        key = (provider_name.strip().lower(), profile.code)
        if key in tts_cache:
            return tts_cache[key]
        async with tts_lock:
            if key in tts_cache:
                return tts_cache[key]
            prov = create_tts_provider(cfg, provider=key[0], language=profile.code)
            await asyncio.to_thread(prov.warmup)
            tts_cache[key] = prov
            return prov

    async def _background_tts_warmup() -> None:
        warmup_state["warming"] = True
        try:
            prov = await get_cached_tts(cfg.tts_provider, "PT-BR")
            logger.info(f"Pre-warmed TTS provider in background: {prov.voice_label}")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            warmup_state["error"] = str(exc)
            logger.warning(f"TTS pre-warm skipped/failed (will retry on call): {exc}")
        finally:
            warmup_state["warming"] = False

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        bg_task: asyncio.Task[None] | None = None
        if warmup_tts:
            bg_task = asyncio.create_task(_background_tts_warmup())
        try:
            yield
        finally:
            await live_monitor.stop()
            if bg_task is not None and not bg_task.done():
                bg_task.cancel()

    app = FastAPI(
        title="Ponte",
        version="0.3.0",
        description="Ponte — Multilingual (EN / PT-BR / ES / RU) AI Voice & Call Multitool by Ternara Studio.",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def _public_request_url(request: Request) -> str:
        if cfg.public_base_url:
            qs = request.url.query
            suffix = f"?{qs}" if qs else ""
            return f"{cfg.public_base_url}{request.url.path}{suffix}"
        return str(request.url)

    def _websocket_url_for_call(request: Request, call_id: str) -> str:
        if cfg.websocket_base_url:
            return f"{cfg.websocket_base_url}/ws/{call_id}"
        scheme = "wss" if request.url.scheme == "https" else "ws"
        host = request.headers.get("host", f"{cfg.host}:{cfg.port}")
        return f"{scheme}://{host}/ws/{call_id}"

    async def _check_twilio_signature(request: Request, form_params: dict[str, str]) -> None:
        if not cfg.twilio_validate_signature or not cfg.twilio_auth_token:
            return
        signature = request.headers.get("X-Twilio-Signature")
        url = _public_request_url(request)
        if not verify_twilio_signature(
            auth_token=cfg.twilio_auth_token,
            url=url,
            params=form_params,
            signature=signature,
        ):
            logger.warning(f"Rejected invalid Twilio webhook signature for {url}")
            raise HTTPException(status_code=403, detail="Invalid Twilio signature")

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "app_name": "Ponte",
            "version": "0.3.0",
            "vendor": "Ternara Studio",
            "bundle_id": "app.ponte.translator",
            "tts_provider": cfg.tts_provider,
            "tts_warmed": len(tts_cache) > 0,
            "tts_warming": bool(warmup_state["warming"]),
            "stt_provider": cfg.stt_provider,
            "llm_provider": cfg.llm_provider,
            "llm_model": cfg.llm_model,
        }

    @app.get("/calls")
    @app.get("/api/calls")
    async def list_calls(limit: int = Query(default=20, ge=1, le=100)) -> dict[str, Any]:
        return {"calls": storage.list_calls(limit=limit)}

    @app.get("/api/calls/{call_id}")
    async def get_call_detail(call_id: str) -> dict[str, Any]:
        safe_id = sanitize_call_id(call_id)
        cdir = _safe_child_path(cfg.resolved_calls_dir, safe_id)
        meta_file = cdir / "metadata.json"
        if not meta_file.exists():
            raise HTTPException(status_code=404, detail="Call not found")
        metadata = json.loads(meta_file.read_text(encoding="utf-8"))
        transcript = (
            json.loads((cdir / "transcript.json").read_text(encoding="utf-8"))
            if (cdir / "transcript.json").exists()
            else []
        )
        summary = (
            json.loads((cdir / "summary.json").read_text(encoding="utf-8"))
            if (cdir / "summary.json").exists()
            else None
        )
        has_rec = (cdir / "recording.wav").exists()
        return {
            "metadata": metadata,
            "transcript": transcript,
            "summary": summary,
            "recording_url": f"/api/audio/calls/{safe_id}/recording.wav" if has_rec else None,
        }

    @app.get("/api/config")
    async def api_config() -> dict[str, Any]:
        twilio_ready = True
        try:
            cfg.require_twilio_credentials()
        except ValueError:
            twilio_ready = False

        samples_dir = cfg.resolved_samples_dir
        prebuilt: list[dict[str, Any]] = []
        for fname, label in (
            ("demo_full_call_pt_br.wav", "Full Two-Sided Hospital Call (PT-BR, 64s)"),
            ("sample_kokoro_pm_alex_pt_br.wav", "Kokoro-82M Male Voice pm_alex (PT-BR)"),
            (
                "sample_chatterbox_multilingual_pt_br.wav",
                "Chatterbox Multilingual V3 MLX (PT-BR)",
            ),
        ):
            fpath = samples_dir / fname
            if fpath.exists():
                info = inspect_wav(fpath)
                prebuilt.append(
                    {
                        "filename": fname,
                        "label": label,
                        "url": f"/api/audio/samples/{fname}",
                        "duration_s": info["duration_s"],
                        "sample_rate": info["sample_rate"],
                    }
                )

        voice_prof = voice_store.get_status()
        effective_default_tts = (
            "my-voice" if (voice_prof["exists"] and voice_prof["active"]) else cfg.tts_provider
        )

        return {
            "languages": [
                {
                    "code": p.code,
                    "label": p.label,
                    "native_name": p.native_name,
                    "kokoro_voice": p.kokoro_male_voice,
                    "default_caller_name": p.default_caller_name,
                    "demo_text": p.demo_text,
                    "default_goal": p.default_goal,
                    "sample_ivr_turns": list(p.sample_ivr_turns),
                }
                for p in LANGUAGE_PROFILES.values()
            ],
            "tts_providers": list(SUPPORTED_TTS_PROVIDERS),
            "default_tts_provider": effective_default_tts,
            "voice_profile": voice_prof,
            "llm_provider": cfg.llm_provider,
            "llm_model": cfg.llm_model,
            "stt_provider": cfg.stt_provider,
            "twilio_ready": twilio_ready,
            "prebuilt_samples": prebuilt,
        }

    @app.get("/api/voice-profile")
    async def api_get_voice_profile() -> dict[str, Any]:
        return voice_store.get_status()

    @app.post("/api/voice-profile")
    async def api_upload_voice_profile(file: UploadFile = File(...)) -> dict[str, Any]:
        raw = await file.read()
        if not raw:
            raise HTTPException(status_code=400, detail="Пустой аудиофайл.")
        try:
            status = await asyncio.to_thread(
                voice_store.save_from_bytes,
                raw,
                filename_hint=file.filename or "recording.wav",
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except Exception as exc:
            logger.exception(f"Voice profile upload failed: {exc}")
            raise HTTPException(status_code=400, detail=f"Не удалось обработать аудиозапись: {exc}")

        _invalidate_cloned_tts_cache()
        return status

    @app.post("/api/voice-profile/toggle")
    async def api_toggle_voice_profile(req: VoiceProfileToggleRequest) -> dict[str, Any]:
        try:
            status = voice_store.set_active(req.active)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        _invalidate_cloned_tts_cache()
        return status

    @app.delete("/api/voice-profile")
    async def api_delete_voice_profile() -> dict[str, Any]:
        status = voice_store.delete()
        _invalidate_cloned_tts_cache()
        return status

    def _mask_secret(val: str) -> str:
        if not val or len(val) < 8 or val.startswith("ACxxxx") or val == "your_twilio_auth_token":
            return ""
        return f"{val[:4]}••••{val[-4:]}"

    @app.get("/api/settings")
    async def api_get_settings() -> dict[str, Any]:
        twilio_ready = True
        try:
            cfg.require_twilio_credentials()
        except ValueError:
            twilio_ready = False
        return {
            "twilio_ready": twilio_ready,
            "twilio_account_sid": (
                ""
                if cfg.twilio_account_sid.startswith("ACxxxx")
                else cfg.twilio_account_sid
            ),
            "twilio_auth_token_masked": _mask_secret(cfg.twilio_auth_token),
            "has_twilio_auth_token": bool(_mask_secret(cfg.twilio_auth_token)),
            "twilio_from_number": (
                "" if cfg.twilio_from_number == "+15551234567" else cfg.twilio_from_number
            ),
            "public_base_url": (
                "" if "your-tunnel-url" in cfg.public_base_url else cfg.public_base_url
            ),
            "llm_provider": cfg.llm_provider,
            "llm_model": cfg.llm_model,
            "has_openai_key": bool(cfg.openai_api_key),
            "has_anthropic_key": bool(cfg.anthropic_api_key),
            "has_gemini_key": bool(cfg.gemini_api_key),
        }

    @app.post("/api/settings")
    async def api_update_settings(req: RuntimeSettingsUpdateRequest) -> dict[str, Any]:
        env_path = cfg.project_root / ".env"
        existing_lines: list[str] = (
            env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
        )
        updates: dict[str, str] = {}

        if req.twilio_account_sid is not None:
            cfg.twilio_account_sid = req.twilio_account_sid.strip()
            updates["TWILIO_ACCOUNT_SID"] = cfg.twilio_account_sid
        if req.twilio_auth_token is not None and req.twilio_auth_token.strip():
            cfg.twilio_auth_token = req.twilio_auth_token.strip()
            updates["TWILIO_AUTH_TOKEN"] = cfg.twilio_auth_token
        if req.twilio_from_number is not None:
            cfg.twilio_from_number = req.twilio_from_number.strip()
            updates["TWILIO_FROM_NUMBER"] = cfg.twilio_from_number
        if req.public_base_url is not None:
            cfg.public_base_url = req.public_base_url.strip().rstrip("/")
            updates["PUBLIC_BASE_URL"] = cfg.public_base_url
        if req.llm_provider is not None and req.llm_provider in (
            "ollama",
            "openai",
            "anthropic",
            "gemini",
        ):
            cfg.llm_provider = req.llm_provider  # type: ignore[assignment]
            updates["LLM_PROVIDER"] = req.llm_provider
        if req.llm_model is not None and req.llm_model.strip():
            cfg.llm_model = req.llm_model.strip()
            updates["LLM_MODEL"] = cfg.llm_model
        if req.openai_api_key is not None and req.openai_api_key.strip():
            cfg.openai_api_key = req.openai_api_key.strip()
            updates["OPENAI_API_KEY"] = cfg.openai_api_key
        if req.anthropic_api_key is not None and req.anthropic_api_key.strip():
            cfg.anthropic_api_key = req.anthropic_api_key.strip()
            updates["ANTHROPIC_API_KEY"] = cfg.anthropic_api_key
        if req.gemini_api_key is not None and req.gemini_api_key.strip():
            cfg.gemini_api_key = req.gemini_api_key.strip()
            updates["GEMINI_API_KEY"] = cfg.gemini_api_key

        seen_keys: set[str] = set()
        new_lines: list[str] = []
        for line in existing_lines:
            stripped = line.strip()
            if stripped and not stripped.startswith("#") and "=" in stripped:
                k = stripped.split("=", 1)[0].strip()
                if k in updates:
                    new_lines.append(f"{k}={updates[k]}")
                    seen_keys.add(k)
                    continue
            new_lines.append(line)
        for k, v in updates.items():
            if k not in seen_keys:
                new_lines.append(f"{k}={v}")

        env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
        return await api_get_settings()

    # =========================================================================
    # Ponte Live Call Co-Pilot & Autonomous Places Search Endpoints
    # =========================================================================

    def _get_or_create_ponte_session(
        session_id: str | None,
        partner_lang: str,
        my_lang: str,
    ) -> PonteCopilotSession:
        sid = sanitize_call_id(session_id or CallRegistry.generate_call_id("ponte"))
        sess = ponte_sessions.get(sid)
        p_code = get_language_profile(partner_lang).code
        m_code = get_language_profile(my_lang).code
        if sess is None:
            sess = PonteCopilotSession(session_id=sid, partner_lang=p_code, my_lang=m_code)
            ponte_sessions[sid] = sess
        else:
            sess.partner_lang = p_code
            sess.my_lang = m_code
        return sess

    @app.get("/api/ponte/status")
    async def api_ponte_status(bundle_id: str | None = Query(default=None)) -> dict[str, Any]:
        info = await asyncio.to_thread(inspect_ponte_and_audio_devices, bundle_id)
        info["live"] = live_monitor.get_state()
        return info

    @app.post("/api/ponte/launch")
    async def api_ponte_launch() -> dict[str, Any]:
        try:
            return await asyncio.to_thread(launch_ponte_app)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Не удалось открыть Ponte.app: {exc}")

    @app.post("/api/ponte/greet")
    async def api_ponte_greet(req: PonteGreetRequest) -> dict[str, Any]:
        sess = _get_or_create_ponte_session(req.session_id, req.partner_lang, req.my_lang)
        greeting = GREETINGS_BY_LANG.get(sess.partner_lang, GREETINGS_BY_LANG["PT-BR"])
        provider = await get_cached_tts(req.provider, sess.partner_lang)
        synth = await provider.synthesize_async(greeting)

        studio_dir = cfg.resolved_samples_dir / "studio"
        studio_dir.mkdir(parents=True, exist_ok=True)
        fname = f"ponte_greet_{sess.partner_lang.lower().replace('-', '_')}_{uuid.uuid4().hex[:6]}.wav"
        wav_path = studio_dir / fname
        save_wav(wav_path, synth.audio, synth.sample_rate)

        sent_bh = False
        if req.send_to_blackhole:
            live_monitor.mark_outgoing_speech(synth.duration_s)
            sent_bh = await asyncio.to_thread(play_wav_to_call_channel, wav_path)

        sess.turns.append(
            {
                "role": "me",
                "original": "Приветствие в звонок",
                "text": greeting,
                "lang": sess.partner_lang,
                "audio_url": f"/api/audio/studio/{fname}",
                "channel": "BlackHole 2ch → Звонок" if sent_bh else "Плеер",
            }
        )
        return {
            "session_id": sess.session_id,
            "spoken_text": greeting,
            "audio_url": f"/api/audio/studio/{fname}",
            "sent_to_blackhole": sent_bh,
            "turns": sess.turns,
            "essence_bullets": sess.essence_bullets,
            "suggestions": sess.suggested_replies,
        }

    @app.post("/api/ponte/speak")
    async def api_ponte_speak(req: PonteSpeakRequest) -> dict[str, Any]:
        sess = _get_or_create_ponte_session(req.session_id, req.partner_lang, req.my_lang)
        spoken = await humanize_and_translate_outgoing(
            cfg,
            user_thought=req.user_thought,
            target_lang=sess.partner_lang,
            history=sess.turns,
        )
        provider = await get_cached_tts(req.provider, sess.partner_lang)
        synth = await provider.synthesize_async(spoken)

        studio_dir = cfg.resolved_samples_dir / "studio"
        studio_dir.mkdir(parents=True, exist_ok=True)
        fname = f"ponte_out_{sess.partner_lang.lower().replace('-', '_')}_{uuid.uuid4().hex[:6]}.wav"
        wav_path = studio_dir / fname
        save_wav(wav_path, synth.audio, synth.sample_rate)

        sent_bh = False
        if req.send_to_blackhole:
            live_monitor.mark_outgoing_speech(synth.duration_s)
            sent_bh = await asyncio.to_thread(play_wav_to_call_channel, wav_path)

        sess.turns.append(
            {
                "role": "me",
                "original": req.user_thought.strip(),
                "text": spoken,
                "lang": sess.partner_lang,
                "audio_url": f"/api/audio/studio/{fname}",
                "channel": "BlackHole 2ch → Звонок" if sent_bh else "Плеер",
            }
        )
        return {
            "session_id": sess.session_id,
            "original_thought": req.user_thought.strip(),
            "spoken_text": spoken,
            "audio_url": f"/api/audio/studio/{fname}",
            "sent_to_blackhole": sent_bh,
            "turns": sess.turns,
            "essence_bullets": sess.essence_bullets,
            "suggestions": sess.suggested_replies,
        }

    async def _process_incoming_partner_phrase(
        sess: PonteCopilotSession,
        partner_text: str,
        *,
        speak_incoming: bool,
        listen_device: str | None,
        tts_provider_name: str,
    ) -> dict[str, Any]:
        analysis = await translate_incoming_and_suggest_replies(
            cfg,
            partner_text=partner_text,
            partner_lang=sess.partner_lang,
            my_lang=sess.my_lang,
            history=sess.turns,
        )
        incoming_audio_url: str | None = None
        in_wav_to_play: Path | None = None
        if speak_incoming and analysis["translation"].strip():
            try:
                in_tts = await get_cached_tts(tts_provider_name, sess.my_lang)
                in_synth = await in_tts.synthesize_async(analysis["translation"])
                studio_dir = cfg.resolved_samples_dir / "studio"
                studio_dir.mkdir(parents=True, exist_ok=True)
                in_fname = f"ponte_in_{sess.my_lang.lower().replace('-', '_')}_{uuid.uuid4().hex[:6]}.wav"
                in_wav_to_play = studio_dir / in_fname
                save_wav(in_wav_to_play, in_synth.audio, in_synth.sample_rate)
                incoming_audio_url = f"/api/audio/studio/{in_fname}"
            except Exception as exc:
                logger.warning(f"Incoming personal headphone TTS synthesis failed: {exc}")

        turn_entry: dict[str, Any] = {
            "role": "partner",
            "original": partner_text.strip(),
            "text": analysis["translation"],
            "lang": sess.partner_lang,
            "audio_url": incoming_audio_url,
            "channel": f"Наушники ({listen_device or 'динамики'})" if in_wav_to_play else "Субтитры",
        }
        sess.turns.append(turn_entry)
        if analysis["essence_bullets"]:
            sess.essence_bullets = analysis["essence_bullets"]
        sess.suggested_replies = analysis["suggestions"]

        # Play voice-over asynchronously into personal output so subtitles appear immediately
        if in_wav_to_play is not None:
            wav_ref = in_wav_to_play

            async def _play_personal_bg() -> None:
                ok_play, dev_used = await asyncio.to_thread(
                    play_wav_to_personal_output, wav_ref, listen_device
                )
                if ok_play:
                    turn_entry["channel"] = f"Наушники ({dev_used})"

            asyncio.create_task(_play_personal_bg())

        return {
            "session_id": sess.session_id,
            "partner_original": partner_text.strip(),
            "translation": analysis["translation"],
            "incoming_audio_url": incoming_audio_url,
            "played_on_device": listen_device,
            "turns": sess.turns,
            "essence_bullets": sess.essence_bullets,
            "suggestions": sess.suggested_replies,
        }

    @app.post("/api/ponte/listen")
    async def api_ponte_listen(req: PonteListenRequest) -> dict[str, Any]:
        sess = _get_or_create_ponte_session(req.session_id, req.partner_lang, req.my_lang)
        return await _process_incoming_partner_phrase(
            sess,
            req.partner_text,
            speak_incoming=req.speak_incoming,
            listen_device=req.listen_device,
            tts_provider_name=req.provider,
        )

    @app.get("/api/ponte/session/{session_id}")
    async def api_ponte_get_session(session_id: str) -> dict[str, Any]:
        sid = sanitize_call_id(session_id)
        sess = ponte_sessions.get(sid)
        if sess is None:
            return {
                "session_id": sid,
                "turns": [],
                "essence_bullets": [],
                "suggestions": [],
                "live": live_monitor.get_state(),
            }
        return {
            "session_id": sess.session_id,
            "turns": sess.turns,
            "essence_bullets": sess.essence_bullets,
            "suggestions": sess.suggested_replies,
            "live": live_monitor.get_state(),
        }

    @app.post("/api/ponte/live/start")
    async def api_ponte_live_start(req: PonteLiveStartRequest) -> dict[str, Any]:
        sess = _get_or_create_ponte_session(req.session_id, req.partner_lang, req.my_lang)

        async def _handle_tapped_wav(wav_path: Path) -> bool:
            from br_caller.stt.factory import LocalWhisperTranscriber
            from br_caller.voice_clone import _decode_any_audio_bytes

            raw_bytes = await asyncio.to_thread(wav_path.read_bytes)
            audio_arr, sr = await asyncio.to_thread(_decode_any_audio_bytes, raw_bytes, wav_path.name)
            p_prof = get_language_profile(sess.partner_lang)
            transcriber = stt_holder.get(p_prof.whisper_lang)
            if transcriber is None:
                stt_cfg = cfg.model_copy(update={"stt_language": p_prof.whisper_lang})
                transcriber = LocalWhisperTranscriber(stt_cfg)
                stt_holder[p_prof.whisper_lang] = transcriber
            text = (await asyncio.to_thread(transcriber.transcribe_array, audio_arr, sr)).strip()
            if is_likely_whisper_hallucination(text):
                return False
            await _process_incoming_partner_phrase(
                sess,
                text,
                speak_incoming=live_monitor.speak_incoming,
                listen_device=live_monitor.listen_device,
                tts_provider_name=live_monitor.tts_provider,
            )
            return True

        try:
            state = await live_monitor.start(
                session_id=sess.session_id,
                source_bundle_id=req.source_bundle_id,
                source_label=req.source_label,
                my_lang=sess.my_lang,
                partner_lang=sess.partner_lang,
                tts_provider=req.provider,
                listen_device=req.listen_device,
                speak_incoming=req.speak_incoming,
                mute_original=req.mute_original,
                on_captured_wav=_handle_tapped_wav,
            )
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc))

        return {
            "session_id": sess.session_id,
            "live": state,
            "turns": sess.turns,
            "essence_bullets": sess.essence_bullets,
            "suggestions": sess.suggested_replies,
        }

    @app.post("/api/ponte/live/stop")
    async def api_ponte_live_stop() -> dict[str, Any]:
        state = await live_monitor.stop()
        return {"live": state}

    @app.get("/api/places/search")
    async def api_search_places(
        query: str = Query(..., min_length=2, max_length=200),
        city: str = Query(default="Florianópolis", max_length=120),
    ) -> dict[str, Any]:
        places = await search_places_with_phones(query=query, city=city)
        return {"query": query, "city": city, "places": places}

    @app.post("/api/stt")
    async def api_transcribe_speech(
        file: UploadFile = File(...),
        language: str = Query(default="RU"),
    ) -> dict[str, Any]:
        """Transcribe voice-dictated call instructions or mic input via local Whisper."""
        raw = await file.read()
        if not raw:
            raise HTTPException(status_code=400, detail="Пустой аудиофайл.")
        from br_caller.voice_clone import _decode_any_audio_bytes

        try:
            audio_arr, sr = await asyncio.to_thread(
                _decode_any_audio_bytes,
                raw,
                file.filename or "dictation.wav",
            )
            profile = get_language_profile(language)
            transcriber = stt_holder.get(profile.whisper_lang)
            if transcriber is None:
                from br_caller.stt.factory import LocalWhisperTranscriber

                stt_cfg = cfg.model_copy(update={"stt_language": profile.whisper_lang})
                transcriber = LocalWhisperTranscriber(stt_cfg)
                stt_holder[profile.whisper_lang] = transcriber
            text = await asyncio.to_thread(transcriber.transcribe_array, audio_arr, sr)
        except Exception as exc:
            logger.exception(f"STT dictation failed: {exc}")
            raise HTTPException(status_code=400, detail=f"Ошибка распознавания речи: {exc}")
        return {"text": text.strip(), "language": profile.code}

    @app.post("/api/tts")
    async def api_synthesize_tts(req: TTSRequest) -> dict[str, Any]:
        try:
            profile = get_language_profile(req.language)
            provider = await get_cached_tts(req.provider, profile.code)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

        synth = await provider.synthesize_async(req.text)
        studio_dir = cfg.resolved_samples_dir / "studio"
        studio_dir.mkdir(parents=True, exist_ok=True)
        fname = f"tts_{profile.code.lower().replace('-', '_')}_{provider.name}_{uuid.uuid4().hex[:8]}.wav"
        out_path = studio_dir / fname
        save_wav(out_path, synth.audio, synth.sample_rate)

        return {
            "audio_url": f"/api/audio/studio/{fname}",
            "filename": fname,
            "language": profile.code,
            "provider": synth.provider,
            "voice": synth.voice,
            "sample_rate": synth.sample_rate,
            "duration_s": round(synth.duration_s, 3),
            "synthesis_time_s": round(synth.elapsed_s, 3),
            "rtf": round(synth.rtf, 3),
        }

    @app.post("/api/simulate/turn")
    async def api_simulate_turn(req: SimTurnRequest) -> dict[str, Any]:
        try:
            profile = get_language_profile(req.language)
            provider = await get_cached_tts(req.provider, profile.code)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

        session_id = sanitize_call_id(req.session_id or CallRegistry.generate_call_id("web"))
        session = sim_sessions.get(session_id)
        if session is None:
            record = CallRecord(
                call_id=session_id,
                mode="simulate",
                to_number=f"web-sim ({profile.code})",
                from_number="web-ui",
                goal=req.goal.strip(),
                caller_name=profile.default_caller_name,
                tts_provider=provider.name,
                stt_provider="web-text",
                llm_provider=cfg.llm_provider,
                llm_model=cfg.llm_model,
                status="in-progress",
            )
            sys_prompt = build_multilingual_caller_prompt(
                lang=profile.code,
                goal=req.goal.strip(),
                caller_name=profile.default_caller_name,
                target_name=req.target_name,
            )
            session = _ActiveSimSession(
                record=record,
                language=profile.code,
                provider_name=provider.name,
                messages=[{"role": "system", "content": sys_prompt}],
                sample_rate=provider.sample_rate,
            )
            sim_sessions[session_id] = session

        callee_text = req.callee_text.strip()
        session.record.add_entry("callee", callee_text)
        session.messages.append({"role": "user", "content": callee_text})

        client = UnifiedChatClient(cfg)
        reply = await client.complete(session.messages, use_caller_tools=True)
        spoken_text, inline_calls = extract_inline_tool_calls(reply.text)
        all_tool_calls = list(reply.tool_calls)
        for idx, (tc_name, tc_args) in enumerate(inline_calls):
            all_tool_calls.append(
                ToolCall(
                    id=f"inline_tc_{session.turn_index}_{idx}",
                    name=tc_name,
                    arguments=tc_args,
                )
            )

        audio_url: str | None = None
        synth_metrics: dict[str, Any] | None = None
        if spoken_text:
            session.turn_index += 1
            session.record.add_entry("agent", spoken_text)
            synth = await provider.synthesize_async(spoken_text)
            turn_name = f"turn_{session.turn_index:02d}_agent.wav"
            turn_path = storage.call_dir(session_id) / turn_name
            save_wav(turn_path, synth.audio, synth.sample_rate)
            session.sample_rate = synth.sample_rate
            session.combined_pcm.append(synth.to_pcm16_bytes())
            audio_url = f"/api/audio/calls/{session_id}/{turn_name}"
            synth_metrics = {
                "duration_s": round(synth.duration_s, 2),
                "elapsed_s": round(synth.elapsed_s, 2),
                "rtf": round(synth.rtf, 3),
            }

        assistant_msg: dict[str, Any] = {"role": "assistant", "content": spoken_text or ""}
        if reply.tool_calls:
            assistant_msg["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {
                        "name": tc.name,
                        "arguments": json.dumps(tc.arguments, ensure_ascii=False),
                    },
                }
                for tc in reply.tool_calls
            ]
        session.messages.append(assistant_msg)

        dtmf_digits: list[str] = []
        dtmf_audio_url: str | None = None
        ended = False
        structured_ids = {tc.id for tc in reply.tool_calls}

        for tc in all_tool_calls:
            if tc.name == "press_dtmf":
                raw_digits = str(tc.arguments.get("digits", "")).strip()
                reason = str(tc.arguments.get("reason", "")).strip()
                try:
                    normalized = normalize_dtmf_digits(raw_digits)
                    dtmf_digits.append(normalized)
                    session.record.dtmf_sent.append(normalized)
                    session.record.add_entry(
                        "dtmf", format_dtmf_log(normalized, reason), digits=normalized, reason=reason
                    )
                    dtmf_pcm = synthesize_dtmf_pcm16(normalized, sample_rate=session.sample_rate)
                    session.combined_pcm.append(dtmf_pcm)
                    dtmf_fname = f"dtmf_{len(session.record.dtmf_sent):02d}.wav"
                    storage.save_recording_pcm16(
                        session_id,
                        dtmf_pcm,
                        sample_rate=session.sample_rate,
                        num_channels=1,
                        filename=dtmf_fname,
                    )
                    dtmf_audio_url = f"/api/audio/calls/{session_id}/{dtmf_fname}"
                    tool_res = {"status": "sent", "digits": normalized}
                except ValueError as exc:
                    tool_res = {"status": "error", "message": str(exc)}
                if tc.id in structured_ids:
                    session.messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc.id,
                            "content": json.dumps(tool_res, ensure_ascii=False),
                        }
                    )
            elif tc.name == "end_call":
                reason = str(tc.arguments.get("reason", "Call completed")).strip()
                session.record.end_reason = reason
                session.record.add_entry("system", f"Call ended by agent: {reason}")
                if tc.id in structured_ids:
                    session.messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc.id,
                            "content": json.dumps({"status": "ending"}, ensure_ascii=False),
                        }
                    )
                ended = True

        summary_dict: dict[str, Any] | None = None
        if ended:
            summary_dict = await _finalize_sim_session(session_id)
        else:
            storage.save_call(session.record)

        return {
            "session_id": session_id,
            "caller_name": session.record.caller_name,
            "agent_text": spoken_text,
            "audio_url": audio_url,
            "metrics": synth_metrics,
            "dtmf_digits": dtmf_digits,
            "dtmf_audio_url": dtmf_audio_url,
            "ended": ended,
            "end_reason": session.record.end_reason,
            "transcript": [e.model_dump() for e in session.record.transcript],
            "summary": summary_dict,
        }

    async def _finalize_sim_session(session_id: str) -> dict[str, Any]:
        safe_id = sanitize_call_id(session_id)
        session = sim_sessions.pop(safe_id, None)
        if session is None:
            raise HTTPException(status_code=404, detail="Simulation session not found")
        if session.combined_pcm:
            rec_path = storage.save_recording_pcm16(
                safe_id,
                b"".join(session.combined_pcm),
                sample_rate=session.sample_rate,
                num_channels=1,
            )
            session.record.recording_path = str(rec_path)
        session.record.status = "completed"
        session.record.ended_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        session.record.summary = await summarize_call(session.record, cfg)
        storage.save_call(session.record)
        return session.record.summary.model_dump()

    @app.post("/api/simulate/finish")
    async def api_simulate_finish(req: SimFinishRequest) -> dict[str, Any]:
        summary_dict = await _finalize_sim_session(req.session_id)
        safe_id = sanitize_call_id(req.session_id)
        has_rec = (storage.call_dir(safe_id) / "recording.wav").exists()
        return {
            "session_id": safe_id,
            "summary": summary_dict,
            "recording_url": f"/api/audio/calls/{safe_id}/recording.wav" if has_rec else None,
        }

    @app.post("/api/call")
    async def api_place_call(req: OutboundCallRequest) -> dict[str, Any]:
        try:
            res = place_outbound_call(
                cfg,
                to_number=req.to_number,
                goal=req.goal,
                language=req.language,
                tts_provider=req.provider,
                target_name=req.target_name,
                caller_name=req.caller_name,
                extra_context=req.extra_context,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        return {
            "call_id": res.call_id,
            "twilio_call_sid": res.twilio_call_sid,
            "to_number": res.to_number,
            "from_number": res.from_number,
            "status": res.status,
            "twiml_url": res.twiml_url,
        }

    @app.get("/api/audio/samples/{filename}")
    async def serve_sample_audio(filename: str) -> FileResponse:
        target = _safe_child_path(cfg.resolved_samples_dir, filename)
        if not target.is_file():
            raise HTTPException(status_code=404, detail="Sample not found")
        return FileResponse(target, media_type="audio/wav")

    @app.get("/api/audio/studio/{filename}")
    async def serve_studio_audio(filename: str) -> FileResponse:
        target = _safe_child_path(cfg.resolved_samples_dir / "studio", filename)
        if not target.is_file():
            raise HTTPException(status_code=404, detail="Studio audio not found")
        return FileResponse(target, media_type="audio/wav")

    @app.get("/api/audio/voices/{filename}")
    async def serve_voice_profile_audio(filename: str) -> FileResponse:
        target = _safe_child_path(cfg.resolved_samples_dir / "voices", filename)
        if not target.is_file():
            raise HTTPException(status_code=404, detail="Voice profile audio not found")
        return FileResponse(target, media_type="audio/wav")

    @app.get("/api/audio/calls/{call_id}/{filename}")
    async def serve_call_audio(call_id: str, filename: str) -> FileResponse:
        target = _safe_child_path(cfg.resolved_calls_dir, sanitize_call_id(call_id), filename)
        if not target.is_file():
            raise HTTPException(status_code=404, detail="Call audio not found")
        return FileResponse(target, media_type="audio/wav")

    @app.api_route("/twilio/voice", methods=["GET", "POST"])
    async def twilio_voice_webhook(
        request: Request,
        call_id: str | None = Query(default=None),
    ) -> Response:
        form_params: dict[str, str] = {}
        if request.method == "POST":
            form = await request.form()
            form_params = {str(k): str(v) for k, v in form.items()}
            await _check_twilio_signature(request, form_params)

        resolved_call_id = (
            call_id
            or form_params.get("CallSid")
            or registry.generate_call_id("inbound")
        )
        ws_url = _websocket_url_for_call(request, resolved_call_id)
        custom_params: dict[str, str] = {}
        spec = registry.get(resolved_call_id)
        if spec is not None:
            custom_params["to_number"] = spec.to_number
            custom_params["language"] = spec.language
            if spec.target_name:
                custom_params["target_name"] = spec.target_name

        twiml_xml = build_media_stream_twiml(
            websocket_url=ws_url,
            call_id=resolved_call_id,
            custom_parameters=custom_params,
        )
        logger.info(f"Serving TwiML for call_id={resolved_call_id} -> {ws_url}")
        return Response(content=twiml_xml, media_type="application/xml")

    @app.post("/twilio/status")
    async def twilio_status_callback(
        request: Request,
        call_id: str | None = Query(default=None),
    ) -> dict[str, str]:
        form = await request.form()
        form_params = {str(k): str(v) for k, v in form.items()}
        await _check_twilio_signature(request, form_params)
        call_sid = form_params.get("CallSid", "")
        call_status = form_params.get("CallStatus", "")
        logger.info(
            f"Twilio status callback: call_id={call_id} call_sid={call_sid} status={call_status}"
        )
        return {"status": "received"}

    @app.websocket("/ws")
    @app.websocket("/ws/{call_id}")
    async def twilio_media_stream(websocket: WebSocket, call_id: str | None = None) -> None:
        from br_caller.pipeline.voice_pipeline import run_twilio_voice_session

        await websocket.accept()
        try:
            await run_twilio_voice_session(
                websocket,
                settings=cfg,
                call_id_hint=call_id,
                tts_provider=tts_cache.get((cfg.tts_provider, "PT-BR")),
                storage=storage,
                registry=registry,
            )
        except WebSocketDisconnect:
            logger.info(f"WebSocket closed cleanly for call_id={call_id}")
        except Exception as exc:
            logger.exception(f"Unhandled WebSocket error for call_id={call_id}: {exc}")

    # Mount compiled frontend SPA (web/dist) if available
    web_dist = cfg.project_root / "web" / "dist"
    if (web_dist / "index.html").exists():
        app.mount("/", StaticFiles(directory=str(web_dist), html=True), name="web-ui")

    return app
