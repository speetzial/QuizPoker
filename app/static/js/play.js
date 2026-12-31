import { connect, el, formatNumber, icon, keepAwake, send, toast } from './live.js';
import { Keypad } from './keypad.js';

const { code } = document.body.dataset;
const $ = (id) => document.getElementById(id);
const SLIPS = [
  { id: 'question', suit: 'spade', title: 'Frage' },
  { id: 'hint1', suit: 'heart', title: 'Hinweis 1', red: true },
  { id: 'hint2', suit: 'club', title: 'Hinweis 2' },
  { id: 'solution', suit: 'diamond', title: 'Lösung', red: true },
];
let state = null;
let entryKey = '';

const keypad = new Keypad($('keypad'), () => {
  $('readout').textContent = keypad.text;
  $('readout').classList.toggle('long', keypad.text.length > 11);
  const unit = state?.cards?.question.unit ?? '';
  $('unit').textContent = [unit, keypad.words].filter(Boolean).join(', ');
  $('submit').disabled = keypad.value === '';
});

function describe({ me, phase, prompt, hand, cards, players }) {
  const self = players.find((p) => p.id === me.id);
  if (phase === 'lobby') return ['Du sitzt am Tisch', 'Gleich geht es los'];
  if (phase === 'finished') {
    return ['Feierabend', self.pots === 1 ? 'Du hast 1 Pott gewonnen' : `Du hast ${self.pots} Pötte gewonnen`];
  }
  if (me.out && !me.playing) return ['Ausgeschieden', 'Danke fürs Mitspielen'];
  if (!me.playing) return ['Gleich bist du dabei', 'Du steigst mit der nächsten Hand ein'];
  if (phase === 'showdown') return self.winner ? ['Der Pott gehört dir', prompt.detail] : [prompt.title, prompt.detail];
  if (self.folded) return ['Du hast gepasst', prompt.title];
  if (phase === 'question' && me.estimate === null) return [`Hand ${hand}`, 'Tippe deine Schätzung ein'];
  return self.starts ? [prompt.title, 'Du beginnst'] : [prompt.title, prompt.detail];
}

function render(next) {
  state = next;
  const { me, cards, phase, blinds } = state;
  const self = state.players.find((p) => p.id === me.id);
  const active = Boolean(cards);

  $('name').textContent = me.name;
  $('roles').replaceChildren(...self.roles.map((role) => el('span', `disc disc-${role}`, role)));
  $('blinds').hidden = !active;
  $('blinds').replaceChildren(document.createTextNode('Blinds'), el('b', '', `${formatNumber(blinds.small)} / ${formatNumber(blinds.big)}`));
  const [title, detail] = describe(state);
  $('title').textContent = title;
  $('detail').textContent = detail;

  renderSlips(cards);

  const estimating = active && me.playing && !self.folded && phase === 'question' && me.estimate === null;
  $('entry').hidden = !estimating;
  const key = estimating ? `${state.hand}:${cards.question.text}` : '';
  if (key && key !== entryKey) keypad.reset(cards.question.kind);
  entryKey = key;

  $('hole').hidden = !(active && me.estimate !== null);
  document.querySelector('.phone').classList.toggle('compact', active && cards.hint1.open);
  $('hole').classList.toggle('folded', self.folded);
  const [value, unit, diff] = $('peek').querySelectorAll('.face > *');
  value.textContent = me.estimate ?? '';
  value.style.fontSize = me.estimate?.length > 7 ? `${Math.max(140 / me.estimate.length, 8)}cqi` : '';
  unit.textContent = cards?.question.unit ?? '';
  diff.textContent = me.diff ?? '';
  $('hole-text').textContent = me.diff ? 'Halten zeigt, wie dicht du dran bist' : 'Halten, um deine Schätzung anzusehen';

  const others = state.players.filter((p) => p.playing && !p.folded).length;
  $('fold').hidden = !(active && me.playing && !self.folded && phase !== 'showdown' && others > 1);
  if ($('fold').hidden && $('fold-dialog').open) $('fold-dialog').close();
}

function renderSlips(cards) {
  const root = $('slips');
  const open = cards ? SLIPS.filter(({ id }) => cards[id].open) : [];
  for (const slip of root.querySelectorAll('.slip')) {
    if (!open.some(({ id }) => id === slip.dataset.id)) slip.remove();
  }
  for (const { id, suit, title, red } of open) {
    let slip = root.querySelector(`[data-id="${id}"]`);
    if (!slip) {
      slip = el('article', `slip ${id}${red ? ' red' : ''}`);
      slip.dataset.id = id;
      const head = el('h3');
      head.append(icon(suit), document.createTextNode(title));
      slip.append(head, el('p'));
      root.prepend(slip); // das Neueste steht oben
    }
    const data = cards[id];
    slip.querySelector('p').textContent = id === 'solution' ? `${data.value} ${data.unit}`.trim() : data.text;
  }
}

async function act(data) {
  try {
    await send(`/api/${code}/play`, { hand: state.hand, ...data });
  } catch (error) {
    toast(error.message);
  }
}

$('submit').addEventListener('click', async () => {
  $('submit').disabled = true;
  await act({ action: 'estimate', value: keypad.value });
  $('submit').disabled = false;
});

const peek = $('peek');
const show = (on) => peek.classList.toggle('peek', on);
peek.addEventListener('pointerdown', () => show(true));
for (const event of ['pointerup', 'pointercancel', 'pointerleave', 'blur']) peek.addEventListener(event, () => show(false));
peek.addEventListener('contextmenu', (event) => event.preventDefault());
peek.addEventListener('keydown', (event) => { if (event.key === ' ' || event.key === 'Enter') { event.preventDefault(); show(true); } });
peek.addEventListener('keyup', () => show(false));

$('fold').addEventListener('click', () => $('fold-dialog').showModal());
$('fold-yes').addEventListener('click', () => { $('fold-dialog').close(); act({ action: 'fold' }); });
document.querySelector('[data-close]').addEventListener('click', () => $('fold-dialog').close());

keepAwake();
connect(code, 'player', render);
