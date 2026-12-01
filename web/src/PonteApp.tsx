import { useCallback, useEffect, useRef, useState } from "react";
import {
  Camera,
  Check,
  Code2,
  Copy,
  Cpu,
  Eye,
  Hand,
  Headphones,
  Image as ImageIcon,
  Maximize2,
  Mic,
  Minimize2,
  Moon,
  Pin,
  Play,
  Radio,
  RefreshCw,
  RotateCcw,
  Send,
  Settings2,
  Sparkles,
  Square,
  Sun,
  Volume2,
  VolumeX,
  X,
} from "lucide-react";
import { convertBlobToWav } from "./audioRecorder";
import { LangCode } from "./i18n";

declare global {
  interface Window {
    webkit?: {
      messageHandlers?: {
        ponteWindow?: {
          postMessage: (msg: Record<string, unknown>) => void;
        };
      };
    };
  }
}

type LayoutMode = "mini" | "triptych" | "expanded";

interface CallAppItem {
  name: string;
  bundle_id: string;
  pids: number[];
  is_call_app: boolean;
  is_playing: boolean;
}

interface ListenDeviceItem {
  id: number;
  name: string;
  channels: number;
  sample_rate: number;
  uid?: string;
  is_default?: boolean;
  is_loudspeaker?: boolean;
}

interface LiveMonitorState {
  running: boolean;
  session_id: string | null;
  source_bundle_id: string;
  source_label: string;
  my_lang: string;
  partner_lang: string;
  listen_device: string | null;
  speak_incoming: boolean;
  mute_original: boolean;
  interview_mode?: boolean;
  interview_focus?: string;
  chunk_seconds?: number;
  last_rms: number;
  last_peak: number;
  last_error: string | null;
  silence_warning: boolean;
  chunks_captured: number;
  phrases_translated: number;
}

interface PonteStatus {
  ponte_installed: boolean;
  ponte_running: boolean;
  audio_probe_available?: boolean;
  blackhole_available: boolean;
  blackhole_device_name?: string;
  listen_devices?: ListenDeviceItem[];
  suggested_listen_device?: string | null;
  speaker_warning?: boolean;
  call_apps?: CallAppItem[];
  listener_status?: string;
  listener_detail?: string;
  live?: LiveMonitorState;
}

interface PonteTurn {
  role: "me" | "partner";
  original: string;
  text: string;
  lang: string;
  audio_url?: string | null;
  channel?: string;
  degraded?: boolean;
}

interface ReplySuggestion {
  label: string;
  my_text: string;
}

interface CopilotCard {
  headline: string;
  key_points: string[];
  code_language: string;
  code_solution: string;
  spoken_pitch_partner: string;
  spoken_pitch_native: string;
  extracted_text?: string;
}

interface VoiceProfileStatus {
  exists: boolean;
  active: boolean;
  duration_s: number;
  sample_rate: number;
  audio_url: string | null;
}

const LANG_ITEMS: { code: LangCode; short: string; label: string }[] = [
  { code: "RU", short: "RU", label: "Русский" },
  { code: "EN", short: "EN", label: "English" },
  { code: "PT-BR", short: "PT-BR", label: "Português" },
  { code: "ES", short: "ES", label: "Español" },
];

const FOCUS_PRESETS = [
  { id: "asic_fpga", label: "ASIC / FPGA / Firmware" },
  { id: "software", label: "Software / AI / Code" },
  { id: "system_design", label: "System Design" },
  { id: "general", label: "Tech & Contract Call" },
];

const SAMPLE_INTERVIEW_QUESTIONS: Record<LangCode, string> = {
  EN: "Walk me through how you handle clock domain crossing between asynchronous FIFOs on an FPGA, and how you verify setup and hold timing.",
  "PT-BR": "Pode me explicar como funciona sua arquitetura e qual seria o prazo para entregar o primeiro protótipo funcional?",
  ES: "¿Podrías explicarme cómo diseñaste la arquitectura de baja latencia y cómo manejas los casos borde?",
  RU: "Расскажите, как устроен конвейер обработки сигнала на FPGA и как вы решаете проблему метастабильности между клоковыми доменами?",
};

function postNativeWindow(payload: Record<string, unknown>) {
  try {
    window.webkit?.messageHandlers?.ponteWindow?.postMessage(payload);
  } catch {
    // Browser mode outside WKWebView
  }
}

async function parseJsonOrThrow<T = Record<string, any>>(res: Response, fallbackMsg: string): Promise<T> {
  const raw = await res.text();
  let parsed: any = null;
  if (raw) {
    try {
      parsed = JSON.parse(raw);
    } catch {
      parsed = null;
    }
  }
  if (!res.ok) {
    const det = parsed?.detail;
    if (typeof det === "string" && det.trim()) {
      throw new Error(det.trim());
    }
    if (Array.isArray(det) && det.length > 0) {
      const msg = det
        .map((item: any) => {
          const loc = Array.isArray(item?.loc) ? item.loc[item.loc.length - 1] : "";
          const m = item?.msg || JSON.stringify(item);
          return loc ? `${loc}: ${m}` : String(m);
        })
        .join("; ");
      throw new Error(msg);
    }
    if (raw && raw.length < 240 && !raw.trim().startsWith("<")) {
      throw new Error(raw.trim());
    }
    throw new Error(`${fallbackMsg} (HTTP ${res.status})`);
  }
  return (parsed ?? {}) as T;
}

