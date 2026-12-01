"""Interview & Live-Coding Co-Pilot engine for Ponte (T · Translator) with macOS Apple Vision OCR."""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from loguru import logger

from br_caller.config import Settings
from br_caller.languages import get_language_profile
from br_caller.llm.chat_client import UnifiedChatClient
from br_caller.ponte_hub import _extract_json_dict

INTERVIEW_FOCUS_PROFILES: dict[str, str] = {
    "asic_fpga": (
        "Senior Staff ASIC / FPGA / RTL / Firmware Engineer "
        "(SystemVerilog, Verilog, VHDL, Vivado/Quartus, STA timing closure, CDC, AXI4, RISC-V, WASM-on-FPGA, embedded C/Rust)"
    ),
    "software": (
        "Senior / Staff Software & AI Systems Engineer "
        "(Algorithms & Data Structures, Python, TypeScript, Rust, C++, Concurrency, Distributed Systems, LLM Agents)"
    ),
    "system_design": (
        "Principal System Architect "
        "(High-load architecture, low-latency streaming, databases, caching, fault tolerance, trade-offs & estimations)"
    ),
    "general": (
        "Senior Technical & Product Specialist "
        "(Clear structured executive communication, STAR method, concrete engineering impact, contract negotiation)"
    ),
}


class CopilotLLMError(RuntimeError):
    """Raised when the configured LLM fails or returns malformed/truncated output."""


def resolve_screen_ocr_binary() -> Path | None:
    """Locate the native macOS Apple Vision `ScreenOCR` helper binary."""
    env_bin = os.environ.get("PONTE_SCREEN_OCR", "").strip()
    here = Path(__file__).resolve()
    repo_root = here.parent.parent.parent
    candidates = [
        Path(env_bin) if env_bin else None,
        repo_root / "macos" / "bin" / "ScreenOCR",
        Path("/Applications/Ponte.app/Contents/MacOS/ScreenOCR"),
        Path("/Users/ssdm4/Desktop/Ponte.app/Contents/MacOS/ScreenOCR"),
        Path("/Volumes/SSDD/PROGS/br-caller/macos/bin/ScreenOCR"),
    ]
    for cand in candidates:
        if cand is not None and cand.is_file() and os.access(cand, os.X_OK):
            return cand
    return None


def extract_text_via_vision_ocr(
    image_bytes: bytes | None = None,
    filename_hint: str = "screen.png",
) -> str:
    """Extract text & code from either uploaded image bytes or a live macOS display capture.

    Always manages temporary image lifecycle in Python `finally` so zero screenshots remain on disk.
    """
    ocr_bin = resolve_screen_ocr_binary()
    if ocr_bin is None:
        raise RuntimeError("Нативный модуль Apple Vision ScreenOCR не найден.")

    suffix = Path(filename_hint).suffix.lower() if image_bytes is not None else ".png"
    if suffix not in (".png", ".jpg", ".jpeg", ".webp", ".tiff", ".bmp"):
        suffix = ".png"

    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        if image_bytes is not None:
            tmp.write(image_bytes)
        tmp_path = Path(tmp.name)

    try:
        cmd = [str(ocr_bin), "file", str(tmp_path)] if image_bytes is not None else [str(ocr_bin), "capture", str(tmp_path)]
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=15,
        )
        if res.returncode != 0:
            detail = (res.stderr or res.stdout or "OCR failed").strip()
            if image_bytes is None:
                raise RuntimeError(
                    "Не удалось считать экран. Проверьте доступ Ponte в «Системные настройки → Конфиденциальность → Запись экрана». "
                    f"({detail})"
                )
            raise RuntimeError(f"Не удалось распознать изображение: {detail}")
        return (res.stdout or "").strip()
    finally:
        tmp_path.unlink(missing_ok=True)


