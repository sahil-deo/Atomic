// Live voice: sends the microphone to the server and plays what comes back (see atomic/agent/voice.py).
// One session at a time, and not part of any chat. "voice-changed" is emitted whenever `voice` changes.

import { perform } from "./hands.js";
import { screen } from "./panels.js";
import { emit, on, state } from "./store.js";

const SPEECH_RATE = 24000;   // what Gemini speaks in

/** status: starting, connecting, reconnecting, listening or speaking. `doing` is the tool at work. */
export const voice = { on: false, status: "", muted: false, doing: "" };

let session = null;          // {ctx, stream, mic, ws, heard, spoken, playing: Set, next}

function set(change) {
  Object.assign(voice, change);
  emit("voice-changed");
}

export async function startVoice() {
  if (session) return;
  const s = session = { ctx: new AudioContext(), playing: new Set(), next: 0 };   // made in the click, or it may not play
  s.spoken = s.ctx.createAnalyser();
  s.spoken.connect(s.ctx.destination);
  set({ on: true, status: "starting", muted: false, doing: "" });
  try {
    if (!navigator.mediaDevices) throw new Error("Voice needs a secure page. Open Atomic at 127.0.0.1, or over HTTPS.");
    s.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } })
      .catch((e) => { throw new Error(e.name === "NotAllowedError" ? "The browser did not allow the microphone." : "No microphone was found."); });
    await s.ctx.audioWorklet.addModule("/static/js/voice-worklet.js");
    if (session !== s) { release(s); return; }   // ended while it was starting
    set({ status: "connecting" });
    connect(s);
  } catch (e) {
    finish(s, e.message);
  }
}

function connect(s) {
  s.ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/voice/ws`);
  s.ws.binaryType = "arraybuffer";
  s.ws.onopen = () => {
    s.ws.send(JSON.stringify({ type: "start", project: state.project, screen: screen() }));
    s.mic = new AudioWorkletNode(s.ctx, "microphone", { numberOfOutputs: 0 });
    s.mic.port.onmessage = (e) => { if (s.ws.readyState === WebSocket.OPEN) s.ws.send(e.data); };
    s.heard = s.ctx.createAnalyser();
    s.ctx.createMediaStreamSource(s.stream).connect(s.heard).connect(s.mic);
  };
  s.ws.onmessage = (e) => {
    if (session !== s) return;
    if (typeof e.data !== "string") { play(s, e.data); return; }
    const m = JSON.parse(e.data);
    if (m.type === "ready") set({ status: "listening" });
    else if (m.type === "reconnecting") set({ status: "reconnecting" });
    else if (m.type === "interrupted") hush(s);
    else if (m.type === "do") perform(m.action, m.args).then((did) => { if (s.ws.readyState === WebSocket.OPEN) s.ws.send(JSON.stringify({ type: "did", id: m.id, ...did })); });
    else if (m.type === "ended") {
      const left = m.finish && s.playing.size ? s.next - s.ctx.currentTime : 0;   // seconds of goodbye still to play
      if (left <= 0) { finish(s, m.notice); return; }
      s.ws.onclose = null;
      for (const track of s.stream.getTracks()) track.stop();
      setTimeout(() => finish(s, m.notice), Math.min(left, 10) * 1000 + 100);
    }
  };
  s.ws.onclose = () => finish(s, "Live voice was cut off.");
}

// Pieces arrive faster than they are spoken, so each is queued to start where the last one ends.
function play(s, data) {
  const pcm = new Int16Array(data);
  if (!pcm.length) return;
  const buffer = s.ctx.createBuffer(1, pcm.length, SPEECH_RATE);
  const out = buffer.getChannelData(0);
  for (let i = 0; i < pcm.length; i++) out[i] = pcm[i] / 32768;
  const piece = s.ctx.createBufferSource();
  piece.buffer = buffer;
  piece.connect(s.spoken);
  s.next = Math.max(s.next, s.ctx.currentTime + 0.04);
  piece.start(s.next);
  s.next += buffer.duration;
  s.playing.add(piece);
  piece.onended = () => {
    s.playing.delete(piece);
    if (session === s && !s.playing.size && voice.status === "speaking") set({ status: "listening" });
  };
  if (voice.status === "listening") set({ status: "speaking" });
}

// The owner spoke over it: drop everything still queued.
function hush(s) {
  for (const piece of s.playing) { piece.onended = null; piece.stop(); }
  s.playing.clear();
  s.next = 0;
  if (voice.status === "speaking") set({ status: "listening" });
}

/** How loud whoever is speaking is, from 0 to 1. */
export function level() {
  const from = voice.status === "speaking" ? session?.spoken : voice.status === "listening" && !voice.muted ? session?.heard : null;
  if (!from) return 0;
  const wave = new Float32Array(from.fftSize);
  from.getFloatTimeDomainData(wave);
  return Math.min(1, Math.sqrt(wave.reduce((sum, v) => sum + v * v, 0) / wave.length) * 5);
}

// Say which project is open, so what is asked for next happens there.
on("project-changed", (id) => { if (session?.ws?.readyState === WebSocket.OPEN) session.ws.send(JSON.stringify({ type: "project", id })); });

export function toggleMute() {
  if (!session?.mic) return;
  session.mic.port.postMessage({ muted: !voice.muted });
  set({ muted: !voice.muted });
}

export function endVoice() {
  if (session) finish(session);
}

function release(s) {
  for (const track of s.stream?.getTracks() || []) track.stop();
  if (s.ctx.state !== "closed") s.ctx.close().catch(() => {});
  if (s.ws) {
    s.ws.onclose = null;
    if (s.ws.readyState === WebSocket.OPEN) s.ws.send(JSON.stringify({ type: "end" }));
    s.ws.close();
  }
}

function finish(s, problem) {
  if (session !== s) return;
  session = null;
  release(s);
  set({ on: false, status: "", muted: false, doing: "" });
  if (problem) emit("toast", { text: problem, error: true });
}
