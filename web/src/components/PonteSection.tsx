import { useCallback, useEffect, useRef, useState } from "react";
import {
  Building2,
  Hand,
  Headphones,
  Lightbulb,
  MapPin,
  Mic,
  PhoneForwarded,
  Radio,
  RotateCcw,
  Search,
  Send,
  Square,
} from "lucide-react";
import { convertBlobToWav } from "../audioRecorder";
import { LangCode } from "../i18n";
import { NeuAudioPlayer } from "./NeuAudioPlayer";
import { NeuHint } from "./NeuHint";
import { RiseHeading } from "./RiseHeading";

interface PonteStatus {
  ponte_installed: boolean;
  ponte_app_path: string | null;
  ponte_running: boolean;
  blackhole_available: boolean;
  blackhole_output_index: number | null;
}

interface PonteTurn {
  role: "me" | "partner";
  original: string;
  text: string;
  lang: string;
}

interface ReplySuggestion {
  label: string;
  my_text: string;
}

interface PlaceItem {
  name: string;
  category: string;
  address: string;
  phone: string;
  hours: string;
}

interface PonteSectionProps {
  uiLang: LangCode;
  partnerLang: LangCode;
  onChangePartnerLang: (code: LangCode) => void;
  ttsProvider: string;
  onAssignPlaceToDialer: (place: PlaceItem) => void;
  showPonte: boolean;
  showPlaces: boolean;
}

const LANG_PILLS: { code: LangCode; label: string }[] = [
  { code: "PT-BR", label: "PT-BR · Português" },
  { code: "EN", label: "EN · English" },
  { code: "ES", label: "ES · Español" },
  { code: "RU", label: "RU · Русский" },
];

const DEMO_PARTNER_PHRASES: Record<LangCode, string[]> = {
  "PT-BR": [
    "Olá! Tudo ótimo por aqui. Podemos agendar a visita técnica para amanhã às 15 horas? O valor da consulta fica 350 reais.",
    "Perfeito! Você prefere pagar por PIX na hora ou precisa que eu envie os dados bancários antes pelo WhatsApp?",
  ],
  EN: [
    "Hi! Good to meet you. We have an opening tomorrow at 3 PM, and the consultation fee is $180. Does that time work for you?",
    "Sounds great! Would you like me to send the confirmation and address to your WhatsApp right now?",
  ],
  ES: [
    "¡Hola! Mucho gusto. Tenemos disponibilidad mañana a las 15 horas y la consulta cuesta 90 dólares. ¿Le queda bien ese horario?",
    "¡Perfecto! ¿Prefiere que le envíe la ubicación exacta y los detalles por WhatsApp?",
  ],
  RU: [
    "Здравствуйте! Мы можем встретиться завтра в 15:00, стоимость консультации составит 4500 рублей. Вам удобно это время?",
    "Отлично! Прислать вам точный адрес и пропуск в Telegram или WhatsApp?",
  ],
};

