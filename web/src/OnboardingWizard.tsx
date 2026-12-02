import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  Check,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Copy,
  ExternalLink,
  Headphones,
  Loader2,
  Mic,
  Monitor,
  Play,
  Radio,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Volume2,
  X,
} from "lucide-react";
import { convertBlobToWav, openRealHardwareMicStream } from "./audioRecorder";
import { LangCode } from "./i18n";

interface WizardCallApp {
  name: string;
  bundle_id: string;
  is_call_app: boolean;
  is_playing: boolean;
}

interface WizardListenDevice {
  id: number;
  name: string;
  uid?: string;
  is_loudspeaker?: boolean;
}

interface PreflightStatus {
  mic_permission: string;
  blackhole_available: boolean;
  blackhole_device_name?: string;
  blackhole_input_running?: boolean;
  listener_status?: string;
  listener_detail?: string;
  speaker_warning?: boolean;
  call_apps?: WizardCallApp[];
  listen_devices?: WizardListenDevice[];
  suggested_listen_device?: string | null;
  suggested_mic_device?: string | null;
  recommended_source_bundle_id?: string;
  screen_ocr_ready?: boolean;
  llm_ready?: boolean;
  llm_detail?: string;
  stt_ready?: boolean;
  tts_ready?: boolean;
}

interface OnboardingWizardProps {
  isNativeMac: boolean;
  myLang: LangCode;
  partnerLang: LangCode;
  sourceBundleId: string;
  listenDevice: string;
  ttsProvider: string;
  onSelectMyLang: (code: LangCode) => void;
  onSelectPartnerLang: (code: LangCode) => void;
  onSelectSourceBundle: (bundleId: string) => void;
  onSelectListenDevice: (device: string) => void;
  onHeaderMouseDown: (e: React.MouseEvent) => void;
  postNativeWindow: (payload: Record<string, unknown>) => void;
  onFinish: (markCompleted: boolean) => void;
}

const LANG_OPTIONS: { code: LangCode; label: string }[] = [
  { code: "RU", label: "Русский (RU)" },
  { code: "EN", label: "English (EN)" },
  { code: "PT-BR", label: "Português (PT-BR)" },
  { code: "ES", label: "Español (ES)" },
];

const APP_GUIDES: { id: string; title: string; mic: string; speaker: string; steps: string }[] = [
  {
    id: "meet",
    title: "Google Meet (Chrome / BrowserOS)",
    mic: "BlackHole 2ch (Virtual)",
    speaker: "Ваши наушники (AirPods) или динамики",
    steps:
      "В окне звонка Google Meet нажмите «⋮» (Ещё) → «Настройки» → «Аудио». В поле «Микрофон» выберите «BlackHole 2ch», а в поле «Динамики» оставьте ваши наушники (НЕ BlackHole!). Проверьте, что у браузера разрешён Микрофон в настройках macOS — иначе Meet не покажет BlackHole в списке.",
  },
  {
    id: "zoom",
    title: "Zoom",
    mic: "BlackHole 2ch",
    speaker: "Ваши наушники",
    steps:
      "Откройте Настройки Zoom → «Звук»: выберите «Динамик» — ваши наушники, «Микрофон» — «BlackHole 2ch». Рекомендуется снять галочку «Автоматически регулировать громкость микрофона».",
  },
  {
    id: "telegram",
    title: "Telegram",
    mic: "BlackHole 2ch",
    speaker: "Ваши наушники",
    steps:
      "Во время звонка Telegram нажмите иконку шестерёнки (или Настройки → «Динамики и камера»): «Микрофон» — «BlackHole 2ch», «Вывод звука» — ваши наушники.",
  },
  {
    id: "teams",
    title: "WhatsApp / Teams / FaceTime",
    mic: "BlackHole 2ch",
    speaker: "Ваши наушники",
    steps:
      "WhatsApp: меню устройств в окне звонка → Микрофон «BlackHole 2ch». Teams: Настройки → Устройства. FaceTime: верхнее меню «Видео» → Микрофон «BlackHole 2ch».",
  },
];

type CheckMark = "idle" | "busy" | "ok" | "warn" | "fail";

