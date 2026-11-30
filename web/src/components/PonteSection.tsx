import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  Building2,
  CheckCircle2,
  Hand,
  Headphones,
  Lightbulb,
  MapPin,
  Mic,
  PhoneForwarded,
  Play,
  Radio,
  RefreshCw,
  RotateCcw,
  Search,
  Send,
  Square,
  Volume2,
  VolumeX,
} from "lucide-react";
import { convertBlobToWav } from "../audioRecorder";
import { LangCode } from "../i18n";
import { NeuAudioPlayer } from "./NeuAudioPlayer";
import { NeuHint } from "./NeuHint";
import { RiseHeading } from "./RiseHeading";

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
  last_rms: number;
  last_peak: number;
  last_error: string | null;
  silence_warning: boolean;
  chunks_captured: number;
  phrases_translated: number;
}

interface PonteStatus {
  ponte_installed: boolean;
  ponte_app_path: string | null;
  ponte_running: boolean;
  audio_probe_available?: boolean;
  blackhole_available: boolean;
  blackhole_device_name?: string;
  blackhole_output_index: number | null;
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
}

interface ReplySuggestion {
  label: string;
  my_text: string;
}

export interface PlaceItem {
  name: string;
  category: string;
  address: string;
  phone: string;
  hours: string;
}

interface PonteSectionProps {
  uiLang: LangCode;
  partnerLang: LangCode;
  onChangePartnerLang: (lang: LangCode) => void;
  ttsProvider: string;
  showPonte?: boolean;
  showPlaces?: boolean;
  onAssignPlaceToDialer: (place: PlaceItem) => void;
}

const SAMPLE_PARTNER_SPEECH: Record<LangCode, string> = {
  "PT-BR":
    "Olá! Tudo ótimo por aqui. Nós temos horário disponível hoje às 16h30, a consulta custa 380 reais e você pode pagar no Pix na recepção.",
  EN: "Hi! Good to meet you too. We have an opening today at 4:30 PM, the visit is $190 self-pay, and no referral is needed.",
  ES: "¡Hola! Qué gusto saludarte. Tenemos turno disponible hoy a las 16:30, la consulta cuesta 90 dólares y no necesitas orden médica.",
  RU: "Здравствуйте! У нас есть свободное окно сегодня в 16:30, приём стоит 4200 рублей, оплата на месте.",
};

