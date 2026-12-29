const inputRate = 16_000;
const voiceRate = 24_000;

// Keep partial frames across worklet messages. Give each 100 ms packet its
// own buffer so the consumer can transfer it without affecting the next one.
function packets(send: (pcm: ArrayBuffer) => void) {
  const size = (inputRate / 10) * 2;
  let frame = new DataView(new ArrayBuffer(size));
  let offset = 0;
  function feed(samples: Float32Array) {
    for (const sample of samples) {
      const value = Math.min(1, Math.max(-1, sample));
      frame.setInt16(
        offset,
        Math.round(value * (value < 0 ? 32768 : 32767)),
        true,
      );
      offset += 2;
      if (offset === size) {
        send(frame.buffer);
        frame = new DataView(new ArrayBuffer(size));
        offset = 0;
      }
    }
  }
  // Unused bytes in the last packet are already zero-filled PCM silence.
  return { feed, tail: () => (offset ? frame.buffer : undefined) };
}

function phrase(context: AudioContext, bytes: string) {
  const buffer = context.createBuffer(1, bytes.length / 2, voiceRate);
  const samples = buffer.getChannelData(0);
  for (let i = 0; i < samples.length; i++) {
    const word = bytes.charCodeAt(2 * i) | (bytes.charCodeAt(2 * i + 1) << 8);
    samples[i] = (word >= 0x8000 ? word - 0x10000 : word) / 32768;
  }
  return buffer;
}

// Sarvam sends signed PCM16 little-endian samples without a container. Keep
// those exact samples for the browser's native pitch-preserving media player.
function speechFile(bytes: string) {
  const wav = new Uint8Array(44 + bytes.length);
  const view = new DataView(wav.buffer);
  const encoder = new TextEncoder();
  wav.set(encoder.encode("RIFF"), 0);
  view.setUint32(4, wav.length - 8, true);
  wav.set(encoder.encode("WAVEfmt "), 8);
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, voiceRate, true);
  view.setUint32(28, voiceRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  wav.set(encoder.encode("data"), 36);
  view.setUint32(40, bytes.length, true);
  for (let i = 0; i < bytes.length; i++) wav[i + 44] = bytes.charCodeAt(i);
  return new Blob([wav], { type: "audio/wav" });
}

type Playback = {
  stop: () => void;
  pause: () => void;
  resume: () => void;
  setRate: () => void;
  setMuted: () => void;
};

export class LiveSound {
  private output?: AudioContext;
  private capture?: AbortController;
  private tail?: () => ArrayBuffer | undefined;
  private playing?: Playback;
  private paused = false;
  private muted = false;
  private rate = 1;

  // Invoke from the learner's click, before waiting for network responses.
  async unlock() {
    const context = (this.output ??= new AudioContext());
    await context.resume();
    if (this.output !== context)
      throw new DOMException("Audio closed.", "AbortError");
  }