export function OnboardingWizard({
  isNativeMac,
  myLang,
  partnerLang,
  sourceBundleId,
  listenDevice,
  ttsProvider,
  onSelectMyLang,
  onSelectPartnerLang,
  onSelectSourceBundle,
  onSelectListenDevice,
  onHeaderMouseDown,
  postNativeWindow,
  onFinish,
}: OnboardingWizardProps) {
  const [step, setStep] = useState<0 | 1 | 2 | 3>(0);
  const [preflight, setPreflight] = useState<PreflightStatus | null>(null);
  const [nativeMicPerm, setNativeMicPerm] = useState<string>("unknown");
  const [nativeScreenPerm, setNativeScreenPerm] = useState<boolean>(false);
  const [selectedGuide, setSelectedGuide] = useState<string>("meet");
  const [copiedCmd, setCopiedCmd] = useState<boolean>(false);

  // Live Self-Test States
  const [captureCheck, setCaptureCheck] = useState<CheckMark>("idle");
  const [captureDetail, setCaptureDetail] = useState<string>(
    "Нажмите «Разрешить и проверить», чтобы macOS выдала доступ к звуку браузеров."
  );

  const [hpCheck, setHpCheck] = useState<CheckMark>("idle");
  const [hpDetail, setHpDetail] = useState<string>("");

  const [micTestCheck, setMicTestCheck] = useState<CheckMark>("idle");
  const [micRecording, setMicRecording] = useState<boolean>(false);
  const [micLevel, setMicLevel] = useState<number>(0);
  const [micHeardText, setMicHeardText] = useState<string>("");
  const [micTranslatedText, setMicTranslatedText] = useState<string>("");
  const [micError, setMicError] = useState<string>("");
  const micRecRef = useRef<MediaRecorder | null>(null);

  const [bhCheck, setBhCheck] = useState<CheckMark>("idle");
  const [bhDetail, setBhDetail] = useState<string>("");
  const [autoSuiteRunning, setAutoSuiteRunning] = useState<boolean>(false);

  const loadPreflight = useCallback(async () => {
    try {
      const qs = sourceBundleId ? `?bundle_id=${encodeURIComponent(sourceBundleId)}` : "";
      const res = await fetch(`/api/ponte/selftest/status${qs}`);
      if (res.ok) {
        const data: PreflightStatus = await res.json();
        setPreflight(data);
        if (data.mic_permission && data.mic_permission !== "unknown") {
          setNativeMicPerm(data.mic_permission);
        }
        if (!listenDevice && data.suggested_listen_device) {
          onSelectListenDevice(data.suggested_listen_device);
        }
      }
    } catch {
      // Ignore transient poll error
    }
    postNativeWindow({ action: "checkPermissions" });
  }, [sourceBundleId, listenDevice, onSelectListenDevice, postNativeWindow]);

  useEffect(() => {
    const onPerm = (e: Event) => {
      const detail = (e as CustomEvent<{ mic?: string; screen?: boolean }>).detail;
      if (detail?.mic) setNativeMicPerm(detail.mic);
      if (typeof detail?.screen === "boolean") setNativeScreenPerm(detail.screen);
    };
    window.addEventListener("ponte-native-permissions", onPerm);
    loadPreflight();
    const id = window.setInterval(loadPreflight, 2200);
    return () => {
      window.removeEventListener("ponte-native-permissions", onPerm);
      window.clearInterval(id);
    };
  }, [loadPreflight]);

  const requestMicrophoneAccess = async () => {
    postNativeWindow({ action: "requestMicPermission" });
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      stream.getTracks().forEach((t) => t.stop());
      setNativeMicPerm("granted");
    } catch {
      // User denied or needs System Settings
    }
    setTimeout(loadPreflight, 400);
  };

  const runCaptureTest = async (): Promise<boolean> => {
    setCaptureCheck("busy");
    setCaptureDetail("Звучит тестовый сигнал — проверяем захват системного звука и браузеров (1.6 сек)…");
    try {
      const res = await fetch("/api/ponte/selftest/capture", { method: "POST" });
      const data = await res.json();
      if (data.ok && data.permission_granted) {
        setCaptureCheck("ok");
        setCaptureDetail(data.detail || "Захват звука браузеров работает!");
        return true;
      } else {
        setCaptureCheck("warn");
        setCaptureDetail(
          data.detail ||
            "Разрешите Ponte запись системного звука в Системных настройках macOS и нажмите «Проверить снова»."
        );
        return false;
      }
    } catch (err) {
      setCaptureCheck("fail");
      setCaptureDetail(err instanceof Error ? err.message : "Ошибка проверки захвата звука");
      return false;
    }
  };

  const runHeadphonesTest = async (): Promise<boolean> => {
    setHpCheck("busy");
    setHpDetail("Озвучиваю тестовую фразу в выбранные наушники / динамики…");
    try {
      const res = await fetch("/api/ponte/selftest/headphones", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          my_lang: myLang,
          listen_device: listenDevice || undefined,
          provider: "kokoro",
        }),
      });
      const data = await res.json();
      if (res.ok && data.ok) {
        setHpCheck("ok");
        setHpDetail(`Звук отправлен в «${data.device_used}»: «${data.text}»`);
        return true;
      } else {
        setHpCheck("fail");
        setHpDetail(`Не удалось вывести звук на устройство «${data.device_used || listenDevice}».`);
        return false;
      }
    } catch {
      setHpCheck("fail");
      setHpDetail("Ошибка проверки канала наушников.");
      return false;
    }
  };

  const runBlackholeTest = async (): Promise<boolean> => {
    setBhCheck("busy");
    setBhDetail("Передаю тестовую реплику в виртуальный микрофон BlackHole 2ch…");
    try {
      const res = await fetch("/api/ponte/selftest/blackhole", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          partner_lang: partnerLang,
          provider: ttsProvider || "kokoro",
          source_bundle_id: sourceBundleId,
        }),
      });
      const data = await res.json();
      if (res.ok && data.ok) {
        const meetListening =
          data.listener_status === "OK" || data.listener_status === "BOTH" || data.blackhole_input_running;
        const callPinnedToRealMic = data.listener_status === "REAL MIC" && !data.blackhole_input_running;
        setBhCheck(callPinnedToRealMic ? "warn" : "ok");
        setBhDetail(
          meetListening
            ? `Звонок подключён и получил фразу через BlackHole 2ch (проверьте, что 🎙 в Meet не выключен): «${data.text}»`
            : callPinnedToRealMic
              ? `Звук отправлен в BlackHole 2ch, но в звонке вручную выбран обычный микрофон (${data.listener_detail || "MacBook"}). Выберите «BlackHole 2ch» или «По умолчанию» в настройках звонка.`
              : `Канал BlackHole 2ch исправен! Когда откроете звонок, Ponte подключит его автоматически (держите 🎙 в Meet включённым).`
        );
        await loadPreflight();
        return !callPinnedToRealMic;
      } else {
        setBhCheck("fail");
        setBhDetail("Не удалось передать звук в BlackHole 2ch. Проверьте установку драйвера BlackHole 2ch.");
        return false;
      }
    } catch {
      setBhCheck("fail");
      setBhDetail("Ошибка проверки канала BlackHole 2ch.");
      return false;
    }
  };

  const runAutoChannelSuite = async () => {
    if (autoSuiteRunning) return;
    setAutoSuiteRunning(true);
    try {
      await runCaptureTest();
      await runHeadphonesTest();
      await runBlackholeTest();
    } finally {
      setAutoSuiteRunning(false);
    }
  };

  const toggleMicSelftest = async () => {
    if (micRecording) {
      if (micRecRef.current && micRecRef.current.state === "recording") {
        micRecRef.current.stop();
      }
      return;
    }
    setMicError("");
    setMicHeardText("");
    setMicTranslatedText("");
    setMicTestCheck("busy");
    try {
      const stream = await openRealHardwareMicStream(preflight?.suggested_mic_device);
      setNativeMicPerm("granted");
      const chunks: BlobPart[] = [];
      const mr = new MediaRecorder(stream);
      micRecRef.current = mr;

      const audioCtx = new AudioContext();
      const src = audioCtx.createMediaStreamSource(stream);
      const analyser = audioCtx.createAnalyser();
      analyser.fftSize = 512;
      src.connect(analyser);
      const buf = new Float32Array(analyser.fftSize);
      let heardSpeech = false;
      let quietTicks = 0;
      let totalTicks = 0;

      const meterId = window.setInterval(() => {
        totalTicks += 1;
        analyser.getFloatTimeDomainData(buf);
        let sum = 0;
        for (let i = 0; i < buf.length; i++) sum += buf[i] * buf[i];
        const rms = Math.sqrt(sum / buf.length);
        setMicLevel(Math.min(100, Math.round(rms * 420)));
        if (rms >= 0.013) {
          heardSpeech = true;
          quietTicks = 0;
        } else if (heardSpeech) {
          quietTicks += 1;
        }
        if ((heardSpeech && quietTicks >= 10) || totalTicks >= 80) {
          if (mr.state === "recording") mr.stop();
        }
      }, 100);

      mr.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) chunks.push(ev.data);
      };
      mr.onstop = async () => {
        window.clearInterval(meterId);
        setMicRecording(false);
        setMicLevel(0);
        audioCtx.close().catch(() => {});
        stream.getTracks().forEach((t) => t.stop());

        if (chunks.length === 0) {
          setMicTestCheck("warn");
          setMicError("Запись пуста — попробуйте сказать фразу громче.");
          return;
        }
        try {
          const rawBlob = new Blob(chunks, { type: mr.mimeType || "audio/webm" });
          const converted = await convertBlobToWav(rawBlob);
          const fd = new FormData();
          fd.append("file", converted.blob, converted.filename || "selftest_mic.wav");
          const sttRes = await fetch(`/api/stt?language=${encodeURIComponent(myLang)}`, {
            method: "POST",
            body: fd,
          });
          if (!sttRes.ok) throw new Error("Ошибка распознавания речи (Whisper)");
          const sttData = await sttRes.json();
          const text = (sttData.text || "").trim();
          if (!text) {
            setMicTestCheck("warn");
            setMicError("Речь не распознана — скажите короткую фразу (например: «Привет, как меня слышно?»).");
            return;
          }
          setMicHeardText(text);

          const speakRes = await fetch("/api/ponte/speak", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              user_thought: text,
              my_lang: myLang,
              partner_lang: partnerLang,
              provider: "kokoro",
              send_to_blackhole: false,
            }),
          });
          const speakData = await speakRes.json();
          if (!speakRes.ok) {
            throw new Error(speakData?.detail || "Ошибка ИИ-перевода (проверьте запуск Ollama)");
          }
          setMicTranslatedText(speakData.spoken_text || "");
          setMicTestCheck("ok");
        } catch (err) {
          setMicTestCheck("fail");
          setMicError(err instanceof Error ? err.message : "Ошибка проверки микрофона и перевода");
        }
      };

      mr.start(150);
      setMicRecording(true);
    } catch {
      setMicTestCheck("fail");
      setMicError("Нет доступа к микрофону. Разрешите микрофон на Шаге 1.");
    }
  };

  const micGranted = nativeMicPerm === "granted";
  const bhReady = Boolean(preflight?.blackhole_available);
  const meetConnectedToBh =
    preflight?.listener_status === "OK" ||
    preflight?.listener_status === "BOTH" ||
    Boolean(preflight?.blackhole_input_running);
  const activeGuide = APP_GUIDES.find((g) => g.id === selectedGuide) || APP_GUIDES[0];

  const renderBadge = (state: CheckMark, okText = "Проверено") => {
    if (state === "busy") {
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-sky-500/20 px-2.5 py-0.5 text-[11px] font-medium text-sky-300">
          <Loader2 className="h-3 w-3 animate-spin" />
          Проверяю…
        </span>
      );
    }
    if (state === "ok") {
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/20 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-300">
          <CheckCircle2 className="h-3 w-3" />
          {okText}
        </span>
      );
    }
    if (state === "warn") {
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-amber-500/20 px-2.5 py-0.5 text-[11px] font-medium text-amber-300">
          <AlertTriangle className="h-3 w-3" />
          Нужна настройка
        </span>
      );
    }
    if (state === "fail") {
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-rose-500/20 px-2.5 py-0.5 text-[11px] font-medium text-rose-300">
          <AlertTriangle className="h-3 w-3" />
          Ошибка
        </span>
      );
    }
    return (
      <span className="rounded-full bg-white/5 px-2.5 py-0.5 text-[11px] lg-text-muted">Ожидает проверки</span>
    );
  };

  const STEPS_META = [
    {
      idx: 0 as const,
      title: "1. Разрешения macOS",
      sub: "Микрофон и звук браузеров",
      done: micGranted && captureCheck === "ok",
    },
    {
      idx: 1 as const,
      title: "2. Схема каналов звука",
      sub: "Где и что выбрать в Meet",
      done:
        bhReady &&
        (meetConnectedToBh || !(preflight?.call_apps || []).some((a) => a.is_call_app && a.is_playing)),
    },
    {
      idx: 2 as const,
      title: "3. Тест всех каналов",
      sub: "Наушники · Микрофон · Meet",
      done: hpCheck === "ok" && bhCheck === "ok",
    },
    {
      idx: 3 as const,
      title: "4. Готово к звонку",
      sub: "Памятка и запуск Ponte",
      done: false,
    },
  ];

  return (
    <div className={isNativeMac ? "h-screen w-screen overflow-hidden" : "w-full p-2.5"}>
      <div
        className={`lg-window-shell mx-auto flex flex-col ${
          isNativeMac ? "h-full w-full px-3.5 pb-3 pt-0" : "max-w-[1120px] rounded-[22px] p-3"
        }`}
      >
        {/* Top 30px Native Window Drag Bar (Traffic lights sit cleanly on left!) */}
        <div
          onMouseDown={onHeaderMouseDown}
          className={`lg-WindowDrag grid h-[30px] shrink-0 cursor-grab grid-cols-[1fr_auto_1fr] items-center border-b border-white/[0.08] text-[11px] active:cursor-grabbing ${
            isNativeMac ? "pl-[80px] pr-1" : "px-1"
          }`}
        >
          <div className="flex items-center gap-2">
            <span className="lg-btn-active flex h-4.5 w-4.5 items-center justify-center rounded font-mono text-[10px] font-bold">
              T
            </span>
            <span className="font-semibold lg-text-primary">Ponte · Мастер настройки и проверки звука</span>
          </div>
          <div className="flex items-center justify-center px-4">
            <div className="h-1 w-12 rounded-full bg-white/25" />
          </div>
          <div className="flex items-center justify-end text-[10.5px] lg-text-muted">
            <span>Шаг {step + 1} из 4</span>
          </div>
        </div>

        {/* Main Wizard Body */}
        <div className="mt-2.5 grid min-h-0 flex-1 grid-cols-1 gap-3 md:grid-cols-12">
          {/* Left Sidebar Steps */}
          <aside className="lg-panel flex flex-col justify-between p-3 md:col-span-3">
            <div className="space-y-1.5">
              <div className="px-2 pb-1 text-[11px] font-semibold uppercase tracking-wider text-sky-400">
                Настройка перед звонком
              </div>
              {STEPS_META.map((s) => {
                const active = step === s.idx;
                return (
                  <button
                    key={s.idx}
                    type="button"
                    onClick={() => setStep(s.idx)}
                    className={`flex w-full cursor-pointer items-start gap-2.5 rounded-xl px-2.5 py-2 text-left transition ${
                      active ? "lg-btn-active" : "hover:bg-white/[0.05]"
                    }`}
                  >
                    <span
                      className={`mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[11px] font-bold ${
                        s.done
                          ? "bg-emerald-500/25 text-emerald-300"
                          : active
                            ? "bg-sky-400/25 text-sky-200"
                            : "bg-white/10 lg-text-muted"
                      }`}
                    >
                      {s.done ? <Check className="h-3 w-3" /> : s.idx + 1}
                    </span>
                    <div className="min-w-0">
                      <div className="truncate text-xs font-semibold lg-text-primary">{s.title}</div>
                      <div className="truncate text-[10.5px] lg-text-muted">{s.sub}</div>
                    </div>
                  </button>
                );
              })}
            </div>

            <div className="lg-well space-y-1 p-2.5 text-[10.5px] lg-text-muted">
              <div className="flex items-center justify-between">
                <span>BlackHole 2ch:</span>
                <span className={bhReady ? "font-semibold text-emerald-400" : "text-amber-300"}>
                  {bhReady ? "Готов ✓" : "Не найден"}
                </span>
              </div>
              <div className="flex items-center justify-between">
                <span>Whisper STT:</span>
                <span className={preflight?.stt_ready ? "font-semibold text-emerald-400" : "text-amber-300"}>
                  {preflight?.stt_ready ? "Готов ✓" : "Загрузка…"}
                </span>
              </div>
              <div className="flex items-center justify-between">
                <span>ИИ-перевод:</span>
                <span className={preflight?.llm_ready ? "font-semibold text-emerald-400" : "text-amber-300"}>
                  {preflight?.llm_ready ? "Активен ✓" : "Проверьте LLM"}
                </span>
              </div>
            </div>
          </aside>

          {/* Right Active Step Panel */}
          <section className="lg-panel-focus flex min-h-0 flex-col justify-between p-4 md:col-span-9">
            <div className="lg-scroll min-h-0 flex-1 space-y-3 overflow-y-auto pr-1">
              {/* ==================== STEP 1: MACOS PERMISSIONS ==================== */}
              {step === 0 && (
                <>
                  <div>
                    <h2 className="flex items-center gap-2 text-base font-semibold lg-text-primary">
                      <ShieldCheck className="h-4.5 w-4.5 text-sky-400" />
                      <span>Шаг 1. Выдайте разрешения macOS и проверьте захват звука</span>
                    </h2>
                    <p className="mt-0.5 text-xs lg-text-secondary">
                      macOS запрашивает доступ один раз. Нажмите кнопки ниже по порядку, чтобы выдать разрешения и
                      убедиться, что Ponte слышит и вас, и собеседника из браузера.
                    </p>
                  </div>

                  {/* 1. Microphone Permission */}
                  <div className="lg-well space-y-2 p-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <Mic className="h-4 w-4 text-sky-400" />
                        <span className="text-xs font-semibold lg-text-primary">
                          1. Доступ к микрофону (ваша речь на родном языке)
                        </span>
                      </div>
                      {micGranted ? (
                        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/20 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-300">
                          <CheckCircle2 className="h-3 w-3" />
                          Разрешён
                        </span>
                      ) : nativeMicPerm === "denied" ? (
                        <span className="inline-flex items-center gap-1 rounded-full bg-rose-500/20 px-2.5 py-0.5 text-[11px] font-medium text-rose-300">
                          <AlertTriangle className="h-3 w-3" />
                          Отклонён в настройках
                        </span>
                      ) : (
                        <span className="rounded-full bg-amber-500/20 px-2.5 py-0.5 text-[11px] font-medium text-amber-300">
                          Требуется разрешение
                        </span>
                      )}
                    </div>
                    <p className="text-[11.5px] lg-text-secondary">
                      Нужен, чтобы Ponte слышал ваш голос (через встроенный микрофон MacBook) и переводил его
                      собеседнику в звонок.
                    </p>
                    <div className="flex flex-wrap gap-2">
                      {!micGranted && (
                        <button
                          type="button"
                          onClick={requestMicrophoneAccess}
                          className="lg-btn-primary inline-flex cursor-pointer items-center gap-1.5 px-3.5 py-1.5 text-xs font-semibold"
                        >
                          <Mic className="h-3.5 w-3.5" />
                          <span>Разрешить доступ к микрофону</span>
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => postNativeWindow({ action: "openPrivacy", anchor: "Privacy_Microphone" })}
                        className="lg-btn inline-flex cursor-pointer items-center gap-1 px-3 py-1 text-[11px] lg-text-secondary"
                      >
                        <ExternalLink className="h-3 w-3" />
                        <span>Открыть Настройки → Микрофон</span>
                      </button>
                    </div>
                  </div>

                  {/* 2. Browser / System Audio Recording Permission */}
                  <div className="lg-well space-y-2 p-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <Volume2 className="h-4 w-4 text-emerald-400" />
                        <span className="text-xs font-semibold lg-text-primary">
                          2. Захват звука из браузеров (Google Meet, Chrome, BrowserOS, Zoom)
                        </span>
                      </div>
                      {renderBadge(captureCheck, "Звук браузеров слышен")}
                    </div>
                    <p className="text-[11.5px] lg-text-secondary">{captureDetail}</p>
                    <div className="flex flex-wrap gap-2">
                      <button
                        type="button"
                        disabled={captureCheck === "busy"}
                        onClick={runCaptureTest}
                        className="lg-btn-primary inline-flex cursor-pointer items-center gap-1.5 px-3.5 py-1.5 text-xs font-semibold disabled:opacity-50"
                      >
                        {captureCheck === "busy" ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <Play className="h-3.5 w-3.5 fill-current" />
                        )}
                        <span>
                          {captureCheck === "ok"
                            ? "Проверить захват ещё раз"
                            : "Разрешить и проверить звук браузеров"}
                        </span>
                      </button>
                      <button
                        type="button"
                        onClick={() => postNativeWindow({ action: "openPrivacy", anchor: "Privacy_ScreenCapture" })}
                        className="lg-btn inline-flex cursor-pointer items-center gap-1 px-3 py-1 text-[11px] lg-text-secondary"
                      >
                        <ExternalLink className="h-3 w-3" />
                        <span>Настройки → Запись экрана и системного звука</span>
                      </button>
                    </div>
                  </div>

                  {/* 3. Screen Capture for Interview Co-Pilot */}
                  <div className="lg-well space-y-2 p-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <Monitor className="h-4 w-4 text-indigo-400" />
                        <span className="text-xs font-semibold lg-text-primary">
                          3. Захват экрана для Ко-Пилота задач и кода (опционально)
                        </span>
                      </div>
                      {nativeScreenPerm ? (
                        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/20 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-300">
                          <CheckCircle2 className="h-3 w-3" />
                          Разрешён
                        </span>
                      ) : (
                        <span className="rounded-full bg-white/5 px-2.5 py-0.5 text-[11px] lg-text-muted">
                          По желанию (для кнопки «С экрана»)
                        </span>
                      )}
                    </div>
                    <div className="flex flex-wrap gap-2">
                      {!nativeScreenPerm && (
                        <button
                          type="button"
                          onClick={() => postNativeWindow({ action: "requestScreenPermission" })}
                          className="lg-btn inline-flex cursor-pointer items-center gap-1.5 px-3 py-1 text-[11px] font-medium"
                        >
                          <span>Запросить доступ к экрану</span>
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => postNativeWindow({ action: "openPrivacy", anchor: "Privacy_ScreenCapture" })}
                        className="lg-btn inline-flex cursor-pointer items-center gap-1 px-3 py-1 text-[11px] lg-text-secondary"
                      >
                        <ExternalLink className="h-3 w-3" />
                        <span>Открыть настройки</span>
                      </button>
                    </div>
                  </div>
                </>
              )}

              {/* ==================== STEP 2: AUDIO ROUTING GUIDE ==================== */}
              {step === 1 && (
                <>
                  <div>
                    <h2 className="flex items-center gap-2 text-base font-semibold lg-text-primary">
                      <Radio className="h-4.5 w-4.5 text-sky-400" />
                      <span>Шаг 2. Где и что выбрать, чтобы звук шёл правильно</span>
                    </h2>
                    <p className="mt-0.5 text-xs lg-text-secondary">
                      Главное правило Ponte: <strong>наушники — только для ваших ушей</strong>, а{" "}
                      <strong>BlackHole 2ch — только в поле «Микрофон» внутри звонилки</strong>.
                    </p>
                  </div>

                  {/* Visual 2-Box Golden Rule */}
                  <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
                    <div className="lg-well space-y-1.5 border border-sky-400/25 p-3">
                      <div className="text-xs font-semibold text-sky-300">
                        1. В самой macOS (Системный звук Мака)
                      </div>
                      <div className="text-[11.5px] leading-relaxed lg-text-primary">
                        • <strong>Выход (Динамики):</strong> Ваши наушники (AirPods) или динамики MacBook.{" "}
                        <span className="text-rose-300">Никогда не ставьте BlackHole системным выходом Мака!</span>
                      </div>
                      <div className="text-[11.5px] leading-relaxed lg-text-primary">
                        • <strong>Вход (Микрофон):</strong> <code>MacBook Pro Microphone</code>.
                      </div>
                    </div>

                    <div className="lg-well space-y-1.5 border border-emerald-400/25 p-3">
                      <div className="text-xs font-semibold text-emerald-300">
                        2. Внутри Google Meet / Zoom / Telegram
                      </div>
                      <div className="text-[11.5px] leading-relaxed lg-text-primary">
                        • <strong>Микрофон в звонке:</strong> обязательно выберите{" "}
                        <code className="rounded bg-emerald-500/20 px-1.5 py-0.5 text-emerald-200">
                          BlackHole 2ch
                        </code>
                        .
                      </div>
                      <div className="text-[11.5px] leading-relaxed lg-text-primary">
                        • <strong>Динамики в звонке:</strong> оставьте{" "}
                        <strong>Ваши наушники / По умолчанию</strong> (НЕ BlackHole!).
                      </div>
                    </div>
                  </div>

                  {/* Per-App Tabs (Google Meet / Zoom / Telegram / WhatsApp) */}
                  <div className="lg-well space-y-2 p-3">
                    <div className="flex flex-wrap gap-1.5">
                      {APP_GUIDES.map((g) => (
                        <button
                          key={g.id}
                          type="button"
                          onClick={() => setSelectedGuide(g.id)}
                          className={`cursor-pointer rounded-full px-3 py-1 text-[11px] font-medium ${
                            selectedGuide === g.id ? "lg-btn-active" : "lg-btn lg-text-secondary"
                          }`}
                        >
                          {g.title}
                        </button>
                      ))}
                    </div>
                    <p className="text-xs leading-relaxed lg-text-primary">{activeGuide.steps}</p>
                  </div>

                  {/* Live Radar of Current Call App & BlackHole */}
                  <div className="lg-well space-y-2 p-3">
                    <div className="flex items-center justify-between text-xs font-semibold lg-text-primary">
                      <span>Живой статус каналов прямо сейчас:</span>
                      <button
                        type="button"
                        onClick={loadPreflight}
                        className="lg-btn inline-flex cursor-pointer items-center gap-1 px-2 py-0.5 text-[10.5px]"
                      >
                        <RefreshCw className="h-3 w-3" />
                        <span>Обновить</span>
                      </button>
                    </div>

                    {!bhReady ? (
                      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-amber-500/15 p-2.5 text-xs text-amber-200">
                        <span>
                          Драйвер <strong>BlackHole 2ch</strong> не найден. Установите командой:{" "}
                          <code>brew install --cask blackhole-2ch</code>
                        </span>
                        <button
                          type="button"
                          onClick={() => {
                            navigator.clipboard.writeText("brew install --cask blackhole-2ch");
                            setCopiedCmd(true);
                            setTimeout(() => setCopiedCmd(false), 1800);
                          }}
                          className="lg-btn inline-flex cursor-pointer items-center gap-1 px-2.5 py-1 text-[11px]"
                        >
                          {copiedCmd ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}
                          <span>{copiedCmd ? "Скопировано" : "Копировать"}</span>
                        </button>
                      </div>
                    ) : (
                      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                        <div className="rounded-xl bg-white/[0.04] px-3 py-2 text-xs">
                          <div className="text-[10.5px] lg-text-muted">Откуда Ponte слушает собеседника:</div>
                          <select
                            value={sourceBundleId}
                            onChange={(e) => onSelectSourceBundle(e.target.value)}
                            className="mt-1 w-full bg-transparent font-semibold text-sky-300 focus:outline-none"
                          >
                            <option value="system" className="bg-[#0d121d] text-white">
                              Весь звук Мака (Google Meet / Zoom)
                            </option>
                            {(preflight?.call_apps || []).map((a) => (
                              <option key={a.bundle_id} value={a.bundle_id} className="bg-[#0d121d] text-white">
                                {a.name} {a.is_playing ? "🔊 (активен)" : ""}
                              </option>
                            ))}
                          </select>
                        </div>

                        <div className="rounded-xl bg-white/[0.04] px-3 py-2 text-xs">
                          <div className="text-[10.5px] lg-text-muted">Подключён ли Meet к BlackHole 2ch:</div>
                          <div
                            className={`mt-1 font-semibold ${
                              meetConnectedToBh ? "text-emerald-400" : "text-amber-300"
                            }`}
                          >
                            {meetConnectedToBh
                              ? "● Да! Звонок уже слушает BlackHole 2ch (не выключайте 🎙 в Meet)"
                              : "○ Звонок пока на обычном микрофоне"}
                          </div>
                          {!meetConnectedToBh && (
                            <button
                              type="button"
                              onClick={async () => {
                                await fetch(
                                  `/api/ponte/route-call-mic?bundle_id=${encodeURIComponent(sourceBundleId)}`,
                                  { method: "POST" }
                                ).catch(() => {});
                                await loadPreflight();
                              }}
                              className="lg-btn-primary mt-1.5 inline-flex cursor-pointer items-center gap-1 px-2.5 py-1 text-[11px] font-semibold"
                            >
                              <span>⚡ Подключить BlackHole 2ch к звонку</span>
                            </button>
                          )}
                        </div>
                      </div>
                    )}
                  </div>
                </>
              )}

              {/* ==================== STEP 3: LIVE 3-CHANNEL INTERACTIVE TESTS ==================== */}
              {step === 2 && (
                <>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <h2 className="flex items-center gap-2 text-base font-semibold lg-text-primary">
                        <Sparkles className="h-4.5 w-4.5 text-sky-400" />
                        <span>Шаг 3. Протестируйте все каналы вживую</span>
                      </h2>
                      <p className="mt-0.5 text-xs lg-text-secondary">
                        Выберите языки и наушники, затем проверьте звук в ушах, свой микрофон и передачу в Meet.
                      </p>
                    </div>
                    <button
                      type="button"
                      disabled={autoSuiteRunning}
                      onClick={runAutoChannelSuite}
                      className="lg-btn-primary inline-flex cursor-pointer items-center gap-1.5 px-3.5 py-1.5 text-xs font-semibold disabled:opacity-50"
                    >
                      {autoSuiteRunning ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Play className="h-3.5 w-3.5 fill-current" />
                      )}
                      <span>Авто-тест каналов в 1 клик</span>
                    </button>
                  </div>

                  {/* Language & Headphones Row */}
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                    <div className="lg-well px-3 py-2 text-xs">
                      <div className="text-[10.5px] lg-text-muted">1. Ваш родной язык:</div>
                      <select
                        value={myLang}
                        onChange={(e) => onSelectMyLang(e.target.value as LangCode)}
                        className="mt-0.5 w-full bg-transparent font-semibold lg-text-primary focus:outline-none"
                      >
                        {LANG_OPTIONS.map((l) => (
                          <option key={l.code} value={l.code} className="bg-[#0d121d] text-white">
                            {l.label}
                          </option>
                        ))}
                      </select>
                    </div>

                    <div className="lg-well px-3 py-2 text-xs">
                      <div className="text-[10.5px] lg-text-muted">2. Язык ответа собеседнику:</div>
                      <select
                        value={partnerLang}
                        onChange={(e) => onSelectPartnerLang(e.target.value as LangCode)}
                        className="mt-0.5 w-full bg-transparent font-semibold text-sky-400 focus:outline-none"
                      >
                        {LANG_OPTIONS.map((l) => (
                          <option key={l.code} value={l.code} className="bg-[#0d121d] text-white">
                            {l.label}
                          </option>
                        ))}
                      </select>
                    </div>

                    <div className="lg-well px-3 py-2 text-xs">
                      <div className="text-[10.5px] lg-text-muted">3. Ваши наушники / динамики:</div>
                      <select
                        value={listenDevice}
                        onChange={(e) => onSelectListenDevice(e.target.value)}
                        className="mt-0.5 w-full bg-transparent font-semibold text-emerald-300 focus:outline-none"
                      >
                        {(preflight?.listen_devices || []).map((d) => (
                          <option key={d.uid || d.name} value={d.name} className="bg-[#0d121d] text-white">
                            {d.name}
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>

                  {/* Test A: Headphones */}
                  <div className="lg-well space-y-1.5 p-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2 text-xs font-semibold lg-text-primary">
                        <Headphones className="h-4 w-4 text-emerald-400" />
                        <span>Тест А. Канал в ваши наушники (перевод речи собеседника на {myLang})</span>
                      </div>
                      {renderBadge(hpCheck, "Слышно в наушниках")}
                    </div>
                    {hpDetail && <p className="text-[11.5px] lg-text-secondary">{hpDetail}</p>}
                    <button
                      type="button"
                      disabled={hpCheck === "busy"}
                      onClick={runHeadphonesTest}
                      className="lg-btn inline-flex cursor-pointer items-center gap-1.5 px-3 py-1 text-xs font-medium"
                    >
                      <Volume2 className="h-3.5 w-3.5 text-emerald-400" />
                      <span>Прослушать тестовую фразу в наушниках</span>
                    </button>
                  </div>

                  {/* Test B: User Mic + Whisper + LLM */}
                  <div className="lg-well space-y-2 p-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2 text-xs font-semibold lg-text-primary">
                        <Mic className="h-4 w-4 text-sky-400" />
                        <span>
                          Тест Б. Ваш микрофон + распознавание и перевод ({myLang} → {partnerLang})
                        </span>
                      </div>
                      {renderBadge(micTestCheck, "Распознано и переведено")}
                    </div>

                    <div className="flex flex-wrap items-center gap-2.5">
                      <button
                        type="button"
                        onClick={toggleMicSelftest}
                        className={`inline-flex cursor-pointer items-center gap-1.5 px-3.5 py-1.5 text-xs font-semibold ${
                          micRecording ? "lg-btn-live" : "lg-btn-primary"
                        }`}
                      >
                        <Mic className="h-3.5 w-3.5" />
                        <span>
                          {micRecording ? "Говорите… (нажмите или сделайте паузу)" : `Сказать фразу на ${myLang}`}
                        </span>
                      </button>

                      {micRecording && (
                        <div className="flex flex-1 items-center gap-2">
                          <div className="h-2 flex-1 overflow-hidden rounded-full bg-white/10">
                            <div
                              className="h-full rounded-full bg-emerald-400 transition-all duration-75"
                              style={{ width: `${Math.max(6, micLevel)}%` }}
                            />
                          </div>
                          <span className="font-mono text-[10.5px] text-emerald-300">{micLevel}%</span>
                        </div>
                      )}
                    </div>

                    {micError && <p className="text-[11.5px] text-amber-300">{micError}</p>}
                    {(micHeardText || micTranslatedText) && (
                      <div className="rounded-xl bg-white/[0.04] p-2.5 text-xs">
                        <div>
                          <span className="lg-text-muted">Распознано ({myLang}): </span>
                          <span className="font-medium lg-text-primary">«{micHeardText}»</span>
                        </div>
                        {micTranslatedText && (
                          <div className="mt-1">
                            <span className="lg-text-muted">Перевод ({partnerLang}): </span>
                            <span className="font-semibold text-sky-300">«{micTranslatedText}»</span>
                          </div>
                        )}
                      </div>
                    )}
                  </div>

                  {/* Test C: Outgoing BlackHole 2ch into Google Meet */}
                  <div className="lg-well space-y-1.5 p-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2 text-xs font-semibold lg-text-primary">
                        <Radio className="h-4 w-4 text-sky-400" />
                        <span>
                          Тест В. Отправка перевода в Google Meet через BlackHole 2ch ({partnerLang})
                        </span>
                      </div>
                      {renderBadge(bhCheck, "Ушло в BlackHole 2ch")}
                    </div>
                    {bhDetail ? (
                      <p className="text-[11.5px] lg-text-secondary">{bhDetail}</p>
                    ) : (
                      <p className="text-[11.5px] lg-text-muted">
                        Во время этого теста индикатор микрофона в открытом окне Google Meet / Zoom должен задвигаться.
                      </p>
                    )}
                    <button
                      type="button"
                      disabled={bhCheck === "busy" || !bhReady}
                      onClick={runBlackholeTest}
                      className="lg-btn inline-flex cursor-pointer items-center gap-1.5 px-3 py-1 text-xs font-medium disabled:opacity-45"
                    >
                      <Radio className="h-3.5 w-3.5 text-sky-400" />
                      <span>Отправить тестовую фразу в BlackHole 2ch (в звонок)</span>
                    </button>
                  </div>
                </>
              )}

              {/* ==================== STEP 4: SUMMARY & QUICK START ==================== */}
              {step === 3 && (
                <>
                  <div>
                    <h2 className="flex items-center gap-2 text-base font-semibold lg-text-primary">
                      <CheckCircle2 className="h-5 w-5 text-emerald-400" />
                      <span>Шаг 4. Ponte готов к работе на звонке!</span>
                    </h2>
                    <p className="mt-0.5 text-xs lg-text-secondary">
                      Все основные узлы настроены. Этот мастер всегда можно открыть повторно кнопкой{" "}
                      <strong>«Гид / Тест»</strong> в верхней панели (или <code>⌘0</code>).
                    </p>
                  </div>

                  <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                    <div className="lg-well p-2.5 text-xs">
                      <div className="text-[10.5px] lg-text-muted">Микрофон</div>
                      <div className={micGranted ? "mt-0.5 font-semibold text-emerald-400" : "mt-0.5 text-amber-300"}>
                        {micGranted ? "✓ Разрешён" : "Проверьте шаг 1"}
                      </div>
                    </div>
                    <div className="lg-well p-2.5 text-xs">
                      <div className="text-[10.5px] lg-text-muted">Звук браузеров</div>
                      <div
                        className={
                          captureCheck === "ok" ? "mt-0.5 font-semibold text-emerald-400" : "mt-0.5 text-amber-300"
                        }
                      >
                        {captureCheck === "ok" ? "✓ Проверен" : "Проверьте шаг 1"}
                      </div>
                    </div>
                    <div className="lg-well p-2.5 text-xs">
                      <div className="text-[10.5px] lg-text-muted">Канал в Meet</div>
                      <div className={bhReady ? "mt-0.5 font-semibold text-emerald-400" : "mt-0.5 text-amber-300"}>
                        {bhReady ? "✓ BlackHole 2ch" : "Не установлен"}
                      </div>
                    </div>
                    <div className="lg-well p-2.5 text-xs">
                      <div className="text-[10.5px] lg-text-muted">Языковая пара</div>
                      <div className="mt-0.5 font-semibold text-sky-300">
                        {myLang} ⇄ {partnerLang}
                      </div>
                    </div>
                  </div>

                  <div className="lg-well space-y-2 p-3.5 text-xs leading-relaxed lg-text-primary">
                    <div className="font-semibold text-sky-300">Памятка на 15 секунд:</div>
                    <div>
                      <strong>1. Начало звонка:</strong> в Google Meet стоит Микрофон <code>BlackHole 2ch</code> и
                      Динамики — ваши наушники. В Ponte нажмите синюю кнопку <strong>«▶ Старт звонка»</strong> прямо
                      под веб-камерой.
                    </div>
                    <div>
                      <strong>2. Живой диалог:</strong> собеседника вы слышите с переводом на <strong>{myLang}</strong>{" "}
                      в наушниках (и видите слева). Чтобы ответить — просто говорите на <strong>{myLang}</strong>:
                      авто-микрофон переведёт вашу фразу на <strong>{partnerLang}</strong> и отправит в Meet.
                    </div>
                    <div>
                      <strong>3. Суфлёр и Ко-Пилот кода:</strong> по центру прямо под камерой появляется готовая
                      реплика на <strong>{partnerLang}</strong> (ваш взгляд направлен точно в объектив камеры) и
                      кнопка <strong>«📷 С экрана»</strong> для мгновенного разбора задач / кода.
                    </div>
                  </div>
                </>
              )}
            </div>

            {/* Wizard Footer Navigation */}
            <div className="mt-3 flex shrink-0 items-center justify-between border-t border-white/[0.08] pt-3">
              <button
                type="button"
                onClick={() => onFinish(true)}
                className="lg-btn inline-flex cursor-pointer items-center gap-1 px-3 py-1.5 text-xs lg-text-muted hover:lg-text-primary"
              >
                <X className="h-3.5 w-3.5" />
                <span>Пропустить и закрыть</span>
              </button>

              <div className="flex items-center gap-2">
                {step > 0 && (
                  <button
                    type="button"
                    onClick={() => setStep((s) => (s - 1) as 0 | 1 | 2 | 3)}
                    className="lg-btn inline-flex cursor-pointer items-center gap-1 px-3.5 py-1.5 text-xs font-medium"
                  >
                    <ChevronLeft className="h-3.5 w-3.5" />
                    <span>Назад</span>
                  </button>
                )}

                {step < 3 ? (
                  <button
                    type="button"
                    onClick={() => setStep((s) => (s + 1) as 0 | 1 | 2 | 3)}
                    className="lg-btn-primary inline-flex cursor-pointer items-center gap-1.5 px-4 py-1.5 text-xs font-semibold"
                  >
                    <span>Далее</span>
                    <ChevronRight className="h-3.5 w-3.5" />
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={() => onFinish(true)}
                    className="lg-btn-primary inline-flex cursor-pointer items-center gap-1.5 px-4.5 py-1.5 text-xs font-semibold"
                  >
                    <span>Начать работу с Ponte</span>
                    <ArrowRight className="h-3.5 w-3.5" />
                  </button>
                )}
              </div>
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
