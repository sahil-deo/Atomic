// Runs on the audio thread: turns the microphone into 16-bit 16 kHz PCM, 40 ms at a time.
// While muted it sends silence, which keeps the connection open without sending any sound.

const RATE = 16000;
const CHUNK = 640;

class Microphone extends AudioWorkletProcessor {
  constructor() {
    super();
    this.muted = false;
    this.out = new Int16Array(CHUNK);
    this.n = 0;
    this.sum = 0;
    this.count = 0;
    this.phase = 0;
    this.port.onmessage = (e) => { this.muted = e.data.muted; };
  }

  process([input]) {
    const samples = input[0];
    if (!samples) return true;
    for (const s of samples) {
      // Average the samples that fall into one 16 kHz step.
      this.sum += s;
      this.count++;
      this.phase += RATE;
      if (this.phase < sampleRate) continue;
      this.phase -= sampleRate;
      const v = this.muted ? 0 : Math.max(-1, Math.min(1, this.sum / this.count));
      this.sum = this.count = 0;
      this.out[this.n++] = v * 32767;
      if (this.n === CHUNK) {
        this.port.postMessage(this.out.buffer, [this.out.buffer]);
        this.out = new Int16Array(CHUNK);
        this.n = 0;
      }
    }
    return true;
  }
}

registerProcessor("microphone", Microphone);
