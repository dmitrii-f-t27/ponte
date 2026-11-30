"""Post-call structured Russian + Portuguese summarizer with deterministic fallback."""

from __future__ import annotations

import json
import re
from typing import Any

from loguru import logger

from br_caller.config import Settings
from br_caller.llm.chat_client import UnifiedChatClient
from br_caller.prompts import build_summarizer_system_prompt
from br_caller.storage import CallRecord, CallSummary, CallSummaryDetails


def _extract_json_object(raw: str) -> dict[str, Any]:
    """Parse JSON from raw LLM output, stripping optional markdown fences."""
    cleaned = raw.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, flags=re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1)
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end != -1 and end > start:
            cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


def build_fallback_summary(record: CallRecord) -> CallSummary:
    """Create an honest, deterministic Russian/Portuguese summary when LLM is unavailable."""
    callee_turns = [e.text for e in record.transcript if e.role == "callee" and e.text]
    agent_turns = [e.text for e in record.transcript if e.role == "agent" and e.text]

    if not callee_turns:
        return CallSummary(
            outcome="no_answer" if record.status != "failed" else "failed",
            answer_found=False,
            headline_ru="Ответ от собеседника не получен",
            summary_ru=(
                f"Звонок завершён со статусом '{record.status}'. "
                f"Реплик собеседника не зафиксировано (реплик агента: {len(agent_turns)})."
            ),
            details_ru=CallSummaryDetails(
                next_steps="Попробуйте перезвонить позже или проверьте номер телефона."
            ),
            key_quotes_pt=[],
        )

    dtmf_note = f" Отправлены DTMF-сигналы: {', '.join(record.dtmf_sent)}." if record.dtmf_sent else ""
    return CallSummary(
        outcome="partial",
        answer_found=True,
        headline_ru="Разговор состоялся (автоматическая сводка без LLM)",
        summary_ru=(
            f"Зафиксировано {len(callee_turns)} реплик собеседника и {len(agent_turns)} "
            f"реплик агента.{dtmf_note} Ознакомьтесь с ключевыми фразами и полной расшифровкой ниже."
        ),
        details_ru=CallSummaryDetails(
            next_steps="Проверьте полную португальскую расшифровку в transcript.txt."
        ),
        key_quotes_pt=callee_turns[-3:],
    )


async def summarize_call(
    record: CallRecord,
    settings: Settings,
    *,
    chat_client: UnifiedChatClient | None = None,
) -> CallSummary:
    """Generate a structured Russian summary + key Portuguese quotes for a completed call."""
    transcript_pt = record.format_transcript_pt()
    if not any(e.role == "callee" for e in record.transcript):
        return build_fallback_summary(record)

    client = chat_client or UnifiedChatClient(settings)
    user_payload = (
        f"Objetivo original da ligação: {record.goal}\n"
        f"DTMF enviados: {', '.join(record.dtmf_sent) if record.dtmf_sent else 'nenhum'}\n"
        f"Motivo do encerramento: {record.end_reason or record.status}\n\n"
        f"Transcrição completa (pt-BR):\n{transcript_pt}"
    )

    try:
        result = await client.complete(
            messages=[
                {"role": "system", "content": build_summarizer_system_prompt()},
                {"role": "user", "content": user_payload},
            ],
            use_caller_tools=False,
            temperature=0.1,
            max_tokens=500,
            json_mode=True,
        )
        data = _extract_json_object(result.text)
        return CallSummary.model_validate(data)
    except Exception as exc:
        logger.warning(f"LLM call summarization failed ({exc}); using deterministic fallback.")
        return build_fallback_summary(record)
