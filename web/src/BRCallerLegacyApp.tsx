import { useCallback, useEffect, useRef, useState } from "react";
import {
  BookOpen,
  CheckCircle2,
  ChevronRight,
  Globe,
  Hash,
  HelpCircle,
  Info,
  Mic,
  Mic2,
  Moon,
  PhoneCall,
  PhoneOff,
  Power,
  RefreshCw,
  Send,
  Settings2,
  ShieldCheck,
  Sparkles,
  Square,
  Sun,
  Trash2,
  Upload,
  Volume2,
  X,
} from "lucide-react";
import { convertBlobToWav } from "./audioRecorder";
import { HeroBackdrop } from "./components/HeroBackdrop";
import { NeuAudioPlayer } from "./components/NeuAudioPlayer";
import { NeuHint } from "./components/NeuHint";
import { PonteSection } from "./components/PonteSection";
import { RiseHeading } from "./components/RiseHeading";
import { LangCode, UI_TRANSLATIONS } from "./i18n";

type AppTabMode = "all" | "ponte" | "dialer" | "voice" | "simulator";

const LANG_OPTIONS: { code: LangCode; badge: string; label: string }[] = [
  { code: "EN", badge: "EN", label: "English" },
  { code: "PT-BR", badge: "PT-BR", label: "Português (BR)" },
  { code: "ES", badge: "ES", label: "Español" },
  { code: "RU", badge: "RU", label: "Русский" },
];

const KEYPAD_KEYS = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "*", "0", "#"];

interface BackendLangInfo {
  code: LangCode;
  label: string;
  native_name: string;
  kokoro_voice: string;
  default_caller_name: string;
  demo_text: string;
  default_goal: string;
  sample_ivr_turns: string[];
}

interface PrebuiltSample {
  filename: string;
  label: string;
  url: string;
  duration_s: number;
  sample_rate: number;
}

interface VoiceProfileStatus {
  exists: boolean;
  active: boolean;
  duration_s: number;
  sample_rate: number;
  created_at: string | null;
  audio_url: string | null;
  recommended_min_s: number;
  recommended_max_s: number;
}

interface AppConfig {
  languages: BackendLangInfo[];
  tts_providers: string[];
  default_tts_provider: string;
  voice_profile?: VoiceProfileStatus;
  llm_provider: string;
  llm_model: string;
  stt_provider: string;
  twilio_ready: boolean;
  prebuilt_samples: PrebuiltSample[];
}

interface TTSResult {
  audio_url: string;
  filename: string;
  language: string;
  provider: string;
  voice: string;
  sample_rate: number;
  duration_s: number;
  synthesis_time_s: number;
  rtf: number;
}

interface TranscriptItem {
  timestamp: string;
  role: "agent" | "callee" | "dtmf" | "system";
  text: string;
}

interface CallSummaryData {
  outcome: string;
  answer_found: boolean;
  headline_ru: string;
  summary_ru: string;
  details_ru?: {
    availability?: string | null;
    hours?: string | null;
    price?: string | null;
    requirements?: string | null;
    address_or_entrance?: string | null;
    next_steps?: string | null;
  };
  key_quotes_pt?: string[];
}

interface SavedCallMeta {
  call_id: string;
  mode: string;
  to_number: string;
  goal: string;
  started_at: string;
  status: string;
  dtmf_sent?: string[];
}

interface CallDetailPayload {
  metadata: SavedCallMeta;
  transcript: TranscriptItem[];
  summary: CallSummaryData | null;
  recording_url: string | null;
}

const FALLBACK_PRESETS: Record<
  LangCode,
  { demoText: string; goal: string; turns: string[] }
> = {
  EN: {
    demoText:
      "Hi, good morning! How are you doing? I wanted to quickly check before heading over: do you have a venous Doppler ultrasound on duty in Urgent Care today for a self-pay patient?",
    goal: "Confirm whether Urgent Care has a venous Doppler ultrasound available today for a self-pay patient, operating hours, and approximate cost.",
    turns: [
      "Bayview Medical Center. For scheduled appointments, press 1. For 24-hour Urgent Care, press 2.",
      "Urgent Care reception, Sarah speaking. How may I help you today?",
      "Yes, we have an on-call radiologist until 10 PM tonight for self-pay patients. The venous Doppler is $240.",
    ],
  },
  "PT-BR": {
    demoText:
      "Olá, bom dia! Tudo bem? Queria confirmar uma informação antes de ir até aí: hoje, domingo, vocês têm ultrassom com Doppler venoso de plantão no Pronto Atendimento para paciente particular?",
    goal: "Confirmar se hoje há ultrassom com Doppler venoso de plantão no Pronto Atendimento para paciente particular, horário de atendimento, valor aproximado e se precisa de pedido médico.",
    turns: [
      "Hospital Baía Sul, boa noite. Para exames agendados, digite 1. Para Pronto Atendimento 24 horas, digite 2.",
      "Pronto atendimento 24 horas, boa noite, Fernanda falando. Pois não?",
      "Temos médico radiologista de plantão até as 23 horas para particular. O Doppler venoso custa 450 reais e, sem pedido médico, passa antes na triagem.",
    ],
  },
  ES: {
    demoText:
      "Hola, ¡buenos días! ¿Qué tal? Quería confirmar una información rápida antes de acercarme: ¿tienen hoy ecografía Doppler venosa de guardia en Urgencias para paciente particular?",
    goal: "Confirmar si hoy tienen ecografía Doppler venosa de guardia en Urgencias para paciente particular, horario, precio aproximado y si hace falta orden médica.",
    turns: [
      "Clínica Santa María. Para turnos programados, marque 1. Para Guardia y Urgencias 24 horas, marque 2.",
      "Guardia médica, buenos días, habla Valeria. ¿En qué le puedo ayudar?",
      "Sí, contamos con ecografista de guardia hasta las 22 horas para pacientes particulares. El Doppler venoso cuesta 85 dólares.",
    ],
  },
  RU: {
    demoText:
      "Здравствуйте, доброе утро! Подскажите, пожалуйста, перед тем как подъехать: есть ли у вас сегодня дежурное УЗИ вен с допплером в приёмном отделении на платной основе?",
    goal: "Уточнить, работает ли сегодня дежурное УЗИ вен с допплером на платной основе, до которого часа приём, стоимость и нужно ли направление.",
    turns: [
      "Клиника МедСфера, здравствуйте. Для плановой записи нажмите 1. Для соединения с круглосуточным приёмным отделением нажмите 2.",
      "Приёмное отделение, здравствуйте, администратор Елена. Чем могу помочь?",
      "Да, сегодня дежурный врач УЗИ принимает до 22:00 платно без записи. Дуплексное сканирование вен стоит 4500 рублей.",
    ],
  },
};

