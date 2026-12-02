"""Unified lightweight async LLM chat client for `simulate` and post-call summarization."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from br_caller.config import Settings


@dataclass(slots=True)
class ToolCall:
    """Normalized tool call emitted by any supported LLM backend."""

    id: str
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ChatTurnResult:
    """Normalized assistant reply for a single conversation turn."""

    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)


CALLER_OPENAI_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "press_dtmf",
            "description": (
                "Pressiona teclas DTMF no telefone para navegar em menus eletrônicos (URA/IVR)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "digits": {
                        "type": "string",
                        "description": "Dígitos DTMF: 0-9, *, # ou w. Exemplo: '2'.",
                    },
                    "reason": {
                        "type": "string",
                        "description": "Motivo da escolha no menu.",
                    },
                },
                "required": ["digits"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "end_call",
            "description": "Encerra a ligação educadamente após despedida.",
            "parameters": {
                "type": "object",
                "properties": {
                    "reason": {"type": "string", "description": "Motivo do encerramento."},
                },
                "required": ["reason"],
            },
        },
    },
]


_SHARED_OPENAI_CLIENTS: dict[tuple[str, str], Any] = {}


class UnifiedChatClient:
    """Provider-agnostic async chat completion wrapper (OpenAI / Ollama / Anthropic / Gemini)."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        use_caller_tools: bool = False,
        temperature: float | None = None,
        max_tokens: int | None = None,
        json_mode: bool = False,
    ) -> ChatTurnResult:
        provider = self.settings.llm_provider
        temp = self.settings.llm_temperature if temperature is None else temperature
        max_tok = self.settings.llm_max_tokens if max_tokens is None else max_tokens

        if provider in ("openai", "ollama"):
            return await self._complete_openai_compat(
                messages,
                use_caller_tools=use_caller_tools,
                temperature=temp,
                max_tokens=max_tok,
                json_mode=json_mode,
            )
        if provider == "anthropic":
            return await self._complete_anthropic(
                messages,
                use_caller_tools=use_caller_tools,
                temperature=temp,
                max_tokens=max_tok,
            )
        if provider == "gemini":
            return await self._complete_gemini(
                messages,
                use_caller_tools=use_caller_tools,
                temperature=temp,
                max_tokens=max_tok,
                json_mode=json_mode,
            )
        raise ValueError(f"Unsupported LLM provider: {provider!r}")

    async def _complete_openai_compat(
        self,
        messages: list[dict[str, Any]],
        *,
        use_caller_tools: bool,
        temperature: float,
        max_tokens: int,
        json_mode: bool,
    ) -> ChatTurnResult:
        from openai import AsyncOpenAI

        if self.settings.llm_provider == "ollama":
            base_url = self.settings.ollama_base_url.replace("://localhost:", "://127.0.0.1:")
            api_key = "ollama"
        else:
            if not self.settings.openai_api_key:
                raise ValueError("OPENAI_API_KEY is not set.")
            base_url = self.settings.openai_base_url or "https://api.openai.com/v1"
            api_key = self.settings.openai_api_key

        ckey = (base_url, api_key)
        client = _SHARED_OPENAI_CLIENTS.get(ckey)
        if client is None:
            client = AsyncOpenAI(base_url=base_url, api_key=api_key, timeout=25.0)
            _SHARED_OPENAI_CLIENTS[ckey] = client

        kwargs: dict[str, Any] = {
            "model": self.settings.llm_model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if use_caller_tools:
            kwargs["tools"] = CALLER_OPENAI_TOOLS
            kwargs["tool_choice"] = "auto"
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}

        resp = await client.chat.completions.create(**kwargs)
        msg = resp.choices[0].message
        tool_calls: list[ToolCall] = []
        for tc in msg.tool_calls or []:
            raw_args = tc.function.arguments or "{}"
            try:
                parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except json.JSONDecodeError:
                parsed_args = {}
            tool_calls.append(ToolCall(id=tc.id, name=tc.function.name, arguments=parsed_args))

        return ChatTurnResult(text=(msg.content or "").strip(), tool_calls=tool_calls)

    async def _complete_anthropic(
        self,
        messages: list[dict[str, Any]],
        *,
        use_caller_tools: bool,
        temperature: float,
        max_tokens: int,
    ) -> ChatTurnResult:
        if not self.settings.anthropic_api_key:
            raise ValueError("ANTHROPIC_API_KEY is not set.")
        from anthropic import AsyncAnthropic

        client = AsyncAnthropic(api_key=self.settings.anthropic_api_key)
        system_parts = [m["content"] for m in messages if m.get("role") == "system"]
        chat_msgs = [
            {"role": m["role"], "content": m["content"]}
            for m in messages
            if m.get("role") in ("user", "assistant")
        ]

        kwargs: dict[str, Any] = {
            "model": self.settings.llm_model,
            "messages": chat_msgs,
            "max_tokens": max_tokens,
        }
        if system_parts:
            kwargs["system"] = "\n\n".join(system_parts)
        if use_caller_tools:
            kwargs["tools"] = [
                {
                    "name": t["function"]["name"],
                    "description": t["function"]["description"],
                    "input_schema": t["function"]["parameters"],
                }
                for t in CALLER_OPENAI_TOOLS
            ]

        resp = await client.messages.create(**kwargs)
        texts: list[str] = []
        tool_calls: list[ToolCall] = []
        for block in resp.content:
            if block.type == "text":
                texts.append(block.text)
            elif block.type == "tool_use":
                tool_calls.append(
                    ToolCall(
                        id=block.id,
                        name=block.name,
                        arguments=dict(block.input) if isinstance(block.input, dict) else {},
                    )
                )
        return ChatTurnResult(text=" ".join(texts).strip(), tool_calls=tool_calls)

    async def _complete_gemini(
        self,
        messages: list[dict[str, Any]],
        *,
        use_caller_tools: bool,
        temperature: float,
        max_tokens: int,
        json_mode: bool,
    ) -> ChatTurnResult:
        if not self.settings.gemini_api_key:
            raise ValueError("GEMINI_API_KEY is not set.")
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=self.settings.gemini_api_key)
        system_parts = [m["content"] for m in messages if m.get("role") == "system"]
        contents = [
            types.Content(
                role="model" if m["role"] == "assistant" else "user",
                parts=[types.Part.from_text(text=str(m["content"]))],
            )
            for m in messages
            if m.get("role") in ("user", "assistant")
        ]

        config_kwargs: dict[str, Any] = {
            "system_instruction": "\n\n".join(system_parts) or None,
            "temperature": temperature,
            "max_output_tokens": max_tokens,
        }
        if json_mode:
            config_kwargs["response_mime_type"] = "application/json"
        if use_caller_tools:
            decls = [
                types.FunctionDeclaration(
                    name=t["function"]["name"],
                    description=t["function"]["description"],
                    parameters_json_schema=t["function"]["parameters"],
                )
                for t in CALLER_OPENAI_TOOLS
            ]
            config_kwargs["tools"] = [types.Tool(function_declarations=decls)]

        resp = await client.aio.models.generate_content(
            model=self.settings.llm_model,
            contents=contents,
            config=types.GenerateContentConfig(**config_kwargs),
        )

        texts: list[str] = []
        tool_calls: list[ToolCall] = []
        for idx, fc in enumerate(resp.function_calls or []):
            tool_calls.append(
                ToolCall(
                    id=f"gemini_tc_{idx}",
                    name=fc.name or "",
                    arguments=dict(fc.args or {}),
                )
            )
        if resp.text:
            texts.append(resp.text)

        return ChatTurnResult(text=" ".join(texts).strip(), tool_calls=tool_calls)
