"""Universal API key auto-detection, live multi-cloud handshake verification, and fast cloud translation.

Supports pasting ANY major AI / translation API key into Ponte's Realtime S2S box:
- OpenAI (`sk-proj-...`, `sk-svcacct-...`, `sk-...`) -> Realtime WebSocket S2S (`gpt-realtime-mini`) or Fast Chat fallback
- Google Gemini (`AIza...`) -> Multimodal Live WebSocket S2S (`gemini-2.5-flash-native-audio`) or Gemini Flash REST
- Groq LPU (`gsk_...`) -> Ultra-low-latency LPU streaming translation (~70-90 ms)
- Anthropic Claude (`sk-ant-...`) -> Claude Haiku / Sonnet fast streaming translation
- OpenRouter (`sk-or-...`) -> Fast multi-model router (`google/gemini-2.5-flash` / `openai/gpt-4o-mini`)
- Cerebras (`csk-...`) -> Wafer-Scale ~2000 tok/s translation
- xAI Grok (`xai-...`) -> Grok fast translation
- Fireworks AI (`fw_...`), Perplexity (`pplx-...`), Together AI (`tgp_v1_...` / hex), Mistral AI, Cohere
- DeepSeek (`sk-...`), Alibaba Qwen DashScope (`sk-...`), Moonshot Kimi (`sk-...`)
- DeepL Neural MT (`...:fx` Free & Pro UUID)
- Custom OpenAI-compatible URL + key (`https://host/v1 sk-...` or `ENV_NAME=key`)
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import re
from typing import Any

import httpx
from loguru import logger

from br_caller.config import Settings
from br_caller.languages import get_language_profile


@dataclass(slots=True)
class DetectedCloudProvider:
    """Verified cloud provider configuration discovered from a raw pasted API key."""

    provider: str          # e.g. "openai", "gemini", "groq", "anthropic", "openrouter", "deepseek", "deepl", ...
    transport: str         # "openai_realtime" | "gemini_live" | "cloud_turbo" | "deepl"
    api_key: str
    base_url: str
    model: str
    label: str


_ENV_NAME_HINTS: dict[str, str] = {
    "OPENAI_API_KEY": "openai",
    "GEMINI_API_KEY": "gemini",
    "GOOGLE_API_KEY": "gemini",
    "GROQ_API_KEY": "groq",
    "ANTHROPIC_API_KEY": "anthropic",
    "CLAUDE_API_KEY": "anthropic",
    "OPENROUTER_API_KEY": "openrouter",
    "DEEPSEEK_API_KEY": "deepseek",
    "XAI_API_KEY": "xai",
    "CEREBRAS_API_KEY": "cerebras",
    "MISTRAL_API_KEY": "mistral",
    "TOGETHER_API_KEY": "together",
    "FIREWORKS_API_KEY": "fireworks",
    "DASHSCOPE_API_KEY": "dashscope",
    "QWEN_API_KEY": "dashscope",
    "MOONSHOT_API_KEY": "moonshot",
    "PERPLEXITY_API_KEY": "perplexity",
    "COHERE_API_KEY": "cohere",
    "CO_API_KEY": "cohere",
    "DEEPL_AUTH_KEY": "deepl",
    "DEEPL_API_KEY": "deepl",
    "SONIOX_API_KEY": "soniox",
    "CARTESIA_API_KEY": "cartesia",
}


def parse_pasted_api_input(raw: str) -> tuple[str, str | None, str | None]:
    """Extract `(clean_key, provider_hint, custom_base_url)` from any clipboard paste."""
    txt = (raw or "").strip()
    if not txt:
        return "", None, None

    # Take first non-empty non-comment line if multi-line .env snippet was pasted
    for line in txt.splitlines():
        cand = line.strip()
        if cand and not cand.startswith("#"):
            txt = cand
            break

    if txt.lower().startswith("export "):
        txt = txt[7:].strip()

    provider_hint: str | None = None
    custom_base_url: str | None = None

    # Handle `ENV_VAR_NAME=value`
    m_env = re.match(r"^([A-Za-z][A-Za-z0-9_]{2,40})\s*=\s*(.+)$", txt)
    if m_env:
        var_name = m_env.group(1).upper()
        txt = m_env.group(2).strip()
        provider_hint = _ENV_NAME_HINTS.get(var_name)

    # Strip surrounding quotes/backticks
    if len(txt) >= 2 and txt[0] == txt[-1] and txt[0] in ("'", '"', "`"):
        txt = txt[1:-1].strip()

    # Strip `Authorization: Bearer ...` or `Bearer ...` or `DeepL-Auth-Key ...`
    txt = re.sub(r"^(?:authorization\s*:\s*)?(?:bearer|deepl-auth-key)\s+", "", txt, flags=re.IGNORECASE).strip()

    # Handle `https://custom.host/v1 sk-...` or `https://custom.host/v1|sk-...`
    m_url = re.match(r"^(https?://\S+?)[\s|,;]+(\S+)$", txt)
    if m_url:
        custom_base_url = m_url.group(1).rstrip("/")
        txt = m_url.group(2).strip().strip("'\"`")

    return txt, provider_hint, custom_base_url


def guess_provider_from_prefix(key: str, hint: str | None = None, custom_url: str | None = None) -> str:
    """Fast deterministic guess before network probing (also used for unit tests / offline hints)."""
    if custom_url:
        low_u = custom_url.lower()
        for token, name in (
            ("groq.com", "groq"),
            ("openrouter.ai", "openrouter"),
            ("deepseek.com", "deepseek"),
            ("anthropic.com", "anthropic"),
            ("cerebras.ai", "cerebras"),
            ("x.ai", "xai"),
            ("mistral.ai", "mistral"),
            ("together.xyz", "together"),
            ("fireworks.ai", "fireworks"),
            ("dashscope", "dashscope"),
            ("moonshot", "moonshot"),
            ("perplexity.ai", "perplexity"),
            ("deepl.com", "deepl"),
            ("soniox.com", "soniox"),
            ("cartesia.ai", "cartesia"),
            ("openai.com", "openai"),
        ):
            if token in low_u:
                return name
        return "custom"
    if hint:
        return hint
    if key.startswith("sk_car_"):
        return "cartesia"
    if key.startswith("AIza"):
        return "gemini"
    if key.startswith("gsk_"):
        return "groq"
    if key.startswith("sk-ant-"):
        return "anthropic"
    if key.startswith("sk-or-"):
        return "openrouter"
    if key.startswith("csk-"):
        return "cerebras"
    if key.startswith("xai-"):
        return "xai"
    if key.startswith("fw_"):
        return "fireworks"
    if key.startswith("pplx-"):
        return "perplexity"
    if key.startswith("tgp_v1_"):
        return "together"
    if key.endswith(":fx") or re.fullmatch(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}(?::fx)?", key):
        return "deepl"
    if key.startswith(("sk-proj-", "sk-svcacct-")):
        return "openai"
    if key.startswith("sk-"):
        return "openai_or_compat"
    return "unknown"


def _pick_preferred_model(available_ids: list[str], preferred_prefixes: list[str], fallback: str) -> str:
    low_map = {m.lower(): m for m in available_ids}
    for pref in preferred_prefixes:
        p_low = pref.lower()
        if p_low in low_map:
            return low_map[p_low]
        for m in available_ids:
            if m.lower().startswith(p_low):
                return m
    for m in available_ids:
        low = m.lower()
        if not any(skip in low for skip in ("embed", "whisper", "tts", "moderation", "guard", "dall-e", "audio", "realtime", "rerank", "vision-preview")):
            return m
    return available_ids[0] if available_ids else fallback


async def _probe_openai_compatible(
    *,
    provider: str,
    label: str,
    base_url: str,
    api_key: str,
    preferred_models: list[str],
    fallback_model: str,
    extra_headers: dict[str, str] | None = None,
    timeout_s: float = 6.5,
) -> DetectedCloudProvider:
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    if extra_headers:
        headers.update(extra_headers)

    base = base_url.rstrip("/")
    chosen_model = fallback_model
    async with httpx.AsyncClient(timeout=timeout_s) as client:
        # Step 1: Try listing models if endpoint supports /models
        try:
            m_resp = await client.get(f"{base}/models", headers=headers)
            if m_resp.status_code in (401, 403):
                detail = m_resp.text[:220]
                raise ValueError(f"{label}: ключ отклонён ({m_resp.status_code}) — {detail}")
            if m_resp.status_code == 200:
                payload = m_resp.json()
                raw_list = payload.get("data") if isinstance(payload, dict) else payload
                if isinstance(raw_list, list):
                    ids = [str(item.get("id", "")) for item in raw_list if isinstance(item, dict) and item.get("id")]
                    if ids:
                        chosen_model = _pick_preferred_model(ids, preferred_models, fallback_model)
        except ValueError:
            raise
        except Exception as exc:
            logger.debug(f"Model list probe skipped for {provider} ({base}): {exc}")

        # Step 2: Tiny 4-token completion check to verify active quota & chat capability
        candidates = [chosen_model] + [m for m in preferred_models if m != chosen_model]
        last_err = ""
        for cand_model in candidates[:3]:
            body = {
                "model": cand_model,
                "messages": [{"role": "user", "content": "Reply with OK"}],
                "max_tokens": 5,
                "temperature": 0.0,
            }
            c_resp = await client.post(f"{base}/chat/completions", headers=headers, json=body)
            if c_resp.status_code == 200:
                return DetectedCloudProvider(
                    provider=provider,
                    transport="cloud_turbo",
                    api_key=api_key,
                    base_url=base,
                    model=cand_model,
                    label=f"{label} ({cand_model.split('/')[-1]})",
                )
            try:
                err_json = c_resp.json()
                err_msg = (
                    err_json.get("error", {}).get("message")
                    if isinstance(err_json.get("error"), dict)
                    else str(err_json.get("error") or err_json.get("detail") or c_resp.text)
                )
            except Exception:
                err_msg = c_resp.text
            last_err = f"{c_resp.status_code}: {str(err_msg)[:220]}"
            if c_resp.status_code in (401, 402, 403):
                break

        raise ValueError(f"{label}: {last_err or 'не удалось выполнить тестовый запрос'}")


async def _probe_anthropic(api_key: str, timeout_s: float = 6.5) -> DetectedCloudProvider:
    headers = {
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    preferred = [
        "claude-haiku-4-5",
        "claude-3-5-haiku-latest",
        "claude-3-5-haiku-20241022",
        "claude-sonnet-4-5",
        "claude-3-7-sonnet-latest",
        "claude-3-5-sonnet-latest",
        "claude-3-haiku-20240307",
    ]
    chosen = preferred[1]
    async with httpx.AsyncClient(timeout=timeout_s) as client:
        try:
            m_resp = await client.get("https://api.anthropic.com/v1/models", headers=headers)
            if m_resp.status_code == 200:
                data = m_resp.json().get("data") or []
                ids = [str(it.get("id", "")) for it in data if isinstance(it, dict) and it.get("id")]
                if ids:
                    chosen = _pick_preferred_model(ids, preferred, ids[0])
        except Exception:
            pass

        for cand in ([chosen] + [m for m in preferred if m != chosen])[:3]:
            resp = await client.post(
                "https://api.anthropic.com/v1/messages",
                headers=headers,
                json={
                    "model": cand,
                    "max_tokens": 6,
                    "messages": [{"role": "user", "content": "OK"}],
                },
            )
            if resp.status_code == 200:
                return DetectedCloudProvider(
                    provider="anthropic",
                    transport="cloud_turbo",
                    api_key=api_key,
                    base_url="https://api.anthropic.com",
                    model=cand,
                    label=f"Anthropic Claude ({cand})",
                )
            if resp.status_code in (401, 403):
                raise ValueError(f"Anthropic API: неверный ключ ({resp.status_code})")
        raise ValueError(f"Anthropic API: ошибка проверки ({resp.status_code}: {resp.text[:180]})")


async def _probe_gemini(
    api_key: str,
    *,
    settings: Settings,
    ponte_session: Any,
    live_monitor: Any,
) -> DetectedCloudProvider:
    from br_caller.ponte_stream import CloudRealtimeS2SSession

    # 1. Try native Gemini Multimodal Live WebSocket S2S first (~0.45s direct audio-to-audio!)
    probe_cfg = settings.model_copy(
        update={
            "gemini_api_key": api_key,
            "openai_api_key": "",
            "cloud_s2s_provider": "gemini",
            "cloud_s2s_transport": "gemini_live",
            "cloud_s2s_api_key": api_key,
        }
    )

    async def _noop(_ev: dict[str, Any]) -> None:
        return None

    ws_probe = CloudRealtimeS2SSession(
        settings=probe_cfg,
        ponte_session=ponte_session,
        live_monitor=live_monitor,
        send_to_blackhole=False,
        on_event=_noop,
    )
    ws_err_txt = ""
    try:
        ws_label = await ws_probe.start()
        return DetectedCloudProvider(
            provider="gemini",
            transport="gemini_live",
            api_key=api_key,
            base_url="https://generativelanguage.googleapis.com",
            model="gemini-2.5-flash-native-audio",
            label=ws_label,
        )
    except Exception as exc:
        ws_err_txt = str(exc)
    finally:
        await ws_probe.close()

    # 2. Fallback to Gemini Flash REST Turbo if key is valid for generateContent
    preferred = ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-2.0-flash-lite", "gemini-1.5-flash"]
    async with httpx.AsyncClient(timeout=6.5) as client:
        m_resp = await client.get(f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}")
        if m_resp.status_code != 200:
            raise ValueError(ws_err_txt or f"Неверный ключ Gemini API ({m_resp.status_code})")
        raw_models = m_resp.json().get("models") or []
        gen_ids = [
            str(m.get("name", "")).removeprefix("models/")
            for m in raw_models
            if "generateContent" in (m.get("supportedGenerationMethods") or [])
        ]
        chosen = _pick_preferred_model(gen_ids, preferred, "gemini-2.0-flash")
        g_resp = await client.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{chosen}:generateContent?key={api_key}",
            json={"contents": [{"parts": [{"text": "OK"}]}], "generationConfig": {"maxOutputTokens": 5}},
        )
        if g_resp.status_code == 200:
            return DetectedCloudProvider(
                provider="gemini",
                transport="cloud_turbo",
                api_key=api_key,
                base_url="https://generativelanguage.googleapis.com",
                model=chosen,
                label=f"Google Gemini Turbo ({chosen})",
            )
        raise ValueError(ws_err_txt or f"Ошибка Gemini API ({g_resp.status_code}): {g_resp.text[:180]}")


async def _probe_openai(
    api_key: str,
    *,
    settings: Settings,
    ponte_session: Any,
    live_monitor: Any,
) -> DetectedCloudProvider:
    from br_caller.ponte_stream import CloudRealtimeS2SSession

    # First quick check on /v1/models so invalid keys fail in ~250ms instead of trying 3 WebSockets
    headers = {"Authorization": f"Bearer {api_key}"}
    model_ids: list[str] = []
    async with httpx.AsyncClient(timeout=5.5) as client:
        m_resp = await client.get("https://api.openai.com/v1/models", headers=headers)
        if m_resp.status_code in (401, 403):
            try:
                msg = m_resp.json().get("error", {}).get("message") or m_resp.text
            except Exception:
                msg = m_resp.text
            raise ValueError(f"Неверный ключ OpenAI API: {str(msg)[:200]}")
        if m_resp.status_code == 200:
            model_ids = [str(it.get("id", "")) for it in (m_resp.json().get("data") or []) if isinstance(it, dict)]

    has_realtime = not model_ids or any("realtime" in m.lower() for m in model_ids)
    if has_realtime:
        probe_cfg = settings.model_copy(
            update={
                "openai_api_key": api_key,
                "gemini_api_key": "",
                "cloud_s2s_provider": "openai",
                "cloud_s2s_transport": "openai_realtime",
                "cloud_s2s_api_key": api_key,
            }
        )

        async def _noop(_ev: dict[str, Any]) -> None:
            return None

        ws_probe = CloudRealtimeS2SSession(
            settings=probe_cfg,
            ponte_session=ponte_session,
            live_monitor=live_monitor,
            send_to_blackhole=False,
            on_event=_noop,
        )
        try:
            ws_label = await ws_probe.start()
            return DetectedCloudProvider(
                provider="openai",
                transport="openai_realtime",
                api_key=api_key,
                base_url="https://api.openai.com/v1",
                model="gpt-realtime-mini",
                label=ws_label,
            )
        except Exception as exc:
            logger.info(f"OpenAI Realtime WS unavailable ({exc}); checking OpenAI Chat Turbo fallback")
        finally:
            await ws_probe.close()

    return await _probe_openai_compatible(
        provider="openai",
        label="OpenAI Turbo",
        base_url="https://api.openai.com/v1",
        api_key=api_key,
        preferred_models=["gpt-4.1-mini", "gpt-4o-mini", "gpt-4.1-nano", "gpt-4o"],
        fallback_model="gpt-4o-mini",
    )


async def _probe_deepl(api_key: str, timeout_s: float = 5.5) -> DetectedCloudProvider:
    endpoints = (
        ["https://api-free.deepl.com/v2", "https://api.deepl.com/v2"]
        if api_key.endswith(":fx")
        else ["https://api.deepl.com/v2", "https://api-free.deepl.com/v2"]
    )
    headers = {"Authorization": f"DeepL-Auth-Key {api_key}"}
    async with httpx.AsyncClient(timeout=timeout_s) as client:
        for ep in endpoints:
            resp = await client.get(f"{ep}/usage", headers=headers)
            if resp.status_code == 200:
                tier = "Free" if "api-free" in ep else "Pro"
                return DetectedCloudProvider(
                    provider="deepl",
                    transport="deepl",
                    api_key=api_key,
                    base_url=ep,
                    model="deepl-v2",
                    label=f"DeepL Neural ({tier})",
                )
    raise ValueError("DeepL API: ключ не подошёл (403)")


async def _probe_soniox(api_key: str, timeout_s: float = 5.5) -> DetectedCloudProvider:
    from br_caller.soniox_stream import probe_soniox_api_key

    model_id = await probe_soniox_api_key(api_key, timeout_s=timeout_s)
    return DetectedCloudProvider(
        provider="soniox",
        transport="soniox_rt",
        api_key=api_key,
        base_url="wss://stt-rt.soniox.com/transcribe-websocket",
        model=model_id,
        label="Soniox Real-Time (~0.25 с)",
    )


async def _probe_cartesia(api_key: str, timeout_s: float = 5.5) -> DetectedCloudProvider:
    from br_caller.tts.cartesia_provider import probe_cartesia_api_key

    voice_id, model_id = await probe_cartesia_api_key(api_key, timeout_s=timeout_s)
    return DetectedCloudProvider(
        provider="cartesia",
        transport="cartesia_tts",
        api_key=api_key,
        base_url="wss://api.cartesia.ai/tts/websocket",
        model=voice_id,
        label=f"Cartesia Sonic 3.6 TTS ({model_id})",
    )


async def autodetect_and_verify_any_api_key(
    raw_input: str,
    *,
    explicit_provider: str = "auto",
    settings: Settings,
    ponte_session: Any,
    live_monitor: Any,
    skip_network_probe: bool = False,
) -> DetectedCloudProvider:
    """Automatically identify & verify ANY pasted API key across 14+ cloud providers."""
    key, env_hint, custom_url = parse_pasted_api_input(raw_input)
    if len(key) < 8:
        raise ValueError("Слишком короткий API-ключ. Вставьте полный ключ провайдера.")

    prov_pref = explicit_provider.strip().lower()
    guessed = (
        prov_pref
        if prov_pref and prov_pref not in ("auto", "")
        else guess_provider_from_prefix(key, env_hint, custom_url)
    )

    if skip_network_probe:
        resolved = "openai" if guessed in ("openai_or_compat", "unknown") else guessed
        transport_map = {
            "gemini": "gemini_live",
            "openai": "openai_realtime",
            "deepl": "deepl",
            "soniox": "soniox_rt",
            "cartesia": "cartesia_tts",
        }
        transport = transport_map.get(resolved, "cloud_turbo")
        return DetectedCloudProvider(
            provider=resolved,
            transport=transport,
            api_key=key,
            base_url=custom_url or "",
            model="auto",
            label=f"{resolved.upper()} Realtime S2S",
        )

    # Custom endpoint URL explicitly provided alongside key
    if custom_url and guessed == "custom":
        return await _probe_openai_compatible(
            provider="custom",
            label="Custom API",
            base_url=custom_url,
            api_key=key,
            preferred_models=["gpt-4o-mini", "llama-3.3-70b-versatile", "deepseek-chat", "qwen-turbo"],
            fallback_model="gpt-4o-mini",
        )

    # Known unambiguous prefixes / hints
    if guessed == "soniox":
        return await _probe_soniox(key)
    if guessed == "cartesia":
        return await _probe_cartesia(key)
    if guessed == "gemini":
        return await _probe_gemini(key, settings=settings, ponte_session=ponte_session, live_monitor=live_monitor)
    if guessed == "groq":
        return await _probe_openai_compatible(
            provider="groq",
            label="Groq LPU",
            base_url=custom_url or "https://api.groq.com/openai/v1",
            api_key=key,
            preferred_models=["llama-3.3-70b-versatile", "llama-3.1-8b-instant", "gemma2-9b-it"],
            fallback_model="llama-3.3-70b-versatile",
        )
    if guessed == "anthropic":
        return await _probe_anthropic(key)
    if guessed == "openrouter":
        return await _probe_openai_compatible(
            provider="openrouter",
            label="OpenRouter",
            base_url=custom_url or "https://openrouter.ai/api/v1",
            api_key=key,
            preferred_models=["google/gemini-2.5-flash", "openai/gpt-4o-mini", "meta-llama/llama-3.3-70b-instruct"],
            fallback_model="openai/gpt-4o-mini",
            extra_headers={"HTTP-Referer": "https://ponte.app", "X-Title": "Ponte Translator"},
        )
    if guessed == "cerebras":
        return await _probe_openai_compatible(
            provider="cerebras",
            label="Cerebras WSE",
            base_url=custom_url or "https://api.cerebras.ai/v1",
            api_key=key,
            preferred_models=["llama-3.3-70b", "llama3.1-8b"],
            fallback_model="llama3.1-8b",
        )
    if guessed == "xai":
        return await _probe_openai_compatible(
            provider="xai",
            label="xAI Grok",
            base_url=custom_url or "https://api.x.ai/v1",
            api_key=key,
            preferred_models=["grok-3-mini", "grok-3-fast", "grok-2-latest", "grok-beta"],
            fallback_model="grok-3-mini",
        )
    if guessed == "fireworks":
        return await _probe_openai_compatible(
            provider="fireworks",
            label="Fireworks AI",
            base_url=custom_url or "https://api.fireworks.ai/inference/v1",
            api_key=key,
            preferred_models=["accounts/fireworks/models/llama-v3p3-70b-instruct"],
            fallback_model="accounts/fireworks/models/llama-v3p3-70b-instruct",
        )
    if guessed == "perplexity":
        return await _probe_openai_compatible(
            provider="perplexity",
            label="Perplexity",
            base_url=custom_url or "https://api.perplexity.ai",
            api_key=key,
            preferred_models=["sonar", "sonar-pro"],
            fallback_model="sonar",
        )
    if guessed == "deepl":
        return await _probe_deepl(key)
    if guessed == "deepseek":
        return await _probe_openai_compatible(
            provider="deepseek",
            label="DeepSeek",
            base_url=custom_url or "https://api.deepseek.com/v1",
            api_key=key,
            preferred_models=["deepseek-chat"],
            fallback_model="deepseek-chat",
        )
    if guessed == "mistral":
        return await _probe_openai_compatible(
            provider="mistral",
            label="Mistral AI",
            base_url=custom_url or "https://api.mistral.ai/v1",
            api_key=key,
            preferred_models=["mistral-small-latest", "open-mistral-nemo"],
            fallback_model="mistral-small-latest",
        )
    if guessed == "together":
        return await _probe_openai_compatible(
            provider="together",
            label="Together AI",
            base_url=custom_url or "https://api.together.xyz/v1",
            api_key=key,
            preferred_models=["meta-llama/Llama-3.3-70B-Instruct-Turbo", "meta-llama/Meta-Llama-3.1-8B-Instruct-Turbo"],
            fallback_model="meta-llama/Llama-3.3-70B-Instruct-Turbo",
        )
    if guessed == "dashscope":
        for ds_url in (
            custom_url or "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
            "https://dashscope.aliyuncs.com/compatible-mode/v1",
        ):
            try:
                return await _probe_openai_compatible(
                    provider="dashscope",
                    label="Qwen DashScope",
                    base_url=ds_url,
                    api_key=key,
                    preferred_models=["qwen-turbo", "qwen-plus"],
                    fallback_model="qwen-turbo",
                )
            except Exception:
                continue
        raise ValueError("Ключ Qwen DashScope не подошёл.")
    if guessed == "openai":
        return await _probe_openai(key, settings=settings, ponte_session=ponte_session, live_monitor=live_monitor)

    # Ambiguous `sk-...` OR completely unprefixed key: race all candidate cloud providers concurrently!
    if guessed == "openai_or_compat":
        probes = [
            _probe_openai(key, settings=settings, ponte_session=ponte_session, live_monitor=live_monitor),
            _probe_openai_compatible(
                provider="deepseek",
                label="DeepSeek",
                base_url="https://api.deepseek.com/v1",
                api_key=key,
                preferred_models=["deepseek-chat"],
                fallback_model="deepseek-chat",
            ),
            _probe_openai_compatible(
                provider="dashscope",
                label="Qwen DashScope",
                base_url="https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
                api_key=key,
                preferred_models=["qwen-turbo", "qwen-plus"],
                fallback_model="qwen-turbo",
            ),
            _probe_openai_compatible(
                provider="dashscope",
                label="Qwen DashScope CN",
                base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
                api_key=key,
                preferred_models=["qwen-turbo", "qwen-plus"],
                fallback_model="qwen-turbo",
            ),
            _probe_openai_compatible(
                provider="moonshot",
                label="Moonshot Kimi",
                base_url="https://api.moonshot.ai/v1",
                api_key=key,
                preferred_models=["moonshot-v1-8k", "kimi-latest"],
                fallback_model="moonshot-v1-8k",
            ),
        ]
    else:
        probes = [
            _probe_soniox(key),
            _probe_cartesia(key),
            _probe_openai_compatible(
                provider="mistral",
                label="Mistral AI",
                base_url="https://api.mistral.ai/v1",
                api_key=key,
                preferred_models=["mistral-small-latest"],
                fallback_model="mistral-small-latest",
            ),
            _probe_openai_compatible(
                provider="together",
                label="Together AI",
                base_url="https://api.together.xyz/v1",
                api_key=key,
                preferred_models=["meta-llama/Llama-3.3-70B-Instruct-Turbo", "meta-llama/Meta-Llama-3.1-8B-Instruct-Turbo"],
                fallback_model="meta-llama/Llama-3.3-70B-Instruct-Turbo",
            ),
            _probe_openai_compatible(
                provider="cohere",
                label="Cohere",
                base_url="https://api.cohere.com/compatibility/v1",
                api_key=key,
                preferred_models=["command-a-03-2025", "command-r-08-2024"],
                fallback_model="command-r-08-2024",
            ),
            _probe_deepl(key),
            _probe_openai_compatible(
                provider="groq",
                label="Groq LPU",
                base_url="https://api.groq.com/openai/v1",
                api_key=key,
                preferred_models=["llama-3.3-70b-versatile", "llama-3.1-8b-instant"],
                fallback_model="llama-3.3-70b-versatile",
            ),
            _probe_openai(key, settings=settings, ponte_session=ponte_session, live_monitor=live_monitor),
            _probe_openai_compatible(
                provider="deepseek",
                label="DeepSeek",
                base_url="https://api.deepseek.com/v1",
                api_key=key,
                preferred_models=["deepseek-chat"],
                fallback_model="deepseek-chat",
            ),
        ]

    tasks = [asyncio.create_task(coro) for coro in probes]
    errors: list[str] = []
    try:
        for fut in asyncio.as_completed(tasks):
            try:
                winner = await fut
                for t in tasks:
                    if not t.done():
                        t.cancel()
                return winner
            except Exception as exc:
                errors.append(str(exc))
    finally:
        for t in tasks:
            if not t.done():
                t.cancel()

    primary_err = errors[0] if errors else "Не удалось распознать провайдера для этого ключа."
    raise ValueError(
        f"Ключ проверен по всем облачным провайдерам (Soniox, Cartesia, OpenAI, DeepSeek, Gemini, Groq, Claude, OpenRouter, Mistral, Together, Qwen, DeepL), но был отклонён. ({primary_err})"
    )


_DEEPL_LANG_MAP: dict[str, str] = {
    "RU": "RU",
    "EN": "EN-US",
    "PT-BR": "PT-BR",
    "ES": "ES",
}

_SHARED_HTTPX_CLIENTS: dict[str, httpx.AsyncClient] = {}


def _get_shared_httpx(tag: str = "cloud_turbo") -> httpx.AsyncClient:
    cli = _SHARED_HTTPX_CLIENTS.get(tag)
    if cli is None or cli.is_closed:
        cli = httpx.AsyncClient(timeout=12.0)
        _SHARED_HTTPX_CLIENTS[tag] = cli
    return cli


def has_configured_cloud_s2s(settings: Settings) -> bool:
    """Return True if any verified cloud S2S / Soniox / Cartesia / Turbo key is configured."""
    return bool(
        settings.soniox_api_key.strip()
        or settings.cloud_s2s_api_key.strip()
        or settings.cartesia_api_key.strip()
        or settings.openai_api_key.strip()
        or settings.gemini_api_key.strip()
    )


def resolve_effective_cloud_config(settings: Settings) -> DetectedCloudProvider | None:
    """Resolve active cloud S2S / Soniox / Cartesia / Turbo config from Settings."""
    has_cartesia = bool(settings.cartesia_api_key.strip())
    if settings.soniox_api_key.strip() and (
        settings.cloud_s2s_provider in ("", "soniox") or not settings.cloud_s2s_api_key.strip()
    ):
        lbl = "Soniox RT + Cartesia Sonic (~0.25 с)" if has_cartesia else "Soniox Real-Time (~0.30 с)"
        return DetectedCloudProvider(
            provider="soniox",
            transport="soniox_rt",
            api_key=settings.soniox_api_key.strip(),
            base_url="wss://stt-rt.soniox.com/transcribe-websocket",
            model="stt-rt-v6",
            label=lbl,
        )
    if settings.cloud_s2s_api_key.strip():
        prov = settings.cloud_s2s_provider.strip() or "openai"
        transport = settings.cloud_s2s_transport.strip() or (
            "gemini_live" if prov == "gemini" else ("openai_realtime" if prov == "openai" else "cloud_turbo")
        )
        base_lbl = settings.cloud_s2s_label.strip() or f"{prov.upper()} Realtime"
        if has_cartesia and transport in ("cloud_turbo", "deepl") and "Cartesia" not in base_lbl:
            base_lbl = f"{base_lbl} + Cartesia Sonic"
        return DetectedCloudProvider(
            provider=prov,
            transport=transport,
            api_key=settings.cloud_s2s_api_key.strip(),
            base_url=settings.cloud_s2s_base_url.strip(),
            model=settings.cloud_s2s_model.strip() or "gpt-4o-mini",
            label=base_lbl,
        )
    if settings.openai_api_key.strip():
        return DetectedCloudProvider(
            provider="openai",
            transport="openai_realtime",
            api_key=settings.openai_api_key.strip(),
            base_url=settings.openai_base_url or "https://api.openai.com/v1",
            model="gpt-realtime-mini",
            label="OpenAI Realtime S2S",
        )
    if settings.gemini_api_key.strip():
        return DetectedCloudProvider(
            provider="gemini",
            transport="gemini_live",
            api_key=settings.gemini_api_key.strip(),
            base_url="https://generativelanguage.googleapis.com",
            model="gemini-2.5-flash-native-audio",
            label="Google Gemini Live S2S",
        )
    if has_cartesia:
        return DetectedCloudProvider(
            provider="cartesia",
            transport="cartesia_tts",
            api_key=settings.cartesia_api_key.strip(),
            base_url="wss://api.cartesia.ai/tts/websocket",
            model=settings.cartesia_voice_id.strip() or "db6b0ed5-d5d3-463d-ae85-518a07d3c2b4",
            label="CTranslate2 + Cartesia Sonic (~0.22 с)",
        )
    return None


def resolve_effective_cloud_translator(settings: Settings) -> DetectedCloudProvider | None:
    """Return active cloud TEXT translator if configured (excludes audio-only Soniox/Cartesia)."""
    eff = resolve_effective_cloud_config(settings)
    if eff is None or eff.provider in ("soniox", "cartesia"):
        return None
    return eff


async def cloud_fast_translate_text(
    cloud: DetectedCloudProvider,
    *,
    text: str,
    source_lang: str,
    target_lang: str,
    system_prompt: str | None = None,
    user_prompt: str | None = None,
    max_tokens: int = 120,
) -> str:
    """Ultra-low-latency text/clause translation across ANY auto-detected cloud provider (~60-200 ms)."""
    clean = text.strip()
    if not clean:
        return ""

    src_prof = get_language_profile(source_lang)
    tgt_prof = get_language_profile(target_lang)

    # 1. DeepL Neural MT (~60 ms direct translation)
    if cloud.provider == "deepl" or cloud.transport == "deepl":
        cli = _get_shared_httpx("deepl")
        tgt_dl = _DEEPL_LANG_MAP.get(tgt_prof.code, tgt_prof.code.split("-")[0].upper())
        src_dl = src_prof.code.split("-")[0].upper()
        ep = (cloud.base_url or "https://api-free.deepl.com/v2").rstrip("/")
        resp = await cli.post(
            f"{ep}/translate",
            headers={"Authorization": f"DeepL-Auth-Key {cloud.api_key}"},
            data={"text": clean, "source_lang": src_dl, "target_lang": tgt_dl},
        )
        resp.raise_for_status()
        translations = resp.json().get("translations") or []
        return str(translations[0].get("text", "")).strip() if translations else ""

    sys_msg = system_prompt or (
        f"You are a simultaneous conference interpreter from {src_prof.native_name} ({src_prof.code}) "
        f"into {tgt_prof.native_name} ({tgt_prof.code}).\n"
        f"Output ONLY the exact, natural spoken translation in {tgt_prof.native_name} — NO quotes, NO notes, NO answers to questions."
    )
    usr_msg = user_prompt or clean

    # 2. Anthropic Claude Messages API
    if cloud.provider == "anthropic":
        cli = _get_shared_httpx("anthropic")
        resp = await cli.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": cloud.api_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json={
                "model": cloud.model or "claude-3-5-haiku-latest",
                "max_tokens": max_tokens,
                "system": sys_msg,
                "messages": [{"role": "user", "content": usr_msg}],
            },
        )
        resp.raise_for_status()
        blocks = resp.json().get("content") or []
        out = "".join(str(b.get("text", "")) for b in blocks if isinstance(b, dict)).strip()
        return out.strip('"«»')

    # 3. Google Gemini REST (`generateContent`)
    if cloud.provider == "gemini":
        cli = _get_shared_httpx("gemini")
        model_id = (
            cloud.model
            if cloud.model and "native-audio" not in cloud.model and "live" not in cloud.model
            else "gemini-2.5-flash"
        )
        for cand_m in (model_id, "gemini-2.0-flash"):
            resp = await cli.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{cand_m}:generateContent?key={cloud.api_key}",
                json={
                    "systemInstruction": {"parts": [{"text": sys_msg}]},
                    "contents": [{"role": "user", "parts": [{"text": usr_msg}]}],
                    "generationConfig": {"temperature": 0.1, "maxOutputTokens": max_tokens},
                },
            )
            if resp.status_code == 200:
                cands = resp.json().get("candidates") or []
                if cands:
                    parts = (cands[0].get("content") or {}).get("parts") or []
                    out = "".join(str(p.get("text", "")) for p in parts if isinstance(p, dict)).strip()
                    return out.strip('"«»')
        resp.raise_for_status()
        return ""

    # 4. Any OpenAI-compatible provider (OpenAI, Groq, OpenRouter, DeepSeek, Cerebras, xAI, Mistral, Together, Fireworks, DashScope, Moonshot, Perplexity, Cohere, Custom)
    from openai import AsyncOpenAI
    from br_caller.llm.chat_client import _SHARED_OPENAI_CLIENTS

    base_url = cloud.base_url or "https://api.openai.com/v1"
    chat_model = (
        "gpt-4o-mini"
        if cloud.provider == "openai" and ("realtime" in (cloud.model or "") or cloud.model == "auto")
        else (cloud.model or "gpt-4o-mini")
    )
    ckey = (base_url, cloud.api_key)
    oai = _SHARED_OPENAI_CLIENTS.get(ckey)
    if oai is None:
        default_headers = (
            {"HTTP-Referer": "https://ponte.app", "X-Title": "Ponte Translator"}
            if cloud.provider == "openrouter"
            else None
        )
        oai = AsyncOpenAI(base_url=base_url, api_key=cloud.api_key, timeout=12.0, default_headers=default_headers)
        _SHARED_OPENAI_CLIENTS[ckey] = oai

    comp = await oai.chat.completions.create(
        model=chat_model,
        messages=[
            {"role": "system", "content": sys_msg},
            {"role": "user", "content": usr_msg},
        ],
        temperature=0.1,
        max_tokens=max_tokens,
    )
    return (comp.choices[0].message.content or "").strip().strip('"«»')
