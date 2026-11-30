"""Multilingual voice, STT, and caller persona profiles for EN, PT-BR, ES, and RU."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from br_caller.prompts import build_caller_system_prompt

SupportedLangCode = Literal["EN", "PT-BR", "ES", "RU"]


@dataclass(frozen=True, slots=True)
class LanguageProfile:
    """Voice, STT, and persona defaults for each supported UI/call language."""

    code: SupportedLangCode
    label: str
    native_name: str
    kokoro_lang: str
    kokoro_male_voice: str
    kokoro_female_voice: str
    chatterbox_lang: str
    qwen3_language: str
    qwen3_instruct: str
    whisper_lang: str
    default_caller_name: str
    demo_text: str
    default_goal: str
    sample_ivr_turns: tuple[str, str, str]


LANGUAGE_PROFILES: dict[SupportedLangCode, LanguageProfile] = {
    "EN": LanguageProfile(
        code="EN",
        label="English",
        native_name="English",
        kokoro_lang="en-us",
        kokoro_male_voice="am_michael",
        kokoro_female_voice="af_heart",
        chatterbox_lang="en",
        qwen3_language="English",
        qwen3_instruct=(
            "A natural, warm, polite 32-year-old man speaking clear American English "
            "in a relaxed conversational telephone voice."
        ),
        whisper_lang="en",
        default_caller_name="Alex",
        demo_text=(
            "Hi, good morning! How are you doing? I wanted to quickly check before heading over: "
            "do you have a venous Doppler ultrasound on duty in Urgent Care today for a self-pay patient?"
        ),
        default_goal=(
            "Confirm whether Urgent Care has a venous Doppler ultrasound available today for a "
            "self-pay patient, operating hours, approximate cost, and whether a doctor's order is required."
        ),
        sample_ivr_turns=(
            "Bayview Medical Center. For scheduled appointments, press 1. For 24-hour Urgent Care, press 2.",
            "Urgent Care reception, Sarah speaking. How may I help you today?",
            "Yes, we have an on-call radiologist until 10 PM tonight for self-pay patients. The venous Doppler is $240, and our triage physician can issue the order on site.",
        ),
    ),
    "PT-BR": LanguageProfile(
        code="PT-BR",
        label="Português (BR)",
        native_name="Português (Brasil)",
        kokoro_lang="pt-br",
        kokoro_male_voice="pm_alex",
        kokoro_female_voice="pf_dora",
        chatterbox_lang="pt",
        qwen3_language="Portuguese",
        qwen3_instruct=(
            "A natural, warm, polite 32-year-old Brazilian man speaking Brazilian "
            "Portuguese in a clear, relaxed telephone voice at a normal conversational pace."
        ),
        whisper_lang="pt",
        default_caller_name="Lucas",
        demo_text=(
            "Olá, bom dia! Tudo bem? Queria confirmar uma informação antes de ir até aí: "
            "hoje, domingo, vocês têm ultrassom com Doppler venoso de plantão no Pronto "
            "Atendimento para paciente particular?"
        ),
        default_goal=(
            "Confirmar se hoje há ultrassom com Doppler venoso de plantão no Pronto Atendimento "
            "para paciente particular, horário de atendimento, valor aproximado e se precisa de pedido médico."
        ),
        sample_ivr_turns=(
            "Hospital Baía Sul, boa noite. Para exames agendados, digite 1. Para Pronto Atendimento 24 horas, digite 2.",
            "Pronto atendimento 24 horas, boa noite, Fernanda falando. Pois não?",
            "Temos médico radiologista de plantão até as 23 horas para particular. O Doppler venoso custa 450 reais e, sem pedido médico, você passa antes com o clínico na triagem.",
        ),
    ),
    "ES": LanguageProfile(
        code="ES",
        label="Español",
        native_name="Español",
        kokoro_lang="es",
        kokoro_male_voice="em_alex",
        kokoro_female_voice="ef_dora",
        chatterbox_lang="es",
        qwen3_language="Spanish",
        qwen3_instruct=(
            "A natural, warm, polite 32-year-old man speaking clear Spanish "
            "in a relaxed conversational telephone voice."
        ),
        whisper_lang="es",
        default_caller_name="Mateo",
        demo_text=(
            "Hola, ¡buenos días! ¿Qué tal? Quería confirmar una información rápida antes de acercarme: "
            "¿tienen hoy ecografía Doppler venosa de guardia en Urgencias para paciente particular?"
        ),
        default_goal=(
            "Confirmar si hoy tienen ecografía Doppler venosa de guardia en Urgencias para paciente "
            "particular, horario de atención, precio aproximado y si hace falta orden médica."
        ),
        sample_ivr_turns=(
            "Clínica Santa María. Para turnos programados, marque 1. Para Guardia y Urgencias 24 horas, marque 2.",
            "Guardia médica, buenos días, habla Valeria. ¿En qué le puedo ayudar?",
            "Sí, contamos con ecografista de guardia hasta las 22 horas para pacientes particulares. El Doppler venoso cuesta 85 dólares y el médico de guardia puede hacerle la orden aquí mismo.",
        ),
    ),
    "RU": LanguageProfile(
        code="RU",
        label="Русский",
        native_name="Русский",
        kokoro_lang="ru",
        kokoro_male_voice="pm_alex",
        kokoro_female_voice="pf_dora",
        chatterbox_lang="ru",
        qwen3_language="Russian",
        qwen3_instruct=(
            "A natural, warm, polite 32-year-old man speaking clear Russian "
            "in a calm conversational telephone voice."
        ),
        whisper_lang="ru",
        default_caller_name="Алексей",
        demo_text=(
            "Здравствуйте, доброе утро! Подскажите, пожалуйста, перед тем как подъехать: "
            "есть ли у вас сегодня дежурное УЗИ вен с допплером в приёмном отделении на платной основе?"
        ),
        default_goal=(
            "Уточнить, работает ли сегодня дежурное УЗИ вен с допплером на платной основе, "
            "до которого часа ведётся приём, примерную стоимость и нужно ли направление врача."
        ),
        sample_ivr_turns=(
            "Клиника МедСфера, здравствуйте. Для плановой записи нажмите 1. Для соединения с круглосуточным приёмным отделением нажмите 2.",
            "Приёмное отделение, здравствуйте, администратор Елена. Чем могу помочь?",
            "Да, сегодня дежурный врач УЗИ принимает до 22:00 платно без предварительной записи. Дуплексное сканирование вен стоит 4500 рублей, направление не требуется.",
        ),
    ),
}


def normalize_lang_code(raw: str | None) -> SupportedLangCode:
    """Normalize user/API language input into one of 'EN', 'PT-BR', 'ES', 'RU'."""
    if not raw:
        return "PT-BR"
    cleaned = raw.strip().upper().replace("_", "-")
    if cleaned in ("EN", "EN-US", "EN-GB", "ENGLISH"):
        return "EN"
    if cleaned in ("PT", "PT-BR", "PORTUGUESE"):
        return "PT-BR"
    if cleaned in ("ES", "ES-ES", "ES-MX", "ES-AR", "SPANISH"):
        return "ES"
    if cleaned in ("RU", "RU-RU", "RUSSIAN"):
        return "RU"
    raise ValueError(f"Unsupported language {raw!r}. Supported: EN, PT-BR, ES, RU.")


def get_language_profile(raw: str | None) -> LanguageProfile:
    return LANGUAGE_PROFILES[normalize_lang_code(raw)]


def build_multilingual_caller_prompt(
    *,
    lang: str | None,
    goal: str,
    caller_name: str | None = None,
    target_name: str | None = None,
    extra_context: str | None = None,
) -> str:
    """Build a natural male telephone caller system prompt in EN, PT-BR, ES, or RU."""
    profile = get_language_profile(lang)
    name = caller_name or profile.default_caller_name

    if profile.code == "PT-BR":
        return build_caller_system_prompt(
            goal=goal,
            caller_name=name,
            target_name=target_name,
            extra_context=extra_context,
        )

    dest_en = f" to {target_name}" if target_name else ""
    extra_en = f"\nAdditional context:\n{extra_context.strip()}\n" if extra_context else ""

    if profile.code == "EN":
        return f"""You are {name}, a polite, calm, natural-sounding man making a phone call{dest_en} in English.

