"""Speech-to-text providers for Brazilian Portuguese telephony audio."""

from br_caller.stt.factory import LocalWhisperTranscriber, create_pipecat_stt_service

__all__ = ["LocalWhisperTranscriber", "create_pipecat_stt_service"]