export function PonteApp() {
  const isNativeMac = Boolean(window.webkit?.messageHandlers?.ponteWindow);

  const [myLang, setMyLang] = useState<LangCode>(() => {
    try {
      const s = localStorage.getItem("ponte_native_lang") as LangCode | null;
      return s && ["RU", "EN", "PT-BR", "ES"].includes(s) ? s : "RU";
    } catch {
      return "RU";
    }
  });

  const [partnerLang, setPartnerLang] = useState<LangCode>(() => {
    try {
      const s = localStorage.getItem("ponte_reply_lang") as LangCode | null;
      return s && ["RU", "EN", "PT-BR", "ES"].includes(s) ? s : "EN";
    } catch {
      return "EN";
    }
  });

  const [theme, setTheme] = useState<"dark" | "light">(() => {
    try {
      return localStorage.getItem("ponte_glass_theme") === "light" ? "light" : "dark";
    } catch {
      return "dark";
    }
  });

  const [layoutMode, setLayoutMode] = useState<LayoutMode>(() => {
    try {
      const saved = sessionStorage.getItem("ponte_layout_mode") as LayoutMode | null;
      return saved && ["mini", "triptych", "expanded"].includes(saved) ? saved : "triptych";
    } catch {
      return "triptych";
    }
  });

  const [pinned, setPinned] = useState<boolean>(() => {
    try {
      return sessionStorage.getItem("ponte_pinned") !== "false";
    } catch {
      return true;
    }
  });

  const [interviewMode, setInterviewMode] = useState<boolean>(true);
  const [interviewFocus, setInterviewFocus] = useState<string>("asic_fpga");
  const [chunkSeconds, setChunkSeconds] = useState<number>(2.6);

  // Audio & Backend State (with refs so user choices are NEVER overwritten by polls!)
  const [status, setStatus] = useState<PonteStatus | null>(null);
  const [sourceBundleId, setSourceBundleId] = useState<string>("system");
  const sourceBundleRef = useRef<string>("system");
  const [listenDevice, setListenDevice] = useState<string>("");
  const [speakIncoming, setSpeakIncoming] = useState<boolean>(true);
  const [muteOriginal, setMuteOriginal] = useState<boolean>(false);
  const [sendToBlackhole, setSendToBlackhole] = useState<boolean>(true);
  const userToggledBlackholeRef = useRef<boolean>(false);
  const [ttsProvider, setTtsProvider] = useState<string>("kokoro");
  const userPickedVoiceRef = useRef<boolean>(false);
  const [voiceProfile, setVoiceProfile] = useState<VoiceProfileStatus | null>(null);
  const [liveRunning, setLiveRunning] = useState<boolean>(false);

  // Conversation & Teleprompter State
  const [sessionId, setSessionId] = useState<string | null>(null);
  const sessionIdRef = useRef<string | null>(null);
  const [turns, setTurns] = useState<PonteTurn[]>([]);
  const [cameraCuePartner, setCameraCuePartner] = useState<string>("");
  const [cameraCueNative, setCameraCueNative] = useState<string>("");
  const [essence, setEssence] = useState<string[]>([]);
  const [suggestions, setSuggestions] = useState<ReplySuggestion[]>([]);
  const [myThought, setMyThought] = useState<string>("");
  const [showSampleInput, setShowSampleInput] = useState<boolean>(false);
  const [manualPartnerText, setManualPartnerText] = useState<string>("");

  // Interview & Live-Coding Co-Pilot State
  const [copilotCard, setCopilotCard] = useState<CopilotCard | null>(null);
  const [showTaskBox, setShowTaskBox] = useState<boolean>(false);
  const [taskInput, setTaskInput] = useState<string>("");
  const [copilotBusy, setCopilotBusy] = useState<boolean>(false);
  const copilotBusyRef = useRef<boolean>(false);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const screenshotInputRef = useRef<HTMLInputElement | null>(null);

  // Settings & Voice Cloning Drawer State
  const [showSettings, setShowSettings] = useState<boolean>(false);
  const [llmProvider, setLlmProvider] = useState<string>("ollama");
  const [llmModel, setLlmModel] = useState<string>("qwen2.5:7b");
  const [llmApiKey, setLlmApiKey] = useState<string>("");
  const [settingsSaved, setSettingsSaved] = useState<boolean>(false);
  const [recordingSample, setRecordingSample] = useState<boolean>(false);
  const sampleRecRef = useRef<MediaRecorder | null>(null);
  const sampleChunksRef = useRef<BlobPart[]>([]);

  // Mic Dictation State
  const [recMic, setRecMic] = useState<boolean>(false);
  const micRecRef = useRef<MediaRecorder | null>(null);
  const micChunksRef = useRef<BlobPart[]>([]);

  const [busy, setBusy] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  useEffect(() => {
    sessionIdRef.current = sessionId;
  }, [sessionId]);

  useEffect(() => {
    sourceBundleRef.current = sourceBundleId;
  }, [sourceBundleId]);

  useEffect(() => {
    copilotBusyRef.current = copilotBusy;
  }, [copilotBusy]);

  // Apply Liquid Glass Persona, Theme & Native Window Sync on mount/reload (M8)
  useEffect(() => {
    document.documentElement.dataset.persona = "ponte";
    document.documentElement.dataset.nativeMac = isNativeMac ? "true" : "false";
    document.documentElement.dataset.theme = theme;
    try {
      localStorage.setItem("ponte_glass_theme", theme);
    } catch {}
    postNativeWindow({ action: "setTheme", theme });
  }, [theme, isNativeMac]);

  useEffect(() => {
    postNativeWindow({ action: "setLayout", mode: layoutMode });
    postNativeWindow({ action: "setPinned", pinned });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Listen for macOS native menu shortcuts (Cmd+1 / Cmd+2 / Cmd+3 / Cmd+P)
  useEffect(() => {
    const onNativeLayout = (e: Event) => {
      const mode = (e as CustomEvent<{ mode: LayoutMode }>).detail?.mode;
      if (mode) {
        setLayoutMode(mode);
        try {
          sessionStorage.setItem("ponte_layout_mode", mode);
        } catch {}
      }
    };
    const onNativePin = (e: Event) => {
      const next = (e as CustomEvent<{ pinned: boolean }>).detail?.pinned;
      if (typeof next === "boolean") {
        setPinned(next);
        try {
          sessionStorage.setItem("ponte_pinned", String(next));
        } catch {}
      }
    };
    window.addEventListener("ponte-native-layout", onNativeLayout);
    window.addEventListener("ponte-native-pin", onNativePin);
    return () => {
      window.removeEventListener("ponte-native-layout", onNativeLayout);
      window.removeEventListener("ponte-native-pin", onNativePin);
    };
  }, []);

  const changeLayout = useCallback((mode: LayoutMode) => {
    setLayoutMode(mode);
    try {
      sessionStorage.setItem("ponte_layout_mode", mode);
    } catch {}
    postNativeWindow({ action: "setLayout", mode });
  }, []);

  const togglePinned = () => {
    const next = !pinned;
    setPinned(next);
    try {
      sessionStorage.setItem("ponte_pinned", String(next));
    } catch {}
    postNativeWindow({ action: "setPinned", pinned: next });
    if (next) {
      postNativeWindow({ action: "snapToCamera" });
    }
  };

  // Push live runtime parameter changes immediately to backend if Live Call is running (M4)
  useEffect(() => {
    if (!liveRunning) return;
    fetch("/api/ponte/live/update", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        session_id: sessionIdRef.current,
        my_lang: myLang,
        partner_lang: partnerLang,
        provider: ttsProvider,
        listen_device: listenDevice || undefined,
        speak_incoming: speakIncoming,
        interview_mode: interviewMode,
        interview_focus: interviewFocus,
        chunk_seconds: chunkSeconds,
      }),
    }).catch(() => {});
  }, [
    liveRunning,
    myLang,
    partnerLang,
    ttsProvider,
    listenDevice,
    speakIncoming,
    interviewMode,
    interviewFocus,
    chunkSeconds,
  ]);

  const handleSelectMyLang = (code: LangCode) => {
    setMyLang(code);
    try {
      localStorage.setItem("ponte_native_lang", code);
    } catch {}
    if (partnerLang === code) {
      const fallback: LangCode = code === "EN" ? "RU" : "EN";
      setPartnerLang(fallback);
      try {
        localStorage.setItem("ponte_reply_lang", fallback);
      } catch {}
    }
  };

  const handleSelectPartnerLang = (code: LangCode) => {
    setPartnerLang(code);
    try {
      localStorage.setItem("ponte_reply_lang", code);
    } catch {}
  };

  const copyText = async (text: string, key: string) => {
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(key);
      window.setTimeout(() => setCopiedKey((prev) => (prev === key ? null : prev)), 1600);
    } catch {}
  };

  const loadStatus = useCallback(async (bundleOverride?: string) => {
    try {
      const target = bundleOverride ?? sourceBundleRef.current;
      const qs = target ? `?bundle_id=${encodeURIComponent(target)}` : "";
      const res = await fetch(`/api/ponte/status${qs}`);
      if (res.ok) {
        const data: PonteStatus = await res.json();
        setStatus(data);
        if (!userToggledBlackholeRef.current) {
          setSendToBlackhole(Boolean(data.blackhole_available));
        }
        if (data.live) {
          setLiveRunning(Boolean(data.live.running));
          if (data.live.session_id && !sessionIdRef.current) {
            setSessionId(data.live.session_id);
          }
        }
        setListenDevice((prev) => prev || data.suggested_listen_device || data.listen_devices?.[0]?.name || "");
        setSourceBundleId((prev) => {
          if (prev !== "system") return prev;
          const meetApp = data.call_apps?.find(
            (a) =>
              a.is_call_app &&
              (a.name.toLowerCase().includes("meet") ||
                a.bundle_id.toLowerCase().includes("chrome") ||
                a.bundle_id.toLowerCase().includes("browser"))
          );
          return meetApp ? meetApp.bundle_id : prev;
        });
      }
    } catch {
      // Ignore transient status error
    }
  }, []);

  // Load initial config & settings ONCE on mount (B4)
  useEffect(() => {
    (async () => {
      try {
        const [cfgRes, setRes] = await Promise.all([fetch("/api/config"), fetch("/api/settings")]);
        if (cfgRes.ok) {
          const cfg = await cfgRes.json();
          if (cfg.voice_profile) setVoiceProfile(cfg.voice_profile);
          if (cfg.default_tts_provider && !userPickedVoiceRef.current) {
            setTtsProvider(cfg.default_tts_provider);
          }
        }
        if (setRes.ok) {
          const s = await setRes.json();
          setLlmProvider(s.llm_provider || "ollama");
          setLlmModel(s.llm_model || "qwen2.5:7b");
        }
      } catch {}
    })();
    loadStatus();
  }, [loadStatus]);

  // Live call polling
  useEffect(() => {
    const intervalMs = liveRunning ? 1100 : 5000;
    const id = window.setInterval(async () => {
      try {
        await loadStatus();
        const sid = sessionIdRef.current;
        if (sid && liveRunning) {
          const sRes = await fetch(`/api/ponte/session/${encodeURIComponent(sid)}`);
          if (sRes.ok) {
            const sData = await sRes.json();
            setTurns(sData.turns || []);
            setCameraCuePartner(sData.camera_cue_partner || "");
            setCameraCueNative(sData.camera_cue_native || "");
            setEssence(sData.essence_bullets || []);
            setSuggestions(sData.suggestions || []);
            if (sData.copilot_card) setCopilotCard(sData.copilot_card);
          }
        }
      } catch {}
    }, intervalMs);
    return () => window.clearInterval(id);
  }, [liveRunning, loadStatus]);

  const uploadScreenshotForCopilot = useCallback(
    async (fileOrBlob: Blob, filename = "screenshot.png") => {
      if (copilotBusyRef.current) return;
      setCopilotBusy(true);
      copilotBusyRef.current = true;
      setError(null);
      try {
        const fd = new FormData();
        fd.append("file", fileOrBlob, filename);
        const params = new URLSearchParams({
          domain_focus: interviewFocus,
          partner_lang: partnerLang,
          my_lang: myLang,
        });
        if (sessionIdRef.current) params.set("session_id", sessionIdRef.current);
        const res = await fetch(`/api/ponte/copilot/image?${params.toString()}`, {
          method: "POST",
          body: fd,
        });
        const data = await parseJsonOrThrow<any>(res, "Ошибка анализа скриншота");
        setSessionId(data.session_id);
        setCopilotCard(data.copilot_card);
        if (data.camera_cue_partner) setCameraCuePartner(data.camera_cue_partner);
        if (data.camera_cue_native) setCameraCueNative(data.camera_cue_native);
        if (layoutMode === "mini") {
          changeLayout(data.copilot_card?.code_solution ? "expanded" : "triptych");
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : String(err));
      } finally {
        setCopilotBusy(false);
        copilotBusyRef.current = false;
      }
    },
    [interviewFocus, partnerLang, myLang, layoutMode, changeLayout]
  );

  // Global Cmd+V screenshot paste handler (guarded against duplicate concurrent paste)
  useEffect(() => {
    const onPaste = (e: ClipboardEvent) => {
      if (copilotBusyRef.current) return;
      const items = e.clipboardData?.items;
      if (!items) return;
      for (let i = 0; i < items.length; i++) {
        const item = items[i];
        if (item.type.startsWith("image/")) {
          const blob = item.getAsFile();
          if (blob) {
            e.preventDefault();
            uploadScreenshotForCopilot(blob, "clipboard_task.png");
            return;
          }
        }
      }
    };
    window.addEventListener("paste", onPaste);
    return () => window.removeEventListener("paste", onPaste);
  }, [uploadScreenshotForCopilot]);

  const handleToggleLive = async () => {
    setError(null);
    setBusy(true);
    try {
      if (liveRunning) {
        const res = await fetch("/api/ponte/live/stop", { method: "POST" });
        if (res.ok) {
          setLiveRunning(false);
          await loadStatus();
        }
      } else {
        const appObj = status?.call_apps?.find((a) => a.bundle_id === sourceBundleId);
        const label =
          sourceBundleId === "system"
            ? "Весь звук Мака (Google Meet / Zoom)"
            : appObj?.name || sourceBundleId;
        const res = await fetch("/api/ponte/live/start", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            session_id: sessionIdRef.current,
            source_bundle_id: sourceBundleId,
            source_label: label,
            my_lang: myLang,
            partner_lang: partnerLang,
            provider: ttsProvider,
            listen_device: listenDevice || undefined,
            speak_incoming: speakIncoming,
            mute_original: muteOriginal,
            interview_mode: interviewMode,
            interview_focus: interviewFocus,
            chunk_seconds: chunkSeconds,
          }),
        });
        const data = await parseJsonOrThrow<any>(res, "Не удалось запустить прослушивание звонка");
        setSessionId(data.session_id);
        setLiveRunning(true);
        setTurns(data.turns || []);
        await loadStatus();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const playPreviewIfLocal = (audioUrl?: string | null, sentToBlackhole?: boolean) => {
    if (audioUrl && !sentToBlackhole && audioRef.current) {
      audioRef.current.src = audioUrl;
      audioRef.current.play().catch(() => {});
    }
  };

  const handleSpeak = async (opts: { thought?: string; exactPartner?: string }) => {
    const isFromInputBox = !opts.thought && !opts.exactPartner;
    const thought = (opts.thought ?? myThought).trim();
    const exact = (opts.exactPartner ?? "").trim();
    if ((!thought && !exact) || busy) return;
    setBusy(true);
    setError(null);
    try {
      const res = await fetch("/api/ponte/speak", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          session_id: sessionIdRef.current,
          user_thought: thought,
          exact_partner_text: exact || undefined,
          partner_lang: partnerLang,
          my_lang: myLang,
          provider: ttsProvider,
          send_to_blackhole: sendToBlackhole,
        }),
      });
      const data = await parseJsonOrThrow<any>(res, "Ошибка озвучивания ответа");
      if (isFromInputBox) {
        setMyThought("");
      }
      setSessionId(data.session_id);
      setTurns(data.turns || []);
      playPreviewIfLocal(data.audio_url, data.sent_to_blackhole);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleGreet = async () => {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      const res = await fetch("/api/ponte/greet", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          session_id: sessionIdRef.current,
          partner_lang: partnerLang,
          my_lang: myLang,
          provider: ttsProvider,
          send_to_blackhole: sendToBlackhole,
        }),
      });
      const data = await parseJsonOrThrow<any>(res, "Ошибка приветствия");
      setSessionId(data.session_id);
      setTurns(data.turns || []);
      playPreviewIfLocal(data.audio_url, data.sent_to_blackhole);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleSimulatedPartnerTurn = async (textOverride?: string) => {
    const text = (textOverride ?? manualPartnerText).trim();
    if (!text || busy) return;
    setBusy(true);
    setError(null);
    try {
      const res = await fetch("/api/ponte/listen", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          session_id: sessionIdRef.current,
          partner_text: text,
          partner_lang: partnerLang,
          my_lang: myLang,
          speak_incoming: speakIncoming,
          listen_device: listenDevice || undefined,
          provider: ttsProvider,
          interview_mode: interviewMode,
          interview_focus: interviewFocus,
        }),
      });
      const data = await parseJsonOrThrow<any>(res, "Ошибка перевода");
      if (!textOverride) setManualPartnerText("");
      setSessionId(data.session_id);
      setTurns(data.turns || []);
      setCameraCuePartner(data.camera_cue_partner || "");
      setCameraCueNative(data.camera_cue_native || "");
      setEssence(data.essence_bullets || []);
      setSuggestions(data.suggestions || []);
      if (data.degraded && data.llm_error) {
        setError(data.llm_error);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const toggleMicSpeak = async () => {
    if (recMic) {
      if (micRecRef.current && micRecRef.current.state !== "inactive") {
        micRecRef.current.stop();
      }
      setRecMic(false);
      return;
    }
    if (busy) return;
    setError(null);
    try {
      let audioConstraint: boolean | MediaTrackConstraints = {
        echoCancellation: true,
        noiseSuppression: true,
      };
      if (navigator.mediaDevices.enumerateDevices) {
        const devs = await navigator.mediaDevices.enumerateDevices();
        const realMic = devs.find(
          (d) =>
            d.kind === "audioinput" &&
            d.deviceId &&
            d.deviceId !== "default" &&
            !d.label.toLowerCase().includes("blackhole")
        );
        if (realMic) {
          audioConstraint = {
            deviceId: { exact: realMic.deviceId },
            echoCancellation: true,
            noiseSuppression: true,
          };
        }
      }
      const stream = await navigator.mediaDevices.getUserMedia({ audio: audioConstraint });
      micChunksRef.current = [];
      const mr = new MediaRecorder(stream);
      micRecRef.current = mr;
      mr.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) micChunksRef.current.push(ev.data);
      };
      mr.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        setRecMic(false);
        if (micChunksRef.current.length === 0) return;
        setBusy(true);
        try {
          const rawBlob = new Blob(micChunksRef.current, { type: mr.mimeType || "audio/webm" });
          const converted = await convertBlobToWav(rawBlob);
          const fd = new FormData();
          fd.append("file", converted.blob, converted.filename || "speech.wav");
          const res = await fetch(`/api/stt?language=${encodeURIComponent(myLang)}`, {
            method: "POST",
            body: fd,
          });
          const data = await parseJsonOrThrow<any>(res, "Ошибка распознавания речи");
          const recognized = (data.text || "").trim();
          if (recognized) {
            await handleSpeak({ thought: recognized });
          }
        } catch (err) {
          setError(err instanceof Error ? err.message : String(err));
        } finally {
          setBusy(false);
        }
      };
      mr.start(200);
      setRecMic(true);
    } catch {
      setError("Разрешите доступ к микрофону для Ponte.");
    }
  };

  const handleCaptureScreenTask = async () => {
    if (copilotBusyRef.current) return;
    setCopilotBusy(true);
    copilotBusyRef.current = true;
    setError(null);
    try {
      const hint = showTaskBox && taskInput.trim() ? taskInput.trim() : undefined;
      const res = await fetch("/api/ponte/copilot/screen", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          session_id: sessionIdRef.current,
          domain_focus: interviewFocus,
          partner_lang: partnerLang,
          my_lang: myLang,
          extra_hint: hint,
        }),
      });
      const data = await parseJsonOrThrow<any>(res, "Не удалось считать экран");
      setSessionId(data.session_id);
      setCopilotCard(data.copilot_card);
      if (hint) setTaskInput("");
      if (data.camera_cue_partner) setCameraCuePartner(data.camera_cue_partner);
      if (data.camera_cue_native) setCameraCueNative(data.camera_cue_native);
      if (data.copilot_card?.code_solution && layoutMode !== "expanded") {
        changeLayout("expanded");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setCopilotBusy(false);
      copilotBusyRef.current = false;
    }
  };

  const handleSolveTextTask = async (overrideProblem?: string) => {
    const text = (overrideProblem ?? taskInput).trim();
    if (!text || copilotBusyRef.current) return;
    setCopilotBusy(true);
    copilotBusyRef.current = true;
    setError(null);
    try {
      const res = await fetch("/api/ponte/copilot/solve", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          session_id: sessionIdRef.current,
          problem_text: text,
          domain_focus: interviewFocus,
          partner_lang: partnerLang,
          my_lang: myLang,
        }),
      });
      const data = await parseJsonOrThrow<any>(res, "Ошибка решения задачи");
      setSessionId(data.session_id);
      setCopilotCard(data.copilot_card);
      if (data.camera_cue_partner) setCameraCuePartner(data.camera_cue_partner);
      if (data.camera_cue_native) setCameraCueNative(data.camera_cue_native);
      if (!overrideProblem) {
        setTaskInput("");
        setShowTaskBox(false);
      }
      if (data.copilot_card?.code_solution && layoutMode === "mini") {
        changeLayout("expanded");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setCopilotBusy(false);
      copilotBusyRef.current = false;
    }
  };

  const handleResetSession = async () => {
    if (liveRunning) {
      await fetch("/api/ponte/live/stop", { method: "POST" }).catch(() => {});
      setLiveRunning(false);
    }
    setSessionId(null);
    setTurns([]);
    setCameraCuePartner("");
    setCameraCueNative("");
    setEssence([]);
    setSuggestions([]);
    setCopilotCard(null);
    setTaskInput("");
    setError(null);
  };

  const handleSaveLlmSettings = async (e: React.FormEvent) => {
    e.preventDefault();
    setSettingsSaved(false);
    setError(null);
    try {
      const payload: Record<string, string> = {
        llm_provider: llmProvider,
        llm_model: llmModel,
      };
      if (llmApiKey.trim()) {
        if (llmProvider === "openai") payload.openai_api_key = llmApiKey.trim();
        if (llmProvider === "anthropic") payload.anthropic_api_key = llmApiKey.trim();
        if (llmProvider === "gemini") payload.gemini_api_key = llmApiKey.trim();
      }
      const res = await fetch("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      await parseJsonOrThrow(res, "Ошибка сохранения настроек");
      setLlmApiKey("");
      setSettingsSaved(true);
      window.setTimeout(() => setSettingsSaved(false), 2000);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const toggleRecordVoiceSample = async () => {
    if (recordingSample) {
      sampleRecRef.current?.stop();
      setRecordingSample(false);
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      sampleChunksRef.current = [];
      const mr = new MediaRecorder(stream);
      sampleRecRef.current = mr;
      mr.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) sampleChunksRef.current.push(ev.data);
      };
      mr.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        setRecordingSample(false);
        if (!sampleChunksRef.current.length) return;
        const converted = await convertBlobToWav(new Blob(sampleChunksRef.current));
        const fd = new FormData();
        fd.append("file", converted.blob, "voice_sample.wav");
        const res = await fetch("/api/voice-profile", { method: "POST", body: fd });
        if (res.ok) {
          const vp = await res.json();
          setVoiceProfile(vp);
          userPickedVoiceRef.current = true;
          setTtsProvider("my-voice");
        }
      };
      mr.start(200);
      setRecordingSample(true);
      window.setTimeout(() => {
        if (sampleRecRef.current?.state === "recording") {
          sampleRecRef.current.stop();
        }
      }, 14000);
    } catch {
      setError("Нет доступа к микрофону для записи образца голоса.");
    }
  };

  const incomingTurns = turns.filter((t) => t.role === "partner");
  const outgoingTurns = turns.filter((t) => t.role === "me");
  const latestIncoming = incomingTurns[incomingTurns.length - 1] || null;
  const listenerOk = status?.listener_status === "OK";

  const onHeaderMouseDown = (e: React.MouseEvent) => {
    if (e.button !== 0) return;
    if ((e.target as HTMLElement).closest("button, select, input, textarea")) return;
    postNativeWindow({ action: "startDrag" });
  };

  /* =========================================================================
     DEDICATED ULTRA-COMPACT HERMES MINI-PLAYER (Fits cleanly in 780x148!)
     ========================================================================= */
  if (layoutMode === "mini") {
    return (
      <div className="w-full p-1.5">
        <audio ref={audioRef} className="hidden" />
        <input
          ref={screenshotInputRef}
          type="file"
          accept="image/*"
          className="hidden"
          onChange={(e) => {
            const f = e.target.files?.[0];
            e.target.value = "";
            if (f) uploadScreenshotForCopilot(f, f.name);
          }}
        />

        <div className="lg-window-shell mx-auto flex flex-col justify-between rounded-[18px] px-3 py-2">
          {/* Row 1 (28px): Single-Line Draggable Micro Bar */}
          <div
            onMouseDown={onHeaderMouseDown}
            className={`lg-WindowDrag flex items-center justify-between gap-2 ${
              isNativeMac ? "pl-[66px]" : "pl-0.5"
            }`}
          >
            <div className="flex items-center gap-1.5 text-[11px]">
              <span className="lg-btn-active flex h-5 w-5 items-center justify-center rounded-md font-mono text-[10px] font-bold">
                T
              </span>
              <span className="font-semibold lg-text-primary">Ponte</span>
              <span className="font-mono text-[10px] lg-text-muted">
                {myLang}→{partnerLang}
              </span>
            </div>

            <div className="flex items-center gap-1.5">
              <button
                type="button"
                disabled={busy}
                onClick={handleToggleLive}
                className={`inline-flex cursor-pointer items-center gap-1 px-2.5 py-0.5 text-[11px] font-semibold ${
                  liveRunning ? "lg-btn-live" : "lg-btn-primary"
                }`}
              >
                {liveRunning ? <Square className="h-2.5 w-2.5 fill-current" /> : <Play className="h-2.5 w-2.5 fill-current" />}
                <span>{liveRunning ? "Стоп" : "Старт"}</span>
              </button>

              <button
                type="button"
                disabled={busy && !recMic}
                onClick={toggleMicSpeak}
                className={`inline-flex cursor-pointer items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-semibold disabled:opacity-45 ${
                  recMic ? "lg-btn-live" : "lg-btn"
                }`}
              >
                <Mic className="h-3 w-3" />
                <span>{recMic ? "Стоп" : "Сказать"}</span>
              </button>

              <button
                type="button"
                disabled={copilotBusy}
                onClick={handleCaptureScreenTask}
                title="Считать задачу / код с экрана"
                className="lg-btn flex h-6 w-6 cursor-pointer items-center justify-center"
              >
                <Camera className="h-3 w-3 text-sky-400" />
              </button>
            </div>

            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={togglePinned}
                title="Поверх окон у камеры"
                className={`flex h-6 w-6 cursor-pointer items-center justify-center rounded-full ${
                  pinned ? "lg-btn-active" : "lg-btn lg-text-muted"
                }`}
              >
                <Pin className="h-3 w-3" />
              </button>
              <button
                type="button"
                onClick={() => changeLayout("triptych")}
                title="Развернуть Триптих (⌘2)"
                className="lg-btn inline-flex cursor-pointer items-center gap-1 px-2 py-0.5 text-[11px] font-medium"
              >
                <Maximize2 className="h-3 w-3" />
                <span>Триптих</span>
              </button>
            </div>
          </div>

          {/* Row 2 (~64px): Partner Subtitle + Eye-Level Camera Cue */}
          <div className="mt-2 grid grid-cols-12 items-center gap-2">
            <div className="lg-well col-span-5 truncate px-2.5 py-1.5">
              <div className="text-[9.5px] font-medium uppercase tracking-wider text-emerald-400">
                Собеседник ({partnerLang}→{myLang})
              </div>
              <div className="truncate text-xs font-medium lg-text-primary">
                {error
                  ? `⚠ ${error}`
                  : latestIncoming
                    ? latestIncoming.text
                    : liveRunning
                      ? "Слушаю звонок…"
                      : "Нажмите «Старт»"}
              </div>
            </div>

            <div className="lg-panel-focus col-span-7 flex items-center justify-between gap-2 px-3 py-1.5">
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-1 text-[9.5px] font-semibold uppercase tracking-wider text-sky-400">
                  <Eye className="h-2.5 w-2.5" />
                  <span>У камеры ({partnerLang})</span>
                </div>
                <div className="truncate text-xs font-semibold lg-text-primary">
                  {cameraCuePartner || "Готовая реплика появится прямо под камерой"}
                </div>
              </div>
              {cameraCuePartner && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => handleSpeak({ exactPartner: cameraCuePartner })}
                  className="lg-btn-primary shrink-0 cursor-pointer px-2.5 py-1 text-[11px] font-semibold"
                >
                  В Meet
                </button>
              )}
            </div>
          </div>
        </div>
      </div>
    );
  }

  /* =========================================================================
     SACRED T27 TRIPTYCH & EXPANDED CODE CO-PILOT (ЛЕВЫЙ · ЦЕНТР · ПРАВЫЙ)
     ========================================================================= */
  return (
    <div className="w-full p-2 sm:p-2.5">
      <audio ref={audioRef} className="hidden" />
      <input
        ref={screenshotInputRef}
        type="file"
        accept="image/*"
        className="hidden"
        onChange={(e) => {
          const f = e.target.files?.[0];
          e.target.value = "";
          if (f) uploadScreenshotForCopilot(f, f.name);
        }}
      />

      <div className="lg-window-shell mx-auto flex max-w-[1260px] flex-col rounded-[22px] p-2.5 sm:p-3">
        {/* Single-Row Centered Grid Header: Center controls stay locked under MacBook Camera */}
        <header
          onMouseDown={onHeaderMouseDown}
          className={`lg-WindowDrag grid grid-cols-1 items-center gap-2 md:grid-cols-[1fr_auto_1fr] ${
            isNativeMac ? "pl-[68px]" : "pl-1"
          }`}
        >
          {/* Left: T · Ponte + Compact 2-Step Languages */}
          <div className="flex items-center gap-2">
            <div className="flex items-center gap-1.5">
              <span className="lg-btn-active flex h-6 w-6 items-center justify-center rounded-lg font-mono text-xs font-bold">
                T
              </span>
              <span className="text-xs font-semibold tracking-tight lg-text-primary">Ponte</span>
            </div>

            <div className="lg-pill flex items-center gap-1 px-2.5 py-1 text-[11px]">
              <span className="lg-text-muted">Я:</span>
              <select
                aria-label="Выберите родной язык"
                value={myLang}
                onChange={(e) => handleSelectMyLang(e.target.value as LangCode)}
                className="cursor-pointer bg-transparent font-semibold lg-text-primary focus:outline-none"
              >
                {LANG_ITEMS.map((l) => (
                  <option key={l.code} value={l.code} className="bg-[#0d121d] text-white">
                    {l.short}
                  </option>
                ))}
              </select>
              <span className="lg-text-muted">→</span>
              <select
                aria-label="Выберите язык собеседника"
                value={partnerLang}
                onChange={(e) => handleSelectPartnerLang(e.target.value as LangCode)}
                className="cursor-pointer bg-transparent font-semibold text-sky-400 focus:outline-none"
              >
                {LANG_ITEMS.map((l) => (
                  <option key={l.code} value={l.code} className="bg-[#0d121d] text-white">
                    {l.short}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {/* Dead-Center (Directly under MacBook Webcam!): Start Call + Co-Pilot */}
          <div className="flex items-center justify-center gap-1.5">
            <button
              type="button"
              disabled={busy}
              onClick={handleToggleLive}
              className={`inline-flex cursor-pointer items-center gap-1.5 px-3.5 py-1.5 text-xs font-semibold ${
                liveRunning ? "lg-btn-live" : "lg-btn-primary"
              }`}
            >
              {liveRunning ? (
                <>
                  <Square className="h-3 w-3 fill-current" />
                  <span>Стоп Meet</span>
                </>
              ) : (
                <>
                  <Play className="h-3 w-3 fill-current" />
                  <span>Старт звонка</span>
                </>
              )}
            </button>

            <button
              type="button"
              onClick={() => setInterviewMode((v) => !v)}
              title="Режим технического собеседования и лайв-кодинга"
              className={`inline-flex cursor-pointer items-center gap-1 rounded-full px-2.5 py-1.5 text-[11px] font-medium ${
                interviewMode ? "lg-btn-active" : "lg-btn lg-text-secondary"
              }`}
            >
              <Cpu className="h-3.5 w-3.5" />
              <span>Ко-Пилот</span>
            </button>

            {interviewMode && (
              <select
                aria-label="Профиль собеседования"
                value={interviewFocus}
                onChange={(e) => setInterviewFocus(e.target.value)}
                className="lg-pill max-w-[148px] cursor-pointer px-2 py-1 text-[11px] font-medium lg-text-secondary focus:outline-none"
              >
                {FOCUS_PRESETS.map((fp) => (
                  <option key={fp.id} value={fp.id} className="bg-[#0d121d] text-white">
                    {fp.label}
                  </option>
                ))}
              </select>
            )}
          </div>

          {/* Right: Layout Modes + Pin + Theme + Settings */}
          <div className="flex items-center justify-end gap-1">
            <div className="lg-pill flex items-center p-0.5 text-[11px]">
              <button
                type="button"
                onClick={() => changeLayout("mini")}
                title="Мини-плеер у камеры как в Hermes (⌘1)"
                className="cursor-pointer rounded-full px-2 py-0.5 font-medium lg-text-muted hover:lg-text-primary"
              >
                Мини
              </button>
              <button
                type="button"
                onClick={() => changeLayout("triptych")}
                title="Триптих у камеры: Левый · Центр · Правый (⌘2)"
                className={`cursor-pointer rounded-full px-2 py-0.5 font-medium ${
                  layoutMode === "triptych" ? "lg-btn-active" : "lg-text-muted"
                }`}
              >
                Триптих
              </button>
              <button
                type="button"
                onClick={() => changeLayout("expanded")}
                title="Расширенный режим для лайв-кодинга (⌘3)"
                className={`cursor-pointer rounded-full px-2 py-0.5 font-medium ${
                  layoutMode === "expanded" ? "lg-btn-active" : "lg-text-muted"
                }`}
              >
                Код+
              </button>
            </div>

            <button
              type="button"
              onClick={togglePinned}
              title="Закрепить поверх окон прямо под веб-камерой (⌘P)"
              className={`flex h-7 w-7 cursor-pointer items-center justify-center rounded-full ${
                pinned ? "lg-btn-active" : "lg-btn lg-text-muted"
              }`}
            >
              <Pin className="h-3.5 w-3.5" />
            </button>

            <button
              type="button"
              onClick={() => setTheme((t) => (t === "dark" ? "light" : "dark"))}
              title="Тёмное / светлое жидкое стекло (Liquid Glass)"
              className="lg-btn flex h-7 w-7 cursor-pointer items-center justify-center lg-text-secondary"
            >
              {theme === "dark" ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
            </button>

            <button
              type="button"
              onClick={() => setShowSettings((v) => !v)}
              title="Аудио-каналы Google Meet, голос и LLM"
              className={`flex h-7 w-7 cursor-pointer items-center justify-center rounded-full ${
                showSettings ? "lg-btn-active" : "lg-btn lg-text-secondary"
              }`}
            >
              <Settings2 className="h-3.5 w-3.5" />
            </button>
          </div>
        </header>

        {(error || status?.live?.silence_warning) && (
          <div className="lg-well mt-2 flex items-center justify-between px-3 py-1.5 text-[11px] text-amber-300">
            <span>
              {error ||
                "Системный звук тихий — проверьте разрешение «Запись экрана и системного звука» для Ponte."}
            </span>
            <button
              type="button"
              onClick={() => setError(null)}
              className="cursor-pointer pl-2 opacity-70 hover:opacity-100"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        )}

        {showSettings && (
          <div className="lg-panel mt-2.5 grid gap-3 p-3.5 md:grid-cols-3">
            <div className="space-y-2">
              <div className="flex items-center justify-between text-[11px] font-semibold lg-text-secondary">
                <span>1. Каналы звука (Meet / Zoom)</span>
                <button
                  type="button"
                  onClick={() => loadStatus()}
                  className="lg-btn cursor-pointer px-2 py-0.5 text-[10px]"
                >
                  <RefreshCw className="inline h-3 w-3" />
                </button>
              </div>
              <select
                value={sourceBundleId}
                disabled={liveRunning}
                onChange={(e) => {
                  setSourceBundleId(e.target.value);
                  loadStatus(e.target.value);
                }}
                className="lg-well w-full px-2.5 py-1.5 text-xs lg-text-primary focus:outline-none disabled:opacity-60"
              >
                <option value="system" className="bg-[#0d121d] text-white">
                  Весь звук Мака (Google Meet / Zoom)
                </option>
                {(status?.call_apps || []).map((app) => (
                  <option key={app.bundle_id} value={app.bundle_id} className="bg-[#0d121d] text-white">
                    {app.name} {app.is_playing ? "🔊" : ""}
                  </option>
                ))}
              </select>

              <select
                value={listenDevice}
                onChange={(e) => setListenDevice(e.target.value)}
                className="lg-well w-full px-2.5 py-1.5 text-xs lg-text-primary focus:outline-none"
              >
                {(status?.listen_devices || []).map((dev) => (
                  <option key={dev.uid || dev.name} value={dev.name} className="bg-[#0d121d] text-white">
                    Наушники: {dev.name}
                  </option>
                ))}
              </select>

              <div className="flex flex-wrap gap-1.5 text-[11px]">
                <button
                  type="button"
                  onClick={() => setSpeakIncoming((v) => !v)}
                  className={`cursor-pointer rounded-full px-2.5 py-1 ${
                    speakIncoming ? "lg-btn-active" : "lg-btn lg-text-muted"
                  }`}
                >
                  {speakIncoming ? (
                    <Volume2 className="mr-1 inline h-3 w-3" />
                  ) : (
                    <VolumeX className="mr-1 inline h-3 w-3" />
                  )}
                  Озвучка в уши
                </button>
                <button
                  type="button"
                  disabled={liveRunning}
                  onClick={() => setMuteOriginal((v) => !v)}
                  className={`cursor-pointer rounded-full px-2.5 py-1 disabled:opacity-50 ${
                    muteOriginal ? "lg-btn-active" : "lg-btn lg-text-muted"
                  }`}
                >
                  Mute оригинал
                </button>
                <button
                  type="button"
                  onClick={() => setChunkSeconds((s) => (s <= 2.6 ? 3.6 : 2.4))}
                  className="lg-btn cursor-pointer px-2.5 py-1 lg-text-secondary"
                >
                  Окно: {chunkSeconds.toFixed(1)}с
                </button>
              </div>
            </div>

            <div className="space-y-2">
              <div className="flex items-center justify-between text-[11px] font-semibold lg-text-secondary">
                <span>2. Голос и микрофон Meet</span>
                <span className={listenerOk ? "text-emerald-400" : "lg-text-muted"}>
                  {listenerOk
                    ? "● BlackHole в Meet"
                    : status?.blackhole_available
                      ? "BlackHole готов"
                      : "Нет BlackHole"}
                </span>
              </div>

              <div className="flex gap-1.5">
                <button
                  type="button"
                  onClick={() => {
                    userPickedVoiceRef.current = true;
                    setTtsProvider("kokoro");
                  }}
                  className={`flex-1 cursor-pointer rounded-xl px-2.5 py-1.5 text-xs font-medium ${
                    ttsProvider === "kokoro" ? "lg-btn-active" : "lg-btn lg-text-secondary"
                  }`}
                >
                  ⚡ Быстрый голос
                </button>
                <button
                  type="button"
                  disabled={!voiceProfile?.exists}
                  onClick={() => {
                    userPickedVoiceRef.current = true;
                    setTtsProvider("my-voice");
                  }}
                  className={`flex-1 cursor-pointer rounded-xl px-2.5 py-1.5 text-xs font-medium disabled:opacity-40 ${
                    ttsProvider === "my-voice" ? "lg-btn-active" : "lg-btn lg-text-secondary"
                  }`}
                >
                  ★ Мой голос
                </button>
              </div>

              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={toggleRecordVoiceSample}
                  className={`flex-1 cursor-pointer rounded-full px-3 py-1 text-[11px] ${
                    recordingSample ? "lg-btn-live" : "lg-btn lg-text-secondary"
                  }`}
                >
                  <Mic className="mr-1 inline h-3 w-3" />
                  {recordingSample
                    ? "Стоп записи…"
                    : voiceProfile?.exists
                      ? `Обновить (${voiceProfile.duration_s}с)`
                      : "Записать образец (12с)"}
                </button>
                <button
                  type="button"
                  onClick={() => {
                    userToggledBlackholeRef.current = true;
                    setSendToBlackhole((v) => !v);
                  }}
                  className={`cursor-pointer rounded-full px-2.5 py-1 text-[11px] ${
                    sendToBlackhole ? "lg-btn-active" : "lg-btn lg-text-muted"
                  }`}
                >
                  <Radio className="mr-1 inline h-3 w-3" />
                  {sendToBlackhole ? "В Meet" : "Тест"}
                </button>
              </div>
            </div>

            <form onSubmit={handleSaveLlmSettings} className="space-y-2">
              <div className="flex items-center justify-between text-[11px] font-semibold lg-text-secondary">
                <span>3. Интеллект (Перевод и Код)</span>
                {settingsSaved && <span className="text-emerald-400">Сохранено ✓</span>}
              </div>
              <div className="flex gap-1.5">
                <select
                  value={llmProvider}
                  onChange={(e) => setLlmProvider(e.target.value)}
                  className="lg-well w-1/2 px-2 py-1.5 text-xs lg-text-primary focus:outline-none"
                >
                  <option value="ollama" className="bg-[#0d121d] text-white">Ollama (Local)</option>
                  <option value="anthropic" className="bg-[#0d121d] text-white">Claude</option>
                  <option value="openai" className="bg-[#0d121d] text-white">OpenAI</option>
                  <option value="gemini" className="bg-[#0d121d] text-white">Gemini</option>
                </select>
                <input
                  type="text"
                  value={llmModel}
                  onChange={(e) => setLlmModel(e.target.value)}
                  placeholder="Модель (qwen2.5:7b)"
                  className="lg-well w-1/2 px-2.5 py-1.5 text-xs lg-text-primary focus:outline-none"
                />
              </div>
              <div className="flex gap-1.5">
                <input
                  type="password"
                  value={llmApiKey}
                  onChange={(e) => setLlmApiKey(e.target.value)}
                  placeholder={llmProvider === "ollama" ? "Локально без ключа" : "API ключ (опц.)"}
                  disabled={llmProvider === "ollama"}
                  className="lg-well flex-1 px-2.5 py-1 text-xs lg-text-primary focus:outline-none disabled:opacity-45"
                />
                <button
                  type="submit"
                  className="lg-btn-primary cursor-pointer px-3 py-1 text-[11px] font-semibold"
                >
                  OK
                </button>
              </div>
            </form>
          </div>
        )}

        <main className="mt-2.5 grid grid-cols-1 gap-3 md:grid-cols-12">
          {/* 1. LEFT PANEL — СОБЕСЕДНИК */}
          <section className="lg-panel flex flex-col justify-between p-3.5 md:col-span-3">
            <div>
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-1.5 text-xs font-semibold text-emerald-400">
                  <Headphones className="h-3.5 w-3.5" />
                  <span>Собеседник</span>
                </div>
                <div className="flex items-center gap-1">
                  <span className="font-mono text-[10px] lg-text-muted">
                    {partnerLang} → {myLang}
                  </span>
                  <button
                    type="button"
                    onClick={() => setShowSampleInput((v) => !v)}
                    title="Проверить перевод на тестовой реплике"
                    className="lg-btn cursor-pointer px-1.5 py-0.5 text-[10px] lg-text-muted"
                  >
                    тест
                  </button>
                </div>
              </div>

              {showSampleInput && (
                <div className="mt-2 space-y-1.5">
                  <div className="flex gap-1">
                    <input
                      type="text"
                      value={manualPartnerText}
                      onChange={(e) => setManualPartnerText(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") handleSimulatedPartnerTurn();
                      }}
                      placeholder={`Фраза собеседника (${partnerLang})…`}
                      className="lg-well flex-1 px-2.5 py-1 text-xs lg-text-primary focus:outline-none"
                    />
                    <button
                      type="button"
                      onClick={() => handleSimulatedPartnerTurn()}
                      className="lg-btn-primary cursor-pointer px-2.5 py-1 text-[11px]"
                    >
                      →
                    </button>
                  </div>
                  <button
                    type="button"
                    onClick={() => handleSimulatedPartnerTurn(SAMPLE_INTERVIEW_QUESTIONS[partnerLang])}
                    className="lg-btn w-full cursor-pointer py-1 text-[10px] lg-text-secondary"
                  >
                    Вопрос по FPGA / архитектуре ({partnerLang})
                  </button>
                </div>
              )}

              <div
                className={`lg-scroll mt-2.5 space-y-2 overflow-y-auto pr-0.5 ${
                  layoutMode === "expanded" ? "max-h-[520px]" : "max-h-[275px]"
                }`}
              >
                {incomingTurns.length === 0 ? (
                  <div className="py-8 text-center text-xs leading-relaxed lg-text-muted">
                    {liveRunning
                      ? `Слушаю ${status?.live?.source_label || "звонок"}…`
                      : "Нажмите «Старт звонка» сверху, чтобы слышать собеседника."}
                  </div>
                ) : (
                  incomingTurns
                    .slice()
                    .reverse()
                    .map((turn, idx) => (
                      <div key={idx} className="lg-well p-2.5">
                        <div className="text-[13px] font-medium leading-snug lg-text-primary">
                          {turn.text}
                        </div>
                        <div className="mt-1 flex items-center justify-between gap-1 text-[10px] lg-text-muted">
                          <span className="truncate">«{turn.original}»</span>
                          {interviewMode && (
                            <button
                              type="button"
                              onClick={() => handleSolveTextTask(turn.original)}
                              className="shrink-0 cursor-pointer text-sky-400 hover:underline"
                            >
                              разобрать
                            </button>
                          )}
                        </div>
                      </div>
                    ))
                )}
              </div>
            </div>

            <div className="mt-2 flex items-center justify-between pt-1 text-[10px] lg-text-muted">
              <span>
                {liveRunning ? `● LIVE · фраз: ${status?.live?.phrases_translated || 0}` : "Канал готов"}
              </span>
              <button
                type="button"
                onClick={handleResetSession}
                title="Очистить сессию"
                className="cursor-pointer opacity-70 hover:opacity-100"
              >
                <RotateCcw className="h-3 w-3" />
              </button>
            </div>
          </section>

          {/* 2. CENTER PANEL — СУФЛЁР И КО-ПИЛОТ У ВЕБ-КАМЕРЫ */}
          <section className="lg-panel-focus flex flex-col justify-between p-4 md:col-span-6">
            <div className="space-y-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 text-xs font-semibold text-sky-400">
                  <Eye className="h-3.5 w-3.5" />
                  <span>Центр у камеры · Суфлёр и Ко-Пилот</span>
                </div>

                <div className="flex flex-wrap items-center gap-1.5">
                  <button
                    type="button"
                    disabled={copilotBusy}
                    onClick={handleCaptureScreenTask}
                    title="Считать код / условие с экрана (автоматически скрывая окно Ponte)"
                    className="lg-btn inline-flex cursor-pointer items-center gap-1 px-2.5 py-1 text-[11px] font-medium disabled:opacity-45"
                  >
                    <Camera className="h-3 w-3 text-sky-400" />
                    <span>{copilotBusy ? "Анализ…" : "С экрана"}</span>
                  </button>

                  <button
                    type="button"
                    disabled={copilotBusy}
                    onClick={() => screenshotInputRef.current?.click()}
                    title="Загрузить скриншот задачи (или нажмите ⌘V)"
                    className="lg-btn inline-flex cursor-pointer items-center gap-1 px-2.5 py-1 text-[11px] font-medium disabled:opacity-45"
                  >
                    <ImageIcon className="h-3 w-3 text-indigo-400" />
                    <span>Скрин / ⌘V</span>
                  </button>

                  <button
                    type="button"
                    onClick={() => setShowTaskBox((v) => !v)}
                    className={`inline-flex cursor-pointer items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-medium ${
                      showTaskBox ? "lg-btn-active" : "lg-btn"
                    }`}
                  >
                    <Code2 className="h-3 w-3" />
                    <span>Код / Задача</span>
                  </button>
                </div>
              </div>

              <div className="lg-well p-3">
                {cameraCuePartner ? (
                  <div className="space-y-1.5">
                    <div className="flex items-start justify-between gap-2">
                      <p className="text-[14.5px] font-semibold leading-snug tracking-tight lg-text-primary">
                        {cameraCuePartner}
                      </p>
                      <div className="flex shrink-0 items-center gap-1">
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => handleSpeak({ exactPartner: cameraCuePartner })}
                          className="lg-btn-primary inline-flex cursor-pointer items-center gap-1 px-3 py-1 text-[11px] font-semibold"
                        >
                          <Volume2 className="h-3 w-3" />
                          <span>В Meet</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => copyText(cameraCuePartner, "cue")}
                          className="lg-btn flex h-6 w-6 cursor-pointer items-center justify-center"
                        >
                          {copiedKey === "cue" ? (
                            <Check className="h-3 w-3 text-emerald-400" />
                          ) : (
                            <Copy className="h-3 w-3" />
                          )}
                        </button>
                      </div>
                    </div>
                    {cameraCueNative && (
                      <p className="text-xs lg-text-secondary">{cameraCueNative}</p>
                    )}
                  </div>
                ) : (
                  <div className="py-1.5 text-center text-xs lg-text-muted">
                    Смотрите прямо сюда — под веб-камерой появляется готовая реплика на{" "}
                    <strong className="lg-text-secondary">{partnerLang}</strong> для чтения своими губами или
                    отправки в Meet в 1 клик.
                  </div>
                )}
              </div>

              {showTaskBox && (
                <div className="lg-well space-y-2 p-2.5">
                  <textarea
                    rows={3}
                    value={taskInput}
                    onChange={(e) => setTaskInput(e.target.value)}
                    placeholder="Вставьте условие задачи (LeetCode, SystemVerilog, C/Rust, вопрос с собеседования) или нажмите ⌘V со скриншотом…"
                    className="w-full resize-none bg-transparent font-mono text-xs lg-text-primary focus:outline-none"
                  />
                  <div className="flex justify-end gap-1.5">
                    <button
                      type="button"
                      onClick={() => setShowTaskBox(false)}
                      className="lg-btn cursor-pointer px-2.5 py-1 text-[11px] lg-text-muted"
                    >
                      Скрыть
                    </button>
                    <button
                      type="button"
                      disabled={copilotBusy || !taskInput.trim()}
                      onClick={() => handleSolveTextTask()}
                      className="lg-btn-primary inline-flex cursor-pointer items-center gap-1 px-3.5 py-1 text-xs font-semibold disabled:opacity-45"
                    >
                      <Sparkles className="h-3 w-3" />
                      <span>{copilotBusy ? "Решаю…" : "Решить задачу"}</span>
                    </button>
                  </div>
                </div>
              )}

              {copilotCard && (
                <div
                  className={`lg-well lg-scroll space-y-2 overflow-y-auto p-3 ${
                    layoutMode === "expanded" ? "max-h-[380px]" : "max-h-[195px]"
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="text-xs font-semibold text-sky-300">{copilotCard.headline}</div>
                    <button
                      type="button"
                      onClick={() => setCopilotCard(null)}
                      className="cursor-pointer opacity-60 hover:opacity-100"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  </div>

                  {copilotCard.key_points.length > 0 && (
                    <ul className="space-y-1 text-xs lg-text-secondary">
                      {copilotCard.key_points.map((pt, i) => (
                        <li key={i} className="flex gap-1.5">
                          <span className="text-sky-400">•</span>
                          <span>{pt}</span>
                        </li>
                      ))}
                    </ul>
                  )}

                  {copilotCard.code_solution && (
                    <div className="rounded-xl border border-white/10 bg-black/55 p-2.5">
                      <div className="mb-1.5 flex items-center justify-between font-mono text-[10px] lg-text-muted">
                        <span>{copilotCard.code_language || "code"}</span>
                        <button
                          type="button"
                          onClick={() => copyText(copilotCard.code_solution, "code")}
                          className="inline-flex cursor-pointer items-center gap-1 text-sky-400 hover:underline"
                        >
                          {copiedKey === "code" ? (
                            <>
                              <Check className="h-3 w-3 text-emerald-400" />
                              <span>Скопировано</span>
                            </>
                          ) : (
                            <>
                              <Copy className="h-3 w-3" />
                              <span>Копировать код</span>
                            </>
                          )}
                        </button>
                      </div>
                      <pre className="lg-scroll overflow-x-auto font-mono text-[11.5px] leading-relaxed text-slate-100">
                        <code>{copilotCard.code_solution}</code>
                      </pre>
                    </div>
                  )}
                </div>
              )}

              {(suggestions.length > 0 || essence.length > 0) && (
                <div className="space-y-1.5">
                  {suggestions.length > 0 && (
                    <div className="flex flex-wrap gap-1.5">
                      {suggestions.map((s, idx) => (
                        <button
                          key={idx}
                          type="button"
                          disabled={busy}
                          onClick={() => handleSpeak({ thought: s.my_text })}
                          title={s.my_text}
                          className="lg-btn cursor-pointer px-3 py-1 text-[11px] font-medium lg-text-primary"
                        >
                          {s.label}
                        </button>
                      ))}
                    </div>
                  )}
                  {essence.length > 0 && !copilotCard && (
                    <div className="flex flex-wrap gap-x-3 gap-y-1 text-[11px] lg-text-muted">
                      {essence.slice(0, 3).map((b, i) => (
                        <span key={i}>• {b}</span>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>

            <div className="mt-2 flex items-center justify-between pt-1 text-[10px] lg-text-muted">
              <span>
                {interviewMode ? "Режим: Тех. собеседование + Код" : "Режим: Синхронный перевод"}
              </span>
              <button
                type="button"
                onClick={() => changeLayout("mini")}
                className="inline-flex cursor-pointer items-center gap-1 opacity-75 hover:opacity-100"
              >
                <Minimize2 className="h-3 w-3" />
                <span>Свернуть в мини-плеер</span>
              </button>
            </div>
          </section>

          {/* 3. RIGHT PANEL — МОЙ ОТВЕТ */}
          <section className="lg-panel flex flex-col justify-between p-3.5 md:col-span-3">
            <div>
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-1.5 text-xs font-semibold text-sky-400">
                  <Radio className="h-3.5 w-3.5" />
                  <span>Мой ответ</span>
                </div>
                <span className="font-mono text-[10px] lg-text-muted">
                  {myLang} → {partnerLang}
                </span>
              </div>

              <div className="mt-2.5 flex gap-1.5">
                <button
                  type="button"
                  disabled={busy && !recMic}
                  onClick={toggleMicSpeak}
                  className={`inline-flex flex-1 cursor-pointer items-center justify-center gap-1.5 py-2 text-xs font-semibold disabled:opacity-45 ${
                    recMic ? "lg-btn-live" : "lg-btn-primary"
                  }`}
                >
                  <Mic className="h-3.5 w-3.5" />
                  <span>{recMic ? "Говорю… Стоп" : "Сказать голосом"}</span>
                </button>

                <button
                  type="button"
                  disabled={busy}
                  onClick={handleGreet}
                  title={`Поздороваться в звонок на ${partnerLang}`}
                  className="lg-btn flex cursor-pointer items-center justify-center px-2.5"
                >
                  <Hand className="h-3.5 w-3.5" />
                </button>
              </div>

              <div className="mt-2 flex gap-1.5">
                <input
                  type="text"
                  value={myThought}
                  onChange={(e) => setMyThought(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") handleSpeak({});
                  }}
                  placeholder={`Мысль на ${myLang} → Enter…`}
                  className="lg-well min-w-0 flex-1 px-2.5 py-1.5 text-xs lg-text-primary focus:outline-none"
                />
                <button
                  type="button"
                  disabled={busy || !myThought.trim()}
                  onClick={() => handleSpeak({})}
                  className="lg-btn flex h-8 w-8 shrink-0 cursor-pointer items-center justify-center disabled:opacity-40"
                >
                  <Send className="h-3.5 w-3.5" />
                </button>
              </div>

              <div
                className={`lg-scroll mt-2.5 space-y-2 overflow-y-auto pr-0.5 ${
                  layoutMode === "expanded" ? "max-h-[430px]" : "max-h-[195px]"
                }`}
              >
                {outgoingTurns.length === 0 ? (
                  <div className="py-6 text-center text-xs lg-text-muted">
                    Ваши ответы уходят на <strong>{partnerLang}</strong>{" "}
                    {sendToBlackhole ? (
                      <>
                        в микрофон <code>BlackHole 2ch</code>.
                      </>
                    ) : (
                      "в локальный плеер (режим Тест)."
                    )}
                  </div>
                ) : (
                  outgoingTurns
                    .slice()
                    .reverse()
                    .map((turn, idx) => (
                      <div key={idx} className="lg-well p-2.5">
                        <div className="text-xs font-medium leading-snug lg-text-primary">
                          {turn.text}
                        </div>
                        <div className="mt-1 flex items-center justify-between text-[10px] lg-text-muted">
                          <span className="truncate">{turn.original}</span>
                          {turn.audio_url && (
                            <button
                              type="button"
                              onClick={() => playPreviewIfLocal(turn.audio_url, false)}
                              className="shrink-0 cursor-pointer text-sky-400 hover:underline"
                            >
                              ▶
                            </button>
                          )}
                        </div>
                      </div>
                    ))
                )}
              </div>
            </div>

            <div className="mt-2 flex items-center justify-between pt-1 text-[10px] lg-text-muted">
              <span>
                {!sendToBlackhole
                  ? "○ Режим: Тест в плеере"
                  : listenerOk
                    ? "● Meet слушает BlackHole"
                    : status?.blackhole_available
                      ? "В Meet выберите BlackHole 2ch"
                      : "Локальный плеер"}
              </span>
              <span>Ternara · T27</span>
            </div>
          </section>
        </main>
      </div>
    </div>
  );
}
