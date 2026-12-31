// Klänge ohne Audiodateien, direkt im Browser erzeugt.

let context = null;
let enabled = false;

export function setSound(on) {
  enabled = on;
  if (on) {
    context ??= new (window.AudioContext || window.webkitAudioContext)();
    context.resume();
  }
}

function tone(frequency, start, length, volume = 0.2, type = 'sine') {
  const at = context.currentTime + start;
  const oscillator = context.createOscillator();
  const gain = context.createGain();
  oscillator.type = type;
  oscillator.frequency.value = frequency;
  gain.gain.setValueAtTime(0, at);
  gain.gain.linearRampToValueAtTime(volume, at + 0.008);
  gain.gain.exponentialRampToValueAtTime(0.0001, at + length);
  oscillator.connect(gain).connect(context.destination);
  oscillator.start(at);
  oscillator.stop(at + length + 0.05);
}

function swish(start, length, from, to, volume = 0.35) {
  const at = context.currentTime + start;
  const buffer = context.createBuffer(1, context.sampleRate * length, context.sampleRate);
  const samples = buffer.getChannelData(0);
  for (let i = 0; i < samples.length; i += 1) samples[i] = (Math.random() * 2 - 1) * (1 - i / samples.length) ** 1.5;
  const noise = context.createBufferSource();
  noise.buffer = buffer;
  const filter = context.createBiquadFilter();
  filter.type = 'bandpass';
  filter.Q.value = 0.9;
  filter.frequency.setValueAtTime(from, at);
  filter.frequency.exponentialRampToValueAtTime(to, at + length);
  const gain = context.createGain();
  gain.gain.value = volume;
  noise.connect(filter).connect(gain).connect(context.destination);
  noise.start(at);
}

const SOUNDS = {
  deal() { for (let i = 0; i < 4; i += 1) swish(i * 0.13, 0.14, 2600, 900); },
  flip() { swish(0, 0.09, 900, 2400); swish(0.28, 0.12, 3200, 700, 0.5); },
  chip() { tone(3150, 0, 0.07, 0.12, 'triangle'); tone(4200, 0.045, 0.09, 0.1, 'triangle'); },
  ready() { tone(659, 0, 0.5, 0.12); tone(988, 0.14, 0.8, 0.12); },
  fold() { swish(0, 0.22, 1400, 400, 0.25); },
  solution() { [196, 247, 294, 392].forEach((f, i) => tone(f, i * 0.12, 1.4, 0.1, 'triangle')); SOUNDS.flip(); },
  win() {
    [523, 659, 784, 1047, 1319].forEach((f, i) => tone(f, i * 0.11, 1.5, 0.11, 'triangle'));
    for (let i = 0; i < 9; i += 1) tone(2800 + Math.random() * 1900, 0.65 + i * 0.07, 0.08, 0.07, 'triangle');
  },
  bell() { [880, 1760, 2637].forEach((f, i) => tone(f, 0, 2.2 - i * 0.5, 0.12 / (i + 1))); },
};

export function play(name) {
  if (enabled && context?.state === 'running') SOUNDS[name]();
}

/** Leitet aus zwei aufeinanderfolgenden Zuständen den passenden Klang ab. */
export function playChange(before, after) {
  if (!before || !after.cards) return;
  const count = (state, key) => state.players.filter((player) => player[key]).length;
  if (after.hand !== before.hand) {
    play('deal');
    setTimeout(() => play('flip'), 900);
    if (after.blinds.level > before.blinds.level) setTimeout(() => play('bell'), 1500);
  } else if (after.phase !== before.phase) {
    if (after.phase === 'showdown') {
      // Fanfare erst, wenn die Rangliste bei der besten Schätzung ankommt.
      setTimeout(() => play('win'), Math.min((after.result?.ranking.length ?? 1) - 1, 6) * 550 + 300);
    } else if (after.phase === 'solution') play('solution');
    else play('flip');
  } else if (count(after, 'estimated') > count(before, 'estimated')) {
    const missing = after.players.some((p) => p.playing && !p.folded && !p.estimated);
    play(missing ? 'chip' : 'ready');
  } else if (count(after, 'folded') > count(before, 'folded')) play('fold');
}