export function BRCallerLegacyApp() {
  const [uiLang, setUiLang] = useState<LangCode>(() => {
    try {
      const saved = localStorage.getItem("ponte_native_lang") as LangCode | null;
      return saved && ["EN", "PT-BR", "ES", "RU"].includes(saved) ? saved : "RU";
    } catch {
      return "RU";
    }
  });
  const [voiceLang, setVoiceLang] = useState<LangCode>(() => {
    try {
      const saved = localStorage.getItem("ponte_reply_lang") as LangCode | null;
      return saved && ["EN", "PT-BR", "ES", "RU"].includes(saved) ? saved : "PT-BR";
    } catch {
      return "PT-BR";
    }
  });
  const [theme, setTheme] = useState<"light" | "dark">(() => {
    try {
      return localStorage.getItem("brcaller_theme") === "dark" ? "dark" : "light";
    } catch {
      return "light";
    }
  });
  const [activeTab, setActiveTab] = useState<AppTabMode>("dialer");
  const [showGuide, setShowGuide] = useState<boolean>(false);
  const [showAbout, setShowAbout] = useState<boolean>(false);
  const [config, setConfig] = useState<AppConfig | null>(null);
  const [ttsProvider, setTtsProvider] = useState<string>("kokoro");
  const dialerSectionRef = useRef<HTMLElement | null>(null);
  const aboutSectionRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try {
      localStorage.setItem("brcaller_theme", theme);
    } catch {
      // Ignore storage error
    }
  }, [theme]);

  const toggleTheme = () => {
    setTheme((prev) => (prev === "light" ? "dark" : "light"));
  };

  // Settings Modal / Drawer state
  const [showSettings, setShowSettings] = useState<boolean>(false);
  const [cfgAccountSid, setCfgAccountSid] = useState<string>("");
  const [cfgAuthToken, setCfgAuthToken] = useState<string>("");
  const [cfgAuthTokenMasked, setCfgAuthTokenMasked] = useState<string>("");
  const [cfgFromNumber, setCfgFromNumber] = useState<string>("");
  const [cfgPublicUrl, setCfgPublicUrl] = useState<string>("");
  const [cfgLlmProvider, setCfgLlmProvider] = useState<string>("ollama");
  const [cfgLlmModel, setCfgLlmModel] = useState<string>("qwen2.5:7b");
  const [cfgApiKey, setCfgApiKey] = useState<string>("");
  const [settingsMsg, setSettingsMsg] = useState<string | null>(null);
  const [settingsBusy, setSettingsBusy] = useState<boolean>(false);

  // Voice Cloning Profile state
  const [voiceProfile, setVoiceProfile] = useState<VoiceProfileStatus | null>(null);
  const [recordingMic, setRecordingMic] = useState<boolean>(false);
  const [recordSeconds, setRecordSeconds] = useState<number>(0);
  const [cloneBusy, setCloneBusy] = useState<boolean>(false);
  const [cloneMessage, setCloneMessage] = useState<string | null>(null);
  const [cloneError, setCloneError] = useState<string | null>(null);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const recordedChunksRef = useRef<BlobPart[]>([]);
  const recordTimerRef = useRef<number | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  // Voice Studio state
  const [studioText, setStudioText] = useState<string>(FALLBACK_PRESETS["PT-BR"].demoText);
  const [studioBusy, setStudioBusy] = useState<boolean>(false);
  const [studioResult, setStudioResult] = useState<TTSResult | null>(null);
  const [studioPlaySeq, setStudioPlaySeq] = useState<number>(0);
  const [studioError, setStudioError] = useState<string | null>(null);

  // Interactive Simulator state
  const [simSessionId, setSimSessionId] = useState<string | null>(null);
  const [simGoal, setSimGoal] = useState<string>(FALLBACK_PRESETS["PT-BR"].goal);
  const [calleeInput, setCalleeInput] = useState<string>("");
  const [simBusy, setSimBusy] = useState<boolean>(false);
  const [simTranscript, setSimTranscript] = useState<TranscriptItem[]>([]);
  const [simDtmfHistory, setSimDtmfHistory] = useState<string[]>([]);
  const [lastDtmfKey, setLastDtmfKey] = useState<string | null>(null);
  const [simSummary, setSimSummary] = useState<CallSummaryData | null>(null);
  const [simEnded, setSimEnded] = useState<boolean>(false);
  const [simTurnAudioUrl, setSimTurnAudioUrl] = useState<string | null>(null);
  const [simPlaySeq, setSimPlaySeq] = useState<number>(0);
  const [simError, setSimError] = useState<string | null>(null);

  // Outbound Twilio Dialer & Saved Calls state
  const [toNumber, setToNumber] = useState<string>("+554832297777");
  const [targetName, setTargetName] = useState<string>("Hospital Baía Sul");
  const [dialGoal, setDialGoal] = useState<string>(
    UI_TRANSLATIONS["RU"].dialTemplates[0].text
  );
  const [dialExtra, setDialExtra] = useState<string>("");
  const [dictatingTask, setDictatingTask] = useState<boolean>(false);
  const [transcribingTask, setTranscribingTask] = useState<boolean>(false);
  const taskRecorderRef = useRef<MediaRecorder | null>(null);
  const taskChunksRef = useRef<BlobPart[]>([]);
  const simSectionRef = useRef<HTMLElement | null>(null);
  const [dialStatus, setDialStatus] = useState<string | null>(null);
  const [dialBusy, setDialBusy] = useState<boolean>(false);

  const [savedCalls, setSavedCalls] = useState<SavedCallMeta[]>([]);
  const [selectedCall, setSelectedCall] = useState<CallDetailPayload | null>(null);

  const t = UI_TRANSLATIONS[uiLang];

  const getLangPreset = useCallback(
    (code: LangCode) => {
      const fromServer = config?.languages.find((l) => l.code === code);
      if (fromServer) {
        return {
          demoText: fromServer.demo_text,
          goal: fromServer.default_goal,
          turns: fromServer.sample_ivr_turns,
        };
      }
      return FALLBACK_PRESETS[code];
    },
    [config]
  );

  const fetchCalls = useCallback(async () => {
    try {
      const res = await fetch("/api/calls?limit=15");
      if (res.ok) {
        const data = await res.json();
        setSavedCalls(data.calls || []);
      }
    } catch {
      // Ignore offline fetch error
    }
  }, []);

  const refreshConfig = useCallback(async () => {
    try {
      const res = await fetch("/api/config");
      if (res.ok) {
        const data: AppConfig = await res.json();
        setConfig(data);
        if (data.voice_profile) {
          setVoiceProfile(data.voice_profile);
        }
        setTtsProvider(data.default_tts_provider || "kokoro");
      }
    } catch {
      // Keep fallback defaults
    }
  }, []);

  const loadRuntimeSettings = useCallback(async () => {
    try {
      const res = await fetch("/api/settings");
      if (res.ok) {
        const s = await res.json();
        setCfgAccountSid(s.twilio_account_sid || "");
        setCfgAuthTokenMasked(s.twilio_auth_token_masked || "");
        setCfgAuthToken("");
        setCfgFromNumber(s.twilio_from_number || "");
        setCfgPublicUrl(s.public_base_url || "");
        setCfgLlmProvider(s.llm_provider || "ollama");
        setCfgLlmModel(s.llm_model || "qwen2.5:7b");
        setCfgApiKey("");
      }
    } catch {
      // Ignore error
    }
  }, []);

  useEffect(() => {
    refreshConfig();
    fetchCalls();
  }, [refreshConfig, fetchCalls]);

  const handleOpenSettings = async () => {
    setSettingsMsg(null);
    await loadRuntimeSettings();
    setShowSettings((prev) => !prev);
  };

  const handleSaveSettings = async (e: React.FormEvent) => {
    e.preventDefault();
    setSettingsBusy(true);
    setSettingsMsg(null);
    try {
      const payload: Record<string, string> = {
        twilio_account_sid: cfgAccountSid,
        twilio_from_number: cfgFromNumber,
        public_base_url: cfgPublicUrl,
        llm_provider: cfgLlmProvider,
        llm_model: cfgLlmModel,
      };
      if (cfgAuthToken.trim()) {
        payload.twilio_auth_token = cfgAuthToken.trim();
      }
      if (cfgApiKey.trim()) {
        if (cfgLlmProvider === "openai") payload.openai_api_key = cfgApiKey.trim();
        if (cfgLlmProvider === "anthropic") payload.anthropic_api_key = cfgApiKey.trim();
        if (cfgLlmProvider === "gemini") payload.gemini_api_key = cfgApiKey.trim();
      }
      const res = await fetch("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (res.ok) {
        const updated = await res.json();
        setCfgAuthTokenMasked(updated.twilio_auth_token_masked || "");
        setCfgAuthToken("");
        setCfgApiKey("");
        setSettingsMsg(t.settingsSavedMsg);
        await refreshConfig();
      }
    } finally {
      setSettingsBusy(false);
    }
  };

  const uploadVoiceBlob = useCallback(async (blob: Blob, filename: string) => {
    setCloneBusy(true);
    setCloneError(null);
    setCloneMessage(null);
    try {
      const formData = new FormData();
      formData.append("file", blob, filename);
      const res = await fetch("/api/voice-profile", {
        method: "POST",
        body: formData,
      });
      const data = await res.json().catch(() => ({ detail: res.statusText }));
      if (!res.ok) {
        throw new Error(data.detail || "Voice profile upload failed");
      }
      setVoiceProfile(data);
      setTtsProvider("my-voice");
      setCloneMessage(
        `OK (${data.duration_s}s · ${data.sample_rate} Hz)`
      );
    } catch (err) {
      setCloneError(err instanceof Error ? err.message : String(err));
    } finally {
      setCloneBusy(false);
    }
  }, []);

  const stopMicRecording = useCallback(() => {
    if (recordTimerRef.current !== null) {
      window.clearInterval(recordTimerRef.current);
      recordTimerRef.current = null;
    }
    if (mediaRecorderRef.current && mediaRecorderRef.current.state !== "inactive") {
      mediaRecorderRef.current.stop();
    }
    setRecordingMic(false);
  }, []);

  const startMicRecording = async () => {
    if (recordingMic || cloneBusy) return;
    setCloneError(null);
    setCloneMessage(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      recordedChunksRef.current = [];
      const recorder = new MediaRecorder(stream);
      mediaRecorderRef.current = recorder;

      recorder.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) {
          recordedChunksRef.current.push(ev.data);
        }
      };

      recorder.onstop = async () => {
        stream.getTracks().forEach((track) => track.stop());
        const rawBlob = new Blob(recordedChunksRef.current, {
          type: recorder.mimeType || "audio/webm",
        });
        const converted = await convertBlobToWav(rawBlob);
        await uploadVoiceBlob(converted.blob, converted.filename);
      };

      recorder.start(200);
      setRecordSeconds(0);
      setRecordingMic(true);

      const startedAt = Date.now();
      recordTimerRef.current = window.setInterval(() => {
        const elapsed = (Date.now() - startedAt) / 1000;
        setRecordSeconds(elapsed);
        if (elapsed >= 20.0) {
          stopMicRecording();
        }
      }, 100);
    } catch (err) {
      setCloneError(
        `Mic error: ${err instanceof Error ? err.message : String(err)}`
      );
    }
  };

  const handleUploadVoiceFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    await uploadVoiceBlob(file, file.name);
  };

  const handleToggleMyVoice = async () => {
    if (!voiceProfile?.exists || cloneBusy) return;
    const nextActive = !(voiceProfile.active && ttsProvider === "my-voice");
    setCloneBusy(true);
    setCloneError(null);
    try {
      const res = await fetch("/api/voice-profile/toggle", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ active: nextActive }),
      });
      if (res.ok) {
        const data: VoiceProfileStatus = await res.json();
        setVoiceProfile(data);
        setTtsProvider(nextActive ? "my-voice" : "kokoro");
      }
    } finally {
      setCloneBusy(false);
    }
  };

  const handleDeleteVoiceProfile = async () => {
    if (cloneBusy) return;
    setCloneBusy(true);
    setCloneError(null);
    setCloneMessage(null);
    try {
      const res = await fetch("/api/voice-profile", { method: "DELETE" });
      if (res.ok) {
        const data: VoiceProfileStatus = await res.json();
        setVoiceProfile(data);
        if (ttsProvider === "my-voice") {
          setTtsProvider("kokoro");
        }
      }
    } finally {
      setCloneBusy(false);
    }
  };

  const handleSelectNativeLanguage = (code: LangCode) => {
    setUiLang(code);
    try {
      localStorage.setItem("ponte_native_lang", code);
    } catch {
      // Ignore storage error
    }
    if (voiceLang === code) {
      const fallbackReply: LangCode = code === "RU" ? "PT-BR" : "RU";
      setVoiceLang(fallbackReply);
      try {
        localStorage.setItem("ponte_reply_lang", fallbackReply);
      } catch {
        // Ignore storage error
      }
      const preset = getLangPreset(fallbackReply);
      setStudioText(preset.demoText);
      if (!simSessionId) {
        setSimGoal(preset.goal);
      }
    }
  };

  const handleSelectVoiceLanguage = (code: LangCode) => {
    setVoiceLang(code);
    try {
      localStorage.setItem("ponte_reply_lang", code);
    } catch {
      // Ignore storage error
    }
    const preset = getLangPreset(code);
    setStudioText(preset.demoText);
    if (!simSessionId) {
      setSimGoal(preset.goal);
    }
  };

  const handleSynthesizeStudio = async () => {
    if (!studioText.trim() || studioBusy) return;
    setStudioBusy(true);
    setStudioError(null);
    try {
      const res = await fetch("/api/tts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text: studioText.trim(),
          language: voiceLang,
          provider: ttsProvider,
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: res.statusText }));
        throw new Error(err.detail || "TTS request failed");
      }
      const data: TTSResult = await res.json();
      setStudioResult(data);
      setStudioPlaySeq((n) => n + 1);
    } catch (err) {
      setStudioError(err instanceof Error ? err.message : String(err));
    } finally {
      setStudioBusy(false);
    }
  };

  const sendSimTurn = async (textOverride?: string) => {
    const text = (textOverride ?? calleeInput).trim();
    if (!text || simBusy || simEnded) return;
    setSimBusy(true);
    setSimError(null);
    if (!textOverride) setCalleeInput("");

    try {
      const res = await fetch("/api/simulate/turn", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          session_id: simSessionId,
          language: voiceLang,
          provider: ttsProvider,
          goal: simGoal,
          target_name: targetName,
          callee_text: text,
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: res.statusText }));
        throw new Error(err.detail || "Simulation turn failed");
      }
      const data = await res.json();
      setSimSessionId(data.session_id);
      setSimTranscript(data.transcript || []);
      if (data.dtmf_digits?.length) {
        setSimDtmfHistory((prev) => [...prev, ...data.dtmf_digits]);
        const latestChar = String(data.dtmf_digits[data.dtmf_digits.length - 1]).slice(-1);
        setLastDtmfKey(latestChar);
      }
      if (data.summary) {
        setSimSummary(data.summary);
      }
      if (data.ended) {
        setSimEnded(true);
        await fetchCalls();
      }
      const playableUrl = data.audio_url || data.dtmf_audio_url || null;
      if (playableUrl) {
        setSimTurnAudioUrl(playableUrl);
        setSimPlaySeq((n) => n + 1);
      }
    } catch (err) {
      setSimError(err instanceof Error ? err.message : String(err));
    } finally {
      setSimBusy(false);
    }
  };

  const handleFinishSimulation = async () => {
    if (!simSessionId || simBusy) return;
    setSimBusy(true);
    setSimError(null);
    try {
      const res = await fetch("/api/simulate/finish", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: simSessionId }),
      });
      if (res.ok) {
        const data = await res.json();
        setSimSummary(data.summary);
        setSimEnded(true);
        if (data.recording_url) {
          setSimTurnAudioUrl(data.recording_url);
        }
        await fetchCalls();
      }
    } catch (err) {
      setSimError(err instanceof Error ? err.message : String(err));
    } finally {
      setSimBusy(false);
    }
  };

  const handleResetSimulation = () => {
    setSimSessionId(null);
    setSimTranscript([]);
    setSimDtmfHistory([]);
    setLastDtmfKey(null);
    setSimSummary(null);
    setSimEnded(false);
    setSimTurnAudioUrl(null);
    setSimError(null);
    setSimGoal(getLangPreset(voiceLang).goal);
  };

  const startTaskDictation = async () => {
    if (dictatingTask || transcribingTask) return;
    setDialStatus(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
      taskChunksRef.current = [];
      const recorder = new MediaRecorder(stream);
      taskRecorderRef.current = recorder;

      recorder.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) {
          taskChunksRef.current.push(ev.data);
        }
      };

      recorder.onstop = async () => {
        stream.getTracks().forEach((tr) => tr.stop());
        setDictatingTask(false);
        setTranscribingTask(true);
        try {
          const rawBlob = new Blob(taskChunksRef.current, {
            type: recorder.mimeType || "audio/webm",
          });
          const converted = await convertBlobToWav(rawBlob);
          const formData = new FormData();
          formData.append("file", converted.blob, converted.filename);
          const res = await fetch(`/api/stt?language=${encodeURIComponent(uiLang)}`, {
            method: "POST",
            body: formData,
          });
          const data = await res.json().catch(() => ({ detail: res.statusText }));
          if (!res.ok) {
            throw new Error(data.detail || "STT failed");
          }
          if (data.text) {
            setDialGoal((prev) => (prev.trim() ? `${prev.trim()} ${data.text}` : data.text));
          }
        } catch (err) {
          setDialStatus(`Error: ${err instanceof Error ? err.message : String(err)}`);
        } finally {
          setTranscribingTask(false);
        }
      };

      recorder.start(200);
      setDictatingTask(true);
    } catch (err) {
      setDialStatus(`Mic error: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const stopTaskDictation = () => {
    if (taskRecorderRef.current && taskRecorderRef.current.state !== "inactive") {
      taskRecorderRef.current.stop();
    }
  };

  const handleSendTaskToSimulator = () => {
    setSimSessionId(null);
    setSimTranscript([]);
    setSimDtmfHistory([]);
    setLastDtmfKey(null);
    setSimSummary(null);
    setSimEnded(false);
    setSimTurnAudioUrl(null);
    setSimError(null);
    setSimGoal(dialGoal.trim() || getLangPreset(voiceLang).goal);
    simSectionRef.current?.scrollIntoView({ behavior: "instant", block: "start" });
  };

  const handlePlaceOutboundCall = async () => {
    if (!toNumber.trim() || !dialGoal.trim() || dialBusy) return;
    setDialBusy(true);
    setDialStatus(null);
    try {
      const res = await fetch("/api/call", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          to_number: toNumber.trim(),
          goal: dialGoal.trim(),
          language: voiceLang,
          provider: ttsProvider,
          target_name: targetName.trim() || undefined,
          extra_context: dialExtra.trim() || undefined,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || "Failed to place call");
      }
      setDialStatus(
        `OK — Call ID: ${data.call_id} | Twilio SID: ${data.twilio_call_sid} (${data.status})`
      );
      await fetchCalls();
    } catch (err) {
      setDialStatus(`Error: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setDialBusy(false);
    }
  };

  const handleInspectCall = async (callId: string) => {
    try {
      const res = await fetch(`/api/calls/${encodeURIComponent(callId)}`);
      if (res.ok) {
        const detail: CallDetailPayload = await res.json();
        setSelectedCall(detail);
      }
    } catch {
      // Ignore error
    }
  };

  const featuredSample =
    config?.prebuilt_samples.find((s) => s.filename === "demo_full_call_pt_br.wav") ||
    config?.prebuilt_samples[0];

  const activePreset = getLangPreset(voiceLang);
  const myVoiceIsLive = Boolean(voiceProfile?.exists && ttsProvider === "my-voice");

  return (
    <div className="neu-surface min-h-screen text-[#2B313B]">
      {/* Neumorphic Top Bar */}
      <header className="neu-header-glass sticky top-0 z-30 px-4 pt-3 pb-2 backdrop-blur-md">
        <div className="neu-card mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-5 py-3">
          <div className="flex items-center gap-3.5">
            <div className="neu-btn-primary flex h-10 w-10 items-center justify-center rounded-full">
              <PhoneCall className="h-4 w-4" />
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2 text-sm font-bold tracking-tight text-[#222731]">
                <span>BR-Caller</span>
                <span className="neu-inset-pill px-2 py-0.5 font-mono text-[10px] font-semibold text-[#2546C8]">
                  v0.4.0 · by Ternara Studio
                </span>
                <span className="h-2 w-2 rounded-full bg-[#10B981]" title="Engine Online" />
              </div>
              <p className="text-[11px] font-medium text-[#737D8C]">{t.brandSubtitle}</p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            {/* Live Channel Route Pill */}
            <div className="neu-inset-pill hidden items-center gap-2 px-3.5 py-1.5 font-mono text-xs font-bold text-[#2546C8] sm:inline-flex">
              <Globe className="h-3.5 w-3.5" />
              <span>
                {uiLang} ⇄ {voiceLang}
              </span>
            </div>

            {/* Dark / Light Theme Toggle Button */}
            <button
              type="button"
              onClick={toggleTheme}
              title={
                theme === "light"
                  ? "Переключить на тёмную тему"
                  : "Переключить на светлую тему"
              }
              aria-label="Toggle dark or light theme"
              className="neu-btn inline-flex cursor-pointer items-center gap-1.5 rounded-full px-3.5 py-1.5 text-xs font-semibold text-[#5B6576]"
            >
              {theme === "light" ? (
                <>
                  <Moon className="h-3.5 w-3.5 text-[#2546C8]" />
                  <span>{uiLang === "RU" ? "Тёмная" : uiLang === "PT-BR" ? "Escuro" : uiLang === "ES" ? "Oscuro" : "Dark"}</span>
                </>
              ) : (
                <>
                  <Sun className="h-3.5 w-3.5 text-[#F59E0B]" />
                  <span>{uiLang === "RU" ? "Светлая" : uiLang === "PT-BR" ? "Claro" : uiLang === "ES" ? "Claro" : "Light"}</span>
                </>
              )}
            </button>

            {/* Guide / Hints pill button */}
            <button
              type="button"
              onClick={() => setShowGuide((v) => !v)}
              title="Показать / скрыть подсказки по приложению"
              className={`inline-flex cursor-pointer items-center gap-1.5 rounded-full px-3.5 py-1.5 text-xs font-semibold ${
                showGuide ? "neu-pressed text-[#2546C8]" : "neu-btn text-[#5B6576]"
              }`}
            >
              <HelpCircle className="h-3.5 w-3.5" />
              <span>Подсказки</span>
            </button>

            {/* Settings circular button */}
            <button
              type="button"
              onClick={handleOpenSettings}
              title={t.settingsBtn}
              aria-label={t.settingsBtn}
              className={`flex h-9 w-9 cursor-pointer items-center justify-center rounded-full ${
                showSettings ? "neu-pressed text-[#2546C8]" : "neu-btn text-[#5B6576]"
              }`}
            >
              <Settings2 className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Mode Switcher Tabs Bar (Ponte / Find & Call / Voice Clone / Simulator) */}
        <div className="mx-auto mt-3 flex max-w-6xl justify-center">
          <nav
            aria-label="Разделы мультитула"
            className="neu-inset-pill inline-flex flex-wrap items-center justify-center gap-1 p-1.5"
          >
            {(
              [
                { id: "ponte", label: "1. Живой звонок · Google Meet" },
                { id: "dialer", label: "2. Поиск мест и авто-звонок" },
                { id: "voice", label: "3. Мой голос (клонирование)" },
                { id: "simulator", label: "4. Симулятор IVR и архив" },
                { id: "all", label: "Все разделы" },
              ] as { id: AppTabMode; label: string }[]
            ).map((tab) => {
              const active = activeTab === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setActiveTab(tab.id)}
                  className={`cursor-pointer rounded-full px-4 py-1.5 text-xs font-semibold ${
                    active ? "neu-btn-primary" : "text-[#5B6576] hover:text-[#222731]"
                  }`}
                >
                  {tab.label}
                </button>
              );
            })}
          </nav>
        </div>
      </header>

      {/* Interactive 4-Step Onboarding Guide & Hints */}
      {showGuide && (
        <section className="mx-auto mt-3 max-w-6xl px-4">
          <div className="neu-card p-5">
            <div className="mb-3.5 flex items-center justify-between gap-3">
              <div className="flex items-center gap-2">
                <BookOpen className="h-4 w-4 text-[#2546C8]" />
                <RiseHeading
                  tag="h3"
                  className="text-sm font-bold tracking-tight text-[#222731]"
                >
                  Быстрые подсказки — как пользоваться всеми режимами мультитула
                </RiseHeading>
              </div>
              <button
                type="button"
                onClick={() => setShowGuide(false)}
                aria-label="Скрыть подсказки"
                className="neu-btn flex h-7 w-7 cursor-pointer items-center justify-center rounded-full text-[#646E80]"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>

            <div className="grid gap-3.5 sm:grid-cols-2 lg:grid-cols-4">
              <button
                type="button"
                onClick={() => setActiveTab("ponte")}
                className="neu-row cursor-pointer p-4 text-left"
              >
                <div className="font-mono text-[11px] font-bold text-[#2546C8]">
                  ШАГ 1 · ВИДЕОЗВОНОК (PONTE)
                </div>
                <p className="mt-1.5 text-xs leading-relaxed text-[#3B4454]">
                  Для Meet / Zoom / Telegram выберите микрофоном <strong>BlackHole 2ch</strong>. Жмите «Поприветствовать», говорите по-русски — агент озвучит собеседнику на его языке и подскажет 3 варианта ответа.
                </p>
              </button>

              <button
                type="button"
                onClick={() => setActiveTab("voice")}
                className="neu-row cursor-pointer p-4 text-left"
              >
                <div className="font-mono text-[11px] font-bold text-[#2546C8]">
                  ШАГ 2 · МОЙ ГОЛОС (10–15 СЕК)
                </div>
                <p className="mt-1.5 text-xs leading-relaxed text-[#3B4454]">
                  Запишите <strong>10–15 секунд</strong> своей речи в блоке «Мой голос» — бот сохранит ваш тембр локально и будет говорить вашим собственным голосом на PT-BR, EN, ES и RU.
                </p>
              </button>

              <button
                type="button"
                onClick={() => setActiveTab("dialer")}
                className="neu-row cursor-pointer p-4 text-left"
              >
                <div className="font-mono text-[11px] font-bold text-[#2546C8]">
                  ШАГ 3 · ПОИСК И ПОРУЧЕНИЕ ЗВОНКА
                </div>
                <p className="mt-1.5 text-xs leading-relaxed text-[#3B4454]">
                  Найдите клинику или магазин в поиске, нажмите «Поручить звонок сюда», напишите или надиктуйте голосом задание — бот сам позвонит и принесёт отчёт.
                </p>
              </button>

              <button
                type="button"
                onClick={() => setActiveTab("simulator")}
                className="neu-row cursor-pointer p-4 text-left"
              >
                <div className="font-mono text-[11px] font-bold text-[#2546C8]">
                  ШАГ 4 · БЕСПЛАТНЫЙ ТЕСТ И ?-ПОДСКАЗКИ
                </div>
                <p className="mt-1.5 text-xs leading-relaxed text-[#3B4454]">
                  Перед реальным звонком нажмите «Проверить в симуляторе». Рядом с каждым заголовком есть круглая кнопка <strong>?</strong> с пошаговой инструкцией.
                </p>
              </button>
            </div>
          </div>
        </section>
      )}

      {/* Collapsible Built-in Settings Drawer (Twilio & LLM Keys for Standalone DMG App) */}
      {showSettings && (
        <section className="mx-auto mt-4 max-w-6xl px-4">
          <form onSubmit={handleSaveSettings} className="neu-card p-6">
            <div className="mb-4 flex items-center justify-between">
              <RiseHeading
                tag="h3"
                className="text-base font-bold tracking-tight text-[#222731]"
              >
                {t.settingsHeading}
              </RiseHeading>
              <button
                type="button"
                onClick={() => setShowSettings(false)}
                className="neu-btn flex h-8 w-8 cursor-pointer items-center justify-center rounded-full text-[#5B6576]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <div>
                <label className="mb-1.5 block text-xs font-semibold text-[#5B6576]">
                  TWILIO_ACCOUNT_SID
                </label>
                <input
                  type="text"
                  value={cfgAccountSid}
                  onChange={(e) => setCfgAccountSid(e.target.value)}
                  placeholder="ACxxxxxxxx..."
                  className="neu-inset w-full px-3.5 py-2 font-mono text-xs text-[#222731] focus:outline-none"
                />
              </div>
              <div>
                <label className="mb-1.5 block text-xs font-semibold text-[#5B6576]">
                  TWILIO_AUTH_TOKEN {cfgAuthTokenMasked ? `(${cfgAuthTokenMasked})` : ""}
                </label>
                <input
                  type="password"
                  value={cfgAuthToken}
                  onChange={(e) => setCfgAuthToken(e.target.value)}
                  placeholder="••••••••••••"
                  className="neu-inset w-full px-3.5 py-2 font-mono text-xs text-[#222731] focus:outline-none"
                />
              </div>
              <div>
                <label className="mb-1.5 block text-xs font-semibold text-[#5B6576]">
                  TWILIO_FROM_NUMBER
                </label>
                <input
                  type="text"
                  value={cfgFromNumber}
                  onChange={(e) => setCfgFromNumber(e.target.value)}
                  placeholder="+15551234567"
                  className="neu-inset w-full px-3.5 py-2 font-mono text-xs text-[#222731] focus:outline-none"
                />
              </div>
              <div>
                <label className="mb-1.5 block text-xs font-semibold text-[#5B6576]">
                  PUBLIC_BASE_URL (Tunnel)
                </label>
                <input
                  type="text"
                  value={cfgPublicUrl}
                  onChange={(e) => setCfgPublicUrl(e.target.value)}
                  placeholder="https://....trycloudflare.com"
                  className="neu-inset w-full px-3.5 py-2 font-mono text-xs text-[#222731] focus:outline-none"
                />
              </div>
            </div>

            <div className="mt-4 grid gap-4 sm:grid-cols-3">
              <div>
                <label className="mb-1.5 block text-xs font-semibold text-[#5B6576]">
                  LLM_PROVIDER
                </label>
                <select
                  value={cfgLlmProvider}
                  onChange={(e) => setCfgLlmProvider(e.target.value)}
                  className="neu-inset w-full px-3.5 py-2 text-xs font-semibold text-[#222731] focus:outline-none"
                >
                  <option value="ollama">ollama (Local Free)</option>
                  <option value="openai">openai</option>
                  <option value="gemini">gemini</option>
                  <option value="anthropic">anthropic</option>
                </select>
              </div>
              <div>
                <label className="mb-1.5 block text-xs font-semibold text-[#5B6576]">
                  LLM_MODEL
                </label>
                <input
                  type="text"
                  value={cfgLlmModel}
                  onChange={(e) => setCfgLlmModel(e.target.value)}
                  placeholder="qwen2.5:7b"
                  className="neu-inset w-full px-3.5 py-2 font-mono text-xs text-[#222731] focus:outline-none"
                />
              </div>
              <div>
                <label className="mb-1.5 block text-xs font-semibold text-[#5B6576]">
                  API KEY (OpenAI / Gemini / Anthropic)
                </label>
                <input
                  type="password"
                  value={cfgApiKey}
                  onChange={(e) => setCfgApiKey(e.target.value)}
                  placeholder="Optional for Ollama"
                  className="neu-inset w-full px-3.5 py-2 font-mono text-xs text-[#222731] focus:outline-none"
                />
              </div>
            </div>

            <div className="mt-5 flex flex-wrap items-center justify-between gap-3">
              <div className="text-xs font-semibold text-[#10B981]">{settingsMsg}</div>
              <button
                type="submit"
                disabled={settingsBusy}
                className="neu-btn-primary cursor-pointer rounded-full px-6 py-2.5 text-xs font-semibold disabled:opacity-50"
              >
                {t.saveSettingsBtn}
              </button>
            </div>
          </form>
        </section>
      )}

      {/* Responsive Neumorphic Hero Section with Radial Precision Gauge */}
      {activeTab === "all" && (
      <section className="relative overflow-hidden px-4 pt-6 pb-4">
        <div className="neu-card relative mx-auto max-w-6xl overflow-hidden px-6 py-12 md:py-16">
          <HeroBackdrop theme={theme} />
          <div className="relative z-10 mx-auto flex max-w-4xl flex-col items-center">
            <div className="neu-row mb-5 inline-flex items-center gap-2 rounded-full px-4 py-1.5 text-[11px] font-bold tracking-wider text-[#2546C8] uppercase">
              <Sparkles className="h-3.5 w-3.5 text-[#F59E0B]" />
              <span>{t.heroBadge}</span>
            </div>

            <RiseHeading
              tag="h1"
              centered
              className="max-w-3xl text-3xl font-bold tracking-tight text-[#222731] sm:text-5xl md:text-[50px] md:leading-[1.12]"
            >
              {t.heroTitle}
            </RiseHeading>

            <p className="mt-5 max-w-2xl text-center text-sm leading-relaxed text-[#646E80] sm:text-base">
              {t.heroSubtitle}
            </p>

            {/* Featured Single-File Full Call Neumorphic Audio Deck */}
            {featuredSample && (
              <div className="neu-card mt-8 w-full max-w-2xl p-5">
                <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                  <RiseHeading
                    tag="h3"
                    className="text-sm font-bold tracking-tight text-[#2546C8]"
                  >
                    {t.featuredCallHeading}
                  </RiseHeading>
                  <span className="neu-inset-pill px-3 py-0.5 font-mono text-[11px] font-semibold text-[#5B6576]">
                    {featuredSample.duration_s.toFixed(1)}s · {featuredSample.sample_rate} Hz WAV
                  </span>
                </div>
                <p className="mb-3.5 text-xs leading-relaxed text-[#6C7687]">
                  {t.featuredCallSub}
                </p>
                <NeuAudioPlayer src={featuredSample.url} />
              </div>
            )}
          </div>
        </div>
      </section>
      )}

      {/* Main Sculpted Workspace Grid */}
      <main className="mx-auto max-w-6xl space-y-8 px-4 py-5 pb-16">
        {/* =====================================================================
            STEP 1 & STEP 2: CRYSTAL-CLEAR LANGUAGE PAIR SELECTOR AT THE VERY TOP
            ===================================================================== */}
        <section aria-label="Выбор языков разговора" className="grid gap-5 lg:grid-cols-2">
          {/* STEP 1: NATIVE LANGUAGE */}
          <div className="neu-card p-6">
            <div className="mb-2 flex items-center justify-between gap-2">
              <span className="neu-inset-pill px-3 py-1 font-mono text-[11px] font-bold text-[#2546C8]">
                {uiLang === "RU"
                  ? "ШАГ 1 · ВАШ КАНАЛ (НАУШНИКИ И ЭКРАН)"
                  : uiLang === "PT-BR"
                    ? "PASSO 1 · SEU CANAL (FONES E TELA)"
                    : uiLang === "ES"
                      ? "PASO 1 · TU CANAL (AURICULARES Y PANTALLA)"
                      : "STEP 1 · YOUR CHANNEL (HEADPHONES & UI)"}
              </span>
              <span className="font-mono text-xs font-bold text-[#10B981]">
                {LANG_OPTIONS.find((o) => o.code === uiLang)?.label}
              </span>
            </div>

            <RiseHeading
              tag="h2"
              className="text-lg font-bold tracking-tight text-[#222731] sm:text-xl"
            >
              {uiLang === "RU"
                ? "Выберите родной язык"
                : uiLang === "PT-BR"
                  ? "Escolha seu idioma nativo"
                  : uiLang === "ES"
                    ? "Seleccione su idioma nativo"
                    : "Select your native language"}
            </RiseHeading>
            <p className="mt-1.5 text-xs leading-relaxed text-[#646E80]">
              {uiLang === "RU"
                ? "На вашем родном языке отображается интерфейс, подсказки суфлёра, а также звучит перевод речи собеседника в ваших наушниках."
                : uiLang === "PT-BR"
                  ? "Idioma da interface, das sugestões e da tradução que você ouve nos seus fones."
                  : uiLang === "ES"
                    ? "Idioma de la interfaz, sugerencias y la traducción que escuchas en tus auriculares."
                    : "Used for the app interface, reply coach, and incoming partner translation in your headphones."}
            </p>

            <div
              role="group"
              aria-label="Выберите родной язык"
              className="mt-4 grid grid-cols-2 gap-2.5 sm:grid-cols-4"
            >
              {LANG_OPTIONS.map((opt) => {
                const active = uiLang === opt.code;
                return (
                  <button
                    key={opt.code}
                    type="button"
                    onClick={() => handleSelectNativeLanguage(opt.code)}
                    className={`cursor-pointer rounded-2xl px-3 py-2.5 text-center text-xs font-semibold ${
                      active
                        ? "neu-btn-primary"
                        : "neu-btn text-[#3B4454] hover:text-[#222731]"
                    }`}
                  >
                    <div className="font-mono text-xs font-bold">{opt.badge}</div>
                    <div className="mt-0.5 text-[11px] opacity-90">{opt.label}</div>
                  </button>
                );
              })}
            </div>
          </div>

          {/* STEP 2: PARTNER / REPLY LANGUAGE */}
          <div className="neu-card p-6">
            <div className="mb-2 flex items-center justify-between gap-2">
              <span className="neu-inset-pill px-3 py-1 font-mono text-[11px] font-bold text-[#2546C8]">
                {uiLang === "RU"
                  ? "ШАГ 2 · КАНАЛ В ЗВОНОК (GOOGLE MEET · BLACKHOLE 2CH)"
                  : uiLang === "PT-BR"
                    ? "PASSO 2 · CANAL DA CHAMADA (GOOGLE MEET · BLACKHOLE 2CH)"
                    : uiLang === "ES"
                      ? "PASO 2 · CANAL DE LLAMADA (GOOGLE MEET · BLACKHOLE 2CH)"
                      : "STEP 2 · CALL CHANNEL (GOOGLE MEET · BLACKHOLE 2CH)"}
              </span>
              <span className="font-mono text-xs font-bold text-[#2546C8]">
                {uiLang} → {voiceLang}
              </span>
            </div>

            <RiseHeading
              tag="h2"
              className="text-lg font-bold tracking-tight text-[#222731] sm:text-xl"
            >
              {uiLang === "RU"
                ? "Выберите язык, на котором вы будете отвечать собеседнику"
                : uiLang === "PT-BR"
                  ? "Escolha o idioma em que você responderá na chamada"
                  : uiLang === "ES"
                    ? "Seleccione el idioma en el que responderá a su interlocutor"
                    : "Select the language you will speak back to your partner"}
            </RiseHeading>
            <p className="mt-1.5 text-xs leading-relaxed text-[#646E80]">
              {uiLang === "RU"
                ? "Вы говорите или пишете на родном языке — Ponte переводит на этот язык и передаёт звук напрямую в микрофон Google Meet (BlackHole 2ch)."
                : uiLang === "PT-BR"
                  ? "Você fala no seu idioma nativo e o Ponte traduz e envia a voz direto para o Google Meet (BlackHole 2ch)."
                  : uiLang === "ES"
                    ? "Hablas en tu idioma nativo y Ponte traduce y envía la voz directo a Google Meet (BlackHole 2ch)."
                    : "Speak in your native language — Ponte translates and sends natural voice directly into Google Meet via BlackHole 2ch."}
            </p>

            <div
              role="group"
              aria-label="Выберите язык ответа собеседнику"
              className="mt-4 grid grid-cols-2 gap-2.5 sm:grid-cols-4"
            >
              {LANG_OPTIONS.map((opt) => {
                const active = voiceLang === opt.code;
                return (
                  <button
                    key={opt.code}
                    type="button"
                    onClick={() => handleSelectVoiceLanguage(opt.code)}
                    className={`cursor-pointer rounded-2xl px-3 py-2.5 text-center text-xs font-semibold ${
                      active
                        ? "neu-btn-primary"
                        : "neu-btn text-[#3B4454] hover:text-[#222731]"
                    }`}
                  >
                    <div className="font-mono text-xs font-bold">{opt.badge}</div>
                    <div className="mt-0.5 text-[11px] opacity-90">{opt.label}</div>
                  </button>
                );
              })}
            </div>

            <div className="mt-4 flex flex-wrap items-center justify-between gap-2 pt-1 text-xs">
              <span className="font-medium text-[#646E80]">
                {uiLang === "RU" ? "Голос ответа в звонок:" : "Outgoing call voice:"}
              </span>
              <select
                value={ttsProvider}
                onChange={(e) => setTtsProvider(e.target.value)}
                className="neu-row cursor-pointer rounded-full px-4 py-1.5 text-xs font-semibold text-[#222731] focus:outline-none"
              >
                {voiceProfile?.exists && (
                  <option value="my-voice">★ {t.myVoiceOptionLabel}</option>
                )}
                <option value="kokoro">Kokoro-82M (Быстрый нейро-голос)</option>
                <option value="chatterbox-mlx">Chatterbox V3 (MLX Выразительный)</option>
                <option value="qwen3-mlx">Qwen3-TTS VoiceDesign (MLX)</option>
              </select>
            </div>
          </div>
        </section>

        {/* Ponte Live Video Call Co-Pilot & Autonomous Places Search */}
        <PonteSection
          uiLang={uiLang}
          partnerLang={voiceLang}
          onChangePartnerLang={handleSelectVoiceLanguage}
          ttsProvider={ttsProvider}
          showPonte={activeTab === "all" || activeTab === "ponte"}
          showPlaces={activeTab === "all" || activeTab === "dialer"}
          onAssignPlaceToDialer={(place) => {
            if (place.phone) setToNumber(place.phone);
            setTargetName(place.name);
            setActiveTab("dialer");
            setTimeout(() => {
              dialerSectionRef.current?.scrollIntoView({ behavior: "instant", block: "start" });
            }, 40);
          }}
        />

        {/* 0. My Voice Clone Card (10–15s Voice Recording & Cross-Lingual Cloning) */}
        {(activeTab === "all" || activeTab === "voice") && (
        <section className="neu-card p-6">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="max-w-3xl">
              <div className="flex flex-wrap items-center gap-3">
                <RiseHeading
                  tag="h2"
                  className="text-xl font-bold tracking-tight text-[#222731]"
                >
                  {t.cloneHeading}
                </RiseHeading>
                <NeuHint
                  title="Как записать свой голос для клонирования"
                  steps={[
                    "Нажмите «Записать с микрофона (10–15 сек)» и спокойно прочитайте текст-пример в тихой комнате.",
                    "Нажмите «Остановить и сохранить» — система сама очистит паузы, выровняет громкость и включит режим «★ Мой голос».",
                    "Записывать можно по-русски — нейросеть Chatterbox V3 автоматически перенесёт ваш тембр на португальский, английский и испанский!",
                  ]}
                />
                <span className="neu-inset-pill px-3.5 py-1 font-mono text-xs font-bold text-[#2546C8]">
                  {t.cloneDurationBadge}
                </span>
              </div>
              <p className="mt-2 text-xs leading-relaxed text-[#646E80]">{t.cloneSub}</p>
            </div>

            {voiceProfile?.exists && (
              <div className="flex items-center gap-2.5">
                <button
                  type="button"
                  disabled={cloneBusy}
                  onClick={handleToggleMyVoice}
                  className={`inline-flex cursor-pointer items-center gap-2 rounded-full px-4 py-2 text-xs font-semibold ${
                    myVoiceIsLive ? "neu-btn-primary" : "neu-btn text-[#2546C8]"
                  }`}
                >
                  <Power className="h-3.5 w-3.5" />
                  {myVoiceIsLive ? t.useMyVoiceActive : t.useMyVoiceInactive}
                </button>
                <button
                  type="button"
                  disabled={cloneBusy}
                  onClick={handleDeleteVoiceProfile}
                  className="neu-btn flex h-9 w-9 cursor-pointer items-center justify-center rounded-full text-[#737D8C] hover:text-red-600"
                  title={t.deleteVoiceBtn}
                >
                  <Trash2 className="h-4 w-4" />
                </button>
              </div>
            )}
          </div>

          <div className="mt-5 grid gap-6 lg:grid-cols-12">
            <div className="space-y-4 lg:col-span-7">
              <div className="neu-inset p-4">
                <div className="mb-1.5 text-[11px] font-bold uppercase tracking-wider text-[#2546C8]">
                  {t.clonePromptLabel}
                </div>
                <p className="text-sm leading-relaxed text-[#2B313B]">
                  «{t.cloneReadingPrompt}»
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-3">
                {!recordingMic ? (
                  <button
                    type="button"
                    disabled={cloneBusy}
                    onClick={startMicRecording}
                    className="neu-btn-primary inline-flex cursor-pointer items-center gap-2 rounded-full px-5 py-2.5 text-xs font-semibold disabled:opacity-50"
                  >
                    <Mic className="h-4 w-4" />
                    {t.recordStartBtn}
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={stopMicRecording}
                    className="neu-btn-danger inline-flex cursor-pointer items-center gap-2 rounded-full px-5 py-2.5 text-xs font-semibold"
                  >
                    <Square className="h-3.5 w-3.5 fill-current" />
                    {t.recordStopBtn} ({recordSeconds.toFixed(1)}s / 15s)
                  </button>
                )}

                <input
                  ref={fileInputRef}
                  type="file"
                  accept="audio/*,.wav,.m4a,.mp3,.ogg,.webm"
                  onChange={handleUploadVoiceFile}
                  className="hidden"
                />
                <button
                  type="button"
                  disabled={recordingMic || cloneBusy}
                  onClick={() => fileInputRef.current?.click()}
                  className="neu-btn inline-flex cursor-pointer items-center gap-2 rounded-full px-4 py-2.5 text-xs font-semibold disabled:opacity-50"
                >
                  <Upload className="h-3.5 w-3.5 text-[#2546C8]" />
                  {t.uploadVoiceBtn}
                </button>
              </div>

              {cloneMessage && (
                <div className="neu-row flex items-center gap-2 px-4 py-2.5 text-xs font-semibold text-[#10B981]">
                  <CheckCircle2 className="h-4 w-4" />
                  <span>{cloneMessage}</span>
                </div>
              )}
              {cloneError && (
                <div className="neu-inset px-4 py-2.5 text-xs font-medium text-red-600">
                  {cloneError}
                </div>
              )}
            </div>

            <div className="neu-row p-5 lg:col-span-5">
              <RiseHeading
                tag="h4"
                className="text-sm font-bold tracking-tight text-[#222731]"
              >
                {t.myVoiceOptionLabel}
              </RiseHeading>
              {voiceProfile?.exists && voiceProfile.audio_url ? (
                <div className="mt-3 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-[#646E80]">
                    <span className="font-mono font-bold text-[#2546C8]">
                      {voiceProfile.duration_s.toFixed(1)}s · {voiceProfile.sample_rate} Hz
                    </span>
                    <span className="font-mono text-[11px]">
                      {voiceProfile.created_at || "saved"}
                    </span>
                  </div>
                  <NeuAudioPlayer src={voiceProfile.audio_url} compact />
                  <p className="text-[11px] leading-relaxed text-[#646E80]">
                    Ваш голос сохранён локально на Mac и автоматически используется для синтеза на EN, PT-BR, ES и RU.
                  </p>
                </div>
              ) : (
                <p className="mt-3 text-xs leading-relaxed text-[#7A8494]">
                  Образец вашего голоса ещё не записан. Нажмите кнопку записи слева и прочитайте текст (~10–15 секунд) или загрузите готовый аудиофайл.
                </p>
              )}
            </div>
          </div>
        </section>
        )}

        {/* 1. Multilingual Voice Studio & Telemetry Gauges */}
        {(activeTab === "all" || activeTab === "voice") && (
        <section className="grid gap-8 lg:grid-cols-12">
          <div className="neu-card p-6 lg:col-span-7">
            <div className="mb-1 flex items-center justify-between gap-2">
              <div className="flex items-center">
                <RiseHeading
                  tag="h2"
                  className="text-xl font-bold tracking-tight text-[#222731]"
                >
                  {t.studioHeading}
                </RiseHeading>
                <NeuHint
                  title="Зачем нужна студия синтеза голоса"
                  steps={[
                    "Выберите язык звонка сверху (PT-BR, EN, ES, RU) и нужный движок (★ Мой голос или быстрый Kokoro-82M).",
                    "Введите любую фразу или нажмите «Подставить пример фразы», затем «Синтезировать аудио».",
                    "Справа отобразится скорость генерации (RTF < 1.0x означает быстрее реального времени).",
                  ]}
                />
              </div>
              <span className="neu-inset-pill px-3.5 py-1 font-mono text-xs font-bold text-[#2546C8]">
                {voiceLang} · {ttsProvider}
              </span>
            </div>
            <p className="mb-4 text-xs text-[#646E80]">{t.studioSub}</p>

            <textarea
              rows={4}
              value={studioText}
              onChange={(e) => setStudioText(e.target.value)}
              className="neu-inset w-full p-4 text-sm leading-relaxed text-[#222731] focus:outline-none"
            />

            <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
              <button
                type="button"
                onClick={() => setStudioText(activePreset.demoText)}
                className="neu-btn cursor-pointer rounded-full px-4 py-2.5 text-xs font-semibold"
              >
                {t.loadPresetBtn} ({voiceLang})
              </button>

              <button
                type="button"
                disabled={studioBusy || !studioText.trim()}
                onClick={handleSynthesizeStudio}
                className="neu-btn-primary inline-flex cursor-pointer items-center gap-2 rounded-full px-5 py-2.5 text-xs font-semibold disabled:cursor-not-allowed disabled:opacity-50"
              >
                <Volume2 className="h-4 w-4" />
                {studioBusy ? t.synthesizingBtn : t.synthesizeBtn}
              </button>
            </div>

            {studioError && (
              <div className="neu-inset mt-3 p-3 text-xs font-medium text-red-600">
                {studioError}
              </div>
            )}

            {studioResult && (
              <div className="mt-5 space-y-2">
                <div className="flex items-center justify-between px-1 text-xs text-[#646E80]">
                  <span className="font-mono font-semibold text-[#2546C8]">
                    {studioResult.provider} · {studioResult.voice}
                  </span>
                  <span className="font-mono">{studioResult.filename}</span>
                </div>
                <NeuAudioPlayer src={studioResult.audio_url} autoPlayTrigger={studioPlaySeq} />
              </div>
            )}
          </div>

          {/* Sculpted Telemetry Tiles + Prebuilt Samples */}
          <div className="space-y-8 lg:col-span-5">
            <div className="neu-card p-6">
              <RiseHeading
                tag="h3"
                className="text-base font-bold tracking-tight text-[#222731]"
              >
                {t.metricsHeading}
              </RiseHeading>
              <div className="mt-4 grid grid-cols-2 gap-4">
                <div className="neu-row p-4">
                  <div className="text-[11px] font-semibold text-[#7A8494]">Duration</div>
                  <div className="mt-1 font-mono text-xl font-bold text-[#222731]">
                    {studioResult ? `${studioResult.duration_s}s` : "—"}
                  </div>
                </div>
                <div className="neu-row p-4">
                  <div className="text-[11px] font-semibold text-[#7A8494]">Synth Latency</div>
                  <div className="mt-1 font-mono text-xl font-bold text-[#222731]">
                    {studioResult ? `${studioResult.synthesis_time_s}s` : "—"}
                  </div>
                </div>
                <div className="neu-row p-4">
                  <div className="text-[11px] font-semibold text-[#7A8494]">Real-Time Factor</div>
                  <div className="mt-1 font-mono text-xl font-bold text-[#2546C8]">
                    {studioResult ? `${studioResult.rtf}x` : "—"}
                  </div>
                </div>
                <div className="neu-row p-4">
                  <div className="text-[11px] font-semibold text-[#7A8494]">Sample Rate</div>
                  <div className="mt-1 font-mono text-xl font-bold text-[#222731]">
                    {studioResult ? `${studioResult.sample_rate} Hz` : "24000 Hz"}
                  </div>
                </div>
              </div>
            </div>

            {config && config.prebuilt_samples.length > 0 && (
              <div className="neu-card p-6">
                <RiseHeading
                  tag="h5"
                  className="text-sm font-bold tracking-tight text-[#222731]"
                >
                  {t.samplesHeading}
                </RiseHeading>
                <div className="mt-3.5 space-y-3.5">
                  {config.prebuilt_samples.map((s) => (
                    <div key={s.filename} className="space-y-1.5">
                      <div className="flex items-center justify-between px-1 text-xs">
                        <span className="font-semibold text-[#2B313B]">{s.label}</span>
                        <span className="font-mono text-[11px] font-medium text-[#737D8C]">
                          {s.duration_s.toFixed(1)}s
                        </span>
                      </div>
                      <NeuAudioPlayer src={s.url} compact />
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        </section>
        )}

        {/* 2. Interactive Call & IVR Simulator */}
        {(activeTab === "all" || activeTab === "simulator") && (
        <section ref={simSectionRef} className="neu-card p-6">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div>
              <div className="flex items-center">
                <RiseHeading
                  tag="h2"
                  className="text-xl font-bold tracking-tight text-[#222731]"
                >
                  {t.simHeading}
                </RiseHeading>
                <NeuHint
                  title="Как бесплатно протестировать телефонный диалог и меню IVR"
                  steps={[
                    "Нажимайте по очереди карточки #1, #2, #3 (или вводите свои фразы внизу за оператора клиники).",
                    "На шаге #1 («digite 2») агент сам нажмёт клавишу 2 на DTMF-клавиатуре справа без лишних слов.",
                    "Нажмите «Завершить и создать отчёт», чтобы получить готовую русскую сводку звонка.",
                  ]}
                />
              </div>
              <p className="mt-1 text-xs text-[#646E80]">{t.simSub}</p>
            </div>
            <div className="flex items-center gap-2.5">
              {simSessionId && !simEnded && (
                <button
                  type="button"
                  disabled={simBusy}
                  onClick={handleFinishSimulation}
                  className="neu-btn inline-flex cursor-pointer items-center gap-1.5 rounded-full px-4 py-2 text-xs font-bold text-[#D97706]"
                >
                  <PhoneOff className="h-3.5 w-3.5" />
                  {t.finishCallBtn}
                </button>
              )}
              <button
                type="button"
                onClick={handleResetSimulation}
                className="neu-btn inline-flex cursor-pointer items-center gap-1.5 rounded-full px-4 py-2 text-xs font-semibold"
              >
                <RefreshCw className="h-3.5 w-3.5 text-[#2546C8]" />
                {t.resetSimBtn}
              </button>
            </div>
          </div>

          <div className="mt-5 grid gap-6 lg:grid-cols-12">
            <div className="space-y-4 lg:col-span-8">
              <div>
                <label className="mb-1.5 block text-xs font-semibold text-[#5B6576]">
                  {t.goalLabel} ({voiceLang})
                </label>
                <input
                  type="text"
                  disabled={Boolean(simSessionId)}
                  value={simGoal}
                  onChange={(e) => setSimGoal(e.target.value)}
                  className="neu-inset w-full px-4 py-2.5 text-xs font-medium text-[#222731] focus:outline-none disabled:opacity-60"
                />
              </div>

              {/* 1-Click Preset IVR / Receptionist Prompts */}
              <div>
                <RiseHeading
                  tag="h6"
                  className="mb-2.5 text-xs font-bold uppercase tracking-wider text-[#646E80]"
                >
                  {t.quickIvrHeading}
                </RiseHeading>
                <div className="grid gap-3 sm:grid-cols-3">
                  {activePreset.turns.map((turnText, idx) => (
                    <button
                      key={idx}
                      type="button"
                      disabled={simBusy || simEnded}
                      onClick={() => sendSimTurn(turnText)}
                      className="neu-btn cursor-pointer rounded-2xl p-3 text-left text-xs leading-snug disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      <span className="mb-1 block font-mono text-[10px] font-bold text-[#2546C8]">
                        #{idx + 1} · Click to send
                      </span>
                      <span className="line-clamp-3 text-[#3D4655]">{turnText}</span>
                    </button>
                  ))}
                </div>
              </div>

              {/* Recessed Live Transcript Well */}
              <div className="neu-inset min-h-[210px] max-h-[340px] space-y-3 overflow-y-auto p-4">
                {simTranscript.length === 0 ? (
                  <p className="py-12 text-center text-xs font-medium text-[#8C96A6]">
                    {t.calleeInputPlaceholder}
                  </p>
                ) : (
                  simTranscript.map((item, idx) => (
                    <div
                      key={idx}
                      className={`neu-row px-4 py-3 text-xs leading-relaxed ${
                        item.role === "agent"
                          ? "border-l-4 border-l-[#2546C8] text-[#1E293B]"
                          : item.role === "dtmf"
                          ? "border-l-4 border-l-[#F59E0B] font-mono font-bold text-[#B45309]"
                          : "text-[#475569]"
                      }`}
                    >
                      <span className="mr-2 font-mono text-[10px] font-bold uppercase text-[#64748B]">
                        [{item.role}]
                      </span>
                      {item.text}
                    </div>
                  ))
                )}
              </div>

              {/* Callee Input Form */}
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  sendSimTurn();
                }}
                className="flex gap-3"
              >
                <input
                  type="text"
                  disabled={simBusy || simEnded}
                  value={calleeInput}
                  onChange={(e) => setCalleeInput(e.target.value)}
                  placeholder={t.calleeInputPlaceholder}
                  className="neu-inset flex-1 px-4 py-2.5 text-xs text-[#222731] focus:outline-none disabled:opacity-50"
                />
                <button
                  type="submit"
                  disabled={simBusy || simEnded || !calleeInput.trim()}
                  className="neu-btn-primary inline-flex cursor-pointer items-center gap-1.5 rounded-full px-5 py-2.5 text-xs font-semibold disabled:cursor-not-allowed disabled:opacity-50"
                >
                  <Send className="h-3.5 w-3.5" />
                  {t.sendTurnBtn}
                </button>
              </form>

              {simTurnAudioUrl && (
                <div className="space-y-1.5 pt-1">
                  <div className="flex items-center gap-1.5 px-1 text-[11px] font-bold text-[#2546C8]">
                    <Mic2 className="h-3.5 w-3.5" />
                    <span>Latest Bot Voice / Recording</span>
                  </div>
                  <NeuAudioPlayer src={simTurnAudioUrl} autoPlayTrigger={simPlaySeq} />
                </div>
              )}

              {simError && (
                <div className="neu-inset p-3 text-xs font-medium text-red-600">{simError}</div>
              )}
            </div>

            {/* Right: Tactile Neumorphic 12-Key DTMF Dialpad + Summary */}
            <div className="space-y-5 lg:col-span-4">
              <div className="neu-row p-5">
                <div className="mb-3.5 flex items-center justify-between">
                  <RiseHeading
                    tag="h4"
                    className="text-xs font-bold uppercase tracking-wider text-[#5B6576]"
                  >
                    {t.keypadHeading}
                  </RiseHeading>
                  <Hash className="h-4 w-4 text-[#F59E0B]" />
                </div>
                <div className="grid grid-cols-3 gap-3">
                  {KEYPAD_KEYS.map((k) => {
                    const active = lastDtmfKey === k;
                    return (
                      <div
                        key={k}
                        className={`flex h-12 items-center justify-center rounded-2xl font-mono text-sm font-bold ${
                          active
                            ? "neu-pressed text-[#D97706]"
                            : "neu-btn text-[#3B4454]"
                        }`}
                      >
                        {k}
                      </div>
                    );
                  })}
                </div>
                {simDtmfHistory.length > 0 && (
                  <p className="mt-3.5 text-center font-mono text-xs font-bold text-[#D97706]">
                    DTMF: {simDtmfHistory.join(" · ")}
                  </p>
                )}
              </div>

              {simSummary && (
                <div className="neu-row p-5">
                  <RiseHeading
                    tag="h4"
                    className="text-sm font-bold text-[#2546C8]"
                  >
                    {t.summaryHeading}
                  </RiseHeading>
                  <p className="mt-2 text-xs font-bold text-[#222731]">
                    {simSummary.headline_ru}
                  </p>
                  <p className="mt-1.5 text-xs leading-relaxed text-[#4E5869]">
                    {simSummary.summary_ru}
                  </p>
                  {simSummary.details_ru && (
                    <div className="neu-inset mt-3 space-y-1 p-3 text-[11px] font-medium text-[#4E5869]">
                      {simSummary.details_ru.hours && (
                        <div>• Часы: {simSummary.details_ru.hours}</div>
                      )}
                      {simSummary.details_ru.price && (
                        <div>• Цена: {simSummary.details_ru.price}</div>
                      )}
                      {simSummary.details_ru.requirements && (
                        <div>• Условия: {simSummary.details_ru.requirements}</div>
                      )}
                      {simSummary.details_ru.address_or_entrance && (
                        <div>• Адрес: {simSummary.details_ru.address_or_entrance}</div>
                      )}
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        </section>
        )}

        {/* 3. Live Twilio Outbound Dialer + Saved Call History */}
        {(activeTab === "all" || activeTab === "dialer" || activeTab === "simulator") && (
        <section ref={dialerSectionRef} className="grid gap-8 lg:grid-cols-12">
          <div className="neu-card p-6 lg:col-span-6">
            <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center">
                <RiseHeading
                  tag="h2"
                  className="text-lg font-bold tracking-tight text-[#222731]"
                >
                  {t.dialerHeading}
                </RiseHeading>
                <NeuHint
                  title="Как запустить реальный телефонный звонок через Twilio"
                  steps={[
                    "Нажмите кнопку шестерёнки в правом верхнем углу и заполните TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM_NUMBER и PUBLIC_BASE_URL (туннель cloudflared/ngrok).",
                    "Выберите организацию через «Поиск клиник и магазинов» выше или впишите номер вручную (+55...).",
                    "Напишите или надиктуйте голосом задание по-русски и нажмите «Позвонить» — агент сам дозвонится, пройдёт IVR и сохранит запись с русским отчётом справа!",
                  ]}
                />
              </div>
              <button
                type="button"
                onClick={handleOpenSettings}
                className={`neu-inset-pill cursor-pointer px-3 py-1 text-[11px] font-bold ${
                  config?.twilio_ready ? "text-[#10B981]" : "text-[#2546C8]"
                }`}
              >
                {config?.twilio_ready ? t.twilioReadyBadge : t.twilioMissingBadge}
              </button>
            </div>
            <p className="mb-4 text-xs text-[#646E80]">{t.dialerSub}</p>

            <div className="space-y-4">
              <div className="grid gap-3.5 sm:grid-cols-2">
                <div>
                  <label className="mb-1.5 block text-xs font-semibold text-[#5B6576]">
                    {t.phoneLabel}
                  </label>
                  <input
                    type="text"
                    value={toNumber}
                    onChange={(e) => setToNumber(e.target.value)}
                    className="neu-inset w-full px-3.5 py-2.5 font-mono text-xs font-semibold text-[#222731] focus:outline-none"
                  />
                </div>
                <div>
                  <label className="mb-1.5 block text-xs font-semibold text-[#5B6576]">
                    {t.targetNameLabel}
                  </label>
                  <input
                    type="text"
                    value={targetName}
                    onChange={(e) => setTargetName(e.target.value)}
                    className="neu-inset w-full px-3.5 py-2.5 text-xs font-medium text-[#222731] focus:outline-none"
                  />
                </div>
              </div>

              {/* Agent Call Task Box + Voice Dictation + Templates */}
              <div className="neu-row p-4">
                <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
                  <label className="text-xs font-bold text-[#2546C8]">
                    {t.dialTaskLabel}
                  </label>
                  {!dictatingTask ? (
                    <button
                      type="button"
                      disabled={transcribingTask}
                      onClick={startTaskDictation}
                      className="neu-btn inline-flex cursor-pointer items-center gap-1.5 rounded-full px-3 py-1 text-[11px] font-semibold text-[#2546C8] disabled:opacity-50"
                    >
                      <Mic className="h-3 w-3" />
                      {transcribingTask ? t.dictatingStatus : t.dictateStartBtn}
                    </button>
                  ) : (
                    <button
                      type="button"
                      onClick={stopTaskDictation}
                      className="neu-btn-danger inline-flex cursor-pointer items-center gap-1.5 rounded-full px-3 py-1 text-[11px] font-semibold"
                    >
                      <Square className="h-3 w-3 fill-current" />
                      {t.dictateStopBtn}
                    </button>
                  )}
                </div>

                <p className="mb-2.5 text-[11px] text-[#646E80]">{t.dialTaskHint}</p>

                <textarea
                  rows={4}
                  value={dialGoal}
                  onChange={(e) => setDialGoal(e.target.value)}
                  placeholder={t.dialTaskPlaceholder}
                  className="neu-inset w-full p-3.5 text-xs leading-relaxed text-[#222731] focus:outline-none"
                />

                <div className="mt-3">
                  <span className="text-[11px] font-semibold text-[#646E80]">
                    {t.dialTemplatesLabel}
                  </span>
                  <div className="mt-2 flex flex-wrap gap-2">
                    {t.dialTemplates.map((tpl, idx) => (
                      <button
                        key={idx}
                        type="button"
                        onClick={() => setDialGoal(tpl.text)}
                        className="neu-btn cursor-pointer rounded-full px-3 py-1 text-[11px] font-semibold"
                      >
                        {tpl.label}
                      </button>
                    ))}
                  </div>
                </div>
              </div>

              <div>
                <label className="mb-1.5 block text-xs font-semibold text-[#5B6576]">
                  {t.dialExtraLabel}
                </label>
                <input
                  type="text"
                  value={dialExtra}
                  onChange={(e) => setDialExtra(e.target.value)}
                  placeholder={t.dialExtraPlaceholder}
                  className="neu-inset w-full px-3.5 py-2.5 text-xs text-[#222731] focus:outline-none"
                />
              </div>

              <div className="flex flex-col gap-3 pt-1 sm:flex-row">
                <button
                  type="button"
                  disabled={dialBusy || !dialGoal.trim() || !toNumber.trim()}
                  onClick={handlePlaceOutboundCall}
                  className="neu-btn-primary inline-flex flex-1 cursor-pointer items-center justify-center gap-2 rounded-full px-5 py-3 text-xs font-semibold disabled:cursor-not-allowed disabled:opacity-50"
                >
                  <PhoneCall className="h-3.5 w-3.5" />
                  {t.placeCallBtn} ({voiceLang})
                </button>
                <button
                  type="button"
                  disabled={!dialGoal.trim()}
                  onClick={handleSendTaskToSimulator}
                  className="neu-btn inline-flex cursor-pointer items-center justify-center gap-1.5 rounded-full px-4 py-3 text-xs font-semibold disabled:opacity-50"
                >
                  {t.testInSimBtn}
                </button>
              </div>

              {dialStatus && (
                <div className="neu-inset p-3 font-mono text-xs font-medium text-[#2B313B]">
                  {dialStatus}
                </div>
              )}
            </div>
          </div>

          {/* Saved Calls Archive (Neumorphic List Rows like "AI Power Analytics") */}
          <div className="neu-card p-6 lg:col-span-6">
            <div className="mb-4 flex items-center justify-between">
              <RiseHeading
                tag="h2"
                className="text-lg font-bold tracking-tight text-[#222731]"
              >
                {t.historyHeading}
              </RiseHeading>
              <button
                type="button"
                onClick={fetchCalls}
                className="neu-btn inline-flex cursor-pointer items-center gap-1.5 rounded-full px-3.5 py-1.5 text-xs font-semibold"
              >
                <RefreshCw className="h-3.5 w-3.5 text-[#2546C8]" />
                {t.refreshBtn}
              </button>
            </div>

            {savedCalls.length === 0 ? (
              <div className="neu-inset py-10 text-center text-xs font-medium text-[#7A8494]">
                {t.noCallsYet}
              </div>
            ) : (
              <div className="space-y-3">
                {savedCalls.slice(0, 6).map((c) => {
                  const isSelected = selectedCall?.metadata.call_id === c.call_id;
                  return (
                    <button
                      key={c.call_id}
                      type="button"
                      onClick={() => handleInspectCall(c.call_id)}
                      className={`flex w-full cursor-pointer items-center justify-between gap-3 px-4 py-3 text-left ${
                        isSelected ? "neu-pressed rounded-[20px]" : "neu-row"
                      }`}
                    >
                      <div className="flex min-w-0 flex-1 items-center gap-3">
                        <div className="neu-inset flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-[#2546C8]">
                          <PhoneCall className="h-3.5 w-3.5" />
                        </div>
                        <div className="min-w-0 flex-1">
                          <div className="truncate font-mono text-xs font-bold text-[#222731]">
                            {c.call_id}
                          </div>
                          <p className="mt-0.5 truncate text-xs text-[#646E80]">{c.goal}</p>
                        </div>
                      </div>
                      <div className="flex shrink-0 items-center gap-2">
                        <span className="neu-inset-pill px-2.5 py-0.5 font-mono text-[10px] font-bold text-[#2546C8]">
                          {c.status}
                        </span>
                        <ChevronRight className="h-4 w-4 text-[#737D8C]" />
                      </div>
                    </button>
                  );
                })}
              </div>
            )}

            {selectedCall && (
              <div className="neu-row mt-5 space-y-3 p-4">
                <div className="flex items-center justify-between">
                  <span className="font-mono text-xs font-bold text-[#2546C8]">
                    {selectedCall.metadata.call_id}
                  </span>
                  <span className="font-mono text-[11px] text-[#737D8C]">
                    {selectedCall.metadata.started_at}
                  </span>
                </div>
                {selectedCall.summary && (
                  <p className="text-xs leading-relaxed text-[#3B4454]">
                    <strong className="text-[#222731]">
                      {selectedCall.summary.headline_ru}
                    </strong>{" "}
                    — {selectedCall.summary.summary_ru}
                  </p>
                )}
                {selectedCall.recording_url && (
                  <NeuAudioPlayer src={selectedCall.recording_url} compact />
                )}
              </div>
            )}
          </div>
        </section>
        )}
      </main>

      {/* Publisher & Product Passport Footer (Ternara Studio) */}
      <footer ref={aboutSectionRef} className="mx-auto max-w-6xl px-4 pb-12">
        {showAbout && (
          <div className="neu-card mb-5 p-6">
            <div className="mb-4 flex items-center justify-between gap-3">
              <div className="flex items-center gap-2.5">
                <ShieldCheck className="h-4 w-4 text-[#2546C8]" />
                <RiseHeading
                  tag="h3"
                  className="text-base font-bold tracking-tight text-[#222731]"
                >
                  {uiLang === "RU"
                    ? "О продукте — BR-Caller"
                    : uiLang === "PT-BR"
                      ? "Sobre o Produto — BR-Caller"
                      : uiLang === "ES"
                        ? "Acerca del Producto — BR-Caller"
                        : "About — BR-Caller"}
                </RiseHeading>
              </div>
              <button
                type="button"
                onClick={() => setShowAbout(false)}
                aria-label="Close about panel"
                className="neu-btn flex h-7 w-7 cursor-pointer items-center justify-center rounded-full text-[#646E80]"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>

            <div className="grid gap-3.5 sm:grid-cols-2 lg:grid-cols-4">
              <div className="neu-row p-4">
                <div className="text-[11px] font-semibold text-[#7A8494]">
                  {uiLang === "RU" ? "Разработчик / Издатель" : "Publisher / Vendor"}
                </div>
                <div className="mt-1 text-sm font-bold text-[#222731]">Ternara Studio</div>
                <div className="mt-1 font-mono text-[11px] text-[#646E80]">
                  © 2026 Ternara Studio
                </div>
              </div>

              <div className="neu-row p-4">
                <div className="text-[11px] font-semibold text-[#7A8494]">
                  {uiLang === "RU" ? "Версия и сборка" : "Version & Build"}
                </div>
                <div className="mt-1 font-mono text-sm font-bold text-[#2546C8]">
                  v0.4.0 (Build 26)
                </div>
                <div className="mt-1 font-mono text-[11px] text-[#646E80]">
                  macOS arm64 · Apple Silicon
                </div>
              </div>

              <div className="neu-row p-4">
                <div className="text-[11px] font-semibold text-[#7A8494]">
                  {uiLang === "RU" ? "Идентификатор и лицензия" : "Bundle ID & License"}
                </div>
                <div className="mt-1 font-mono text-xs font-bold text-[#222731]">
                  studio.ternara.brcaller
                </div>
                <div className="mt-1 font-mono text-[11px] text-[#646E80]">
                  MIT License · Open Stack
                </div>
              </div>

              <div className="neu-row p-4">
                <div className="text-[11px] font-semibold text-[#7A8494]">
                  {uiLang === "RU" ? "Приватность данных" : "On-Device Privacy"}
                </div>
                <div className="mt-1 text-xs font-semibold text-[#10B981]">
                  100% Local Voice Profile
                </div>
                <div className="mt-1 text-[11px] leading-snug text-[#646E80]">
                  {uiLang === "RU"
                    ? "Образец голоса и записи хранятся локально на вашем Mac."
                    : "Voice profile & call audio stay locally on your Mac."}
                </div>
              </div>
            </div>
          </div>
        )}

        <div className="neu-card flex flex-wrap items-center justify-between gap-4 px-6 py-4 text-xs text-[#646E80]">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <span className="font-semibold text-[#222731]">© 2026 Ternara Studio.</span>
            <span>All rights reserved.</span>
            <span className="hidden text-[#8C96A6] sm:inline">·</span>
            <span className="font-mono text-[11px] text-[#5B6576]">
              Ponte v0.4.0 · studio.ternara.brcaller
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <span className="neu-inset-pill px-3 py-1 font-mono text-[11px] font-semibold text-[#5B6576]">
              MIT License · Apple Silicon AI
            </span>
            <button
              type="button"
              onClick={() => {
                setShowAbout((prev) => {
                  const next = !prev;
                  if (next) {
                    setTimeout(() => {
                      aboutSectionRef.current?.scrollIntoView({
                        behavior: "instant",
                        block: "end",
                      });
                    }, 30);
                  }
                  return next;
                });
              }}
              className={`inline-flex cursor-pointer items-center gap-1.5 rounded-full px-3.5 py-1.5 text-xs font-semibold ${
                showAbout ? "neu-pressed text-[#2546C8]" : "neu-btn text-[#5B6576]"
              }`}
            >
              <Info className="h-3.5 w-3.5 text-[#2546C8]" />
              <span>
                {uiLang === "RU"
                  ? "О продукте"
                  : uiLang === "PT-BR"
                    ? "Sobre"
                    : uiLang === "ES"
                      ? "Acerca de"
                      : "About"}
              </span>
            </button>
          </div>
        </div>
      </footer>
    </div>
  );
}
