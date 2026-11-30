"""Ponte Live Call Co-Pilot (BlackHole 2ch virtual mic bridge, translator, reply coach) & Places Search."""

from __future__ import annotations

import asyncio
import json
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import numpy as np
from loguru import logger

from br_caller.config import Settings
from br_caller.languages import get_language_profile
from br_caller.llm.chat_client import UnifiedChatClient

PONTE_APP_PATH = Path("/Applications/Ponte.app")


def inspect_ponte_and_audio_devices() -> dict[str, Any]:
    """Check Ponte.app installation, running process, and BlackHole 2ch CoreAudio device."""
    ponte_installed = PONTE_APP_PATH.exists()
    ponte_running = False
    try:
        res = subprocess.run(
            ["pgrep", "-x", "Ponte"],
            capture_output=True,
            text=True,
            timeout=3,
        )
        ponte_running = res.returncode == 0
    except Exception:
        ponte_running = False

    blackhole_output_idx: int | None = None
    blackhole_input_idx: int | None = None
    output_devices: list[dict[str, Any]] = []
    try:
        import sounddevice as sd

        for idx, dev in enumerate(sd.query_devices()):
            name = str(dev.get("name", ""))
            max_out = int(dev.get("max_output_channels", 0))
            max_in = int(dev.get("max_input_channels", 0))
            if max_out > 0:
                output_devices.append({"index": idx, "name": name, "channels": max_out})
            if "blackhole" in name.lower():
                if max_out > 0 and blackhole_output_idx is None:
                    blackhole_output_idx = idx
                if max_in > 0 and blackhole_input_idx is None:
                    blackhole_input_idx = idx
    except Exception as exc:
        logger.warning(f"Audio device query failed: {exc}")

    return {
        "ponte_installed": ponte_installed,
        "ponte_app_path": str(PONTE_APP_PATH) if ponte_installed else None,
        "ponte_running": ponte_running,
        "blackhole_available": blackhole_output_idx is not None,
        "blackhole_output_index": blackhole_output_idx,
        "blackhole_input_index": blackhole_input_idx,
        "output_devices": output_devices,
    }


def launch_ponte_app() -> dict[str, Any]:
    """Open /Applications/Ponte.app on macOS."""
    if not PONTE_APP_PATH.exists():
        raise FileNotFoundError("Приложение /Applications/Ponte.app не найдено.")
    subprocess.run(["/usr/bin/open", str(PONTE_APP_PATH)], check=True, timeout=10)
    return inspect_ponte_and_audio_devices()


def play_audio_to_blackhole(audio: np.ndarray, sample_rate: int) -> bool:
    """Route mono float32 synthesized speech directly into the BlackHole 2ch virtual mic."""
    info = inspect_ponte_and_audio_devices()
    bh_idx = info.get("blackhole_output_index")
    if bh_idx is None or audio.size == 0:
        return False
    try:
        import sounddevice as sd

        # BlackHole 2ch expects 2 channels or mono mapped cleanly; stereo duplicate guarantees both L+R carry voice
        stereo = np.column_stack([audio, audio]).astype(np.float32)
        sd.play(stereo, samplerate=int(sample_rate), device=int(bh_idx))
        sd.wait()
        return True
    except Exception as exc:
        logger.warning(f"BlackHole playback failed: {exc}")
        return False


GREETINGS_BY_LANG: dict[str, str] = {
    "PT-BR": (
        "Olá! Prazer em falar com você! Estou usando meu assistente de voz para conversar "
        "com você em português com clareza. Como você está?"
    ),
    "EN": (
        "Hi there! Great to meet you! I'm using my live voice assistant so we can speak "
        "smoothly and clearly in English. How are you doing today?"
    ),
    "ES": (
        "¡Hola! ¡Mucho gusto saludarte! Estoy usando mi asistente de voz para conversar "
        "contigo con total claridad en español. ¿Qué tal estás?"
    ),
    "RU": (
        "Здравствуйте! Рад вас слышать! Я подключил голосового помощника для удобного "
        "разговора. Как ваши дела?"
    ),
}


@dataclass
class PonteCopilotSession:
    """Rolling state of a live video/audio call with Ponte Co-Pilot."""

    session_id: str
    partner_lang: str = "PT-BR"
    my_lang: str = "RU"
    turns: list[dict[str, str]] = field(default_factory=list)
    essence_bullets: list[str] = field(default_factory=list)
    suggested_replies: list[dict[str, str]] = field(default_factory=list)


