"""Pluggable LLM providers for Pipecat pipelines and local CLI tools."""

from br_caller.llm.chat_client import CALLER_OPENAI_TOOLS, ChatTurnResult, ToolCall, UnifiedChatClient
from br_caller.llm.factory import build_caller_tools_schema, create_pipecat_llm_service

__all__ = [
    "CALLER_OPENAI_TOOLS",
    "ChatTurnResult",
    "ToolCall",
    "UnifiedChatClient",
    "build_caller_tools_schema",
    "create_pipecat_llm_service",
]