  async listen(onChunk: (pcm: ArrayBuffer) => void, onError: () => void) {
    this.stopListening();
    if (!navigator.mediaDevices?.getUserMedia || !globalThis.AudioWorkletNode)
      throw new DOMException(
        "Voice input requires a secure page.",
        "NotSupportedError",
      );

    const capture = new AbortController();
    this.capture = capture;
    const { signal } = capture;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
        },
      });
      const release = () => stream.getTracks().forEach((track) => track.stop());
      // A permission prompt can outlive the lesson or a language change.
      if (signal.aborted) release();
      signal.throwIfAborted();
      signal.addEventListener("abort", release, { once: true });

      // Web Audio resamples to 16 kHz before the mono worklet. Keep playback
      // on its native clock so the 24 kHz voice never passes through 16 kHz.
      const context = new AudioContext({ sampleRate: inputRate });
      signal.addEventListener("abort", () => void context.close(), {
        once: true,
      });
      await Promise.all([
        context.resume(),
        context.audioWorklet.addModule("/voice-capture.js"),
      ]);
      signal.throwIfAborted();
      const track = stream.getAudioTracks()[0];
      if (
        !track ||
        track.readyState !== "live" ||
        context.sampleRate !== inputRate
      )
        throw new DOMException(
          "Voice capture unavailable.",
          "NotReadableError",
        );

      const source = context.createMediaStreamSource(stream);
      const node = new AudioWorkletNode(context, "voice-capture", {
        channelCount: 1,
        channelCountMode: "explicit",
        channelInterpretation: "speakers",
        numberOfOutputs: 0,
      });
      signal.addEventListener(
        "abort",
        () => {
          track.onended = node.onprocessorerror = null;
          node.port.onmessage = node.port.onmessageerror = null;
          node.port.close();
          source.disconnect();
          node.disconnect();
        },
        { once: true },
      );
      const fail = () => {
        if (signal.aborted) return;
        this.stopListening();
        onError();
      };
      track.onended = node.onprocessorerror = node.port.onmessageerror = fail;
      const { feed, tail } = packets((pcm) => {
        if (!signal.aborted) onChunk(pcm);
      });
      this.tail = tail;
      node.port.onmessage = ({ data }: MessageEvent<Float32Array>) => {
        if (signal.aborted) return;
        try {
          feed(data);
        } catch {
          fail();
        }
      };
      source.connect(node);
    } catch (error) {
      if (this.capture === capture) this.stopListening();
      throw error;
    }
  }

  stopListening() {
    const tail = this.tail?.();
    this.tail = undefined;
    this.capture?.abort();
    this.capture = undefined;
    return tail;
  }

  async play(pcmBase64: string, progress: (fraction: number) => void) {
    this.playing?.stop();
    const context = this.output;
    if (context?.state !== "running")
      throw new DOMException(
        "Enable sound before playback.",
        "NotAllowedError",
      );
    const bytes = atob(pcmBase64);
    if (!bytes.length || bytes.length % 2)
      throw new DOMException("Incomplete speech audio.", "DataError");
    const duration = bytes.length / (2 * voiceRate);

    await new Promise<void>((resolve, reject) => {
      let frame = 0;
      let start = 0;
      let offset = 0;
      let source: AudioBufferSourceNode | undefined;
      let buffer: AudioBuffer | undefined;
      let media: HTMLAudioElement | undefined;
      let url: string | undefined;
      let attempt = 0;
      const clock = () =>
        context.getOutputTimestamp?.().contextTime ?? context.currentTime;

      const release = (ended = false) => {
        if (!source) return;
        source.onended = null;
        if (!ended) source.stop();
        source.disconnect();
        source = undefined;
      };
      const finish = (ended: boolean, error?: unknown) => {
        if (this.playing !== playback) return;
        this.playing = undefined;
        cancelAnimationFrame(frame);
        release(ended);
        if (media) {
          media.onended = media.onerror = null;
          media.pause();
          media.removeAttribute("src");
          media.load();
        }
        if (url) URL.revokeObjectURL(url);
        if (error) return reject(error);
        try {
          if (ended) progress(1);
          resolve();
        } catch (error) {
          reject(error);
        }
      };
      const tick = () => {
        if (this.playing !== playback || this.paused) return;
        // Sample the actual audio position, including during a rate change,
        // rather than estimating how far speech advanced between frames.
        const position = media ? media.currentTime : clock() - start;
        try {
          frame = requestAnimationFrame(tick);
          progress(Math.min(1, Math.max(offset, position) / duration));
        } catch (error) {
          finish(false, error);
        }
      };
      const pause = () => {
        cancelAnimationFrame(frame);
        attempt++;
        if (media) media.pause();
        if (source) {
          offset = Math.min(duration, Math.max(offset, clock() - start));
          release();
        }
      };
      const resume = () => {
        if (this.paused || this.playing !== playback) return;
        if (offset >= duration) return finish(true);
        try {
          // Preserve low latency at native speed. Once speed is changed, use
          // the media clock for the rest of this phrase, even back at 1×.
          if (this.rate !== 1 && !media) {
            url = URL.createObjectURL(speechFile(bytes));
            media = new Audio(url);
            media.preservesPitch = true;
            media.onended = () => finish(true);
            media.onerror = () =>
              finish(false, new Error("Speech unavailable"));
            media.currentTime = offset;
          }
          if (media) {
            media.muted = this.muted;
            media.playbackRate = this.rate;
            const id = ++attempt;
            media.play().catch((error) => {
              if (attempt === id) finish(false, error);
            });
          } else {
            buffer ??= phrase(context, bytes);
            const node = context.createBufferSource();
            node.buffer = buffer;
            if (!this.muted) node.connect(context.destination);
            node.onended = () => {
              if (source === node) finish(true);
            };
            const now = context.currentTime;
            start = now - offset;
            node.start(now, offset);
            source = node;
          }
          tick();
        } catch (error) {
          finish(false, error);
        }
      };
      const playback: Playback = {
        stop: () => finish(false),
        pause,
        resume,
        setRate: () => {
          if (media) media.playbackRate = this.rate;
          else if (source) {
            pause();
            resume();
          }
        },
        setMuted: () => {
          if (media) media.muted = this.muted;
          if (source) {
            if (this.muted) source.disconnect(context.destination);
            else source.connect(context.destination);
          }
        },
      };
      this.playing = playback;
      resume();
    });
  }

  pause() {
    if (this.paused) return;
    this.paused = true;
    this.playing?.pause();
  }

  resume() {
    if (!this.paused) return;
    this.paused = false;
    this.playing?.resume();
  }

  setRate(rate: number) {
    if (!Number.isFinite(rate)) return;
    const next = Math.min(2, Math.max(0.75, rate));
    if (next === this.rate) return;
    this.rate = next;
    this.playing?.setRate();
  }

  setMuted(muted: boolean) {
    if (this.muted === muted) return;
    this.muted = muted;
    this.playing?.setMuted();
  }

  stop() {
    this.paused = false;
    this.playing?.stop();
  }

  close() {
    this.stop();
    this.stopListening();
    this.muted = false;
    this.rate = 1;
    if (this.output) void this.output.close();
    this.output = undefined;
  }
}