def _extract_json_dict(raw: str) -> dict[str, Any]:
    cleaned = raw.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, flags=re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    else:
        s = cleaned.find("{")
        e = cleaned.rfind("}")
        if s != -1 and e != -1 and e > s:
            cleaned = cleaned[s : e + 1]
    return json.loads(cleaned)


async def humanize_and_translate_outgoing(
    settings: Settings,
    *,
    user_thought: str,
    target_lang: str,
    history: list[dict[str, str]],
) -> str:
    """Turn user's raw thought/instruction (e.g. in RU) into natural 1st-person speech in target_lang."""
    profile = get_language_profile(target_lang)
    recent = "\n".join(f"{t['role']}: {t['text']}" for t in history[-6:])
    sys_prompt = (
        f"You are a live call speech interpreter helping the user speak {profile.native_name} ({profile.code}).\n"
        f"Convert the user's message or instruction (e.g., 'скажи ему что...' or direct speech) into natural, "
        f"warm, polite, conversational FIRST-PERSON human speech in {profile.native_name}.\n"
        f"Rules:\n"
        f"- Output ONLY the exact spoken phrase in {profile.native_name}, with NO quotes, NO explanations, NO markdown.\n"
        f"- Keep it concise and natural (1–2 sentences), exactly how a native speaker talks on a video call."
    )
    user_msg = (
        (f"Recent call context:\n{recent}\n\n" if recent else "")
        + f"User's thought / instruction to convey in {profile.native_name}:\n{user_thought.strip()}"
    )
    client = UnifiedChatClient(settings)
    res = await client.complete(
        messages=[
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": user_msg},
        ],
        temperature=0.3,
        max_tokens=180,
    )
    return res.text.strip().strip('"«»')


async def translate_incoming_and_suggest_replies(
    settings: Settings,
    *,
    partner_text: str,
    partner_lang: str,
    my_lang: str,
    history: list[dict[str, str]],
) -> dict[str, Any]:
    """Translate partner's speech into user's language, update live call essence, and suggest 3 replies."""
    partner_prof = get_language_profile(partner_lang)
    my_prof = get_language_profile(my_lang)
    recent = "\n".join(f"{t['role']}: {t['text']}" for t in history[-8:])

    sys_prompt = f"""Вы — интеллектуальный суфлёр видеозвонка (Ponte Co-Pilot).
Собеседник говорит на языке {partner_prof.native_name} ({partner_prof.code}), а владелец читает на языке {my_prof.native_name} ({my_prof.code}).

Верните ТОЛЬКО валидный JSON строго по схеме:
{{
  "translation": "Естественный живой перевод последней фразы собеседника на {my_prof.native_name}",
  "essence_bullets": [
    "2–4 коротких тезиса на {my_prof.native_name}: суть разговора на текущий момент (цены, даты, условия, вопросы)"
  ],
  "suggestions": [
    {{
      "label": "Короткое название ответа на {my_prof.native_name} (3–6 слов)",
      "my_text": "Что сказать по смыслу на {my_prof.native_name}"
    }},
    {{
      "label": "Второй вариант ответа",
      "my_text": "..."
    }},
    {{
      "label": "Третий вариант ответа (уточняющий вопрос или вежливое завершение)",
      "my_text": "..."
    }}
  ]
}}
Никогда не используйте китайские иероглифы; пишите строго на {my_prof.native_name}."""

    payload = (
        (f"Предыдущий контекст звонка:\n{recent}\n\n" if recent else "")
        + f"Новая реплика собеседника ({partner_prof.code}):\n{partner_text.strip()}"
    )

    client = UnifiedChatClient(settings)
    try:
        res = await client.complete(
            messages=[
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": payload},
            ],
            temperature=0.25,
            max_tokens=450,
            json_mode=True,
        )
        parsed = _extract_json_dict(res.text)
        return {
            "translation": str(parsed.get("translation") or partner_text),
            "essence_bullets": [str(x) for x in (parsed.get("essence_bullets") or [])][:5],
            "suggestions": [
                {
                    "label": str(s.get("label") or "Ответить"),
                    "my_text": str(s.get("my_text") or s.get("label") or ""),
                }
                for s in (parsed.get("suggestions") or [])[:3]
                if isinstance(s, dict)
            ],
        }
    except Exception as exc:
        logger.warning(f"Co-pilot JSON parse fallback: {exc}")
        return {
            "translation": partner_text,
            "essence_bullets": [f"Собеседник сказал: {partner_text[:120]}"],
            "suggestions": [
                {"label": "Подтвердить, всё понятно", "my_text": "Да, отлично, всё понятно, спасибо!"},
                {"label": "Уточнить стоимость и время", "my_text": "Подскажите, пожалуйста, точную стоимость и удобное время."},
                {"label": "Попросить прислать детали", "my_text": "Можете прислать эти детали сообщением?"},
            ],
        }


