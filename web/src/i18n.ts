export type LangCode = "EN" | "PT-BR" | "ES" | "RU";

export interface UIStrings {
  brandSubtitle: string;
  uiLangLabel: string;
  voiceLangLabel: string;
  heroBadge: string;
  heroTitle: string;
  heroSubtitle: string;
  featuredCallHeading: string;
  featuredCallSub: string;
  cloneHeading: string;
  cloneSub: string;
  cloneDurationBadge: string;
  clonePromptLabel: string;
  cloneReadingPrompt: string;
  recordStartBtn: string;
  recordStopBtn: string;
  uploadVoiceBtn: string;
  useMyVoiceActive: string;
  useMyVoiceInactive: string;
  deleteVoiceBtn: string;
  myVoiceOptionLabel: string;
  studioHeading: string;
  studioSub: string;
  engineLabel: string;
  loadPresetBtn: string;
  synthesizeBtn: string;
  synthesizingBtn: string;
  metricsHeading: string;
  simHeading: string;
  simSub: string;
  goalLabel: string;
  quickIvrHeading: string;
  calleeInputPlaceholder: string;
  sendTurnBtn: string;
  finishCallBtn: string;
  resetSimBtn: string;
  keypadHeading: string;
  summaryHeading: string;
  dialerHeading: string;
  dialerSub: string;
  phoneLabel: string;
  targetNameLabel: string;
  dialTaskLabel: string;
  dialTaskHint: string;
  dialTaskPlaceholder: string;
  dictateStartBtn: string;
  dictateStopBtn: string;
  dictatingStatus: string;
  dialExtraLabel: string;
  dialExtraPlaceholder: string;
  dialTemplatesLabel: string;
  dialTemplates: { label: string; text: string }[];
  testInSimBtn: string;
  placeCallBtn: string;
  twilioReadyBadge: string;
  twilioMissingBadge: string;
  historyHeading: string;
  refreshBtn: string;
  noCallsYet: string;
  samplesHeading: string;
  settingsBtn: string;
  settingsHeading: string;
  saveSettingsBtn: string;
  settingsSavedMsg: string;
}

