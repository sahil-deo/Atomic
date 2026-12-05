// Notification sounds, made in the browser so there are no audio files to ship.

export const SOUNDS = [["default", "System default"], ["chime", "Chime"], ["ping", "Ping"], ["pop", "Pop"], ["none", "No sound"]];

// [frequency in Hz, start in seconds, length in seconds, frequency it slides to]
const NOTES = {
  chime: [[659, 0, 0.5], [988, 0.14, 0.7]],
  ping: [[1319, 0, 0.45]],
  pop: [[520, 0, 0.12, 180]],
};

let audio = null;
// A browser only allows sound once the page has been clicked or typed in.
function unlock() {
  audio ||= new AudioContext();
  if (audio.state === "suspended") audio.resume().catch(() => {});
}
for (const type of ["pointerdown", "keydown"]) window.addEventListener(type, unlock, { capture: true, once: true });

export const canPlay = (name) => !!NOTES[name] && audio?.state === "running";

export function play(name) {
  if (!NOTES[name]) return;
  unlock();
  const now = audio.currentTime;
  for (const [from, at, length, to] of NOTES[name]) {
    const tone = audio.createOscillator();
    const volume = audio.createGain();
    tone.frequency.setValueAtTime(from, now + at);
    if (to) tone.frequency.exponentialRampToValueAtTime(to, now + at + length);
    volume.gain.setValueAtTime(0.0001, now + at);
    volume.gain.exponentialRampToValueAtTime(0.25, now + at + 0.01);
    volume.gain.exponentialRampToValueAtTime(0.0001, now + at + length);
    tone.connect(volume).connect(audio.destination);
    tone.start(now + at);
    tone.stop(now + at + length);
  }
}
