"""Pipecat FrameProcessors that record callee/agent utterances and DTMF into CallRecord."""

from __future__ import annotations

from loguru import logger
from pipecat.frames.frames import (
    Frame,
    InputDTMFFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    TranscriptionFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from br_caller.storage import CallRecord


class CalleeTranscriptTap(FrameProcessor):
    """Captures callee Whisper transcriptions and incoming DTMF digits into CallRecord."""

    def __init__(self, record: CallRecord, **kwargs) -> None:
        super().__init__(**kwargs)
        self._record = record

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)

        if isinstance(frame, TranscriptionFrame) and frame.text and frame.text.strip():
            text = frame.text.strip()
            logger.info(f"[{self._record.call_id}] Atendente: {text}")
            self._record.add_entry("callee", text)
        elif isinstance(frame, InputDTMFFrame):
            digit = frame.button.value
            logger.info(f"[{self._record.call_id}] DTMF recebido: {digit}")
            self._record.add_entry("dtmf", f"[DTMF recebido: {digit}]")

        await self.push_frame(frame, direction)


class AgentTranscriptTap(FrameProcessor):
    """Buffers streamed LLM tokens into full spoken turns and logs them into CallRecord."""

    def __init__(self, record: CallRecord, **kwargs) -> None:
        super().__init__(**kwargs)
        self._record = record
        self._buffer: list[str] = []

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)

        if isinstance(frame, LLMFullResponseStartFrame):
            self._buffer.clear()
        elif isinstance(frame, LLMTextFrame) and frame.text:
            self._buffer.append(frame.text)
        elif isinstance(frame, LLMFullResponseEndFrame):
            utterance = "".join(self._buffer).strip()
            self._buffer.clear()
            if utterance:
                logger.info(f"[{self._record.call_id}] Agente ({self._record.caller_name}): {utterance}")
                self._record.add_entry("agent", utterance)

        await self.push_frame(frame, direction)