export function PonteSection({
  uiLang,
  partnerLang,
  onChangePartnerLang,
  ttsProvider,
  onAssignPlaceToDialer,
  showPonte,
  showPlaces,
}: PonteSectionProps) {
  const [status, setStatus] = useState<PonteStatus | null>(null);
  const [sendToBlackhole, setSendToBlackhole] = useState<boolean>(true);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [turns, setTurns] = useState<PonteTurn[]>([]);
  const [essence, setEssence] = useState<string[]>([]);
  const [suggestions, setSuggestions] = useState<ReplySuggestion[]>([]);
  const [myThought, setMyThought] = useState<string>("");
  const [partnerInput, setPartnerInput] = useState<string>("");
  const [lastAudioUrl, setLastAudioUrl] = useState<string | null>(null);
  const [playSeq, setPlaySeq] = useState<number>(0);
  const [busy, setBusy] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  // Mic dictation state for "My Thought" & "Partner Speech"
  const [recMode, setRecMode] = useState<"me" | "partner" | null>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<BlobPart[]>([]);

  // Places Search state
  const [placeQuery, setPlaceQuery] = useState<string>("Hospital ultrassom Doppler");
  const [placeCity, setPlaceCity] = useState<string>("Florianópolis");
  const [places, setPlaces] = useState<PlaceItem[]>([]);
  const [placesBusy, setPlacesBusy] = useState<boolean>(false);

  const loadStatus = useCallback(async () => {
    try {
      const res = await fetch("/api/ponte/status");
      if (res.ok) {
        const data: PonteStatus = await res.json();
        setStatus(data);
        setSendToBlackhole(Boolean(data.blackhole_available));
      }
    } catch {
      // Ignore offline error
    }
  }, []);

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

  const handleListenPartner = async (partnerOverride?: string) => {
    const text = (partnerOverride ?? partnerInput).trim();
    if (!text || busy) return;
    setBusy(true);
    setError(null);
    if (!partnerOverride) setPartnerInput("");
    try {
      const res = await fetch("/api/ponte/listen", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          session_id: sessionId,
          partner_text: text,
          partner_lang: partnerLang,
          my_lang: uiLang,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Listen failed");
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

  const startMicCapture = async (mode: "me" | "partner") => {
    if (recMode || busy) return;
    setError(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
      chunksRef.current = [];
      const recorder = new MediaRecorder(stream);
      recorderRef.current = recorder;
      recorder.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) chunksRef.current.push(ev.data);
      };
      recorder.onstop = async () => {
        stream.getTracks().forEach((tr) => tr.stop());
        setRecMode(null);
        setBusy(true);
        try {
          const rawBlob = new Blob(chunksRef.current, { type: recorder.mimeType || "audio/webm" });
          const wav = await convertBlobToWav(rawBlob);
          const fd = new FormData();
          fd.append("file", wav.blob, wav.filename);
          const sttLang = mode === "me" ? uiLang : partnerLang;
          const res = await fetch(`/api/stt?language=${encodeURIComponent(sttLang)}`, {
            method: "POST",
            body: fd,
          });
          const data = await res.json();
          if (res.ok && data.text) {
            setBusy(false);
            if (mode === "me") {
              await handleSpeakThought(data.text);
            } else {
              await handleListenPartner(data.text);
            }
            return;
          }
        } catch (err) {
          setError(err instanceof Error ? err.message : String(err));
        }
        setBusy(false);
      };
      recorder.start(200);
      setRecMode(mode);
    } catch (err) {
      setError(`Mic error: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const stopMicCapture = () => {
    if (recorderRef.current && recorderRef.current.state !== "inactive") {
      recorderRef.current.stop();
    }
  };

  const handleResetPonte = () => {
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

  return (
    <div className="space-y-8">
      {/* =====================================================================
          SECTION A: PONTE LIVE VIDEO CALL CO-PILOT
          ===================================================================== */}
      {showPonte && (
        <section className="neu-card p-6">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="max-w-3xl">
              <div className="flex flex-wrap items-center gap-2">
                <RiseHeading
                  tag="h2"
                  className="text-xl font-bold tracking-tight text-[#222731]"
                >
                  Ponte · Живой ассистент и переводчик для видеозвонков
                </RiseHeading>
                <NeuHint
                  title="Как пользоваться Ponte во время видеозвонка (Meet, Zoom, WhatsApp, Telegram)"
                  steps={[
                    "В настройках микрофона Google Meet / Zoom / Telegram выберите «BlackHole 2ch», а наушники оставьте вашим обычным выходом.",
                    "Выберите ниже язык вашего собеседника (например, PT-BR) и нажмите «Поприветствовать собеседника» — агент поздоровается вашим голосом прямо в звонок.",
                    "Говорите вашу мысль по-русски (или пишите в поле «Вы → Собеседнику») — ИИ превратит её в живую естественную речь носителя и озвучит в линию.",
                    "Когда отвечает собеседник — вы видите перевод на русский, краткую суть разговора справа и 3 готовые кнопки следующего ответа (клик по кнопке сразу озвучивает ответ собеседнику!).",
                  ]}
                />
              </div>
              <p className="mt-1.5 text-xs leading-relaxed text-[#646E80]">
                Подключайтесь к видеозвонку: агент приветствует собеседника на его языке, на лету переводит ваши мысли живым человеческим голосом в звонок (через BlackHole 2ch), ведёт конспект сути беседы и подсказывает 3 готовых ответа.
              </p>
            </div>

            {/* Hardware & BlackHole Controls */}
            <div className="flex flex-wrap items-center gap-2.5">
              <button
                type="button"
                onClick={() => setSendToBlackhole((v) => !v)}
                disabled={!status?.blackhole_available}
                className={`inline-flex cursor-pointer items-center gap-2 rounded-full px-4 py-2 text-xs font-semibold ${
                  sendToBlackhole && status?.blackhole_available
                    ? "neu-btn-primary"
                    : "neu-btn text-[#5B6576]"
                }`}
                title="Направлять синтезированный голос напрямую в виртуальный микрофон BlackHole 2ch для Meet/Zoom"
              >
                <Radio className="h-3.5 w-3.5" />
                {status?.blackhole_available
                  ? sendToBlackhole
                    ? "В звонок: BlackHole 2ch (ВКЛ)"
                    : "BlackHole 2ch (ВЫКЛ · только плеер)"
                  : "BlackHole 2ch не найден"}
              </button>

              <button
                type="button"
                onClick={handleResetPonte}
                className="neu-btn flex h-9 w-9 cursor-pointer items-center justify-center rounded-full text-[#646E80]"
                title="Очистить сессию Ponte"
              >
                <RotateCcw className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>

          {/* Language of Interlocutor + 1-Click Auto-Greeting */}
          <div className="neu-row mt-5 flex flex-wrap items-center justify-between gap-3 p-4">
            <div className="flex flex-wrap items-center gap-2.5">
              <span className="text-xs font-bold text-[#4E5869]">
                Язык собеседника на той стороне:
              </span>
              <div className="neu-inset-pill inline-flex flex-wrap p-1">
                {LANG_PILLS.map((lp) => {
                  const active = partnerLang === lp.code;
                  return (
                    <button
                      key={lp.code}
                      type="button"
                      onClick={() => onChangePartnerLang(lp.code)}
                      className={`cursor-pointer rounded-full px-3 py-1 text-xs font-semibold ${
                        active ? "neu-btn-primary" : "text-[#5B6576]"
                      }`}
                    >
                      {lp.label}
                    </button>
                  );
                })}
              </div>
            </div>

            <button
              type="button"
              disabled={busy}
              onClick={handleGreetPartner}
              className="neu-btn-primary inline-flex cursor-pointer items-center gap-2 rounded-full px-5 py-2.5 text-xs font-semibold disabled:opacity-50"
            >
              <Hand className="h-4 w-4" />
              Поприветствовать собеседника ({partnerLang})
            </button>
          </div>

          {/* Two-Column Ponte Live Workspace */}
          <div className="mt-6 grid gap-6 lg:grid-cols-12">
            {/* Left (7 cols): Bidirectional Speech Stream + Inputs */}
            <div className="space-y-4 lg:col-span-7">
              {/* Live Dialogue Stream */}
              <div className="neu-inset min-h-[210px] max-h-[320px] space-y-3 overflow-y-auto p-4">
                {turns.length === 0 ? (
                  <div className="py-10 text-center text-xs leading-relaxed text-[#7A8494]">
                    Нажмите <strong>«Поприветствовать собеседника»</strong> выше или скажите/напишите вашу мысль ниже — агент переведёт её живым языком ({partnerLang}) и озвучит вашим голосом.
                  </div>
                ) : (
                  turns.map((tr, i) => (
                    <div
                      key={i}
                      className={`neu-row px-4 py-3 text-xs leading-relaxed ${
                        tr.role === "me"
                          ? "border-l-4 border-l-[#2546C8]"
                          : "border-l-4 border-l-[#10B981]"
                      }`}
                    >
                      <div className="mb-1 flex items-center justify-between text-[10px] font-bold uppercase tracking-wider text-[#64748B]">
                        <span>
                          {tr.role === "me"
                            ? `Вы → Озвучено в звонок (${tr.lang})`
                            : `Собеседник (${tr.lang}) → Перевод для вас`}
                        </span>
                      </div>
                      <div className="font-semibold text-[#222731]">{tr.text}</div>
                      <div className="mt-1 text-[11px] text-[#737D8C]">
                        Исходно: {tr.original}
                      </div>
                    </div>
                  ))
                )}
              </div>

              {/* Input 1: YOU speak / type thought -> Agent voices in Partner's Language */}
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  handleSpeakThought();
                }}
                className="neu-row space-y-2.5 p-4"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-bold text-[#2546C8]">
                    1. Вы говорите мысль (RU) → Агент живым языком говорит собеседнику ({partnerLang})
                  </span>
                  {recMode !== "me" ? (
                    <button
                      type="button"
                      disabled={busy || recMode !== null}
                      onClick={() => startMicCapture("me")}
                      className="neu-btn inline-flex cursor-pointer items-center gap-1.5 rounded-full px-3 py-1 text-[11px] font-semibold text-[#2546C8] disabled:opacity-50"
                    >
                      <Mic className="h-3 w-3" />
                      Сказать голосом
                    </button>
                  ) : (
                    <button
                      type="button"
                      onClick={stopMicCapture}
                      className="neu-btn-danger inline-flex cursor-pointer items-center gap-1.5 rounded-full px-3 py-1 text-[11px] font-semibold"
                    >
                      <Square className="h-3 w-3 fill-current" />
                      Стоп и перевести
                    </button>
                  )}
                </div>
                <div className="flex gap-2.5">
                  <input
                    type="text"
                    disabled={busy}
                    value={myThought}
                    onChange={(e) => setMyThought(e.target.value)}
                    placeholder="Напр.: Скажи ему, что завтра в 15:00 отлично подходит, и спроси можно ли оплатить на месте..."
                    className="neu-inset flex-1 px-3.5 py-2.5 text-xs text-[#222731] focus:outline-none"
                  />
                  <button
                    type="submit"
                    disabled={busy || !myThought.trim()}
                    className="neu-btn-primary inline-flex cursor-pointer items-center gap-1.5 rounded-full px-4 py-2.5 text-xs font-semibold disabled:opacity-50"
                  >
                    <Send className="h-3.5 w-3.5" />
                    Сказать ({partnerLang})
                  </button>
                </div>
              </form>

              {/* Input 2: PARTNER speaks -> Translate to RU + Essence + 3 Reply Suggestions */}
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  handleListenPartner();
                }}
                className="neu-row space-y-2.5 p-4"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-xs font-bold text-[#059669]">
                    2. Собеседник отвечает ({partnerLang}) → Перевод на русский + подсказки ответа
                  </span>
                  <div className="flex items-center gap-1.5">
                    {DEMO_PARTNER_PHRASES[partnerLang].map((sample, idx) => (
                      <button
                        key={idx}
                        type="button"
                        disabled={busy}
                        onClick={() => handleListenPartner(sample)}
                        className="neu-btn cursor-pointer rounded-full px-2.5 py-1 text-[10px] font-semibold text-[#5B6576]"
                      >
                        Пример #{idx + 1}
                      </button>
                    ))}
                    {recMode !== "partner" ? (
                      <button
                        type="button"
                        disabled={busy || recMode !== null}
                        onClick={() => startMicCapture("partner")}
                        className="neu-btn inline-flex cursor-pointer items-center gap-1 rounded-full px-3 py-1 text-[11px] font-semibold text-[#059669] disabled:opacity-50"
                      >
                        <Headphones className="h-3 w-3" />
                        Слушать
                      </button>
                    ) : (
                      <button
                        type="button"
                        onClick={stopMicCapture}
                        className="neu-btn-danger inline-flex cursor-pointer items-center gap-1 rounded-full px-3 py-1 text-[11px] font-semibold"
                      >
                        <Square className="h-3 w-3 fill-current" />
                        Стоп
                      </button>
                    )}
                  </div>
                </div>
                <div className="flex gap-2.5">
                  <input
                    type="text"
                    disabled={busy}
                    value={partnerInput}
                    onChange={(e) => setPartnerInput(e.target.value)}
                    placeholder={`Фраза собеседника на ${partnerLang} (или нажмите «Пример #1» / «Слушать»)...`}
                    className="neu-inset flex-1 px-3.5 py-2.5 text-xs text-[#222731] focus:outline-none"
                  />
                  <button
                    type="submit"
                    disabled={busy || !partnerInput.trim()}
                    className="neu-btn inline-flex cursor-pointer items-center gap-1.5 rounded-full px-4 py-2.5 text-xs font-bold text-[#059669] disabled:opacity-50"
                  >
                    Перевести
                  </button>
                </div>
              </form>

              {lastAudioUrl && (
                <NeuAudioPlayer src={lastAudioUrl} autoPlayTrigger={playSeq} compact />
              )}

              {error && (
                <div className="neu-inset p-3 text-xs font-medium text-red-600">{error}</div>
              )}
            </div>

            {/* Right (5 cols): Live Call Essence Sidebar + 3 Clickable Suggested Replies */}
            <div className="space-y-5 lg:col-span-5">
              {/* Live Essence / Summary Sidebar */}
              <div className="neu-row p-5">
                <RiseHeading
                  tag="h4"
                  className="text-sm font-bold tracking-tight text-[#222731]"
                >
                  Суть разговора (Live-конспект)
                </RiseHeading>
                {essence.length === 0 ? (
                  <p className="mt-3 text-xs leading-relaxed text-[#7A8494]">
                    Здесь по ходу беседы автоматически собираются главные факты, суммы, время и договорённости.
                  </p>
                ) : (
                  <ul className="mt-3 space-y-2 text-xs leading-relaxed text-[#2B313B]">
                    {essence.map((item, idx) => (
                      <li key={idx} className="neu-inset px-3.5 py-2.5">
                        • {item}
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              {/* 3 Suggested Next Replies */}
              <div className="neu-row p-5">
                <div className="flex items-center justify-between gap-2">
                  <RiseHeading
                    tag="h4"
                    className="text-sm font-bold tracking-tight text-[#2546C8]"
                  >
                    Подсказки следующего ответа
                  </RiseHeading>
                  <Lightbulb className="h-4 w-4 text-[#F59E0B]" />
                </div>
                <p className="mt-1 text-[11px] text-[#646E80]">
                  Нажмите на любой вариант после фразы собеседника — агент сразу переведёт и озвучит его на {partnerLang}:
                </p>

                {suggestions.length === 0 ? (
                  <div className="neu-inset mt-3 p-4 text-center text-xs text-[#7A8494]">
                    После первой реплики собеседника (попробуйте кнопку «Пример #1») здесь появятся 3 готовых варианта ответа.
                  </div>
                ) : (
                  <div className="mt-3 space-y-2.5">
                    {suggestions.map((sug, idx) => (
                      <button
                        key={idx}
                        type="button"
                        disabled={busy}
                        onClick={() => handleSpeakThought(sug.my_text)}
                        className="neu-btn flex w-full cursor-pointer flex-col items-start rounded-2xl p-3.5 text-left disabled:opacity-50"
                      >
                        <span className="font-mono text-[11px] font-bold text-[#2546C8]">
                          Вариант {idx + 1}: {sug.label}
                        </span>
                        <span className="mt-1 text-xs leading-snug text-[#3B4454]">
                          «{sug.my_text}»
                        </span>
                      </button>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </div>
        </section>
      )}

      {/* =====================================================================
          SECTION B: AUTONOMOUS CLINIC / SHOP FINDER ("НАЙДИ И ПОЗВОНИ")
          ===================================================================== */}
      {showPlaces && (
        <section className="neu-card p-6">
          <div className="flex flex-wrap items-center gap-2">
            <RiseHeading
              tag="h2"
              className="text-xl font-bold tracking-tight text-[#222731]"
            >
              Поиск клиник и магазинов для поручения звонка
            </RiseHeading>
            <NeuHint
              title="Как найти организацию и поручить агенту позвонить туда"
              steps={[
                "Введите что вы ищете (например: «Hospital ultrassom», «Clínica odontológica», «Farmácia») и город.",
                "Нажмите «Найти места и телефоны» — приложение покажет найденные организации с адресами и номерами телефонов.",
                "Нажмите «Поручить звонок сюда» на нужной карточке — номер и название автоматически подставятся в карточку звонка ниже, где вы пишете или надиктовываете задание агенту!",
              ]}
            />
          </div>
          <p className="mt-1 text-xs text-[#646E80]">
            Найдите нужную клинику, больницу или магазин, посмотрите контакты и в один клик передайте номер агенту для прозвона.
          </p>

          <form
            onSubmit={handleSearchPlaces}
            className="mt-4 grid gap-3 sm:grid-cols-12"
          >
            <div className="sm:col-span-6">
              <input
                type="text"
                value={placeQuery}
                onChange={(e) => setPlaceQuery(e.target.value)}
                placeholder="Что найти? (напр.: Hospital ultrassom Doppler, Clínica, Farmácia)"
                className="neu-inset w-full px-4 py-2.5 text-xs font-medium text-[#222731] focus:outline-none"
              />
            </div>
            <div className="sm:col-span-4">
              <input
                type="text"
                value={placeCity}
                onChange={(e) => setPlaceCity(e.target.value)}
                placeholder="Город (напр.: Florianópolis, São Paulo)"
                className="neu-inset w-full px-4 py-2.5 text-xs font-medium text-[#222731] focus:outline-none"
              />
            </div>
            <div className="sm:col-span-2">
              <button
                type="submit"
                disabled={placesBusy}
                className="neu-btn-primary inline-flex w-full cursor-pointer items-center justify-center gap-1.5 rounded-full px-4 py-2.5 text-xs font-semibold disabled:opacity-50"
              >
                <Search className="h-3.5 w-3.5" />
                {placesBusy ? "Поиск..." : "Найти"}
              </button>
            </div>
          </form>

          {places.length > 0 && (
            <div className="mt-5 grid gap-4 md:grid-cols-2">
              {places.map((pl, idx) => (
                <div
                  key={idx}
                  className="neu-row flex flex-col justify-between gap-3 p-4"
                >
                  <div>
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex items-center gap-2 font-semibold text-sm text-[#222731]">
                        <Building2 className="h-4 w-4 shrink-0 text-[#2546C8]" />
                        <span>{pl.name}</span>
                      </div>
                      <span className="neu-inset-pill shrink-0 px-2.5 py-0.5 font-mono text-[10px] font-bold text-[#5B6576]">
                        {pl.hours}
                      </span>
                    </div>
                    <div className="mt-1.5 flex items-center gap-1.5 text-xs text-[#646E80]">
                      <MapPin className="h-3.5 w-3.5 shrink-0 text-[#F59E0B]" />
                      <span>{pl.address}</span>
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center justify-between gap-2 border-t border-white/60 pt-2.5">
                    <span className="font-mono text-xs font-bold text-[#2546C8]">
                      {pl.phone || "Телефон не указан"}
                    </span>
                    <button
                      type="button"
                      onClick={() => onAssignPlaceToDialer(pl)}
                      className="neu-btn inline-flex cursor-pointer items-center gap-1.5 rounded-full px-3.5 py-1.5 text-xs font-bold text-[#2546C8]"
                    >
                      <PhoneForwarded className="h-3.5 w-3.5" />
                      Поручить звонок сюда
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      )}
    </div>
  );
}
