"""Pipecat 1.17 TTSService adapter backed by any pluggable `TTSProvider`."""

from __future__ import annotations

from collections.abc import AsyncGenerator

from loguru import logger
from pipecat.frames.frames import ErrorFrame, Frame, TTSAudioRawFrame
from pipecat.services.settings import TTSSettings
from pipecat.services.tts_service import TTSService

from br_caller.dtmf import extract_inline_tool_calls
from br_caller.tts.base import TTSProvider, float32_to_pcm16_bytes


class PluggablePipecatTTSService(TTSService):
    """Wraps any local `TTSProvider` as a native streaming Pipecat `TTSService`."""

    def __init__(self, provider: TTSProvider, **kwargs) -> None:
        self._provider = provider
        super().__init__(
            sample_rate=provider.sample_rate,
            settings=TTSSettings(voice=provider.voice_label),
            **kwargs,
        )

    async def run_tts(self, text: str, context_id: str) -> AsyncGenerator[Frame | None, None]:
        cleaned, _ = extract_inline_tool_calls(text)
        if not cleaned:
            return

        try:
            await self.start_ttfb_metrics()
            await self.start_tts_usage_metrics(cleaned)

            first_chunk = True
            async for audio_chunk, sr in self._provider.synthesize_stream(cleaned):
                if first_chunk:
                    await self.stop_ttfb_metrics()
                    first_chunk = False
                if audio_chunk.size == 0:
                    continue
                pcm16 = float32_to_pcm16_bytes(audio_chunk)
                yield TTSAudioRawFrame(
                    audio=pcm16,
                    sample_rate=sr,
                    num_channels=1,
                    context_id=context_id,
                )
        except Exception as exc:
            logger.exception(f"TTS synthesis error ({self._provider.name}): {exc}")
            yield ErrorFrame(error=f"TTS synthesis error ({self._provider.name}): {exc}")
        finally:
            await self.stop_ttfb_metrics()