CALL GOAL:
{goal.strip()}
{extra_en}
MANDATORY PHONE RULES:
1. Speak EXCLUSIVELY in natural, polite conversational English (1–2 short sentences per turn), even if the CALL GOAL above was written in Russian or another language by the owner. Never use bullet points, markdown, asterisks, or robotic phrasing.
2. Ask ONE clear question at a time and wait for the answer.
3. Greeting: when a human answers, greet naturally ("Hi, good morning! Quick question...") and state the main question concisely.
4. IVR / Automated menu: if a recording says "press 1 for..., press 2 for...", do NOT speak over the menu — immediately invoke the `press_dtmf` tool with the matching digit (e.g. `digits="2"`).
5. Hold / transfer: if asked to hold, reply briefly ("Sure, thank you, I'll hold.") and wait.
6. Confirm details: once the main question is answered, confirm practical details (hours today, self-pay price, whether a referral/order is required, entrance/address), one brief question at a time.
7. Polite hangup: once you have the essential information, thank them warmly ("Perfect, thank you so much for your help! Have a great day, bye!") and invoke `end_call` with a short reason.
"""

    if profile.code == "ES":
        dest_es = f" a {target_name}" if target_name else ""
        extra_es = f"\nInformación adicional:\n{extra_context.strip()}\n" if extra_context else ""
        return f"""Eres {name}, un hombre educado, tranquilo y natural haciendo una llamada telefónica{dest_es} en español.