export function PonteSection({
  uiLang,
  partnerLang,
  ttsProvider,
  showPonte = true,
  showPlaces = true,
  onAssignPlaceToDialer,
}: PonteSectionProps) {
  const [status, setStatus] = useState<PonteStatus | null>(null);
  const [sourceBundleId, setSourceBundleId] = useState<string>("system");
  const [listenDevice, setListenDevice] = useState<string>("");
  const [speakIncoming, setSpeakIncoming] = useState<boolean>(true);
  const [muteOriginal, setMuteOriginal] = useState<boolean>(false);
  const [sendToBlackhole, setSendToBlackhole] = useState<boolean>(true);
  const [liveRunning, setLiveRunning] = useState<boolean>(false);

  const [sessionId, setSessionId] = useState<string | null>(null);
  const [turns, setTurns] = useState<PonteTurn[]>([]);
  const [essence, setEssence] = useState<string[]>([]);
  const [suggestions, setSuggestions] = useState<ReplySuggestion[]>([]);
  const [myThought, setMyThought] = useState<string>("");
  const [partnerInput, setPartnerInput] = useState<string>("");
  const [showManualPartnerBox, setShowManualPartnerBox] = useState<boolean>(false);
  const [lastAudioUrl, setLastAudioUrl] = useState<string | null>(null);
  const [playSeq, setPlaySeq] = useState<number>(0);
  const [busy, setBusy] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  // Mic dictation state for "My Speech" & optional "Partner Speech"
  const [recMode, setRecMode] = useState<"me" | "partner" | null>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<BlobPart[]>([]);

  // Places Search state
  const [placeQuery, setPlaceQuery] = useState<string>("Hospital ultrassom Doppler");
  const [placeCity, setPlaceCity] = useState<string>("Florianópolis");
  const [places, setPlaces] = useState<PlaceItem[]>([]);
  const [placesBusy, setPlacesBusy] = useState<boolean>(false);

  const loadStatus = useCallback(
    async (bundleOverride?: string) => {
      try {
        const target = bundleOverride ?? sourceBundleId;
        const qs = target ? `?bundle_id=${encodeURIComponent(target)}` : "";
        const res = await fetch(`/api/ponte/status${qs}`);
        if (res.ok) {
          const data: PonteStatus = await res.json();
          setStatus(data);
          setSendToBlackhole(Boolean(data.blackhole_available));
          if (data.live) {
            setLiveRunning(Boolean(data.live.running));
            if (data.live.session_id && !sessionId) {
              setSessionId(data.live.session_id);
            }
          }
          setListenDevice((prev) => {
            if (prev) return prev;
            return data.suggested_listen_device || data.listen_devices?.[0]?.name || "";
          });
          // Auto-select BrowserOS (Meet) or Chrome if running and source hasn't been picked manually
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
        // Ignore offline error
      }
    },
    [sourceBundleId, sessionId]
  );

  const runInitialPlaces = useCallback(async () => {
    try {
      const res = await fetch(
        `/api/places/search?query=${encodeURIComponent("Hospital ultrassom Doppler")}&city=${encodeURIComponent("Florianópolis")}`
      );
      if (res.ok) {
        const data = await res.json();
        setPlaces(data.places || []);
      }
    } catch {
      // Ignore error
    }
  }, []);

  useEffect(() => {
    loadStatus();
    runInitialPlaces();
  }, [loadStatus, runInitialPlaces]);

  // Poll incoming Google Meet turns & channel status while Live Listen is active
  useEffect(() => {
    const intervalMs = liveRunning ? 1400 : 5000;
    const id = window.setInterval(async () => {
      try {
        const qs = sourceBundleId ? `?bundle_id=${encodeURIComponent(sourceBundleId)}` : "";
        const stRes = await fetch(`/api/ponte/status${qs}`);
        if (stRes.ok) {
          const stData: PonteStatus = await stRes.json();
          setStatus(stData);
          if (stData.live) {
            setLiveRunning(Boolean(stData.live.running));
          }
        }
        if (sessionId && liveRunning) {
          const sRes = await fetch(`/api/ponte/session/${encodeURIComponent(sessionId)}`);
          if (sRes.ok) {
            const sData = await sRes.json();
            setTurns(sData.turns || []);
            setEssence(sData.essence_bullets || []);
            setSuggestions(sData.suggestions || []);
          }
        }
      } catch {
        // Ignore transient poll error
      }
    }, intervalMs);
    return () => window.clearInterval(id);
  }, [liveRunning, sessionId, sourceBundleId]);

  const handleToggleLiveCallListen = async () => {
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
            session_id: sessionId,
            source_bundle_id: sourceBundleId,
            source_label: label,
            my_lang: uiLang,
            partner_lang: partnerLang,
            provider: ttsProvider,
            listen_device: listenDevice || undefined,
            speak_incoming: speakIncoming,
            mute_original: muteOriginal,
          }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "Не удалось запустить прослушивание звонка");
        setSessionId(data.session_id);
        setLiveRunning(true);
        setTurns(data.turns || []);
        setEssence(data.essence_bullets || []);
        setSuggestions(data.suggestions || []);
        await loadStatus();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleGreetPartner = async () => {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      const res = await fetch("/api/ponte/greet", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          session_id: sessionId,
          partner_lang: partnerLang,
          my_lang: uiLang,
          provider: ttsProvider,
          send_to_blackhole: sendToBlackhole,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Greet failed");
      setSessionId(data.session_id);
      setTurns(data.turns || []);
      if (data.audio_url) {
        setLastAudioUrl(data.audio_url);
        if (!data.sent_to_blackhole) {
          setPlaySeq((n) => n + 1);
        }
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleSpeakThought = async (thoughtOverride?: string) => {
    const text = (thoughtOverride ?? myThought).trim();
    if (!text || busy) return;
    setBusy(true);
    setError(null);
    if (!thoughtOverride) setMyThought("");
    try {
      const res = await fetch("/api/ponte/speak", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          session_id: sessionId,
          user_thought: text,
          partner_lang: partnerLang,
          my_lang: uiLang,
          provider: ttsProvider,
          send_to_blackhole: sendToBlackhole,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Speak failed");
      setSessionId(data.session_id);
      setTurns(data.turns || []);
      if (data.audio_url) {
        setLastAudioUrl(data.audio_url);
        if (!data.sent_to_blackhole) {
          setPlaySeq((n) => n + 1);
        }
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handlePartnerSpoke = async (textOverride?: string) => {
    const text = (textOverride ?? partnerInput).trim();
    if (!text || busy) return;
    setBusy(true);
    setError(null);
    if (!textOverride) setPartnerInput("");
    try {
      const res = await fetch("/api/ponte/listen", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          session_id: sessionId,
          partner_text: text,
          partner_lang: partnerLang,
          my_lang: uiLang,
          speak_incoming: speakIncoming,
          listen_device: listenDevice || undefined,
          provider: ttsProvider,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Translation failed");
      setSessionId(data.session_id);
      setTurns(data.turns || []);
      setEssence(data.essence_bullets || []);
      setSuggestions(data.suggestions || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const toggleMicCapture = async (mode: "me" | "partner") => {
    if (recMode === mode) {
      if (recorderRef.current && recorderRef.current.state !== "inactive") {
        recorderRef.current.stop();
      }
      setRecMode(null);
      return;
    }

    setError(null);
    try {
      // Pick a real physical microphone, NEVER BlackHole 2ch!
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
      chunksRef.current = [];
      const mr = new MediaRecorder(stream);
      recorderRef.current = mr;

      mr.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) chunksRef.current.push(ev.data);
      };

      mr.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        setRecMode(null);
        if (chunksRef.current.length === 0) return;
        setBusy(true);
        try {
          const rawBlob = new Blob(chunksRef.current, { type: mr.mimeType || "audio/webm" });
          const converted = await convertBlobToWav(rawBlob);
          const fd = new FormData();
          fd.append("file", converted.blob, converted.filename || "speech.wav");
          const sttLang = mode === "me" ? uiLang : partnerLang;
          const res = await fetch(`/api/stt?language=${encodeURIComponent(sttLang)}`, {
            method: "POST",
            body: fd,
          });
          const data = await res.json();
          if (!res.ok) throw new Error(data.detail || "STT failed");
          const recognized = (data.text || "").trim();
          if (recognized) {
            if (mode === "me") {
              await handleSpeakThought(recognized);
            } else {
              await handlePartnerSpoke(recognized);
            }
          }
        } catch (err) {
          setError(err instanceof Error ? err.message : String(err));
        } finally {
          setBusy(false);
        }
      };

      mr.start(200);
      setRecMode(mode);
    } catch {
      setError("Нет доступа к микрофону. Разрешите микрофон для Ponte.");
    }
  };

  const handleResetPonte = async () => {
    if (liveRunning) {
      await fetch("/api/ponte/live/stop", { method: "POST" }).catch(() => {});
      setLiveRunning(false);
    }
    setSessionId(null);
    setTurns([]);
    setEssence([]);
    setSuggestions([]);
    setLastAudioUrl(null);
    setError(null);
  };

  const handleSearchPlaces = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    if (!placeQuery.trim() || placesBusy) return;
    setPlacesBusy(true);
    try {
      const res = await fetch(
        `/api/places/search?query=${encodeURIComponent(placeQuery.trim())}&city=${encodeURIComponent(placeCity.trim())}`
      );
      if (res.ok) {
        const data = await res.json();
        setPlaces(data.places || []);
      }
    } finally {
      setPlacesBusy(false);
    }
  };

  const incomingTurns = turns.filter((t) => t.role === "partner");
  const outgoingTurns = turns.filter((t) => t.role === "me");
  const listenerCode = status?.listener_status || "NOBODY";

  return (
    <div className="space-y-8">
      {/* =====================================================================
          SECTION A: ORIGINAL PONTE GOOGLE MEET AUDIO CHANNELS & SPLIT CONSOLE
          ===================================================================== */}
      {showPonte && (
        <section className="neu-card p-6">
          {/* Header + Channel Start/Stop */}
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="max-w-3xl">
              <div className="flex flex-wrap items-center gap-2">
                <RiseHeading
                  tag="h2"
                  className="text-xl font-bold tracking-tight text-[#222731]"
                >
                  {uiLang === "RU"
                    ? "Каналы передачи звука для Google Meet / Zoom / Telegram"
                    : "Google Meet / Call Audio Channels"}
                </RiseHeading>
                <NeuHint
                  title="Как работают звуковые каналы в Google Meet (как в оригинальном Ponte)"
                  steps={[
                    "В Google Meet откройте Настройки → Аудио: в поле «Микрофон» выберите «BlackHole 2ch», а в поле «Динамики» оставьте ваши наушники.",
                    "Ниже выберите программу звонка (например, BrowserOS (Meet) или Google Chrome) и нажмите «▶ Старт перевода звонка».",
                    "КАНАЛ СОБЕСЕДНИКА: Ponte захватывает звук напрямую из браузера, переводит на ваш родной язык (" +
                      uiLang +
                      ") и озвучивает ТОЛЬКО в ваши наушники + даёт 3 готовых ответа.",
                    "ВАШ КАНАЛ: Говорите или пишите на родном языке (" +
                      uiLang +
                      ") — Ponte переводит на " +
                      partnerLang +
                      " и отправляет голос ТОЛЬКО в BlackHole 2ch (прямо в Google Meet, без эха в ваших ушах).",
                  ]}
                />
              </div>
              <p className="mt-1 text-xs leading-relaxed text-[#646E80]">
                {uiLang === "RU"
                  ? `Два изолированных звуковых канала: речь собеседника (${partnerLang}) из Google Meet переводится вам в наушники (${uiLang}), а ваши ответы (${uiLang} → ${partnerLang}) уходят строго в виртуальный микрофон BlackHole 2ch.`
                  : `Strict dual-channel routing: incoming Google Meet audio (${partnerLang}) goes to your headphones in ${uiLang}; your replies (${uiLang} → ${partnerLang}) go strictly into BlackHole 2ch.`}
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2.5">
              <button
                type="button"
                disabled={busy}
                onClick={handleToggleLiveCallListen}
                className={`inline-flex cursor-pointer items-center gap-2 rounded-full px-5 py-2.5 text-xs font-bold ${
                  liveRunning ? "neu-btn-danger" : "neu-btn-primary"
                }`}
              >
                {liveRunning ? (
                  <>
                    <Square className="h-3.5 w-3.5 fill-current" />
                    <span>{uiLang === "RU" ? "■ Стоп прослушивания" : "Stop Call Tap"}</span>
                  </>
                ) : (
                  <>
                    <Play className="h-3.5 w-3.5 fill-current" />
                    <span>
                      {uiLang === "RU"
                        ? "▶ Старт перевода звонка (Meet)"
                        : "Start Google Meet Translation"}
                    </span>
                  </>
                )}
              </button>

              <button
                type="button"
                onClick={() => loadStatus()}
                title="Обновить список программ и аудио-каналов"
                className="neu-btn flex h-9 w-9 cursor-pointer items-center justify-center rounded-full text-[#5B6576]"
              >
                <RefreshCw className="h-3.5 w-3.5" />
              </button>

              <button
                type="button"
                onClick={handleResetPonte}
                title="Очистить историю текущего звонка"
                className="neu-btn flex h-9 w-9 cursor-pointer items-center justify-center rounded-full text-[#5B6576]"
              >
                <RotateCcw className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>

          {/* 3-Channel Routing Deck (Incoming Tap Source / Personal Headphones / Outgoing BlackHole 2ch) */}
          <div className="mt-5 grid gap-4 md:grid-cols-3">
            {/* Channel 1: Call App Audio Source */}
            <div className="neu-row p-4">
              <div className="mb-1.5 flex items-center justify-between text-[11px] font-bold uppercase tracking-wider text-[#2546C8]">
                <span>1. Откуда слушать собеседника</span>
                {liveRunning && (
                  <span className="font-mono text-[10px] text-[#10B981]">● LIVE TAP</span>
                )}
              </div>
              <select
                value={sourceBundleId}
                disabled={liveRunning}
                onChange={(e) => {
                  setSourceBundleId(e.target.value);
                  loadStatus(e.target.value);
                }}
                className="neu-inset w-full cursor-pointer px-3 py-2 text-xs font-semibold text-[#222731] focus:outline-none disabled:opacity-60"
              >
                <option value="system">Весь звук Мака (Google Meet / Zoom / любая)</option>
                {(status?.call_apps || []).map((app) => (
                  <option key={app.bundle_id} value={app.bundle_id}>
                    {app.name} {app.is_playing ? "🔊 (звучит)" : app.is_call_app ? "· звонилка" : ""}
                  </option>
                ))}
              </select>
              <p className="mt-1.5 text-[11px] text-[#646E80]">
                Прямой захват звука процесса macOS (Core Audio Tap без лишних драйверов).
              </p>
            </div>

            {/* Channel 2: Personal Headphones / Speakers Output */}
            <div className="neu-row p-4">
              <div className="mb-1.5 flex items-center justify-between text-[11px] font-bold uppercase tracking-wider text-[#10B981]">
                <span>2. Куда озвучивать перевод вам</span>
                <Headphones className="h-3.5 w-3.5" />
              </div>
              <select
                value={listenDevice}
                onChange={(e) => setListenDevice(e.target.value)}
                className="neu-inset w-full cursor-pointer px-3 py-2 text-xs font-semibold text-[#222731] focus:outline-none"
              >
                {(status?.listen_devices || []).map((dev) => (
                  <option key={dev.uid || dev.name} value={dev.name}>
                    {dev.name} {dev.is_default ? "(по умолчанию)" : ""}
                  </option>
                ))}
              </select>
              <p className="mt-1.5 text-[11px] text-[#646E80]">
                Перевод на <strong>{uiLang}</strong> идёт только сюда и никогда не попадает в звонок.
              </p>
            </div>

            {/* Channel 3: Outgoing Virtual Mic into Google Meet */}
            <div className="neu-row p-4">
              <div className="mb-1.5 flex items-center justify-between text-[11px] font-bold uppercase tracking-wider text-[#2546C8]">
                <span>3. Микрофон в Google Meet</span>
                <Radio className="h-3.5 w-3.5" />
              </div>

              <div className="neu-inset flex items-center justify-between px-3 py-2 text-xs font-semibold">
                <span className="font-mono text-[#222731]">
                  {status?.blackhole_available ? "BlackHole 2ch (48 kHz)" : "BlackHole не найден"}
                </span>
                {listenerCode === "OK" ? (
                  <span className="inline-flex items-center gap-1 font-mono text-[11px] font-bold text-[#10B981]">
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    Meet подключён
                  </span>
                ) : listenerCode === "REAL MIC" ? (
                  <span className="inline-flex items-center gap-1 font-mono text-[11px] font-bold text-[#D97706]">
                    <AlertTriangle className="h-3.5 w-3.5" />
                    Обычный микр.
                  </span>
                ) : (
                  <span className="font-mono text-[11px] text-[#646E80]">Ожидание Meet</span>
                )}
              </div>

              <p className="mt-1.5 text-[11px] text-[#646E80]">
                {listenerCode === "OK"
                  ? `Активно: ${status?.listener_detail || "программа звонка читает BlackHole 2ch"}.`
                  : listenerCode === "REAL MIC"
                    ? "Внимание: в Google Meet сейчас выбран обычный микрофон! Переключите его на «BlackHole 2ch»."
                    : "В настройках микрофона Google Meet выберите «BlackHole 2ch»."}
              </p>
            </div>
          </div>

          {/* Original Ponte Channel Switches + Headphone Warning */}
          <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2.5">
              <button
                type="button"
                onClick={() => setSpeakIncoming((v) => !v)}
                className={`inline-flex cursor-pointer items-center gap-1.5 rounded-full px-3.5 py-1.5 text-xs font-semibold ${
                  speakIncoming ? "neu-btn-primary" : "neu-btn text-[#5B6576]"
                }`}
              >
                {speakIncoming ? <Volume2 className="h-3.5 w-3.5" /> : <VolumeX className="h-3.5 w-3.5" />}
                <span>Голос перевода в наушники ({uiLang}): {speakIncoming ? "ВКЛ" : "ВЫКЛ"}</span>
              </button>

              <button
                type="button"
                disabled={liveRunning}
                onClick={() => setMuteOriginal((v) => !v)}
                title="Приглушать оригинальную иностранную речь собеседника на Маке во время прослушивания"
                className={`inline-flex cursor-pointer items-center gap-1.5 rounded-full px-3.5 py-1.5 text-xs font-semibold disabled:opacity-60 ${
                  muteOriginal ? "neu-pressed text-[#2546C8]" : "neu-btn text-[#5B6576]"
                }`}
              >
                <span>Приглушать оригинал ({partnerLang}): {muteOriginal ? "ДА" : "НЕТ"}</span>
              </button>

              <button
                type="button"
                onClick={() => setSendToBlackhole((v) => !v)}
                disabled={!status?.blackhole_available}
                className={`inline-flex cursor-pointer items-center gap-1.5 rounded-full px-3.5 py-1.5 text-xs font-semibold ${
                  sendToBlackhole && status?.blackhole_available
                    ? "neu-pressed text-[#10B981]"
                    : "neu-btn text-[#5B6576]"
                }`}
              >
                <Radio className="h-3.5 w-3.5" />
                <span>
                  Отправка в BlackHole 2ch ({partnerLang}): {sendToBlackhole ? "ВКЛ" : "ТЕСТ В ПЛЕЕРЕ"}
                </span>
              </button>
            </div>

            {status?.speaker_warning && (
              <div className="neu-inset-pill inline-flex items-center gap-1.5 px-3.5 py-1 text-[11px] font-semibold text-[#D97706]">
                <Headphones className="h-3.5 w-3.5" />
                <span>Динамики Мака активны — рекомендуются наушники против эха</span>
              </div>
            )}
          </div>

          {status?.live?.silence_warning && (
            <div className="neu-inset mt-3 p-3 text-xs font-medium text-[#D97706]">
              Захват системного звука получает тишину. Откройте «Системные настройки → Конфиденциальность и безопасность → Запись экрана и системного звука» и включите доступ для <strong>Ponte</strong>.
            </div>
          )}

          {error && (
            <div className="neu-inset mt-3 p-3 text-xs font-medium text-red-600">{error}</div>
          )}

          {/* =================================================================
              TWO-COLUMN ORIGINAL PONTE CONVERSATION WORKSPACE
              Left:  Partner (Google Meet) -> Native Language (Headphones + Coach)
              Right: You (Native Language) -> Partner Language (BlackHole 2ch -> Meet)
              ================================================================= */}
          <div className="mt-6 grid gap-6 lg:grid-cols-12">
            {/* LEFT COLUMN: THEY -> YOU IN NATIVE LANGUAGE */}
            <div className="neu-row flex flex-col justify-between p-5 lg:col-span-6">
              <div>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Headphones className="h-4 w-4 text-[#10B981]" />
                    <RiseHeading
                      tag="h3"
                      className="text-base font-bold tracking-tight text-[#222731]"
                    >
                      {uiLang === "RU"
                        ? "Собеседник из звонка → Вам на родном языке"
                        : "Partner in Call → To You in Native Language"}
                    </RiseHeading>
                  </div>
                  <span className="neu-inset-pill px-3 py-0.5 font-mono text-[11px] font-bold text-[#10B981]">
                    {partnerLang} → {uiLang}
                  </span>
                </div>

                {/* Incoming Dialogue Stream */}
                <div className="neu-inset mt-3.5 max-h-64 space-y-2.5 overflow-y-auto p-3.5">
                  {incomingTurns.length === 0 ? (
                    <p className="py-6 text-center text-xs leading-relaxed text-[#7A8494]">
                      {liveRunning
                        ? `Ponte слушает звонок (${status?.live?.source_label || "Google Meet"})… Когда собеседник скажет фразу на ${partnerLang}, здесь сразу появится перевод на ${uiLang}.`
                        : `Нажмите «▶ Старт перевода звонка (Meet)» сверху, чтобы автоматически переводить речь собеседника из Google Meet на ${uiLang}.`}
                    </p>
                  ) : (
                    incomingTurns.map((turn, idx) => (
                      <div key={idx} className="neu-row p-3">
                        <div className="mb-1 flex items-center justify-between text-[10px] font-bold uppercase tracking-wider text-[#10B981]">
                          <span>Перевод для вас ({uiLang})</span>
                          <span className="font-mono text-[#737D8C]">{turn.channel || "Субтитры"}</span>
                        </div>
                        <div className="text-sm font-semibold leading-snug text-[#222731]">
                          {turn.text}
                        </div>
                        <div className="mt-1 text-[11px] text-[#737D8C]">
                          Оригинал ({turn.lang}): «{turn.original}»
                        </div>
                      </div>
                    ))
                  )}
                </div>

                {/* Live Essence + 3 One-Click Replies */}
                <div className="mt-4 space-y-3">
                  <div>
                    <div className="mb-1.5 flex items-center gap-1.5 text-xs font-bold text-[#222731]">
                      <Lightbulb className="h-3.5 w-3.5 text-[#F59E0B]" />
                      <span>Краткая суть разговора ({uiLang}):</span>
                    </div>
                    {essence.length === 0 ? (
                      <div className="neu-inset px-3.5 py-2.5 text-xs text-[#7A8494]">
                        Тезисы появятся автоматически после первой реплики собеседника.
                      </div>
                    ) : (
                      <ul className="neu-inset space-y-1.5 p-3 text-xs leading-relaxed text-[#2B313B]">
                        {essence.map((b, i) => (
                          <li key={i} className="flex items-start gap-2">
                            <span className="mt-1 h-1.5 w-1.5 shrink-0 rounded-full bg-[#2546C8]" />
                            <span>{b}</span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>

                  {suggestions.length > 0 && (
                    <div>
                      <div className="mb-1.5 text-xs font-bold text-[#222731]">
                        Быстрый ответ в звонок (1 клик → перевод на {partnerLang} в BlackHole 2ch):
                      </div>
                      <div className="grid gap-2">
                        {suggestions.map((s, i) => (
                          <button
                            key={i}
                            type="button"
                            disabled={busy}
                            onClick={() => handleSpeakThought(s.my_text)}
                            className="neu-btn cursor-pointer rounded-2xl px-3.5 py-2.5 text-left text-xs disabled:opacity-50"
                          >
                            <div className="font-bold text-[#2546C8]">→ {s.label}</div>
                            <div className="mt-0.5 text-[11px] text-[#5B6576]">«{s.my_text}»</div>
                          </button>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              </div>

              {/* Collapsible Manual Test Helper for Incoming Channel */}
              <div className="mt-4 border-t border-white/40 pt-3">
                <button
                  type="button"
                  onClick={() => setShowManualPartnerBox((v) => !v)}
                  className="cursor-pointer text-[11px] font-semibold text-[#646E80] hover:text-[#2546C8]"
                >
                  {showManualPartnerBox
                    ? "▲ Скрыть ручную проверку входящей фразы"
                    : "▼ Проверить перевод входящей фразы вручную (без активного звонка)"}
                </button>
                {showManualPartnerBox && (
                  <div className="mt-2.5 space-y-2">
                    <div className="flex gap-2">
                      <input
                        type="text"
                        value={partnerInput}
                        onChange={(e) => setPartnerInput(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") handlePartnerSpoke();
                        }}
                        placeholder={`Фраза собеседника на ${partnerLang}...`}
                        className="neu-inset flex-1 px-3 py-2 text-xs text-[#222731] focus:outline-none"
                      />
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => handlePartnerSpoke(SAMPLE_PARTNER_SPEECH[partnerLang])}
                        className="neu-btn cursor-pointer rounded-full px-3 py-1.5 text-[11px] font-semibold text-[#2546C8]"
                      >
                        Пример ({partnerLang})
                      </button>
                      <button
                        type="button"
                        disabled={busy || !partnerInput.trim()}
                        onClick={() => handlePartnerSpoke()}
                        className="neu-btn-primary cursor-pointer rounded-full px-3.5 py-1.5 text-[11px] font-semibold disabled:opacity-50"
                      >
                        Перевести
                      </button>
                    </div>
                  </div>
                )}
              </div>
            </div>

            {/* RIGHT COLUMN: YOU (NATIVE LANG) -> PARTNER IN GOOGLE MEET (BLACKHOLE 2CH) */}
            <div className="neu-row flex flex-col justify-between p-5 lg:col-span-6">
              <div>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Mic className="h-4 w-4 text-[#2546C8]" />
                    <RiseHeading
                      tag="h3"
                      className="text-base font-bold tracking-tight text-[#222731]"
                    >
                      {uiLang === "RU"
                        ? "Вы → Отвечаете собеседнику в Google Meet"
                        : "You → Speak to Partner in Google Meet"}
                    </RiseHeading>
                  </div>
                  <span className="neu-inset-pill px-3 py-0.5 font-mono text-[11px] font-bold text-[#2546C8]">
                    {uiLang} → {partnerLang} (BlackHole 2ch)
                  </span>
                </div>

                {/* Quick Greet + Big Mic Push-To-Speak */}
                <div className="mt-3.5 flex flex-wrap items-center gap-2.5">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={handleGreetPartner}
                    className="neu-btn inline-flex cursor-pointer items-center gap-2 rounded-full px-4 py-2 text-xs font-semibold text-[#2546C8] disabled:opacity-50"
                  >
                    <Hand className="h-3.5 w-3.5 text-[#F59E0B]" />
                    <span>Поприветствовать в звонок ({partnerLang})</span>
                  </button>

                  <button
                    type="button"
                    disabled={busy && recMode !== "me"}
                    onClick={() => toggleMicCapture("me")}
                    className={`inline-flex cursor-pointer items-center gap-2 rounded-full px-4 py-2 text-xs font-bold ${
                      recMode === "me" ? "neu-btn-danger" : "neu-btn-primary"
                    }`}
                  >
                    {recMode === "me" ? (
                      <>
                        <Square className="h-3.5 w-3.5 fill-current" />
                        <span>Остановить запись и отправить в Meet</span>
                      </>
                    ) : (
                      <>
                        <Mic className="h-3.5 w-3.5" />
                        <span>Сказать голосом ({uiLang} → {partnerLang})</span>
                      </>
                    )}
                  </button>
                </div>

                {/* Outgoing Transcript Stream */}
                <div className="neu-inset mt-3.5 max-h-64 space-y-2.5 overflow-y-auto p-3.5">
                  {outgoingTurns.length === 0 ? (
                    <p className="py-6 text-center text-xs leading-relaxed text-[#7A8494]">
                      Говорите в микрофон или напишите ниже мысль на <strong>{uiLang}</strong> — Ponte переведёт её в живую речь на <strong>{partnerLang}</strong> и озвучит прямо в микрофон Google Meet (<strong>BlackHole 2ch</strong>).
                    </p>
                  ) : (
                    outgoingTurns.map((turn, idx) => (
                      <div key={idx} className="neu-row p-3">
                        <div className="mb-1 flex items-center justify-between text-[10px] font-bold uppercase tracking-wider text-[#2546C8]">
                          <span>Озвучено собеседнику ({turn.lang})</span>
                          <span className="font-mono text-[#10B981]">
                            {turn.channel || "BlackHole 2ch"}
                          </span>
                        </div>
                        <div className="text-sm font-semibold leading-snug text-[#222731]">
                          {turn.text}
                        </div>
                        <div className="mt-1 text-[11px] text-[#737D8C]">
                          Ваша мысль ({uiLang}): «{turn.original}»
                        </div>
                      </div>
                    ))
                  )}
                </div>
              </div>

              {/* Text Composer (like Original Ponte's «Сказать» ⌘↩) */}
              <div className="mt-4 space-y-3">
                <div className="flex gap-2.5">
                  <textarea
                    rows={2}
                    value={myThought}
                    onChange={(e) => setMyThought(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" && (e.metaKey || e.ctrlKey || !e.shiftKey)) {
                        e.preventDefault();
                        handleSpeakThought();
                      }
                    }}
                    placeholder={`Напишите на ${uiLang}, что ответить собеседнику — Ponte переведёт на ${partnerLang} и скажет в звонок (Enter)...`}
                    className="neu-inset flex-1 p-3 text-xs leading-relaxed text-[#222731] focus:outline-none"
                  />
                  <button
                    type="button"
                    disabled={busy || !myThought.trim()}
                    onClick={() => handleSpeakThought()}
                    className="neu-btn-primary inline-flex shrink-0 cursor-pointer items-center gap-1.5 self-end rounded-full px-5 py-3 text-xs font-bold disabled:opacity-50"
                  >
                    <Send className="h-3.5 w-3.5" />
                    <span>Сказать в Meet</span>
                  </button>
                </div>

                {lastAudioUrl && !sendToBlackhole && (
                  <div className="pt-1">
                    <NeuAudioPlayer src={lastAudioUrl} autoPlayTrigger={playSeq} compact />
                  </div>
                )}
              </div>
            </div>
          </div>
        </section>
      )}

      {/* =====================================================================
          SECTION B: FIND CLINICS / SHOPS & ASSIGN AUTONOMOUS CALL
          ===================================================================== */}
      {showPlaces && (
        <section className="neu-card p-6">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="max-w-3xl">
              <div className="flex items-center">
                <RiseHeading
                  tag="h2"
                  className="text-xl font-bold tracking-tight text-[#222731]"
                >
                  Поиск клиник, магазинов и организаций + авто-звонок агента
                </RiseHeading>
                <NeuHint
                  title="Как найти организацию и поручить звонок боту"
                  steps={[
                    "Введите, что нужно найти (например, «Hospital ultrassom Doppler», «Odontologia», «Farmácia») и укажите город.",
                    "Нажмите «Найти телефоны» — приложение покажет найденные места, адреса и номера телефонов.",
                    "Нажмите «Поручить звонок сюда» на нужной карточке — номер и название автоматически подставятся в блок задания агенту ниже.",
                  ]}
                />
              </div>
              <p className="mt-1.5 text-xs leading-relaxed text-[#646E80]">
                Скажите или напишите, какую клинику, аптеку или магазин нужно найти — приложение покажет адреса и телефоны, а по одной кнопке передаст контакт голосовому агенту для выполнения вашего поручения по телефону.
              </p>
            </div>
          </div>

          <form onSubmit={handleSearchPlaces} className="mt-5 grid gap-3 sm:grid-cols-12">
            <div className="sm:col-span-6">
              <div className="neu-inset flex items-center gap-2 px-3.5 py-2.5">
                <Search className="h-4 w-4 text-[#2546C8]" />
                <input
                  type="text"
                  value={placeQuery}
                  onChange={(e) => setPlaceQuery(e.target.value)}
                  placeholder="Что ищем? (Hospital Doppler, Clínica, Loja...)"
                  className="w-full bg-transparent text-sm text-[#222731] focus:outline-none"
                />
              </div>
            </div>
            <div className="sm:col-span-4">
              <div className="neu-inset flex items-center gap-2 px-3.5 py-2.5">
                <MapPin className="h-4 w-4 text-[#2546C8]" />
                <input
                  type="text"
                  value={placeCity}
                  onChange={(e) => setPlaceCity(e.target.value)}
                  placeholder="Город (Florianópolis, São Paulo, Miami...)"
                  className="w-full bg-transparent text-sm text-[#222731] focus:outline-none"
                />
              </div>
            </div>
            <div className="sm:col-span-2">
              <button
                type="submit"
                disabled={placesBusy}
                className="neu-btn-primary flex h-full w-full cursor-pointer items-center justify-center gap-2 rounded-2xl px-4 py-2.5 text-xs font-semibold disabled:opacity-50"
              >
                <Search className="h-3.5 w-3.5" />
                {placesBusy ? "Поиск..." : "Найти телефоны"}
              </button>
            </div>
          </form>

          <div className="mt-5 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {places.map((p, idx) => (
              <div key={idx} className="neu-row flex flex-col justify-between p-4">
                <div>
                  <div className="flex items-start justify-between gap-2">
                    <div className="neu-inset flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-[#2546C8]">
                      <Building2 className="h-4 w-4" />
                    </div>
                    <span className="neu-inset-pill px-2.5 py-0.5 font-mono text-[10px] font-semibold text-[#646E80]">
                      {p.hours}
                    </span>
                  </div>
                  <div className="mt-2.5 text-sm font-bold leading-snug text-[#222731]">
                    {p.name}
                  </div>
                  <div className="mt-1 text-[11px] font-medium text-[#2546C8]">
                    {p.category}
                  </div>
                  <p className="mt-1.5 text-xs leading-relaxed text-[#646E80]">{p.address}</p>
                </div>

                <div className="mt-4 space-y-2.5 pt-2">
                  <div className="neu-inset px-3 py-1.5 text-center font-mono text-xs font-bold text-[#222731]">
                    {p.phone || "Телефон не указан"}
                  </div>
                  <button
                    type="button"
                    disabled={!p.phone}
                    onClick={() => onAssignPlaceToDialer(p)}
                    className="neu-btn-primary flex w-full cursor-pointer items-center justify-center gap-1.5 rounded-full px-3 py-2 text-xs font-semibold disabled:opacity-40"
                  >
                    <PhoneForwarded className="h-3.5 w-3.5" />
                    Поручить звонок сюда
                  </button>
                </div>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
