"""Pluggable Pipecat LLM factory (OpenAI, Anthropic, Gemini, Ollama)."""

from __future__ import annotations

from loguru import logger
from pipecat.adapters.llm.schemas.function_schema import FunctionSchema
from pipecat.adapters.llm.schemas.tools_schema import ToolsSchema

from br_caller.config import Settings


def build_caller_tools_schema() -> ToolsSchema:
    """Define the telephony tools exposed to the Brazilian Portuguese caller LLM."""
    press_dtmf = FunctionSchema(
        name="press_dtmf",
        description=(
            "Pressiona teclas DTMF no telefone para navegar em menus eletrônicos (URA/IVR). "
            "Use assim que a gravação pedir para digitar um número (ex.: 'digite 1 para pronto atendimento')."
        ),
        properties={
            "digits": {
                "type": "string",
                "description": "Sequência de dígitos a pressionar: 0-9, *, # ou w (pausa de 0,5s). Ex: '2' ou '1#'.",
            },
            "reason": {
                "type": "string",
                "description": "Motivo curto da escolha no menu (ex.: 'Pronto Atendimento').",
            },
        },
        required=["digits"],
    )

    end_call = FunctionSchema(
        name="end_call",
        description=(
            "Encerra a ligação telefônica de forma educada APÓS você já ter se despedido "
            "ou quando não houver atendimento/caixa postal."
        ),
        properties={
            "reason": {
                "type": "string",
                "description": "Breve motivo do encerramento (ex.: 'Informações confirmadas').",
            },
        },
        required=["reason"],
    )

    return ToolsSchema(standard_tools=[press_dtmf, end_call])


def create_pipecat_llm_service(settings: Settings):
    """Instantiate the configured Pipecat 1.17 LLM service."""
    provider = settings.llm_provider

    if provider == "openai":
        if not settings.openai_api_key:
            raise ValueError("OPENAI_API_KEY is required when LLM_PROVIDER=openai")
        from pipecat.services.openai.base_llm import OpenAILLMSettings
        from pipecat.services.openai.llm import OpenAILLMService

        logger.info(f"Using Pipecat OpenAILLMService (model={settings.llm_model})")
        return OpenAILLMService(
            api_key=settings.openai_api_key,
            base_url=settings.openai_base_url or None,
            settings=OpenAILLMSettings(
                model=settings.llm_model,
                temperature=settings.llm_temperature,
                max_completion_tokens=settings.llm_max_tokens,
            ),
        )

    if provider == "ollama":
        from pipecat.services.ollama.llm import OLLamaLLMService

        logger.info(
            f"Using Pipecat OLLamaLLMService (model={settings.llm_model}, url={settings.ollama_base_url})"
        )
        return OLLamaLLMService(
            base_url=settings.ollama_base_url,
            settings=OLLamaLLMService.Settings(
                model=settings.llm_model,
                temperature=settings.llm_temperature,
                max_completion_tokens=settings.llm_max_tokens,
            ),
        )

    if provider == "anthropic":
        if not settings.anthropic_api_key:
            raise ValueError("ANTHROPIC_API_KEY is required when LLM_PROVIDER=anthropic")
        from pipecat.services.anthropic.llm import AnthropicLLMService

        logger.info(f"Using Pipecat AnthropicLLMService (model={settings.llm_model})")
        return AnthropicLLMService(
            api_key=settings.anthropic_api_key,
            settings=AnthropicLLMService.Settings(
                model=settings.llm_model,
                temperature=settings.llm_temperature,
                max_tokens=settings.llm_max_tokens,
            ),
        )

    if provider == "gemini":
        if not settings.gemini_api_key:
            raise ValueError("GEMINI_API_KEY is required when LLM_PROVIDER=gemini")
        from pipecat.services.google.llm import GoogleLLMService

        logger.info(f"Using Pipecat GoogleLLMService (model={settings.llm_model})")
        return GoogleLLMService(
            api_key=settings.gemini_api_key,
            settings=GoogleLLMService.Settings(
                model=settings.llm_model,
                temperature=settings.llm_temperature,
                max_tokens=settings.llm_max_tokens,
            ),
        )

    raise ValueError(f"Unsupported LLM_PROVIDER: {provider!r}")