export const UI_TRANSLATIONS: Record<LangCode, UIStrings> = {
  EN: {
    brandSubtitle: "Autonomous Outbound Voice Agent · Pipecat + Local Neural TTS",
    uiLangLabel: "Interface & Voice Language",
    voiceLangLabel: "Call / Synthesis Language",
    heroBadge: "LOCAL APPLE SILICON VOICE ENGINE · EN · PT-BR · ES · RU",
    heroTitle: "Autonomous Voice Calling in Natural Human Speech",
    heroSubtitle:
      "Clone your own voice in 10–15 seconds, navigate clinic IVR menus with real DTMF tones, converse naturally in English, Brazilian Portuguese, Spanish, or Russian, and get structured reports.",
    featuredCallHeading: "Full Two-Sided Hospital Call Demo",
    featuredCallSub:
      "Listen to a complete 64-second call in one file: ANATEL ringback, hospital IVR, DTMF key 2, receptionist Fernanda, and male AI caller Lucas.",
    cloneHeading: "My Voice Clone — Speak in Your Own Voice",
    cloneSub:
      "Record 10–15 seconds of calm speech in a quiet room (minimum 6s, max 20s). Chatterbox Multilingual V3 will save your voice timbre locally and speak EN, PT-BR, ES, and RU in your own voice.",
    cloneDurationBadge: "Optimal: 10–15 sec",
    clonePromptLabel: "Suggested 12-second script to read aloud:",
    cloneReadingPrompt:
      "Hello! I am recording a short sample of my natural speaking voice so my assistant can make phone calls, ask clear questions, and speak naturally on my behalf in any language.",
    recordStartBtn: "Record Microphone (10–15s)",
    recordStopBtn: "Stop & Save My Voice",
    uploadVoiceBtn: "Upload WAV / M4A",
    useMyVoiceActive: "Speaking in My Voice (Active)",
    useMyVoiceInactive: "Switch to My Cloned Voice",
    deleteVoiceBtn: "Delete Voice",
    myVoiceOptionLabel: "My Cloned Voice (Chatterbox V3 MLX)",
    studioHeading: "Multilingual Voice Studio",
    studioSub:
      "Synthesize realistic telephone speech locally on Apple Silicon in EN, PT-BR, ES, or RU — using your own cloned voice or built-in voices.",
    engineLabel: "Local TTS Engine",
    loadPresetBtn: "Load Preset Inquiry",
    synthesizeBtn: "Synthesize Audio",
    synthesizingBtn: "Synthesizing...",
    metricsHeading: "Synthesis Telemetry",
    simHeading: "Interactive Call & IVR Simulator",
    simSub:
      "Play the clinic IVR or receptionist. The AI caller responds in your selected language and voice, presses DTMF digits, and writes a structured summary.",
    goalLabel: "Call Objective",
    quickIvrHeading: "One-Click Clinic / IVR Prompts",
    calleeInputPlaceholder: "Type what the IVR menu or receptionist says...",
    sendTurnBtn: "Send Reply",
    finishCallBtn: "Finish & Summarize",
    resetSimBtn: "New Session",
    keypadHeading: "DTMF Keypad Monitor",
    summaryHeading: "Structured Call Summary",
    dialerHeading: "Live Twilio Outbound Dialer",
    dialerSub:
      "Place a real phone call via Twilio Media Streams + Silero VAD + Whisper STT once .env is configured.",
    phoneLabel: "Destination Phone (E.164)",
    targetNameLabel: "Clinic / Organization Name",
    dialTaskLabel: "Agent Call Task — What to do & ask on the call",
    dialTaskHint: "Write or dictate in any language — the agent will speak on the call in the selected Call Language.",
    dialTaskPlaceholder: "E.g., Ask if Urgent Care has a venous Doppler ultrasound today for a self-pay patient, hours, and price...",
    dictateStartBtn: "Dictate by Voice",
    dictateStopBtn: "Stop Dictation",
    dictatingStatus: "Transcribing voice...",
    dialExtraLabel: "Caller Name / Extra Info for Receptionist (optional)",
    dialExtraPlaceholder: "E.g., My name is Alex, self-pay patient, can arrive within 1 hour",
    dialTemplatesLabel: "Quick Task Templates:",
    dialTemplates: [
      {
        label: "Clinic & Price",
        text: "Check if they have an on-duty doctor / ultrasound today for a self-pay patient, operating hours, price, and whether a referral is required.",
      },
      {
        label: "Store Stock",
        text: "Ask if the item is currently in stock at this branch, confirm the exact price, and ask if they can hold it until this evening.",
      },
      {
        label: "Book / Schedule",
        text: "Ask about the earliest available appointment slot today or tomorrow, confirm the price and address.",
      },
    ],
    testInSimBtn: "Dry-Run This Task in Simulator",
    placeCallBtn: "Dial Outbound Call",
    twilioReadyBadge: "Twilio Configured",
    twilioMissingBadge: "Configure .env for Live Calls",
    historyHeading: "Saved Call Recordings & Transcripts",
    refreshBtn: "Refresh",
    noCallsYet: "No saved calls yet. Run a simulation above to generate your first call report.",
    samplesHeading: "Prebuilt Benchmark Audio Files",
    settingsBtn: "Settings",
    settingsHeading: "Twilio & LLM Connection Settings",
    saveSettingsBtn: "Save Configuration",
    settingsSavedMsg: "Configuration saved and applied.",
  },
  "PT-BR": {
    brandSubtitle: "Agente de Voz Autônomo · Pipecat + TTS Neural Local",
    uiLangLabel: "Idioma da Interface e Voz",
    voiceLangLabel: "Idioma da Ligação / Voz",
    heroBadge: "MOTOR DE VOZ LOCAL APPLE SILICON · EN · PT-BR · ES · RU",
    heroTitle: "Ligações Inteligentes com Voz Humana Natural",
    heroSubtitle:
      "Clone sua própria voz em 10–15 segundos, navegue por menus URA com tons DTMF reais, converse em Português do Brasil, Inglês, Espanhol ou Russo e receba relatórios estruturados.",
    featuredCallHeading: "Demonstração Completa de Ligação Hospitalar",
    featuredCallSub:
      "Ouça uma ligação completa de 64 segundos em um único arquivo: tom de chamada, URA do hospital, tecla DTMF 2, atendente Fernanda e agente masculino Lucas.",
    cloneHeading: "Minha Voz Clonada — Fale com a Sua Própria Voz",
    cloneSub:
      "Grave de 10 a 15 segundos da sua voz natural em local silencioso (mínimo 6s, máx 20s). O Chatterbox Multilingual V3 salva seu timbre localmente e fala PT-BR, EN, ES e RU com a sua voz.",
    cloneDurationBadge: "Ideal: 10–15 seg",
    clonePromptLabel: "Texto sugerido de ~12 segundos para ler em voz alta:",
    cloneReadingPrompt:
      "Olá, tudo bem? Estou gravando uma amostra curta da minha voz natural para que o meu assistente possa fazer ligações telefônicas e conversar com clareza no meu lugar em qualquer idioma.",
    recordStartBtn: "Gravar Microfone (10–15s)",
    recordStopBtn: "Parar e Salvar Minha Voz",
    uploadVoiceBtn: "Enviar WAV / M4A",
    useMyVoiceActive: "Usando Minha Voz (Ativo)",
    useMyVoiceInactive: "Ativar Minha Voz Clonada",
    deleteVoiceBtn: "Excluir Voz",
    myVoiceOptionLabel: "Minha Voz Clonada (Chatterbox V3 MLX)",
    studioHeading: "Estúdio de Voz Multilíngue",
    studioSub:
      "Sintetize fala telefônica realista localmente no Apple Silicon em EN, PT-BR, ES ou RU — com sua própria voz ou vozes nativas.",
    engineLabel: "Motor TTS Local",
    loadPresetBtn: "Carregar Frase Exemplo",
    synthesizeBtn: "Sintetizar Áudio",
    synthesizingBtn: "Sintetizando...",
    metricsHeading: "Telemetria de Síntese",
    simHeading: "Simulador Interativo de Ligação e URA",
    simSub:
      "Faça o papel da URA ou recepção. O agente responde no idioma e voz selecionados, pressiona dígitos DTMF e gera o resumo final.",
    goalLabel: "Objetivo da Ligação",
    quickIvrHeading: "Respostas Rápidas da URA / Recepção",
    calleeInputPlaceholder: "Digite o que a URA ou atendente diz...",
    sendTurnBtn: "Enviar Fala",
    finishCallBtn: "Encerrar e Resumir",
    resetSimBtn: "Nova Sessão",
    keypadHeading: "Monitor do Teclado DTMF",
    summaryHeading: "Resumo Estruturado da Ligação",
    dialerHeading: "Discador Twilio em Tempo Real",
    dialerSub:
      "Inicie uma ligação real via Twilio Media Streams + Silero VAD + Whisper STT após configurar o .env.",
    phoneLabel: "Telefone de Destino (E.164)",
    targetNameLabel: "Nome do Hospital / Clínica",
    dialTaskLabel: "Tarefa do Agente — O que fazer e perguntar na ligação",
    dialTaskHint: "Escreva ou dite em qualquer idioma — o agente falará na ligação no idioma selecionado.",
    dialTaskPlaceholder: "Ex.: Perguntar se hoje há ultrassom com Doppler venoso particular no Pronto Atendimento, horário e valor...",
    dictateStartBtn: "Ditar por Voz",
    dictateStopBtn: "Parar Ditado",
    dictatingStatus: "Transcrevendo...",
    dialExtraLabel: "Nome / Contexto Extra para o Atendente (opcional)",
    dialExtraPlaceholder: "Ex.: Nome Lucas, paciente particular sem convênio, posso ir em 1 hora",
    dialTemplatesLabel: "Modelos Rápidos de Tarefa:",
    dialTemplates: [
      {
        label: "Clínica e Valor",
        text: "Confirmar se hoje há atendimento / exame de plantão para paciente particular, até que horas atende, valor e se precisa de pedido médico.",
      },
      {
        label: "Estoque em Loja",
        text: "Perguntar se o produto está disponível em estoque hoje na loja, confirmar o preço à vista e o horário de fechamento.",
      },
      {
        label: "Agendamento",
        text: "Verificar o horário disponível mais próximo hoje ou amanhã, confirmar o valor da consulta particular e o endereço.",
      },
    ],
    testInSimBtn: "Testar Tarefa no Simulador",
    placeCallBtn: "Iniciar Ligação",
    twilioReadyBadge: "Twilio Configurado",
    twilioMissingBadge: "Configure o .env para Ligar",
    historyHeading: "Gravações e Transcrições Salvas",
    refreshBtn: "Atualizar",
    noCallsYet: "Nenhuma ligação salva ainda. Execute uma simulação acima para gerar o primeiro relatório.",
    samplesHeading: "Amostras de Áudio Pré-Geradas",
    settingsBtn: "Ajustes",
    settingsHeading: "Configurações Twilio e LLM",
    saveSettingsBtn: "Salvar Configurações",
    settingsSavedMsg: "Configurações salvas com sucesso.",
  },
  ES: {
    brandSubtitle: "Agente de Voz Autónomo · Pipecat + TTS Neuronal Local",
    uiLangLabel: "Idioma de Interfaz y Voz",
    voiceLangLabel: "Idioma de Llamada / Voz",
    heroBadge: "MOTOR DE VOZ LOCAL APPLE SILICON · EN · PT-BR · ES · RU",
    heroTitle: "Llamadas Autónomas con Voz Humana Natural",
    heroSubtitle:
      "Clona tu propia voz en 10–15 segundos, navega por menús IVR con tonos DTMF reales, conversa en Español, Portugués de Brasil, Inglés o Ruso y obtén resúmenes estructurados.",
    featuredCallHeading: "Demostración Completa de Llamada Hospitalaria",
    featuredCallSub:
      "Escucha una llamada completa de 64 segundos en un solo archivo: tono de llamada, IVR del hospital, tecla DTMF 2, recepcionista Fernanda y agente masculino Lucas.",
    cloneHeading: "Mi Voz Clonada — Habla con Tu Propia Voz",
    cloneSub:
      "Graba entre 10 y 15 segundos de tu voz tranquila sin ruido de fondo (mínimo 6s, máx 20s). Chatterbox Multilingual V3 guarda tu timbre localmente y habla ES, PT-BR, EN y RU con tu voz.",
    cloneDurationBadge: "Óptimo: 10–15 seg",
    clonePromptLabel: "Texto sugerido de ~12 segundos para leer en voz alta:",
    cloneReadingPrompt:
      "Hola, ¿qué tal? Estoy grabando una breve muestra de mi voz natural para que mi asistente pueda realizar llamadas telefónicas y conversar con claridad en mi nombre en cualquier idioma.",
    recordStartBtn: "Grabar Micrófono (10–15s)",
    recordStopBtn: "Detener y Guardar Mi Voz",
    uploadVoiceBtn: "Subir WAV / M4A",
    useMyVoiceActive: "Hablando con Mi Voz (Activo)",
    useMyVoiceInactive: "Activar Mi Voz Clonada",
    deleteVoiceBtn: "Borrar Voz",
    myVoiceOptionLabel: "Mi Voz Clonada (Chatterbox V3 MLX)",
    studioHeading: "Estudio de Voz Multilingüe",
    studioSub:
      "Sintetiza voz telefónica realista localmente en Apple Silicon en EN, PT-BR, ES o RU — con tu propia voz clonada o voces integradas.",
    engineLabel: "Motor TTS Local",
    loadPresetBtn: "Cargar Consulta Ejemplo",
    synthesizeBtn: "Sintetizar Audio",
    synthesizingBtn: "Sintetizando...",
    metricsHeading: "Telemetría de Síntesis",
    simHeading: "Simulador Interactivo de Llamada e IVR",
    simSub:
      "Actúa como el menú IVR o la recepción. El agente responde en el idioma y voz elegidos, presiona teclas DTMF y genera un resumen.",
    goalLabel: "Objetivo de la Llamada",
    quickIvrHeading: "Respuestas Rápidas de IVR / Recepción",
    calleeInputPlaceholder: "Escribe lo que dice el IVR o la recepcionista...",
    sendTurnBtn: "Enviar Turno",
    finishCallBtn: "Finalizar y Resumir",
    resetSimBtn: "Nueva Sesión",
    keypadHeading: "Monitor de Teclado DTMF",
    summaryHeading: "Resumen Estructurado de la Llamada",
    dialerHeading: "Marcador Saliente Twilio en Vivo",
    dialerSub:
      "Realiza una llamada telefónica real mediante Twilio Media Streams + Silero VAD + Whisper STT una vez configurado .env.",
    phoneLabel: "Teléfono de Destino (E.164)",
    targetNameLabel: "Nombre de la Clínica / Hospital",
    dialTaskLabel: "Tarea del Agente — Qué hacer y preguntar en la llamada",
    dialTaskHint: "Escribe o dicta en cualquier idioma — el agente hablará en el idioma de llamada elegido.",
    dialTaskPlaceholder: "Ej.: Preguntar si hoy tienen ecografía Doppler venosa de guardia para particular, horario y precio...",
    dictateStartBtn: "Dictar por Voz",
    dictateStopBtn: "Detener Dictado",
    dictatingStatus: "Transcribiendo...",
    dialExtraLabel: "Nombre / Datos Extra para Recepción (opcional)",
    dialExtraPlaceholder: "Ej.: Me llamo Mateo, paciente particular sin seguro, puedo llegar en 1 hora",
    dialTemplatesLabel: "Plantillas Rápidas:",
    dialTemplates: [
      {
        label: "Clínica y Precio",
        text: "Confirmar si hoy tienen atención / estudio de guardia para paciente particular, horario, precio y si requiere orden médica.",
      },
      {
        label: "Stock en Tienda",
        text: "Preguntar si tienen el producto disponible hoy en sucursal, confirmar el precio y hasta qué hora están abiertos.",
      },
      {
        label: "Turno / Reserva",
        text: "Consultar el próximo turno disponible para hoy o mañana, confirmar precio particular y dirección exacta.",
      },
    ],
    testInSimBtn: "Probar Tarea en Simulador",
    placeCallBtn: "Llamar Ahora",
    twilioReadyBadge: "Twilio Listo",
    twilioMissingBadge: "Configura .env para Llamadas Reales",
    historyHeading: "Grabaciones y Transcripciones Guardadas",
    refreshBtn: "Actualizar",
    noCallsYet: "Aún no hay llamadas guardadas. Ejecuta una simulación arriba para crear el primer informe.",
    samplesHeading: "Muestras de Audio Precompiladas",
    settingsBtn: "Ajustes",
    settingsHeading: "Ajustes de Twilio y LLM",
    saveSettingsBtn: "Guardar Ajustes",
    settingsSavedMsg: "Ajustes guardados correctamente.",
  },
  RU: {
    brandSubtitle: "Автономный голосовой AI-агент · Pipecat + локальный нейросетевой TTS",
    uiLangLabel: "Язык интерфейса и голоса",
    voiceLangLabel: "Язык звонка / синтеза",
    heroBadge: "ЛОКАЛЬНЫЙ ГОЛОСОВОЙ ДВИЖОК APPLE SILICON · EN · PT-BR · ES · RU",
    heroTitle: "Голосовые AI-звонки с живой человеческой речью",
    heroSubtitle:
      "Запишите 10–15 секунд своего голоса, чтобы бот говорил вашим тембром на EN, PT-BR, ES и RU, сам проходил IVR-меню клиник тонами DTMF и приносил готовый отчёт.",
    featuredCallHeading: "Полная запись двустороннего звонка в больницу",
    featuredCallSub:
      "Прослушайте весь 64-секундный звонок одним файлом: гудок линии, автоответчик больницы, нажатие кнопки 2 (DTMF), оператор Fernanda и мужской голос бота Lucas.",
    cloneHeading: "Мой голос — клонирование вашего тембра",
    cloneSub:
      "Запишите 10–15 секунд спокойной речи в тишине (минимум 6 сек, максимум 20 сек). Модель Chatterbox Multilingual V3 сохранит образец локально на Mac и будет говорить вашим голосом на любом языке (PT-BR, EN, ES, RU).",
    cloneDurationBadge: "Оптимально: 10–15 сек",
    clonePromptLabel: "Пример текста на ~12 секунд (просто прочитайте вслух):",
    cloneReadingPrompt:
      "Здравствуйте! Сейчас я записываю короткий образец своего обычного голоса, чтобы мой голосовой помощник мог звонить по телефону, вежливо уточнять нужные детали и естественно говорить от моего имени на любом языке.",
    recordStartBtn: "Записать с микрофона (10–15 сек)",
    recordStopBtn: "Остановить и сохранить мой голос",
    uploadVoiceBtn: "Загрузить WAV / M4A",
    useMyVoiceActive: "Говорит моим голосом (включено)",
    useMyVoiceInactive: "Переключить на мой голос",
    deleteVoiceBtn: "Удалить запись",
    myVoiceOptionLabel: "Мой голос — клон (Chatterbox V3 MLX)",
    studioHeading: "Многоязычная студия синтеза голоса",
    studioSub:
      "Генерируйте живую телефонную речь локально на Apple Silicon для EN, PT-BR, ES и RU — вашим собственным голосом или встроенными голосами.",
    engineLabel: "Голос / TTS-движок",
    loadPresetBtn: "Подставить пример фразы",
    synthesizeBtn: "Синтезировать аудио",
    synthesizingBtn: "Синтез речи...",
    metricsHeading: "Метрики синтеза",
    simHeading: "Интерактивный симулятор звонка и IVR",
    simSub:
      "Пишите за автоответчик или регистратуру — бот отвечает выбранным голосом (включая ваш собственный!) на нужном языке, нажимает DTMF и формирует отчёт.",
    goalLabel: "Цель звонка",
    quickIvrHeading: "Быстрые реплики автоответчика и регистратуры",
    calleeInputPlaceholder: "Введите фразу автоответчика или оператора...",
    sendTurnBtn: "Отправить реплику",
    finishCallBtn: "Завершить и создать отчёт",
    resetSimBtn: "Новая сессия",
    keypadHeading: "Монитор DTMF-клавиатуры",
    summaryHeading: "Структурированный итог звонка",
    dialerHeading: "Реальный исходящий звонок через Twilio",
    dialerSub:
      "Запуск настоящего телефонного звонка через Twilio Media Streams + Silero VAD + Whisper STT после заполнения .env.",
    phoneLabel: "Номер назначения (E.164)",
    targetNameLabel: "Название клиники / организации",
    dialTaskLabel: "Задание агенту — что нужно сделать и узнать на звонке",
    dialTaskHint: "Пишите или надиктуйте по-русски — на самом звонке агент будет говорить на выбранном языке (например, PT-BR).",
    dialTaskPlaceholder: "Например: Узнай, работает ли сегодня дежурное УЗИ вен (Doppler venoso) для частного пациента (particular), до скольки приём, сколько стоит и нужно ли направление...",
    dictateStartBtn: "Надиктовать голосом",
    dictateStopBtn: "Остановить запись",
    dictatingStatus: "Распознаю речь...",
    dialExtraLabel: "Кем представиться / доп. детали для оператора (необязательно)",
    dialExtraPlaceholder: "Например: Зовут Дмитрий, оплата частная без страховки (particular), могу подъехать через час",
    dialTemplatesLabel: "Быстрые шаблоны заданий:",
    dialTemplates: [
      {
        label: "Клиника / УЗИ и цена",
        text: "Узнать, есть ли сегодня дежурное УЗИ с венозным допплером для частного пациента (particular), до которого часа ведут приём, сколько стоит и нужно ли направление врача.",
      },
      {
        label: "Магазин / наличие",
        text: "Узнать, есть ли нужный товар сейчас в наличии в этом филиале, уточнить точную цену и до скольки сегодня открыт магазин.",
      },
      {
        label: "Запись / бронь",
        text: "Узнать ближайшее свободное окно для записи на сегодня или завтра, уточнить стоимость приёма и точный адрес входа.",
      },
    ],
    testInSimBtn: "Проверить это задание в симуляторе",
    placeCallBtn: "Позвонить",
    twilioReadyBadge: "Twilio подключён",
    twilioMissingBadge: "Заполните .env для реальных звонков",
    historyHeading: "Сохранённые записи и расшифровки звонков",
    refreshBtn: "Обновить",
    noCallsYet: "Сохранённых звонков пока нет. Запустите симуляцию выше, чтобы получить первый отчёт.",
    samplesHeading: "Готовые эталонные аудио-образцы",
    settingsBtn: "Настройки",
    settingsHeading: "Настройки подключения Twilio и LLM",
    saveSettingsBtn: "Сохранить настройки",
    settingsSavedMsg: "Настройки сохранены и применены.",
  },
};
