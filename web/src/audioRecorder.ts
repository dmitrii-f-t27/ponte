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