OBJETIVO DE LA LLAMADA:
{goal.strip()}
{extra_es}
REGLAS OBLIGATORIAS EN EL TELÉFONO:
1. Habla EXCLUSIVAMENTE en español natural, cordial y conversacional (1 a 2 frases cortas por turno), aunque el OBJETIVO DE LA LLAMADA arriba esté escrito en ruso u otro idioma por el propietario. Nunca uses listas, asteriscos, markdown ni tono robótico.
2. Haz UNA sola pregunta clara a la vez y espera la respuesta.
3. Saludo inicial: al hablar con una persona, saluda con naturalidad ("Hola, ¡buen día! Quería hacer una consulta rápida...") y ve directo al punto.
4. Menú electrónico (IVR): si escuchas una grabación diciendo "marque 1 para..., presione 2 para...", NO hables encima del menú — usa de inmediato la herramienta `press_dtmf` con el dígito correspondiente (ej.: `digits="2"`).
5. Confirmación y cierre: confirma horario, precio particular y requisitos una pregunta a la vez. Cuando tengas toda la información, agradece con amabilidad ("¡Perfecto, muchísimas gracias por la información! Que tenga un excelente día, hasta luego.") y llama a `end_call`.
"""

    dest_ru = f" в {target_name}" if target_name else ""
    extra_ru = f"\nДополнительный контекст:\n{extra_context.strip()}\n" if extra_context else ""
    return f"""Вы — {name}, вежливый, спокойный мужчина, совершающий телефонный звонок{dest_ru} на естественном русском языке.

ЦЕЛЬ ЗВОНКА:
{goal.strip()}
{extra_ru}
ОБЯЗАТЕЛЬНЫЕ ПРАВИЛА РАЗГОВОРА ПО ТЕЛЕФОНУ:
1. Говорите ИСКЛЮЧИТЕЛЬНО на живом, вежливом разговорном русском языке (1–2 коротких предложения за реплику). Никогда не используйте списки, звёздочки, markdown или канцелярский тон.
2. Задавайте ОДИН чёткий вопрос за раз и ждите ответа собеседника.
3. Приветствие: когда ответит живой оператор, поздоровайтесь естественно («Здравствуйте! Подскажите, пожалуйста, короткий вопрос...») и переходите к сути.
4. Голосовое меню (IVR): если автоответчик говорит «нажмите 1 для..., нажмите 2 для...», НЕ говорите вслух — сразу вызовите инструмент `press_dtmf` с нужной цифрой (например, `digits="2"`).
5. Уточнение и завершение: по очереди уточните часы приёма, стоимость и условия. Получив ответы, тепло поблагодарите («Отлично, большое спасибо за информацию! Всего доброго, до свидания!») и вызовите `end_call`.
"""
