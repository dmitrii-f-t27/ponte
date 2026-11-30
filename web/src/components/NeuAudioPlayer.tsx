import { useEffect, useRef, useState } from "react";
import { Pause, Play, Volume2, VolumeX } from "lucide-react";

interface NeuAudioPlayerProps {
  src: string;
  autoPlayTrigger?: number;
  compact?: boolean;
}

const WAVE_BARS = [0.35, 0.62, 0.88, 0.5, 0.95, 0.72, 0.42, 0.8, 1.0, 0.58, 0.76, 0.45, 0.85, 0.6, 0.4, 0.68];

function formatTime(sec: number): string {
  if (!Number.isFinite(sec) || sec < 0) return "0:00";
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m}:${s.toString().padStart(2, "0")}`;
}

/**
 * Tactile Neumorphic audio player matching the hardware music widget aesthetic:
 * raised circular Play/Pause button, cobalt/amber waveform bars, carved inset scrubber,
 * and tabular digital readout.
 */
export function NeuAudioPlayer({
  src,
  autoPlayTrigger = 0,
  compact = false,
}: NeuAudioPlayerProps) {
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const [playing, setPlaying] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [muted, setMuted] = useState(false);

  useEffect(() => {
    setPlaying(false);
    setCurrentTime(0);
  }, [src]);

  useEffect(() => {
    if (autoPlayTrigger > 0 && audioRef.current) {
      audioRef.current.load();
      audioRef.current
        .play()
        .then(() => setPlaying(true))
        .catch(() => setPlaying(false));
    }
  }, [autoPlayTrigger, src]);

  const togglePlay = () => {
    const el = audioRef.current;
    if (!el) return;
    if (el.paused) {
      el.play()
        .then(() => setPlaying(true))
        .catch(() => setPlaying(false));
    } else {
      el.pause();
      setPlaying(false);
    }
  };

  const toggleMute = () => {
    const el = audioRef.current;
    if (!el) return;
    el.muted = !el.muted;
    setMuted(el.muted);
  };

  const handleSeek = (e: React.MouseEvent<HTMLDivElement>) => {
    const el = audioRef.current;
    if (!el || !duration) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    el.currentTime = ratio * duration;
    setCurrentTime(el.currentTime);
  };

  const progressPct = duration > 0 ? Math.min(100, (currentTime / duration) * 100) : 0;

  return (
    <div
      className={`neu-row flex items-center gap-3 ${
        compact ? "px-3 py-2" : "px-4 py-3"
      }`}
    >
      <audio
        ref={audioRef}
        src={src}
        preload="metadata"
        onLoadedMetadata={(e) => setDuration(e.currentTarget.duration || 0)}
        onTimeUpdate={(e) => setCurrentTime(e.currentTarget.currentTime || 0)}
        onEnded={() => setPlaying(false)}
        onPause={() => setPlaying(false)}
        onPlay={() => setPlaying(true)}
      />

      {/* Tactile circular Play / Pause button */}
      <button
        type="button"
        onClick={togglePlay}
        aria-label={playing ? "Pause" : "Play"}
        className={`flex shrink-0 cursor-pointer items-center justify-center rounded-full ${
          compact ? "h-9 w-9" : "h-11 w-11"
        } ${playing ? "neu-btn-primary" : "neu-btn text-[#2546C8]"}`}
      >
        {playing ? (
          <Pause className="h-4 w-4 fill-current" />
        ) : (
          <Play className="ml-0.5 h-4 w-4 fill-current" />
        )}
      </button>

      {/* Waveform bars + recessed scrub groove */}
      <div className="min-w-0 flex-1 space-y-1.5">
        {!compact && (
          <div className="flex h-5 items-end gap-1 px-1" aria-hidden="true">
            {WAVE_BARS.map((h, i) => {
              const barPct = ((i + 0.5) / WAVE_BARS.length) * 100;
              const passed = barPct <= progressPct;
              const isAccent = i % 5 === 2;
              return (
                <div
                  key={i}
                  style={{ height: `${Math.round(h * 100)}%` }}
                  className={`flex-1 rounded-full ${
                    passed
                      ? isAccent
                        ? "bg-[#F59E0B]"
                        : "bg-[#2546C8]"
                      : "bg-[#C5CEDB]"
                  }`}
                />
              );
            })}
          </div>
        )}

        <div
          role="slider"
          aria-label="Audio progress"
          aria-valuemin={0}
          aria-valuemax={Math.round(duration)}
          aria-valuenow={Math.round(currentTime)}
          tabIndex={0}
          onClick={handleSeek}
          className="neu-inset-pill relative h-2.5 w-full cursor-pointer overflow-hidden"
        >
          <div
            style={{ width: `${progressPct}%` }}
            className="h-full rounded-full bg-gradient-to-r from-[#2546C8] to-[#4668F2]"
          />
        </div>
      </div>

      {/* Digital tabular clock readout */}
      <div className="shrink-0 font-mono text-[11px] font-semibold text-[#5A6475] tabular-nums">
        {formatTime(currentTime)} / {formatTime(duration)}
      </div>

      {/* Mute circular button */}
      <button
        type="button"
        onClick={toggleMute}
        aria-label={muted ? "Unmute" : "Mute"}
        className="neu-btn flex h-8 w-8 shrink-0 cursor-pointer items-center justify-center rounded-full text-[#5A6475]"
      >
        {muted ? <VolumeX className="h-3.5 w-3.5" /> : <Volume2 className="h-3.5 w-3.5" />}
      </button>
    </div>
  );
}
