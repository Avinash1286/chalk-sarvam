const sampleRate = 16000;
export const voiceLimit = 25;

/** Standard little-endian, single channel, signed 16-bit PCM WAV. */
export function wav(samples: Float32Array) {
  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(buffer);
  const bytes = new Uint8Array(buffer);
  const encoder = new TextEncoder();
  bytes.set(encoder.encode("RIFF"), 0);
  view.setUint32(4, buffer.byteLength - 8, true);
  bytes.set(encoder.encode("WAVEfmt "), 8);
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  bytes.set(encoder.encode("data"), 36);
  view.setUint32(40, buffer.byteLength - 44, true);
  samples.forEach((sample, i) => {
    const value = Math.max(-1, Math.min(1, sample));
    view.setInt16(
      44 + i * 2,
      Math.round(value * (value < 0 ? 32768 : 32767)),
      true,
    );
  });
  return new Blob([buffer], { type: "audio/wav" });
}

export async function recordVoice(
  signal: AbortSignal,
  ready: (stop: () => void) => void,
  elapsed: (seconds: number) => void,
) {
  if (!navigator.mediaDevices?.getUserMedia || !window.AudioWorkletNode) {
    throw new DOMException(
      "Voice input requires a secure page.",
      "NotSupportedError",
    );
  }
  const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  let context: AudioContext | undefined;
  let node: AudioWorkletNode | undefined;
  let timeout: number | undefined;
  let released = false;
  function release() {
    if (released) return;
    released = true;
    window.clearTimeout(timeout);
    stream.getTracks().forEach((track) => track.stop());
    node?.port.close();
    node?.disconnect();
    if (context && context.state !== "closed") void context.close();
  }
  try {
    // Permission may have been granted after navigation or cancellation.
    signal.throwIfAborted();
    signal.addEventListener("abort", release);
    context = new AudioContext({ sampleRate });
    await Promise.all([
      context.resume(),
      context.audioWorklet.addModule("/voice-capture.js"),
    ]);
    signal.throwIfAborted();
    const capture = new AudioWorkletNode(context, "voice-capture", {
      channelCount: 1,
      channelCountMode: "explicit",
      channelInterpretation: "speakers",
      numberOfOutputs: 0,
    });
    node = capture;
    const samples = new Float32Array(voiceLimit * sampleRate);
    let length = 0;
    const source = context.createMediaStreamSource(stream);
    await new Promise<void>((resolve, reject) => {
      const interrupted = () =>
        reject(new DOMException("Recording interrupted.", "NotReadableError"));
      stream.getAudioTracks()[0].onended = interrupted;
      capture.onprocessorerror = interrupted;
      signal.addEventListener("abort", () => reject(signal.reason), {
        once: true,
      });
      capture.port.onmessage = ({ data }: MessageEvent<Float32Array>) => {
        const frame = data.subarray(0, samples.length - length);
        samples.set(frame, length);
        const prior = Math.floor(length / sampleRate);
        length += frame.length;
        const seconds = Math.floor(length / sampleRate);
        if (seconds !== prior) elapsed(seconds);
        if (length === samples.length) resolve();
      };
      source.connect(capture);
      timeout = window.setTimeout(resolve, voiceLimit * 1000);
      ready(resolve);
    });
    signal.throwIfAborted();
    if (length < sampleRate / 4)
      throw new DOMException("Recording too short.", "DataError");
    return wav(samples.subarray(0, length));
  } finally {
    signal.removeEventListener("abort", release);
    release();
  }
}
