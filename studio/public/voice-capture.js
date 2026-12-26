// The node mixes the microphone to mono at the AudioContext's sample rate.
// An input-only processor keeps the speaker path silent.
class VoiceCapture extends AudioWorkletProcessor {
  process(inputs) {
    const frame = inputs[0]?.[0];
    if (frame) this.port.postMessage(frame);
    return true;
  }
}

registerProcessor("voice-capture", VoiceCapture);
