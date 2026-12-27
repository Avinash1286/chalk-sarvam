const inputRate = 16_000;
const voiceRate = 24_000;

// Keep partial frames across worklet messages. Give each 100 ms packet its
// own buffer so the consumer can transfer it without affecting the next one.
function packets(send: (pcm: ArrayBuffer) => void) {
  const size = (inputRate / 10) * 2;
  let frame = new DataView(new ArrayBuffer(size));
  let offset = 0;
  return (samples: Float32Array) => {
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
  };
}

function phrase(context: AudioContext, encoded: string) {
  const bytes = atob(encoded);
  if (!bytes.length || bytes.length % 2)
    throw new DOMException("Incomplete speech audio.", "DataError");
  const buffer = context.createBuffer(1, bytes.length / 2, voiceRate);
  const samples = buffer.getChannelData(0);
  for (let i = 0; i < samples.length; i++) {
    const word = bytes.charCodeAt(2 * i) | (bytes.charCodeAt(2 * i + 1) << 8);
    samples[i] = (word >= 0x8000 ? word - 0x10000 : word) / 32768;
  }
  return buffer;
}

export class LiveSound {
  private output?: AudioContext;
  private capture?: AbortController;
  private interrupt?: () => void;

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
      const feed = packets((pcm) => {
        if (!signal.aborted) onChunk(pcm);
      });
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
    this.capture?.abort();
    this.capture = undefined;
  }

  async play(pcmBase64: string, progress: (fraction: number) => void) {
    this.stop();
    const context = this.output;
    if (context?.state !== "running")
      throw new DOMException(
        "Enable sound before playback.",
        "NotAllowedError",
      );
    const audio = phrase(context, pcmBase64);
    const source = context.createBufferSource();
    source.buffer = audio;
    source.connect(context.destination);
    const start = context.currentTime;

    await new Promise<void>((resolve, reject) => {
      let frame = 0;
      const finish = (ended: boolean) => {
        if (this.interrupt !== stop) return;
        this.interrupt = undefined;
        cancelAnimationFrame(frame);
        source.onended = null;
        if (!ended) source.stop();
        source.disconnect();
        if (ended) report(1);
        resolve();
      };
      const stop = () => finish(false);
      const report = (fraction: number) => {
        try {
          progress(fraction);
        } catch (error) {
          reject(error);
          stop();
        }
      };
      const tick = () => {
        if (this.interrupt !== stop) return;
        // Animation frames can be delayed. Sample the audio clock on each
        // frame instead of advancing the drawing by a fixed time increment.
        const clock =
          context.getOutputTimestamp?.().contextTime ?? context.currentTime;
        const fraction = Math.max(0, (clock - start) / audio.duration);
        if (fraction < 1) {
          frame = requestAnimationFrame(tick);
          report(fraction);
        }
      };
      this.interrupt = stop;
      source.onended = () => finish(true);
      try {
        source.start(start);
      } catch (error) {
        this.interrupt = undefined;
        source.onended = null;
        source.disconnect();
        reject(error);
        return;
      }
      tick();
    });
  }

  stop() {
    this.interrupt?.();
  }

  close() {
    this.stop();
    this.stopListening();
    if (this.output) void this.output.close();
    this.output = undefined;
  }
}
