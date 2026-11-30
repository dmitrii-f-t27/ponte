"""Real-time Pipecat 1.17 voice pipeline for Twilio Media Streams outbound calls."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

from fastapi import WebSocket
from loguru import logger
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams
from pipecat.frames.frames import (
    EndFrame,
    FunctionCallResultProperties,
    OutputDTMFUrgentFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineParams, PipelineTask
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import (
    LLMContextAggregatorPair,
    LLMUserAggregatorParams,
)
from pipecat.processors.audio.audio_buffer_processor import AudioBufferProcessor
from pipecat.runner.utils import parse_telephony_websocket
from pipecat.serializers.twilio import TwilioFrameSerializer
from pipecat.services.llm_service import FunctionCallParams
from pipecat.transports.websocket.fastapi import (
    FastAPIWebsocketParams,
    FastAPIWebsocketTransport,
)

from br_caller.config import Settings
from br_caller.dtmf import CHAR_TO_KEYPAD, format_dtmf_log, normalize_dtmf_digits
from br_caller.languages import build_multilingual_caller_prompt, get_language_profile
from br_caller.llm import build_caller_tools_schema, create_pipecat_llm_service
from br_caller.pipeline.transcript_tap import AgentTranscriptTap, CalleeTranscriptTap
from br_caller.storage import CallRecord, CallStorage
from br_caller.stt import create_pipecat_stt_service
from br_caller.summarizer import summarize_call
from br_caller.telephony.call_registry import CallContextSpec, CallRegistry
from br_caller.tts import TTSProvider, create_tts_provider
from br_caller.tts.pipecat_adapter import PluggablePipecatTTSService


async def run_twilio_voice_session(
    websocket: WebSocket,
    *,
    settings: Settings,
    call_id_hint: str | None = None,
    tts_provider: TTSProvider | None = None,
    storage: CallStorage | None = None,
    registry: CallRegistry | None = None,
) -> CallRecord:
    """Handle one live Twilio Media Streams WebSocket session end-to-end.

    Pipeline flow:
      Twilio 8kHz u-law -> FastAPIWebsocketTransport -> Whisper STT (pt-BR)
      -> CalleeTranscriptTap -> LLMUserAggregator (Silero VAD + barge-in)
      -> LLM (with press_dtmf & end_call tools) -> AgentTranscriptTap
      -> Pluggable Local TTS (Kokoro / Chatterbox MLX / Qwen3 MLX)
      -> FastAPIWebsocketTransport (Twilio 8kHz u-law + in-band DTMF)
      -> AudioBufferProcessor (stereo WAV recording) -> LLMAssistantAggregator
    """
    call_storage = storage or CallStorage(settings.resolved_calls_dir)
    call_registry = registry or CallRegistry(settings.resolved_calls_dir)

    transport_type, call_data = await parse_telephony_websocket(websocket)
    logger.info(
        f"Telephony WebSocket connected: provider={transport_type}, "
        f"stream_id={call_data.stream_id}, twilio_call_sid={call_data.call_id}"
    )

    custom_params: dict[str, Any] = dict(call_data.body or {})
    resolved_call_id = (
        custom_params.get("call_id")
        or call_id_hint
        or call_data.call_id
        or call_registry.generate_call_id("ws")
    )

    spec: CallContextSpec | None = call_registry.get(str(resolved_call_id))
    lang_code = spec.language if spec is not None else str(custom_params.get("language") or "PT-BR")
    lang_profile = get_language_profile(lang_code)
    goal = (
        spec.goal
        if spec is not None
        else str(custom_params.get("goal") or lang_profile.default_goal)
    )
    caller_name = spec.caller_name if spec is not None else lang_profile.default_caller_name
    target_name = spec.target_name if spec is not None else custom_params.get("target_name")
    extra_context = spec.extra_context if spec is not None else None
    to_number = spec.to_number if spec is not None else ""
    chosen_tts_name = (spec.tts_provider if spec and spec.tts_provider else None) or (
        tts_provider.name if tts_provider else settings.tts_provider
    )

    record = CallRecord(
        call_id=str(resolved_call_id),
        mode="twilio",
        to_number=to_number,
        from_number=settings.twilio_from_number,
        twilio_call_sid=call_data.call_id or (spec.twilio_call_sid if spec else None),
        twilio_stream_sid=call_data.stream_id,
        goal=goal,
        caller_name=caller_name,
        tts_provider=chosen_tts_name,
        stt_provider=settings.stt_provider,
        llm_provider=settings.llm_provider,
        llm_model=settings.llm_model,
        status="in-progress",
    )

    # Save initial metadata immediately so operators can monitor active calls
    call_storage.save_call(record)

    serializer = TwilioFrameSerializer(
        stream_sid=call_data.stream_id,
        call_sid=call_data.call_id,
        account_sid=settings.twilio_account_sid or None,
        auth_token=settings.twilio_auth_token or None,
        params=TwilioFrameSerializer.InputParams(
            twilio_sample_rate=8000,
            sample_rate=16000,
            auto_hang_up=bool(settings.twilio_account_sid and settings.twilio_auth_token),
        ),
    )

    transport = FastAPIWebsocketTransport(
        websocket=websocket,
        params=FastAPIWebsocketParams(
            audio_in_enabled=True,
            audio_out_enabled=True,
            add_wav_header=False,
            serializer=serializer,
        ),
    )

    provider = (
        tts_provider
        if (tts_provider is not None and lang_profile.code == "PT-BR" and chosen_tts_name == tts_provider.name)
        else create_tts_provider(settings, provider=chosen_tts_name, language=lang_profile.code)
    )
    await asyncio.to_thread(provider.warmup)

    call_settings = settings.model_copy(update={"stt_language": lang_profile.whisper_lang})
    stt = create_pipecat_stt_service(call_settings)
    llm = create_pipecat_llm_service(settings)
    tts = PluggablePipecatTTSService(provider)

    system_prompt = build_multilingual_caller_prompt(
        lang=lang_profile.code,
        goal=goal,
        caller_name=caller_name,
        target_name=target_name,
        extra_context=extra_context,
    )
    tools = build_caller_tools_schema()
    context = LLMContext(
        messages=[{"role": "system", "content": system_prompt}],
        tools=tools,
    )

    vad = SileroVADAnalyzer(
        sample_rate=16000,
        params=VADParams(
            confidence=settings.vad_confidence,
            start_secs=settings.vad_start_secs,
            stop_secs=settings.vad_stop_secs,
            min_volume=settings.vad_min_volume,
        ),
    )
    context_aggregator = LLMContextAggregatorPair(
        context,
        user_params=LLMUserAggregatorParams(vad_analyzer=vad),
    )

    callee_tap = CalleeTranscriptTap(record)
    agent_tap = AgentTranscriptTap(record)
    audiobuffer = AudioBufferProcessor(
        sample_rate=16000,
        num_channels=2,
        buffer_size=0,
        auto_start_recording=True,
    )

    @audiobuffer.event_handler("on_audio_data")
    async def on_audio_data(
        _processor: AudioBufferProcessor,
        audio: bytes,
        sample_rate: int,
        num_channels: int,
    ) -> None:
        if not audio:
            return
        wav_path = call_storage.save_recording_pcm16(
            record.call_id,
            audio,
            sample_rate=sample_rate,
            num_channels=num_channels,
        )
        record.recording_path = str(wav_path)
        logger.info(
            f"[{record.call_id}] Saved stereo recording ({len(audio)} bytes, "
            f"{sample_rate} Hz, {num_channels}ch) -> {wav_path}"
        )

    pipeline = Pipeline(
        [
            transport.input(),
            stt,
            callee_tap,
            context_aggregator.user(),
            llm,
            agent_tap,
            tts,
            transport.output(),
            audiobuffer,
            context_aggregator.assistant(),
        ]
    )

    task = PipelineTask(
        pipeline,
        params=PipelineParams(
            audio_in_sample_rate=16000,
            audio_out_sample_rate=provider.sample_rate,
            enable_metrics=True,
            enable_usage_metrics=True,
        ),
    )

    async def handle_press_dtmf(params: FunctionCallParams) -> None:
        raw_digits = str(params.arguments.get("digits", "")).strip()
        reason = str(params.arguments.get("reason", "")).strip()
        try:
            normalized = normalize_dtmf_digits(raw_digits)
        except ValueError as exc:
            await params.result_callback({"status": "error", "message": str(exc)})
            return

        logger.info(f"[{record.call_id}] Pressing DTMF digits={normalized!r} reason={reason!r}")
        record.dtmf_sent.append(normalized)
        record.add_entry("dtmf", format_dtmf_log(normalized, reason), digits=normalized, reason=reason)

        for ch in normalized:
            if ch == "w":
                await asyncio.sleep(0.5)
                continue
            await task.queue_frame(OutputDTMFUrgentFrame(buttons=[CHAR_TO_KEYPAD[ch]]))
            await asyncio.sleep(0.18)

        # Do not immediately run LLM after pressing an IVR key; wait for the menu/agent response.
        await params.result_callback(
            {"status": "sent", "digits": normalized, "reason": reason},
            properties=FunctionCallResultProperties(run_llm=False),
        )

    async def handle_end_call(params: FunctionCallParams) -> None:
        reason = str(params.arguments.get("reason", "Ligação concluída")).strip()
        logger.info(f"[{record.call_id}] Agent ending call: {reason}")
        record.end_reason = reason
        record.add_entry("system", f"Encerramento solicitado pelo agente: {reason}")
        await params.result_callback(
            {"status": "ending", "reason": reason},
            properties=FunctionCallResultProperties(run_llm=False),
        )
        # Allow any in-flight farewell audio to drain before disconnecting Twilio
        await asyncio.sleep(2.0)
        await task.queue_frame(EndFrame())

    llm.register_function("press_dtmf", handle_press_dtmf)
    llm.register_function("end_call", handle_end_call)

    @transport.event_handler("on_client_disconnected")
    async def on_client_disconnected(_transport, _client) -> None:
        logger.info(f"[{record.call_id}] Twilio WebSocket disconnected.")
        await audiobuffer.stop_recording()
        await task.cancel()

    runner = PipelineRunner(handle_sigint=False)
    try:
        await runner.run(task)
        record.status = "completed"
    except Exception as exc:
        logger.exception(f"[{record.call_id}] Pipeline error: {exc}")
        record.status = "failed"
        record.add_entry("system", f"Erro no pipeline: {exc}")
    finally:
        await audiobuffer.stop_recording()
        record.ended_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        record.summary = await summarize_call(record, settings)
        paths = call_storage.save_call(record)
        logger.info(
            f"[{record.call_id}] Saved call artifacts -> {paths.get('summary_md', paths['metadata'])}"
        )

    return record