async def solve_interview_or_coding_task(
    settings: Settings,
    *,
    problem_text: str,
    domain_focus: str = "asic_fpga",
    partner_lang: str = "EN",
    my_lang: str = "RU",
    history: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Analyze an interview question, live-coding problem, or test task and return code + teleprompter pitch."""
    cleaned_problem = problem_text.strip()
    if not cleaned_problem:
        raise ValueError("Пустой текст задачи или вопроса.")

    partner_prof = get_language_profile(partner_lang)
    my_prof = get_language_profile(my_lang)
    role_desc = INTERVIEW_FOCUS_PROFILES.get(
        domain_focus.strip().lower(),
        domain_focus.strip() or INTERVIEW_FOCUS_PROFILES["asic_fpga"],
    )
    recent = "\n".join(f"{t.get('role')}: {t.get('text')}" for t in (history or [])[-6:])

    sys_prompt = f"""You are an elite real-time Technical Interview & Live-Coding Co-Pilot inside Ponte.
Candidate profile: {role_desc}.
Interviewer language: {partner_prof.native_name} ({partner_prof.code}).
Candidate native language: {my_prof.native_name} ({my_prof.code}).

Analyze the interview question, coding challenge, or hardware/RTL test task and return ONLY valid JSON matching this exact schema:
{{
  "headline": "Short 1-sentence essence of what is being asked (strictly in {my_prof.native_name})",
  "key_points": [
    "2 to 4 crisp senior-level technical points, complexity O(...) or hardware timing/area trade-offs, and edge cases (strictly in {my_prof.native_name})"
  ],
  "code_language": "Language identifier such as systemverilog, verilog, python, c, cpp, rust, typescript, sql, or empty string if no code is needed",
  "code_solution": "Clean, complete, idiomatic working code or RTL module solving the task (with brief inline comments), or empty string if purely conceptual",
  "spoken_pitch_partner": "Natural, confident 2-4 sentence FIRST-PERSON spoken answer in {partner_prof.native_name} ({partner_prof.code}) that the candidate can immediately say aloud to the interviewer",
  "spoken_pitch_native": "Exact translation of spoken_pitch_partner into {my_prof.native_name} ({my_prof.code}) so the candidate knows every word they are saying"
}}
Never output markdown outside JSON. Never output Chinese characters."""

    user_payload = (
        (f"Recent call context:\n{recent}\n\n" if recent else "")
        + f"Interview question / Live-coding task / Screen OCR text:\n{cleaned_problem[:8000]}"
    )

    client = UnifiedChatClient(settings)
    try:
        res = await client.complete(
            messages=[
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": user_payload},
            ],
            temperature=0.2,
            max_tokens=3200,
            json_mode=True,
        )
        parsed = _extract_json_dict(res.text)
    except Exception as exc:
        logger.warning(f"Interview Co-Pilot LLM failure: {exc}")
        raise CopilotLLMError(
            f"LLM-модель ({settings.llm_provider}/{settings.llm_model}) недоступна или вернула неполный ответ: {exc}"
        ) from exc

    code_sol = str(parsed.get("code_solution") or "").strip()
    code_sol = re.sub(r"^```[a-zA-Z0-9_+-]*\n?", "", code_sol)
    code_sol = re.sub(r"\n?```$", "", code_sol).strip()

    raw_kp = parsed.get("key_points")
    if isinstance(raw_kp, list):
        key_points = [str(x).strip() for x in raw_kp if str(x).strip()][:5]
    elif isinstance(raw_kp, str) and raw_kp.strip():
        key_points = [raw_kp.strip()]
    else:
        key_points = []

    return {
        "headline": str(parsed.get("headline") or cleaned_problem[:120]),
        "key_points": key_points,
        "code_language": str(parsed.get("code_language") or "").strip().lower(),
        "code_solution": code_sol,
        "spoken_pitch_partner": str(parsed.get("spoken_pitch_partner") or "").strip(),
        "spoken_pitch_native": str(parsed.get("spoken_pitch_native") or "").strip(),
        "extracted_text": cleaned_problem,
    }
