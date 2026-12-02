"""FastAPI server: Twilio Media Streams webhooks + multilingual Web UI REST API + SPA."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from urllib.parse import urlparse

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
from fastapi.responses import FileResponse, JSONResponse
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
from br_caller.interview_copilot import (
    CopilotLLMError,
    INTERVIEW_FOCUS_PROFILES,
    extract_text_via_vision_ocr,
    resolve_screen_ocr_binary,
    solve_interview_or_coding_task,
)
from br_caller.ponte_hub import (
    GREETINGS_BY_LANG,
    SELFTEST_BLACKHOLE_PHRASES,
    SELFTEST_HEADPHONES_PHRASES,
    PonteCopilotSession,
    PonteLiveCallMonitor,
    check_native_mic_permission,
    fast_translate_incoming,
    has_expected_language_script,
    humanize_and_translate_outgoing,
    inspect_ponte_and_audio_devices,
    is_likely_whisper_hallucination,
    is_text_echo_match,
    launch_ponte_app,
    play_wav_to_call_channel,
    play_wav_to_personal_output,
    prepare_outgoing_call_audio,
    restore_default_input_from_blackhole,
    route_call_input_to_blackhole,
    run_browser_audio_capture_selftest,
    search_places_with_phones,
    translate_incoming_and_suggest_replies,
)
from br_caller.ponte_stream import (
    GLOBAL_BH_RING,
    CloudRealtimeS2SSession,
    SimultaneousWait3Session,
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
    user_thought: str = Field(default="", max_length=2500)
    exact_partner_text: str | None = Field(default=None, max_length=2500)
    partner_lang: str = Field(default="EN")
    my_lang: str = Field(default="RU")
    provider: str = Field(default="kokoro")
    send_to_blackhole: bool = Field(default=False)
    from_auto_mic: bool = Field(default=False)


class PonteListenRequest(BaseModel):
    session_id: str | None = None
    partner_text: str = Field(..., min_length=1, max_length=3000)
    partner_lang: str = Field(default="EN")
    my_lang: str = Field(default="RU")
    speak_incoming: bool = Field(default=False)
    listen_device: str | None = None
    provider: str = Field(default="kokoro")
    interview_mode: bool = Field(default=False)
    interview_focus: str = Field(default="asic_fpga")


class PonteLiveStartRequest(BaseModel):
    session_id: str | None = None
    source_bundle_id: str = Field(default="system")
    source_label: str = Field(default="Весь звук Мака (Google Meet / Zoom)")
    my_lang: str = Field(default="RU")
    partner_lang: str = Field(default="EN")
    provider: str = Field(default="kokoro")
    listen_device: str | None = None
    mic_device: str | None = None
    auto_mic: bool = Field(default=True)
    send_to_blackhole: bool = Field(default=True)
    speak_incoming: bool = Field(default=True)
    mute_original: bool = Field(default=False)
    interview_mode: bool = Field(default=False)
    interview_focus: str = Field(default="asic_fpga")
    chunk_seconds: float = Field(default=1.8, ge=1.3, le=6.0)


class PonteLiveUpdateRequest(BaseModel):
    session_id: str | None = None
    my_lang: str | None = None
    partner_lang: str | None = None
    provider: str | None = None
    listen_device: str | None = None
    mic_device: str | None = None
    auto_mic: bool | None = None
    send_to_blackhole: bool | None = None
    speak_incoming: bool | None = None
    interview_mode: bool | None = None
    interview_focus: str | None = None
    chunk_seconds: float | None = Field(default=None, ge=1.3, le=6.0)


class PonteCopilotSolveRequest(BaseModel):
    session_id: str | None = None
    problem_text: str = Field(..., min_length=2, max_length=8000)
    domain_focus: str = Field(default="asic_fpga", max_length=300)
    partner_lang: str = Field(default="EN")
    my_lang: str = Field(default="RU")


class PonteCopilotScreenCaptureRequest(BaseModel):
    session_id: str | None = None
    domain_focus: str = Field(default="asic_fpga", max_length=300)
    partner_lang: str = Field(default="EN")
    my_lang: str = Field(default="RU")
    extra_hint: str | None = Field(default=None, max_length=8000)


class PonteSelftestHeadphonesRequest(BaseModel):
    my_lang: str = Field(default="RU")
    listen_device: str | None = None
    provider: str = Field(default="kokoro")


class PonteSelftestBlackholeRequest(BaseModel):
    partner_lang: str = Field(default="EN")
    provider: str = Field(default="kokoro")
    source_bundle_id: str | None = None


class PonteS2SConfigureRequest(BaseModel):
    api_key: str = Field(..., min_length=1, max_length=1200)
    provider: str = Field(default="auto")
    my_lang: str = Field(default="RU")
    partner_lang: str = Field(default="EN")


MAX_UPLOAD_BYTES = 15 * 1024 * 1024
LOCAL_ALLOWED_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]", "testserver"}


def _reject_env_control_chars(*values: str | None) -> None:
    for val in values:
        if val is not None and any(ch in val for ch in ("\r", "\n", "\x00")):
            raise HTTPException(
                status_code=400,
                detail="Недопустимые управляющие символы (перенос строки / NUL) в полях настроек.",
            )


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
            for warm_lang in ("EN", "PT-BR", "RU"):
                prov = await get_cached_tts("kokoro", warm_lang)
                logger.info(f"Pre-warmed TTS provider in background ({warm_lang}): {prov.voice_label}")
            whisper_cache = cfg.hf_cache_dir / "faster-whisper"
            if whisper_cache.exists() and any(whisper_cache.iterdir()):
                from br_caller.stt.factory import LocalWhisperTranscriber

                def _warm_stt() -> None:
                    for w_lang in ("en", "ru"):
                        if w_lang not in stt_holder:
                            stt_cfg = cfg.model_copy(update={"stt_language": w_lang})
                            tr = LocalWhisperTranscriber(stt_cfg)
                            tr._ensure_faster_whisper()
                            stt_holder[w_lang] = tr
                            logger.info(f"Pre-warmed faster-whisper STT ({w_lang})")

                await asyncio.to_thread(_warm_stt)
            from br_caller.cloud_autodetect import has_configured_cloud_s2s
            from br_caller.local_ct2_mt import is_ct2_pair_cached, translate_ct2_sync

            def _warm_ct2() -> None:
                for s_l, t_l in (("RU", "EN"), ("EN", "RU")):
                    if is_ct2_pair_cached(s_l, t_l):
                        translate_ct2_sync("ok", source_lang=s_l, target_lang=t_l)
                        logger.info(f"Pre-warmed CTranslate2 int8 MT ({s_l}->{t_l})")

            await asyncio.to_thread(_warm_ct2)

            if cfg.llm_provider == "ollama" and cfg.local_mt_engine != "ct2" and not has_configured_cloud_s2s(cfg):
                try:
                    import httpx

                    ollama_root = cfg.ollama_base_url.rstrip("/").removesuffix("/v1")
                    async with httpx.AsyncClient(timeout=20.0) as hc:
                        await hc.post(
                            f"{ollama_root}/api/generate",
                            json={"model": cfg.llm_model, "prompt": "ok", "stream": False, "keep_alive": "30m"},
                        )
                        logger.info(f"Pre-warmed Ollama LLM in memory: {cfg.llm_model}")
                except Exception as exc:
                    logger.debug(f"Ollama warmup skipped: {exc}")
            elif cfg.llm_provider == "ollama":
                # Free 4.7 GB Ollama swap RAM since CTranslate2 int8 (~78 MB) handles live translation!
                try:
                    import httpx

                    ollama_root = cfg.ollama_base_url.rstrip("/").removesuffix("/v1")
                    async with httpx.AsyncClient(timeout=3.0) as hc:
                        await hc.post(
                            f"{ollama_root}/api/generate",
                            json={"model": cfg.llm_model, "keep_alive": 0},
                        )
                except Exception:
                    pass
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            warmup_state["error"] = str(exc)
            logger.warning(f"TTS/STT pre-warm skipped/failed (will retry on call): {exc}")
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

    is_brcaller_persona = cfg.app_persona == "brcaller"
    app = FastAPI(
        title="BR-Caller" if is_brcaller_persona else "Ponte",
        version="0.6.1",
        description=(
            "BR-Caller — Outbound Multilingual AI Phone Agent by Ternara Studio."
            if is_brcaller_persona
            else "Ponte (T · Translator) — Real-Time Call Translator & Technical Interview Co-Pilot by Ternara Studio."
        ),
        lifespan=lifespan,
    )

    @app.middleware("http")
    async def _local_origin_and_host_guard(request: Request, call_next):
        path = request.url.path
        is_twilio_path = path.startswith("/twilio/")

        # 1. Host header validation (blocks DNS rebinding to localhost)
        raw_host = (request.headers.get("host") or "").strip().lower()
        host_only = raw_host.split(":", 1)[0] if not raw_host.startswith("[") else raw_host.split("]", 1)[0] + "]"
        allowed_hosts = set(LOCAL_ALLOWED_HOSTS)
        if is_twilio_path and cfg.public_base_url:
            pub_host = (urlparse(cfg.public_base_url).hostname or "").lower()
            if pub_host:
                allowed_hosts.add(pub_host)
        if host_only and host_only not in allowed_hosts:
            return JSONResponse(status_code=403, content={"detail": "Forbidden Host header"})

        # 2. Cross-site Origin check on local API routes (blocks any website from driving localhost)
        if not is_twilio_path:
            origin = request.headers.get("origin")
            if origin is not None:
                parsed_origin = urlparse(origin)
                origin_host = (parsed_origin.hostname or "").lower()
                if parsed_origin.scheme not in ("http", "https") or origin_host not in LOCAL_ALLOWED_HOSTS:
                    return JSONResponse(status_code=403, content={"detail": "Cross-origin access denied"})

        response = await call_next(request)
        if path == "/" or path.endswith(".html"):
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        return response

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
            "app_name": "BR-Caller" if is_brcaller_persona else "Ponte",
            "app_persona": cfg.app_persona,
            "agent_slot": "C" if is_brcaller_persona else "T",
            "t27_catalog": "C · Caller" if is_brcaller_persona else "T · Translator",
            "version": "0.6.1",
            "vendor": "Ternara Studio",
            "bundle_id": "studio.ternara.brcaller" if is_brcaller_persona else "app.ponte.translator",
            "tts_provider": cfg.tts_provider,
            "tts_warmed": len(tts_cache) > 0,
            "tts_warming": bool(warmup_state["warming"]),
            "stt_provider": cfg.stt_provider,
            "llm_provider": cfg.llm_provider,
            "llm_model": cfg.llm_model,
            "screen_ocr_available": resolve_screen_ocr_binary() is not None,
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
            "app_persona": cfg.app_persona,
            "version": "0.6.1",
            "agent_slot": "C" if is_brcaller_persona else "T",
            "screen_ocr_available": resolve_screen_ocr_binary() is not None,
            "interview_focus_presets": [
                {"id": "asic_fpga", "label": "ASIC / FPGA / Firmware"},
                {"id": "software", "label": "Software / Full-Stack / AI"},
                {"id": "system_design", "label": "System Design"},
                {"id": "general", "label": "Tech & Contract Call"},
            ],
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
        raw = await file.read(MAX_UPLOAD_BYTES + 1)
        if not raw:
            raise HTTPException(status_code=400, detail="Пустой аудиофайл.")
        if len(raw) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="Аудиофайл превышает лимит 15 МБ.")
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
        from br_caller.cloud_autodetect import resolve_effective_cloud_config
        from br_caller.local_ct2_mt import is_ct2_pair_cached

        twilio_ready = True
        try:
            cfg.require_twilio_credentials()
        except ValueError:
            twilio_ready = False
        eff_cloud = resolve_effective_cloud_config(cfg)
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
            "has_soniox_key": bool(cfg.soniox_api_key.strip()),
            "has_cartesia_key": bool(cfg.cartesia_api_key.strip()),
            "local_mt_engine": cfg.local_mt_engine,
            "ct2_ready": is_ct2_pair_cached("RU", "EN"),
            "cloud_s2s_ready": eff_cloud is not None,
            "cloud_s2s_provider": eff_cloud.provider if eff_cloud else None,
            "cloud_s2s_transport": eff_cloud.transport if eff_cloud else None,
            "cloud_s2s_label": eff_cloud.label if eff_cloud else None,
            "cloud_s2s_model": eff_cloud.model if eff_cloud else None,
        }

    @app.post("/api/settings")
    async def api_update_settings(req: RuntimeSettingsUpdateRequest) -> dict[str, Any]:
        _reject_env_control_chars(
            req.twilio_account_sid,
            req.twilio_auth_token,
            req.twilio_from_number,
            req.public_base_url,
            req.llm_provider,
            req.llm_model,
            req.openai_api_key,
            req.anthropic_api_key,
            req.gemini_api_key,
        )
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
        try:
            p_code = get_language_profile(partner_lang).code
            m_code = get_language_profile(my_lang).code
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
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

    @app.get("/api/ponte/selftest/status")
    async def api_ponte_selftest_status(bundle_id: str | None = Query(default=None)) -> dict[str, Any]:
        info, mic_perm = await asyncio.gather(
            asyncio.to_thread(inspect_ponte_and_audio_devices, bundle_id),
            asyncio.to_thread(check_native_mic_permission),
        )
        llm_ready = False
        llm_detail = f"{cfg.llm_provider}/{cfg.llm_model}"
        if cfg.llm_provider == "ollama":
            try:
                import httpx

                ollama_root = cfg.ollama_base_url.rstrip("/").removesuffix("/v1")
                async with httpx.AsyncClient(timeout=1.5) as hc:
                    r = await hc.get(f"{ollama_root}/api/tags")
                    if r.status_code != 200:
                        r = await hc.get(f"{cfg.ollama_base_url.rstrip('/')}/models")
                    llm_ready = r.status_code == 200
            except Exception:
                llm_ready = False
        else:
            llm_ready = bool(
                (cfg.llm_provider == "openai" and cfg.openai_api_key)
                or (cfg.llm_provider == "anthropic" and cfg.anthropic_api_key)
                or (cfg.llm_provider == "gemini" and cfg.gemini_api_key)
            )

        whisper_dir = cfg.hf_cache_dir / "faster-whisper"
        stt_ready = len(stt_holder) > 0 or (whisper_dir.exists() and any(whisper_dir.iterdir()))
        return {
            **info,
            "mic_permission": mic_perm,
            "screen_ocr_ready": resolve_screen_ocr_binary() is not None,
            "llm_ready": llm_ready,
            "llm_detail": llm_detail,
            "stt_ready": stt_ready,
            "tts_ready": len(tts_cache) > 0 or (cfg.kokoro_cache_dir / "kokoro-v1.0.onnx").exists(),
        }

    @app.post("/api/ponte/selftest/capture")
    async def api_ponte_selftest_capture() -> dict[str, Any]:
        if live_monitor.running:
            await live_monitor.stop()
        return await run_browser_audio_capture_selftest()

    @app.post("/api/ponte/selftest/headphones")
    async def api_ponte_selftest_headphones(req: PonteSelftestHeadphonesRequest) -> dict[str, Any]:
        try:
            m_code = get_language_profile(req.my_lang).code
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        phrase = SELFTEST_HEADPHONES_PHRASES.get(m_code, SELFTEST_HEADPHONES_PHRASES["RU"])
        synth = await _synthesize_with_fallback(req.provider, m_code, phrase)
        studio_dir = cfg.resolved_samples_dir / "studio"
        studio_dir.mkdir(parents=True, exist_ok=True)
        fname = f"ponte_selftest_hp_{m_code.lower().replace('-', '_')}_{uuid.uuid4().hex[:6]}.wav"
        wav_path = studio_dir / fname
        save_wav(wav_path, synth.audio, synth.sample_rate)

        ok_play, dev_used = (True, req.listen_device or "динамики")
        if warmup_tts:
            ok_play, dev_used = await asyncio.to_thread(
                play_wav_to_personal_output, wav_path, req.listen_device
            )
        return {
            "ok": ok_play,
            "device_used": dev_used,
            "text": phrase,
            "audio_url": f"/api/audio/studio/{fname}",
        }

    @app.post("/api/ponte/selftest/blackhole")
    async def api_ponte_selftest_blackhole(req: PonteSelftestBlackholeRequest) -> dict[str, Any]:
        try:
            p_code = get_language_profile(req.partner_lang).code
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        phrase = SELFTEST_BLACKHOLE_PHRASES.get(p_code, SELFTEST_BLACKHOLE_PHRASES["EN"])
        synth = await _synthesize_with_fallback(req.provider, p_code, phrase)
        studio_dir = cfg.resolved_samples_dir / "studio"
        studio_dir.mkdir(parents=True, exist_ok=True)
        fname = f"ponte_selftest_bh_{p_code.lower().replace('-', '_')}_{uuid.uuid4().hex[:6]}.wav"
        wav_path = studio_dir / fname
        out_audio, out_sr = prepare_outgoing_call_audio(synth.audio, synth.sample_rate)
        save_wav(wav_path, out_audio, out_sr)

        sent_bh = True
        if warmup_tts:
            await asyncio.to_thread(route_call_input_to_blackhole, req.source_bundle_id)
            live_monitor.mark_outgoing_speech(synth.duration_s + 0.3)
            sent_bh = await asyncio.to_thread(play_wav_to_call_channel, wav_path)
        info = await asyncio.to_thread(inspect_ponte_and_audio_devices, req.source_bundle_id)
        return {
            "ok": sent_bh,
            "sent_to_blackhole": sent_bh,
            "blackhole_available": bool(info.get("blackhole_available")),
            "listener_status": info.get("listener_status"),
            "listener_detail": info.get("listener_detail"),
            "blackhole_input_running": bool(info.get("blackhole_input_running")),
            "text": phrase,
            "audio_url": f"/api/audio/studio/{fname}",
        }

    @app.post("/api/ponte/route-call-mic")
    async def api_ponte_route_call_mic(bundle_id: str | None = Query(default=None)) -> dict[str, Any]:
        return await asyncio.to_thread(route_call_input_to_blackhole, bundle_id)

    @app.post("/api/ponte/restore-mic")
    async def api_ponte_restore_mic() -> dict[str, Any]:
        restored = await asyncio.to_thread(restore_default_input_from_blackhole)
        info = await asyncio.to_thread(inspect_ponte_and_audio_devices)
        return {"ok": True, "restored": restored, "info": info}

    @app.post("/api/ponte/s2s/configure")
    async def api_ponte_s2s_configure(req: PonteS2SConfigureRequest) -> dict[str, Any]:
        import os
        from br_caller.cloud_autodetect import autodetect_and_verify_any_api_key, parse_pasted_api_input

        clean_key, _hint, clean_url = parse_pasted_api_input(req.api_key)
        _reject_env_control_chars(clean_key, clean_url, req.provider)

        dummy_sess = _get_or_create_ponte_session("s2s_probe", req.partner_lang, req.my_lang)
        try:
            detected = await autodetect_and_verify_any_api_key(
                req.api_key,
                explicit_provider=req.provider,
                settings=cfg,
                ponte_session=dummy_sess,
                live_monitor=live_monitor,
                skip_network_probe=bool(os.environ.get("PYTEST_CURRENT_TEST")),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Ошибка подключения облачного API: {exc}") from exc

        updates: dict[str, str] = {}
        if detected.provider == "cartesia":
            # Cartesia Sonic is a TTS voice accelerator — compose alongside existing Soniox/Groq/Local CT2!
            cfg.cartesia_api_key = detected.api_key
            updates["CARTESIA_API_KEY"] = detected.api_key
            if detected.model and detected.model != "auto":
                cfg.cartesia_voice_id = detected.model
                updates["CARTESIA_VOICE_ID"] = detected.model
        elif detected.provider == "soniox":
            cfg.soniox_api_key = detected.api_key
            cfg.cloud_s2s_provider = "soniox"
            cfg.cloud_s2s_transport = "soniox_rt"
            cfg.cloud_s2s_api_key = detected.api_key
            cfg.cloud_s2s_base_url = detected.base_url
            cfg.cloud_s2s_model = detected.model
            cfg.cloud_s2s_label = detected.label
            updates.update(
                {
                    "SONIOX_API_KEY": detected.api_key,
                    "CLOUD_S2S_PROVIDER": "soniox",
                    "CLOUD_S2S_TRANSPORT": "soniox_rt",
                    "CLOUD_S2S_API_KEY": detected.api_key,
                    "CLOUD_S2S_BASE_URL": detected.base_url,
                    "CLOUD_S2S_MODEL": detected.model,
                    "CLOUD_S2S_LABEL": detected.label,
                }
            )
        else:
            cfg.cloud_s2s_provider = detected.provider
            cfg.cloud_s2s_transport = detected.transport
            cfg.cloud_s2s_api_key = detected.api_key
            cfg.cloud_s2s_base_url = detected.base_url
            cfg.cloud_s2s_model = detected.model
            cfg.cloud_s2s_label = detected.label
            updates.update(
                {
                    "CLOUD_S2S_PROVIDER": detected.provider,
                    "CLOUD_S2S_TRANSPORT": detected.transport,
                    "CLOUD_S2S_API_KEY": detected.api_key,
                    "CLOUD_S2S_BASE_URL": detected.base_url,
                    "CLOUD_S2S_MODEL": detected.model,
                    "CLOUD_S2S_LABEL": detected.label,
                }
            )
            if detected.provider == "openai":
                cfg.openai_api_key = detected.api_key
                updates["OPENAI_API_KEY"] = detected.api_key
            elif detected.provider == "gemini":
                cfg.gemini_api_key = detected.api_key
                updates["GEMINI_API_KEY"] = detected.api_key
            elif detected.provider == "anthropic":
                cfg.anthropic_api_key = detected.api_key
                updates["ANTHROPIC_API_KEY"] = detected.api_key

        env_path = cfg.project_root / ".env"
        existing_lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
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

        # Gently free ~4.5 GB of local Ollama swap RAM once a cloud key is active (without touching saved Ollama config!)
        if cfg.llm_provider == "ollama" and not os.environ.get("PYTEST_CURRENT_TEST"):
            async def _release_ollama_vram() -> None:
                try:
                    import httpx

                    ollama_root = cfg.ollama_base_url.rstrip("/").removesuffix("/v1")
                    async with httpx.AsyncClient(timeout=4.0) as hc:
                        await hc.post(
                            f"{ollama_root}/api/generate",
                            json={"model": cfg.llm_model, "keep_alive": 0},
                        )
                except Exception:
                    pass

            asyncio.create_task(_release_ollama_vram())

        from br_caller.cloud_autodetect import resolve_effective_cloud_config

        eff_after = resolve_effective_cloud_config(cfg)
        return {
            "ok": True,
            "provider": detected.provider,
            "transport": detected.transport,
            "model": detected.model,
            "label": eff_after.label if eff_after else detected.label,
            "has_soniox_key": bool(cfg.soniox_api_key.strip()),
            "has_cartesia_key": bool(cfg.cartesia_api_key.strip()),
            "cloud_s2s_ready": True,
        }

    @app.delete("/api/ponte/s2s/configure")
    async def api_ponte_s2s_disconnect() -> dict[str, Any]:
        cfg.cloud_s2s_provider = ""
        cfg.cloud_s2s_transport = ""
        cfg.cloud_s2s_api_key = ""
        cfg.cloud_s2s_base_url = ""
        cfg.cloud_s2s_model = ""
        cfg.cloud_s2s_label = ""
        cfg.soniox_api_key = ""
        cfg.cartesia_api_key = ""
        cfg.openai_api_key = ""
        cfg.gemini_api_key = ""
        env_path = cfg.project_root / ".env"
        if env_path.exists():
            clear_keys = {
                "CLOUD_S2S_PROVIDER",
                "CLOUD_S2S_TRANSPORT",
                "CLOUD_S2S_API_KEY",
                "CLOUD_S2S_BASE_URL",
                "CLOUD_S2S_MODEL",
                "CLOUD_S2S_LABEL",
                "SONIOX_API_KEY",
                "CARTESIA_API_KEY",
                "CARTESIA_VOICE_ID",
                "OPENAI_API_KEY",
                "GEMINI_API_KEY",
            }
            kept = [
                ln
                for ln in env_path.read_text(encoding="utf-8").splitlines()
                if not (ln.strip() and not ln.strip().startswith("#") and "=" in ln and ln.split("=", 1)[0].strip() in clear_keys)
            ]
            env_path.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")
        return {"ok": True, "cloud_s2s_ready": False}

    @app.post("/api/ponte/launch")
    async def api_ponte_launch() -> dict[str, Any]:
        try:
            return await asyncio.to_thread(launch_ponte_app)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Не удалось открыть Ponte.app: {exc}")

    send_to_blackhole_live: dict[str, bool] = {"enabled": True}

    async def _synthesize_with_fallback(provider_name: str, lang_code: str, text: str):
        try:
            provider = await get_cached_tts(provider_name, lang_code)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        try:
            return await provider.synthesize_async(text)
        except Exception as exc:
            if provider_name.strip().lower() != "kokoro":
                logger.warning(f"TTS provider '{provider_name}' failed ({exc}); falling back to 'kokoro'")
                fb = await get_cached_tts("kokoro", lang_code)
                return await fb.synthesize_async(text)
            raise

    @app.post("/api/ponte/greet")
    async def api_ponte_greet(req: PonteGreetRequest) -> dict[str, Any]:
        sess = _get_or_create_ponte_session(req.session_id, req.partner_lang, req.my_lang)
        greeting = GREETINGS_BY_LANG.get(sess.partner_lang, GREETINGS_BY_LANG["PT-BR"])
        synth = await _synthesize_with_fallback(req.provider, sess.partner_lang, greeting)

        studio_dir = cfg.resolved_samples_dir / "studio"
        studio_dir.mkdir(parents=True, exist_ok=True)
        fname = f"ponte_greet_{sess.partner_lang.lower().replace('-', '_')}_{uuid.uuid4().hex[:6]}.wav"
        wav_path = studio_dir / fname
        save_wav(wav_path, synth.audio, synth.sample_rate)

        sent_bh = False
        if req.send_to_blackhole:
            live_monitor.mark_outgoing_speech(synth.duration_s)
            sent_bh = await asyncio.to_thread(play_wav_to_call_channel, wav_path)
        elif warmup_tts:
            # Also play preview on personal headphones when macOS default output is BlackHole 2ch
            live_monitor.mark_personal_speech(synth.duration_s)
            asyncio.create_task(
                asyncio.to_thread(play_wav_to_personal_output, wav_path, live_monitor.listen_device)
            )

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
        direct = (req.exact_partner_text or "").strip()
        thought = (req.user_thought or "").strip()
        if not direct and not thought:
            raise HTTPException(status_code=400, detail="Пустая реплика для озвучивания.")

        if req.from_auto_mic and thought:
            if not has_expected_language_script(thought, sess.my_lang):
                logger.info(f"Auto-mic dropped foreign-script room bleed ({sess.my_lang}): {thought!r}")
                return {
                    "session_id": sess.session_id,
                    "skipped_echo": True,
                    "original_thought": thought,
                    "spoken_text": "",
                    "audio_url": None,
                    "sent_to_blackhole": False,
                    "turns": sess.turns,
                    "camera_cue_partner": sess.camera_cue_partner,
                    "camera_cue_native": sess.camera_cue_native,
                    "essence_bullets": sess.essence_bullets,
                    "suggestions": sess.suggested_replies,
                }
            recent_in_native = [txt for ts, txt in sess.recent_incoming_native if (time.monotonic() - ts) < 18.0]
            recent_in_orig = [txt for ts, txt in sess.recent_incoming_original if (time.monotonic() - ts) < 18.0]
            if is_text_echo_match(thought, recent_in_native + recent_in_orig, threshold=0.44):
                logger.info(f"Auto-mic blocked loudspeaker echo of incoming translation: {thought!r}")
                return {
                    "session_id": sess.session_id,
                    "skipped_echo": True,
                    "original_thought": thought,
                    "spoken_text": "",
                    "audio_url": None,
                    "sent_to_blackhole": False,
                    "turns": sess.turns,
                    "camera_cue_partner": sess.camera_cue_partner,
                    "camera_cue_native": sess.camera_cue_native,
                    "essence_bullets": sess.essence_bullets,
                    "suggestions": sess.suggested_replies,
                }

        if direct:
            spoken = direct
        else:
            try:
                spoken = await humanize_and_translate_outgoing(
                    cfg,
                    user_thought=thought,
                    target_lang=sess.partner_lang,
                    history=sess.turns,
                )
            except Exception as exc:
                logger.warning(f"Outgoing translation LLM failed: {exc}")
                raise HTTPException(
                    status_code=502,
                    detail=f"LLM-модель ({cfg.llm_provider}/{cfg.llm_model}) недоступна для перевода: {exc}",
                ) from exc
        synth = await _synthesize_with_fallback(req.provider, sess.partner_lang, spoken)

        studio_dir = cfg.resolved_samples_dir / "studio"
        studio_dir.mkdir(parents=True, exist_ok=True)
        fname = f"ponte_out_{sess.partner_lang.lower().replace('-', '_')}_{uuid.uuid4().hex[:6]}.wav"
        wav_path = studio_dir / fname
        if req.send_to_blackhole:
            out_audio, out_sr = prepare_outgoing_call_audio(synth.audio, synth.sample_rate)
            save_wav(wav_path, out_audio, out_sr)
        else:
            save_wav(wav_path, synth.audio, synth.sample_rate)

        sent_bh = False
        if req.send_to_blackhole:
            sess.recent_outgoing_partner.append((time.monotonic(), spoken))
            live_monitor.mark_outgoing_speech(synth.duration_s + 0.3)
            sent_bh, _ = await asyncio.to_thread(GLOBAL_BH_RING.push_pcm, synth.audio, synth.sample_rate)
            if not sent_bh:
                sent_bh = await asyncio.to_thread(play_wav_to_call_channel, wav_path)
        elif warmup_tts:
            live_monitor.mark_personal_speech(synth.duration_s)
            asyncio.create_task(
                asyncio.to_thread(play_wav_to_personal_output, wav_path, live_monitor.listen_device)
            )

        sess.turns.append(
            {
                "role": "me",
                "original": thought or "Суфлёр у камеры",
                "text": spoken,
                "lang": sess.partner_lang,
                "audio_url": f"/api/audio/studio/{fname}",
                "channel": "BlackHole 2ch → Звонок" if sent_bh else "Плеер",
            }
        )
        return {
            "session_id": sess.session_id,
            "original_thought": thought or spoken,
            "spoken_text": spoken,
            "audio_url": f"/api/audio/studio/{fname}",
            "sent_to_blackhole": sent_bh,
            "turns": sess.turns,
            "camera_cue_partner": sess.camera_cue_partner,
            "camera_cue_native": sess.camera_cue_native,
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
        interview_mode: bool = False,
        interview_focus: str = "asic_fpga",
    ) -> dict[str, Any]:
        sess.interview_mode = interview_mode
        sess.interview_focus = interview_focus or sess.interview_focus
        if warmup_tts:
            analysis = await fast_translate_incoming(
                cfg,
                partner_text=partner_text,
                partner_lang=sess.partner_lang,
                my_lang=sess.my_lang,
            )
        else:
            analysis = await translate_incoming_and_suggest_replies(
                cfg,
                partner_text=partner_text,
                partner_lang=sess.partner_lang,
                my_lang=sess.my_lang,
                history=sess.turns,
                interview_mode=sess.interview_mode,
                interview_focus=sess.interview_focus,
            )
        is_degraded = bool(analysis.get("degraded"))
        should_voice = bool(speak_incoming and not is_degraded and analysis["translation"].strip())

        # Append subtitle IMMEDIATELY (~0.35s) so UI and personal Russian audio never wait on Co-Pilot JSON!
        sess.recent_incoming_original.append((time.monotonic(), partner_text.strip()))
        sess.recent_incoming_native.append((time.monotonic(), str(analysis["translation"]).strip()))
        if should_voice:
            # Immediately reserve personal speaker window so auto-mic cannot race before TTS finishes!
            live_monitor.mark_personal_speech(max(1.8, len(str(analysis["translation"])) * 0.075))

        turn_entry: dict[str, Any] = {
            "role": "partner",
            "original": partner_text.strip(),
            "text": analysis["translation"],
            "lang": sess.partner_lang,
            "audio_url": None,
            "degraded": is_degraded,
            "channel": f"Наушники ({listen_device or 'динамики'})" if should_voice else "Субтитры",
        }
        sess.turns.append(turn_entry)
        if not warmup_tts:
            if not is_degraded:
                sess.camera_cue_partner = str(analysis.get("camera_cue_partner") or "")
                sess.camera_cue_native = str(analysis.get("camera_cue_native") or "")
                if analysis.get("essence_bullets"):
                    sess.essence_bullets = analysis["essence_bullets"]
                sess.suggested_replies = analysis.get("suggestions") or []
            else:
                sess.camera_cue_partner = ""
                sess.camera_cue_native = ""
                sess.suggested_replies = []
        elif not is_degraded and sess.interview_mode and len(partner_text.strip()) >= 12:
            async def _enrich_copilot_bg() -> None:
                try:
                    rich = await translate_incoming_and_suggest_replies(
                        cfg,
                        partner_text=partner_text,
                        partner_lang=sess.partner_lang,
                        my_lang=sess.my_lang,
                        history=sess.turns,
                        interview_mode=sess.interview_mode,
                        interview_focus=sess.interview_focus,
                    )
                    if not rich.get("degraded"):
                        sess.camera_cue_partner = str(rich.get("camera_cue_partner") or "")
                        sess.camera_cue_native = str(rich.get("camera_cue_native") or "")
                        if rich.get("essence_bullets"):
                            sess.essence_bullets = rich["essence_bullets"]
                        sess.suggested_replies = rich.get("suggestions") or []
                except Exception as exc:
                    logger.debug(f"Background Co-Pilot cue enrichment skipped: {exc}")

            asyncio.create_task(_enrich_copilot_bg())

        if should_voice:
            translation_text = analysis["translation"]
            target_my_lang = sess.my_lang

            async def _synth_and_play_personal_bg() -> None:
                try:
                    import os as _os

                    in_audio = None
                    in_sr = 24000
                    if cfg.cartesia_api_key.strip() and not _os.environ.get("PYTEST_CURRENT_TEST"):
                        try:
                            from br_caller.tts.cartesia_provider import get_shared_cartesia_streamer

                            c_st = get_shared_cartesia_streamer(cfg.cartesia_api_key, cfg.cartesia_voice_id)
                            c_arr, c_sr, _ = await c_st.synthesize_stream(translation_text, lang_code=target_my_lang)
                            if c_arr.size > 0:
                                in_audio, in_sr = c_arr, c_sr
                        except Exception as c_exc:
                            logger.debug(f"Personal Cartesia TTS fallback to Kokoro: {c_exc}")

                    if in_audio is None:
                        in_tts = await get_cached_tts("kokoro", target_my_lang)
                        in_synth = await in_tts.synthesize_async(translation_text)
                        in_audio, in_sr = in_synth.audio, in_synth.sample_rate

                    in_duration_s = float(len(in_audio)) / float(in_sr) if in_sr > 0 else 0.0
                    studio_dir = cfg.resolved_samples_dir / "studio"
                    studio_dir.mkdir(parents=True, exist_ok=True)
                    in_fname = f"ponte_in_{target_my_lang.lower().replace('-', '_')}_{uuid.uuid4().hex[:6]}.wav"
                    in_wav = studio_dir / in_fname
                    save_wav(in_wav, in_audio, in_sr)
                    turn_entry["audio_url"] = f"/api/audio/studio/{in_fname}"

                    if in_duration_s > 0:
                        live_monitor.mark_personal_speech(in_duration_s)
                        if live_monitor.running and live_monitor.source_bundle_id == "system":
                            live_monitor.mark_outgoing_speech(in_duration_s)

                    ok_play, dev_used = await asyncio.to_thread(
                        play_wav_to_personal_output, in_wav, listen_device
                    )
                    if ok_play:
                        turn_entry["channel"] = f"Наушники ({dev_used})"
                except Exception as exc:
                    logger.warning(f"Incoming personal headphone TTS/playback failed: {exc}")

            asyncio.create_task(_synth_and_play_personal_bg())

        return {
            "session_id": sess.session_id,
            "partner_original": partner_text.strip(),
            "translation": analysis["translation"],
            "degraded": is_degraded,
            "llm_error": analysis.get("llm_error"),
            "camera_cue_partner": sess.camera_cue_partner,
            "camera_cue_native": sess.camera_cue_native,
            "incoming_audio_url": turn_entry["audio_url"],
            "played_on_device": listen_device,
            "turns": sess.turns,
            "essence_bullets": sess.essence_bullets,
            "suggestions": sess.suggested_replies,
            "copilot_card": sess.latest_copilot_card,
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
            interview_mode=req.interview_mode,
            interview_focus=req.interview_focus,
        )

    @app.get("/api/ponte/session/{session_id}")
    async def api_ponte_get_session(session_id: str) -> dict[str, Any]:
        sid = sanitize_call_id(session_id)
        sess = ponte_sessions.get(sid)
        if sess is None:
            return {
                "session_id": sid,
                "turns": [],
                "camera_cue_partner": "",
                "camera_cue_native": "",
                "essence_bullets": [],
                "suggestions": [],
                "copilot_card": None,
                "live": live_monitor.get_state(),
            }
        return {
            "session_id": sess.session_id,
            "turns": sess.turns,
            "camera_cue_partner": sess.camera_cue_partner,
            "camera_cue_native": sess.camera_cue_native,
            "essence_bullets": sess.essence_bullets,
            "suggestions": sess.suggested_replies,
            "copilot_card": sess.latest_copilot_card,
            "live": live_monitor.get_state(),
        }

    @app.post("/api/ponte/live/start")
    async def api_ponte_live_start(req: PonteLiveStartRequest) -> dict[str, Any]:
        sess = _get_or_create_ponte_session(req.session_id, req.partner_lang, req.my_lang)
        sess.interview_mode = req.interview_mode
        sess.interview_focus = req.interview_focus
        send_to_blackhole_live["enabled"] = req.send_to_blackhole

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
            if sess.my_lang != sess.partner_lang and not has_expected_language_script(text, sess.partner_lang):
                logger.info(f"Incoming tap dropped own-language room bleed ({sess.partner_lang}): {text!r}")
                return False
            recent_out = [txt for ts, txt in sess.recent_outgoing_partner if (time.monotonic() - ts) < 18.0]
            if is_text_echo_match(text, recent_out, threshold=0.40):
                logger.info(f"Incoming tap blocked room echo of outgoing translation: {text!r}")
                return False
            await _process_incoming_partner_phrase(
                sess,
                text,
                speak_incoming=live_monitor.speak_incoming,
                listen_device=live_monitor.listen_device,
                tts_provider_name=live_monitor.tts_provider,
                interview_mode=live_monitor.interview_mode,
                interview_focus=live_monitor.interview_focus,
            )
            return True

        async def _handle_mic_utterance(audio_arr, sr: int) -> bool:
            from br_caller.stt.factory import LocalWhisperTranscriber

            m_prof = get_language_profile(sess.my_lang)
            transcriber = stt_holder.get(m_prof.whisper_lang)
            if transcriber is None:
                stt_cfg = cfg.model_copy(update={"stt_language": m_prof.whisper_lang})
                transcriber = LocalWhisperTranscriber(stt_cfg)
                stt_holder[m_prof.whisper_lang] = transcriber
            user_text = (await asyncio.to_thread(transcriber.transcribe_array, audio_arr, sr)).strip()
            if is_likely_whisper_hallucination(user_text) or len(user_text) < 3:
                return False
            logger.info(f"Live outgoing mic recognized ({sess.my_lang}): {user_text}")
            spoken = await humanize_and_translate_outgoing(
                cfg,
                user_thought=user_text,
                target_lang=sess.partner_lang,
                history=sess.turns,
            )
            if not spoken.strip():
                return False
            synth = await _synthesize_with_fallback(live_monitor.tts_provider, sess.partner_lang, spoken)
            studio_dir = cfg.resolved_samples_dir / "studio"
            studio_dir.mkdir(parents=True, exist_ok=True)
            fname = f"ponte_mic_{sess.partner_lang.lower().replace('-', '_')}_{uuid.uuid4().hex[:6]}.wav"
            wav_path = studio_dir / fname
            if send_to_blackhole_live["enabled"]:
                out_audio, out_sr = prepare_outgoing_call_audio(synth.audio, synth.sample_rate)
                save_wav(wav_path, out_audio, out_sr)
            else:
                save_wav(wav_path, synth.audio, synth.sample_rate)

            sent_bh = False
            if send_to_blackhole_live["enabled"]:
                live_monitor.mark_outgoing_speech(synth.duration_s + 0.3)
                sent_bh = await asyncio.to_thread(play_wav_to_call_channel, wav_path)
            else:
                live_monitor.mark_personal_speech(synth.duration_s)
                await asyncio.to_thread(
                    play_wav_to_personal_output, wav_path, live_monitor.listen_device
                )

            sess.turns.append(
                {
                    "role": "me",
                    "original": user_text,
                    "text": spoken,
                    "lang": sess.partner_lang,
                    "audio_url": f"/api/audio/studio/{fname}",
                    "channel": "BlackHole 2ch → Звонок" if sent_bh else "Плеер",
                }
            )
            return True

        if send_to_blackhole_live["enabled"]:
            await asyncio.to_thread(route_call_input_to_blackhole, req.source_bundle_id)

        try:
            state = await live_monitor.start(
                session_id=sess.session_id,
                source_bundle_id=req.source_bundle_id,
                source_label=req.source_label,
                my_lang=sess.my_lang,
                partner_lang=sess.partner_lang,
                tts_provider=req.provider,
                listen_device=req.listen_device,
                mic_device=req.mic_device,
                auto_mic=req.auto_mic,
                speak_incoming=req.speak_incoming,
                mute_original=req.mute_original,
                interview_mode=req.interview_mode,
                interview_focus=req.interview_focus,
                chunk_seconds=req.chunk_seconds,
                on_captured_wav=_handle_tapped_wav,
                on_captured_mic_audio=None,
            )
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc))

        return {
            "session_id": sess.session_id,
            "live": state,
            "turns": sess.turns,
            "camera_cue_partner": sess.camera_cue_partner,
            "camera_cue_native": sess.camera_cue_native,
            "essence_bullets": sess.essence_bullets,
            "suggestions": sess.suggested_replies,
            "copilot_card": sess.latest_copilot_card,
        }

    @app.post("/api/ponte/live/stop")
    async def api_ponte_live_stop() -> dict[str, Any]:
        state = await live_monitor.stop()
        return {"live": state}

    @app.post("/api/ponte/live/update")
    async def api_ponte_live_update(req: PonteLiveUpdateRequest) -> dict[str, Any]:
        target_sid = req.session_id or live_monitor.session_id
        sess = ponte_sessions.get(sanitize_call_id(target_sid)) if target_sid else None
        if req.my_lang is not None:
            try:
                m_code = get_language_profile(req.my_lang).code
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            live_monitor.my_lang = m_code
            if sess is not None:
                sess.my_lang = m_code
        if req.partner_lang is not None:
            try:
                p_code = get_language_profile(req.partner_lang).code
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            live_monitor.partner_lang = p_code
            if sess is not None:
                sess.partner_lang = p_code
        if req.provider is not None:
            live_monitor.tts_provider = req.provider.strip().lower()
        if req.listen_device is not None:
            live_monitor.listen_device = req.listen_device.strip() or None
        if req.mic_device is not None:
            live_monitor.mic_device = req.mic_device.strip() or None
        if req.auto_mic is not None:
            live_monitor.auto_mic = req.auto_mic
        if req.send_to_blackhole is not None:
            send_to_blackhole_live["enabled"] = req.send_to_blackhole
            if req.send_to_blackhole:
                await asyncio.to_thread(route_call_input_to_blackhole, live_monitor.source_bundle_id)
            else:
                await asyncio.to_thread(restore_default_input_from_blackhole)
        if req.speak_incoming is not None:
            live_monitor.speak_incoming = req.speak_incoming
        if req.interview_mode is not None:
            live_monitor.interview_mode = req.interview_mode
            if sess is not None:
                sess.interview_mode = req.interview_mode
        if req.interview_focus is not None:
            live_monitor.interview_focus = req.interview_focus.strip() or "asic_fpga"
            if sess is not None:
                sess.interview_focus = live_monitor.interview_focus
        if req.chunk_seconds is not None:
            live_monitor.chunk_seconds = max(1.8, min(6.0, float(req.chunk_seconds)))
        return {"live": live_monitor.get_state()}

    @app.post("/api/ponte/copilot/solve")
    async def api_ponte_copilot_solve(req: PonteCopilotSolveRequest) -> dict[str, Any]:
        sess = _get_or_create_ponte_session(req.session_id, req.partner_lang, req.my_lang)
        sess.interview_mode = True
        sess.interview_focus = req.domain_focus
        try:
            card = await solve_interview_or_coding_task(
                cfg,
                problem_text=req.problem_text,
                domain_focus=req.domain_focus,
                partner_lang=sess.partner_lang,
                my_lang=sess.my_lang,
                history=sess.turns,
            )
        except CopilotLLMError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        sess.latest_copilot_card = card
        if card.get("spoken_pitch_partner"):
            sess.camera_cue_partner = str(card["spoken_pitch_partner"])
            sess.camera_cue_native = str(card.get("spoken_pitch_native") or "")
        return {
            "session_id": sess.session_id,
            "copilot_card": card,
            "camera_cue_partner": sess.camera_cue_partner,
            "camera_cue_native": sess.camera_cue_native,
            "focus_profiles": list(INTERVIEW_FOCUS_PROFILES.keys()),
        }

    @app.post("/api/ponte/copilot/screen")
    async def api_ponte_copilot_screen_capture(req: PonteCopilotScreenCaptureRequest) -> dict[str, Any]:
        sess = _get_or_create_ponte_session(req.session_id, req.partner_lang, req.my_lang)
        sess.interview_mode = True
        sess.interview_focus = req.domain_focus
        try:
            ocr_text = await asyncio.to_thread(extract_text_via_vision_ocr, None)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        combined = f"{req.extra_hint.strip()}\n\n{ocr_text}".strip() if req.extra_hint else ocr_text
        if not combined.strip():
            raise HTTPException(
                status_code=400,
                detail="На экране не удалось распознать текст задачи. Откройте условие задачи на экране или вставьте код вручную.",
            )
        try:
            card = await solve_interview_or_coding_task(
                cfg,
                problem_text=combined,
                domain_focus=req.domain_focus,
                partner_lang=sess.partner_lang,
                my_lang=sess.my_lang,
                history=sess.turns,
            )
        except CopilotLLMError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        sess.latest_copilot_card = card
        if card.get("spoken_pitch_partner"):
            sess.camera_cue_partner = str(card["spoken_pitch_partner"])
            sess.camera_cue_native = str(card.get("spoken_pitch_native") or "")
        return {
            "session_id": sess.session_id,
            "ocr_text": ocr_text,
            "copilot_card": card,
            "camera_cue_partner": sess.camera_cue_partner,
            "camera_cue_native": sess.camera_cue_native,
        }

    @app.post("/api/ponte/copilot/image")
    async def api_ponte_copilot_image_upload(
        file: UploadFile = File(...),
        session_id: str | None = Query(default=None),
        domain_focus: str = Query(default="asic_fpga"),
        partner_lang: str = Query(default="EN"),
        my_lang: str = Query(default="RU"),
    ) -> dict[str, Any]:
        raw = await file.read(MAX_UPLOAD_BYTES + 1)
        if not raw:
            raise HTTPException(status_code=400, detail="Пустой файл скриншота.")
        if len(raw) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="Скриншот превышает лимит 15 МБ.")
        sess = _get_or_create_ponte_session(session_id, partner_lang, my_lang)
        sess.interview_mode = True
        sess.interview_focus = domain_focus
        try:
            ocr_text = await asyncio.to_thread(
                extract_text_via_vision_ocr,
                raw,
                file.filename or "screenshot.png",
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not ocr_text.strip():
            raise HTTPException(status_code=400, detail="На скриншоте не найден читаемый текст или код.")
        try:
            card = await solve_interview_or_coding_task(
                cfg,
                problem_text=ocr_text,
                domain_focus=domain_focus,
                partner_lang=sess.partner_lang,
                my_lang=sess.my_lang,
                history=sess.turns,
            )
        except CopilotLLMError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        sess.latest_copilot_card = card
        if card.get("spoken_pitch_partner"):
            sess.camera_cue_partner = str(card["spoken_pitch_partner"])
            sess.camera_cue_native = str(card.get("spoken_pitch_native") or "")
        return {
            "session_id": sess.session_id,
            "ocr_text": ocr_text,
            "copilot_card": card,
            "camera_cue_partner": sess.camera_cue_partner,
            "camera_cue_native": sess.camera_cue_native,
        }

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
        raw = await file.read(MAX_UPLOAD_BYTES + 1)
        if not raw:
            raise HTTPException(status_code=400, detail="Пустой аудиофайл.")
        if len(raw) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="Аудиофайл превышает лимит 15 МБ.")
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
            text = (await asyncio.to_thread(transcriber.transcribe_array, audio_arr, sr)).strip()
            if is_likely_whisper_hallucination(text):
                text = ""
        except Exception as exc:
            logger.exception(f"STT dictation failed: {exc}")
            raise HTTPException(status_code=400, detail=f"Ошибка распознавания речи: {exc}")
        return {"text": text, "language": profile.code}

    @app.websocket("/ws/ponte/stream")
    async def ws_ponte_simultaneous_stream(
        websocket: WebSocket,
        mode: str = Query(default="wait3"),
        session_id: str | None = Query(default=None),
        my_lang: str = Query(default="RU"),
        partner_lang: str = Query(default="EN"),
        provider: str = Query(default="kokoro"),
        send_to_blackhole: bool = Query(default=True),
    ) -> None:
        host_hdr = (websocket.headers.get("host") or "").split(":")[0].lower()
        if host_hdr and host_hdr not in LOCAL_ALLOWED_HOSTS:
            await websocket.close(code=1008)
            return
        await websocket.accept()
        sess = _get_or_create_ponte_session(session_id, partner_lang, my_lang)

        def _get_transcriber_for_lang(whisper_lang: str):
            tr = stt_holder.get(whisper_lang)
            if tr is None:
                from br_caller.stt.factory import LocalWhisperTranscriber

                stt_cfg = cfg.model_copy(update={"stt_language": whisper_lang})
                tr = LocalWhisperTranscriber(stt_cfg)
                stt_holder[whisper_lang] = tr
            return tr

        ws_send_lock = asyncio.Lock()

        async def _emit_ws(payload: dict[str, Any]) -> None:
            async with ws_send_lock:
                try:
                    await websocket.send_json({"session_id": sess.session_id, **payload})
                except Exception:
                    pass

        stream_mode = mode.strip().lower()
        wait3_engine: SimultaneousWait3Session | None = None
        cloud_engine: CloudRealtimeS2SSession | None = None
        soniox_engine: Any = None

        try:
            if send_to_blackhole:
                await asyncio.to_thread(route_call_input_to_blackhole, live_monitor.source_bundle_id)

            if stream_mode == "cloud_s2s":
                import os as _os
                from br_caller.cloud_autodetect import resolve_effective_cloud_config

                eff_cloud = resolve_effective_cloud_config(cfg)
                if eff_cloud is None:
                    raise RuntimeError("Сначала вставьте API-ключ любого облачного провайдера.")

                if eff_cloud.transport == "soniox_rt":
                    if _os.environ.get("PYTEST_CURRENT_TEST"):
                        await _emit_ws(
                            {
                                "type": "ready",
                                "mode": "cloud_s2s",
                                "provider": "soniox",
                                "transport": "soniox_rt",
                                "label": eff_cloud.label,
                            }
                        )
                    else:
                        from br_caller.soniox_stream import SonioxRealtimeSession

                        soniox_engine = SonioxRealtimeSession(
                            api_key=eff_cloud.api_key,
                            settings=cfg,
                            ponte_session=sess,
                            live_monitor=live_monitor,
                            synthesize_fn=_synthesize_with_fallback,
                            send_to_blackhole=send_to_blackhole,
                            on_event=_emit_ws,
                        )
                        s_lbl = await soniox_engine.start()
                        await _emit_ws(
                            {
                                "type": "ready",
                                "mode": "cloud_s2s",
                                "provider": "soniox",
                                "transport": "soniox_rt",
                                "label": s_lbl,
                            }
                        )
                elif eff_cloud.transport == "cartesia_tts":
                    wait3_engine = SimultaneousWait3Session(
                        settings=cfg,
                        ponte_session=sess,
                        live_monitor=live_monitor,
                        get_transcriber=_get_transcriber_for_lang,
                        synthesize_fn=_synthesize_with_fallback,
                        tts_provider_name=provider,
                        send_to_blackhole=send_to_blackhole,
                        on_event=_emit_ws,
                        use_cloud_turbo=False,
                        channel_label="⚡ CT2 + Cartesia Sonic → Meet",
                    )
                    await _emit_ws(
                        {
                            "type": "ready",
                            "mode": "cloud_s2s",
                            "provider": "cartesia",
                            "transport": "cartesia_tts",
                            "label": eff_cloud.label,
                        }
                    )
                elif eff_cloud.transport in ("openai_realtime", "gemini_live"):
                    try:
                        cloud_engine = CloudRealtimeS2SSession(
                            settings=cfg,
                            ponte_session=sess,
                            live_monitor=live_monitor,
                            send_to_blackhole=send_to_blackhole,
                            on_event=_emit_ws,
                        )
                        label = await cloud_engine.start()
                        await _emit_ws(
                            {
                                "type": "ready",
                                "mode": "cloud_s2s",
                                "provider": eff_cloud.provider,
                                "transport": eff_cloud.transport,
                                "label": label,
                            }
                        )
                    except Exception as ws_exc:
                        logger.warning(f"Native WS S2S unavailable ({ws_exc}); using Cloud Turbo streaming fallback")
                        if cloud_engine is not None:
                            await cloud_engine.close()
                            cloud_engine = None
                        wait3_engine = SimultaneousWait3Session(
                            settings=cfg,
                            ponte_session=sess,
                            live_monitor=live_monitor,
                            get_transcriber=_get_transcriber_for_lang,
                            synthesize_fn=_synthesize_with_fallback,
                            tts_provider_name=provider,
                            send_to_blackhole=send_to_blackhole,
                            on_event=_emit_ws,
                            use_cloud_turbo=True,
                            channel_label=f"⚡ {eff_cloud.label} → Meet",
                        )
                        await _emit_ws(
                            {
                                "type": "ready",
                                "mode": "cloud_s2s",
                                "provider": eff_cloud.provider,
                                "transport": "cloud_turbo",
                                "label": eff_cloud.label,
                            }
                        )
                else:
                    wait3_engine = SimultaneousWait3Session(
                        settings=cfg,
                        ponte_session=sess,
                        live_monitor=live_monitor,
                        get_transcriber=_get_transcriber_for_lang,
                        synthesize_fn=_synthesize_with_fallback,
                        tts_provider_name=provider,
                        send_to_blackhole=send_to_blackhole,
                        on_event=_emit_ws,
                        use_cloud_turbo=True,
                        channel_label=f"⚡ {eff_cloud.label} → Meet",
                    )
                    await _emit_ws(
                        {
                            "type": "ready",
                            "mode": "cloud_s2s",
                            "provider": eff_cloud.provider,
                            "transport": eff_cloud.transport,
                            "label": eff_cloud.label,
                        }
                    )
            else:
                wait3_engine = SimultaneousWait3Session(
                    settings=cfg,
                    ponte_session=sess,
                    live_monitor=live_monitor,
                    get_transcriber=_get_transcriber_for_lang,
                    synthesize_fn=_synthesize_with_fallback,
                    tts_provider_name=provider,
                    send_to_blackhole=send_to_blackhole,
                    on_event=_emit_ws,
                    channel_label="⚡ CT2 Wait-3 → Meet" if send_to_blackhole else "⚡ CT2 Wait-3",
                )
                await _emit_ws(
                    {
                        "type": "ready",
                        "mode": "wait3",
                        "label": "Локальный CTranslate2 int8 (~0.18 с)",
                    }
                )

            while True:
                msg = await websocket.receive()
                if msg.get("type") == "websocket.disconnect":
                    break
                if msg.get("bytes"):
                    pcm = msg["bytes"]
                    if soniox_engine is not None:
                        await soniox_engine.feed_pcm16_16k(pcm)
                    elif cloud_engine is not None:
                        await cloud_engine.feed_pcm16_16k(pcm)
                    elif wait3_engine is not None:
                        await wait3_engine.feed_pcm16_16k(pcm)
                elif msg.get("text"):
                    try:
                        ctrl = json.loads(msg["text"])
                    except Exception:
                        continue
                    if ctrl.get("type") == "clear":
                        GLOBAL_BH_RING.clear()
                    elif ctrl.get("type") == "config":
                        if ctrl.get("my_lang"):
                            sess.my_lang = get_language_profile(str(ctrl["my_lang"])).code
                        if ctrl.get("partner_lang"):
                            sess.partner_lang = get_language_profile(str(ctrl["partner_lang"])).code
        except WebSocketDisconnect:
            pass
        except Exception as exc:
            logger.warning(f"Simultaneous stream WS error ({stream_mode}): {exc}")
            await _emit_ws({"type": "error", "detail": str(exc)})
        finally:
            if wait3_engine is not None:
                wait3_engine.close()
            if cloud_engine is not None:
                await cloud_engine.close()
            if soniox_engine is not None:
                await soniox_engine.close()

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
