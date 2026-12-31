import { connect, keepAwake } from './live.js';
import { play, playChange, setSound } from './sound.js';
import { Table } from './table.js';

const { code, join } = document.body.dataset;
let previous = null;

const table = new Table(document.querySelector('.stage-wrap'), { code, joinLabel: join, onBlindsDue: () => play('bell') });
const controls = document.querySelector('.corner-br');
table.stage.append(controls);
controls.hidden = false;

const sound = document.getElementById('sound');
let on = false;
sound.addEventListener('click', () => {
  on = !on;
  setSound(on);
  sound.textContent = on ? 'Ton aus' : 'Ton an';
  if (on) play('chip');
});

const full = document.getElementById('full');
full.hidden = !document.documentElement.requestFullscreen;
full.addEventListener('click', () => {
  if (document.fullscreenElement) document.exitFullscreen(); else document.documentElement.requestFullscreen();
});
document.addEventListener('fullscreenchange', () => { full.hidden = Boolean(document.fullscreenElement); });

// Nach ein paar Sekunden Ruhe verschwinden Knöpfe und Mauszeiger.
let idle;
function wake() {
  document.body.classList.remove('idle');
  clearTimeout(idle);
  idle = setTimeout(() => document.body.classList.add('idle'), 4000);
}
for (const event of ['pointermove', 'pointerdown', 'keydown', 'focusin']) document.addEventListener(event, wake);
wake();

keepAwake();
connect(code, 'tv', (state) => {
  table.render(state);
  playChange(previous, state);
  previous = state;
});