CURATED_PLACES_FALLBACK: list[dict[str, str]] = [
    {
        "name": "Hospital Baía Sul — Pronto Atendimento 24h",
        "category": "Hospital / Doppler & Imagem",
        "address": "Rua Menino Deus, 376 — Centro, Florianópolis - SC",
        "phone": "+554832297777",
        "hours": "24 horas",
    },
    {
        "name": "Hospital SOS Cárdio — Emergência & Diagnóstico",
        "category": "Hospital / Cardiologia & Vascular",
        "address": "Rod. SC-401, 121 — Itacorubi, Florianópolis - SC",
        "phone": "+554832125000",
        "hours": "24 horas",
    },
    {
        "name": "Clínica Imagem — Centro de Diagnóstico",
        "category": "Clínica de Ultrassom & Ressonância",
        "address": "Rua Menino Deus, 63 — Centro, Florianópolis - SC",
        "phone": "+554832296000",
        "hours": "Seg–Sáb 07:00–19:00",
    },
    {
        "name": "Clínica Kozma / Sonitec Diagnósticos",
        "category": "Ultrassonografia & Doppler",
        "address": "Av. Rio Branco, 404 — Centro, Florianópolis - SC",
        "phone": "+554830286060",
        "hours": "Seg–Sex 07:30–18:30",
    },
]


def _normalize_br_phone(raw: str) -> str:
    digits = re.sub(r"\D+", "", raw)
    if not digits:
        return ""
    if digits.startswith("55") and len(digits) >= 12:
        return f"+{digits}"
    if len(digits) in (10, 11):
        return f"+55{digits}"
    return f"+{digits}" if not raw.strip().startswith("+") else raw.strip()


async def search_places_with_phones(query: str, city: str = "Florianópolis") -> list[dict[str, str]]:
    """Search clinics, hospitals, or shops via OpenStreetMap Nominatim/Overpass with phone numbers."""
    q = query.strip()
    city_clean = city.strip() or "Florianópolis"
    results: list[dict[str, str]] = []

    try:
        async with httpx.AsyncClient(
            timeout=8.0,
            headers={"User-Agent": "BRCallerStudio/0.2 (local macOS voice assistant)"},
        ) as client:
            resp = await client.get(
                "https://nominatim.openstreetmap.org/search",
                params={
                    "q": f"{q} {city_clean}",
                    "format": "jsonv2",
                    "addressdetails": 1,
                    "extratags": 1,
                    "limit": 12,
                },
            )
            if resp.status_code == 200:
                for item in resp.json():
                    extratags = item.get("extratags") or {}
                    raw_phone = (
                        extratags.get("phone")
                        or extratags.get("contact:phone")
                        or extratags.get("contact:whatsapp")
                        or ""
                    )
                    phone = _normalize_br_phone(str(raw_phone).split(";")[0])
                    name = str(item.get("name") or "").strip()
                    if not name:
                        continue
                    addr = item.get("address") or {}
                    road = addr.get("road") or ""
                    num = addr.get("house_number") or ""
                    suburb = addr.get("suburb") or addr.get("city_district") or ""
                    town = addr.get("city") or addr.get("town") or city_clean
                    short_addr = ", ".join(p for p in [f"{road} {num}".strip(), suburb, town] if p)
                    results.append(
                        {
                            "name": name,
                            "category": str(item.get("type") or item.get("category") or "place"),
                            "address": short_addr or str(item.get("display_name", ""))[:90],
                            "phone": phone,
                            "hours": str(extratags.get("opening_hours") or "Уточнить по звонку"),
                        }
                    )
    except Exception as exc:
        logger.warning(f"Live OSM search fallback triggered: {exc}")

    # Prioritize entries that actually have phone numbers, then supplement with verified local directory
    with_phone = [r for r in results if r["phone"]]
    without_phone = [r for r in results if not r["phone"]]
    merged = with_phone + without_phone

    if len(with_phone) < 2 and any(
        kw in (q + " " + city_clean).lower()
        for kw in ("florian", "hospital", "clínica", "clinica", "клиник", "узи", "doppler", "врач", "больниц")
    ):
        existing_names = {r["name"].lower() for r in merged}
        for item in CURATED_PLACES_FALLBACK:
            if item["name"].lower() not in existing_names:
                merged.insert(0, dict(item))

    return merged[:8]
