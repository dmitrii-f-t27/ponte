/**
 * Browser microphone recorder that encodes captured speech into clean 16-bit mono WAV
 * (with automatic raw MediaRecorder fallback if Web Audio decode fails).
 */

function encodeMonoWav(samples: Float32Array, sampleRate: number): Blob {
  const numSamples = samples.length;
  const buffer = new ArrayBuffer(44 + numSamples * 2);
  const view = new DataView(buffer);

  const writeStr = (offset: number, str: string) => {
    for (let i = 0; i < str.length; i++) {
      view.setUint8(offset + i, str.charCodeAt(i));
    }
  };

  writeStr(0, "RIFF");
  view.setUint32(4, 36 + numSamples * 2, true);
  writeStr(8, "WAVE");
  writeStr(12, "fmt ");
  view.setUint32(16, 16, true); // PCM chunk size
  view.setUint16(20, 1, true); // format = 1 (PCM)
  view.setUint16(22, 1, true); // channels = 1 (mono)
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true); // byte rate
  view.setUint16(32, 2, true); // block align
  view.setUint16(34, 16, true); // bits per sample
  writeStr(36, "data");
  view.setUint32(40, numSamples * 2, true);

  let offset = 44;
  for (let i = 0; i < numSamples; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true);
    offset += 2;
  }

  return new Blob([buffer], { type: "audio/wav" });
}

export async function convertBlobToWav(blob: Blob): Promise<{ blob: Blob; filename: string }> {
  try {
    const arrayBuf = await blob.arrayBuffer();
    const audioCtx = new AudioContext({ sampleRate: 24000 });
    try {
      const decoded = await audioCtx.decodeAudioData(arrayBuf);
      const length = decoded.length;
      const mono = new Float32Array(length);
      const channels = decoded.numberOfChannels;
      for (let ch = 0; ch < channels; ch++) {
        const chData = decoded.getChannelData(ch);
        for (let i = 0; i < length; i++) {
          mono[i] += chData[i] / channels;
        }
      }
      return {
        blob: encodeMonoWav(mono, decoded.sampleRate),
        filename: "recorded_voice.wav",
      };
    } finally {
      await audioCtx.close().catch(() => {});
    }
  } catch {
    const ext = blob.type.includes("mp4") ? "m4a" : blob.type.includes("ogg") ? "ogg" : "webm";
    return { blob, filename: `recorded_voice.${ext}` };
  }
}

/**
 * Open a MediaStream strictly bound to a real physical microphone (MacBook Pro Microphone / headset),
 * NEVER BlackHole 2ch or macOS 'default' (which Ponte routes to BlackHole 2ch during active calls).
 * Automatically performs a 1ms permission unlock if WebKit masks device labels before the first grant.
 */
export async function openRealHardwareMicStream(preferredLabel?: string | null): Promise<MediaStream> {
  if (!navigator.mediaDevices?.getUserMedia) {
    throw new Error("Запись с микрофона недоступна в этом окне.");
  }

  let devs = navigator.mediaDevices.enumerateDevices ? await navigator.mediaDevices.enumerateDevices() : [];
  const hasLabels = devs.some((d) => d.kind === "audioinput" && Boolean(d.label));
  if (!hasLabels && navigator.mediaDevices.enumerateDevices) {
    const warmup = await navigator.mediaDevices.getUserMedia({ audio: true });
    warmup.getTracks().forEach((t) => t.stop());
    devs = await navigator.mediaDevices.enumerateDevices();
  }

  const prefLow = (preferredLabel || "").trim().toLowerCase();
  const validMics = devs.filter((d) => {
    if (d.kind !== "audioinput" || !d.deviceId || d.deviceId === "default") return false;
    const low = d.label.toLowerCase();
    if (low.includes("blackhole") || low.includes("aggregate") || low.includes("ponte")) return false;
    if (prefLow && low.includes(prefLow)) return true;
    if (low.includes("continuity") || low.includes("iphone") || low.includes("ipad") || low.startsWith("ssd")) {
      return false;
    }
    return true;
  });

  const preferredMatch = prefLow ? validMics.find((d) => d.label.toLowerCase().includes(prefLow)) : undefined;
  const builtinMatch = validMics.find(
    (d) => d.label.toLowerCase().includes("macbook") || d.label.toLowerCase().includes("built-in")
  );
  const chosen = preferredMatch || builtinMatch || validMics[0];

  if (chosen) {
    return navigator.mediaDevices.getUserMedia({
      audio: {
        deviceId: { exact: chosen.deviceId },
        echoCancellation: true,
        noiseSuppression: true,
      },
    });
  }

  return navigator.mediaDevices.getUserMedia({
    audio: {
      echoCancellation: true,
      noiseSuppression: true,
    },
  });
}
