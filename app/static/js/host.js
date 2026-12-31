import { connect, el, formatNumber, keepAwake, send, toast } from './live.js';
import { fillHole, holdToPeek } from './hole.js';
import { Keypad } from './keypad.js';
import { play, playChange, setSound } from './sound.js';
import { Table } from './table.js';

const { code, join } = document.body.dataset;
const $ = (id) => document.getElementById(id);
const LADDER = [1, 2, 3, 5, 10, 15, 20, 30, 40, 60, 100]; // wie BLIND_LADDER in engine.py
let state = null;
let officeOpen = false;
let dragging = false;

const table = new Table($('stage'), {
  code, joinLabel: join, onSeat: openSeat, onCard: openReader, onBlindsDue: () => play('bell'),
});

async function act(action, data = {}) {
  try {
    await send(`/api/${code}/host`, { action, ...data });
    return true;
  } catch (error) {
    toast(error.message);
    return false;
  }
}

// --- Dialoge ------------------------------------------------------------------

const sheet = $('sheet');
function openSheet(title, text, ...content) {
  const body = $('sheet-body');
  body.replaceChildren(el('h2', '', title), ...(text ? [el('p', '', text)] : []), ...content, closer());
  if (!sheet.open) sheet.showModal();
}
function closer(label = 'Schließen') {
  const button = el('button', 'btn btn-block', label);
  button.type = 'button';
  button.addEventListener('click', () => sheet.close());
  return button;
}
function choice(label, run, style = '') {
  const button = el('button', `btn btn-block ${style}`, label);
  button.type = 'button';
  button.addEventListener('click', () => { sheet.close(); run(); });
  return button;
}
for (const dialog of document.querySelectorAll('dialog')) {
  dialog.addEventListener('click', (event) => { if (event.target === dialog) dialog.close(); });
}

function openReader(id) {
  const holder = document.querySelector('.reader-card');
  const copy = table.cards[id].cloneNode(true);
  copy.className = copy.className.replace(/\b(enter|current)\b/g, '');
  const card = el('div', copy.className);
  card.append(...copy.childNodes);
  holder.replaceChildren(card);
  $('reader').showModal();
}
document.querySelector('.reader-card').addEventListener('click', () => $('reader').close());

// --- Einzelner Platz -------------------------------------------------------------

function openSeat(id) {
  const player = state.players.find((p) => p.id === id);
  if (!player) return;
  const running = Boolean(state.cards) && player.playing;
  const options = [];
  if (running && state.phase === 'question' && !player.folded) {
    options.push(player.estimated
      ? choice('Schätzung zurückgeben', () => act('clear_estimate', { player: id }))
      : choice('Schätzung eintippen', () => openEstimate(player), 'btn-gold'));
  }
  if (running) {
    options.push(player.folded
      ? choice('Passen zurücknehmen', () => act('unfold', { player: id }))
      : choice('Passt', () => act('fold', { player: id })));
  }
  if (state.phase !== 'finished') {
    if (state.phase !== 'lobby') {
      options.push(player.out
        ? choice('Wieder mitspielen', () => act('back', { player: id }))
        : choice('Ausgeschieden', () => act('out', { player: id })));
    }
    if (!player.out) {
      options.push(choice(state.phase === 'lobby' ? 'Gibt die erste Hand' : 'Gibt die nächste Hand',
        async () => { if (await act('dealer', { player: id })) toast(`${player.name} gibt die nächste Hand.`); }));
    }
  }
  if (id === state.me?.id) {
    options.push(choice('Mit dem Handy weiterspielen', async () => { if (await seat('leave')) openSeatCode(player); }));
  } else {
    if (!state.me && !player.phone) options.push(choice('An diesem Gerät spielen', () => seat('join', { claim: id })));
    options.push(choice(player.phone ? 'Anderes Handy verbinden' : 'Handy verbinden', () => openSeatCode(player)));
  }
  options.push(choice('Umbenennen', () => openRename(player)));
  if (state.phase === 'lobby') options.push(choice('Vom Tisch nehmen', () => act('remove', { player: id }), 'btn-red'));
  openSheet(player.name, player.out ? 'Ausgeschieden' : '', ...options);
}

function openSeatCode(player) {
  const image = el('img');
  image.src = `/qr/${code}.svg?fuer=platz&platz=${player.id}`;
  image.alt = `QR-Code für den Platz von ${player.name}`;
  openSheet(player.name, 'Diesen Code mit dem Handy scannen, dann gehört der Platz dem Handy.', image);
}

function openRename(player) {
  const form = el('form', 'stack');
  const input = el('input', 'input');
  Object.assign(input, { value: player.name, maxLength: 14, required: true });
  input.setAttribute('aria-label', 'Name');
  form.append(input, el('button', 'btn btn-gold btn-block', 'Speichern'));
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    if (await act('rename', { player: player.id, name: input.value })) sheet.close();
  });
  openSheet('Umbenennen', '', form);
  input.select();
}

function openEstimate(player) {
  const { unit, kind, text } = state.cards.question;
  const readout = el('div', 'readout');
  const output = el('output');
  output.dataset.hint = 'Schätzung';
  const small = el('small');
  readout.append(output, small);
  const submit = el('button', 'btn btn-gold btn-block', 'Verdeckt ablegen');
  submit.type = 'button';
  const pad = el('div');
  const keypad = new Keypad(pad, () => {
    output.textContent = keypad.text;
    output.classList.toggle('long', keypad.text.length > 11);
    small.textContent = [unit, keypad.words].filter(Boolean).join(', ');
    submit.disabled = keypad.value === '';
  });
  submit.addEventListener('click', async () => {
    if (await act('estimate', { player: player.id, value: keypad.value })) sheet.close();
  });
  openSheet(player.name, text, readout, pad, submit);
  keypad.reset(kind);
}

// --- Selbst mitspielen --------------------------------------------------------------

/** Nimmt mit diesem Gerät einen Platz ein oder gibt ihn ab. */
async function seat(path, data = {}) {
  try {
    await send(`/api/${code}/${path}`, data);
    reconnect();
    return true;
  } catch (error) {
    toast(error.message);
    return false;
  }
}
$('self').addEventListener('submit', (event) => {
  event.preventDefault();
  const { name } = event.target.elements;
  if (name.value.trim()) seat('join', { name: name.value });
});

function mineStatus(self) {
  const { me, phase } = state;
  if (!me.playing) return 'Du steigst mit der nächsten Hand ein';
  if (phase === 'showdown' && self.winner) return 'Der Pott gehört dir';
  if (self.folded) return 'Du hast gepasst';
  if (phase === 'question' && me.estimate === null) return 'Deine Schätzung fehlt noch';
  if (phase !== 'showdown' && self.starts) return 'Du beginnst';
  return me.diff ? 'Halten zeigt, wie dicht du dran bist' : 'Halten zeigt deine Schätzung';
}

function renderMine() {
  const { me, cards, phase, players } = state;
  $('self').hidden = Boolean(me) || phase === 'finished';
  $('mine').hidden = !me || !cards || (me.out && !me.playing);
  if ($('mine').hidden) return;
  const self = players.find((p) => p.id === me.id);
  $('mine-name').textContent = me.name;
  $('mine-status').textContent = mineStatus(self);
  $('mine').classList.toggle('folded', self.folded);
  $('mine-estimate').hidden = !(me.playing && !self.folded && phase === 'question' && me.estimate === null);
  $('mine-card').hidden = me.estimate === null;
  fillHole($('mine-card'), me, cards);
  const live = players.filter((p) => p.playing && !p.folded).length;
  $('mine-fold').hidden = !(me.playing && !self.folded && phase !== 'showdown' && live > 1);
}

holdToPeek($('mine-card'));
$('mine-estimate').addEventListener('click', () => openEstimate(state.me));
$('mine-fold').addEventListener('click', () => openSheet('Wirklich passen?',
  'Du bist dann für diese Hand raus. Zurücknehmen kannst du es über deinen Platz am Tisch.',
  choice('Ja, ich passe', () => act('fold', { player: state.me.id }), 'btn-red')));

// --- Weiter ----------------------------------------------------------------------

function next(force = false) {
  return act('next', { phase: state.phase, hand: state.hand, force });
}
$('next').addEventListener('click', async () => {
  const { missing, ready, notice } = state.host;
  if (!ready) {
    if (state.phase === 'showdown') confirmFinish(); else toast(notice);
    return;
  }
  if (missing.length) {
    openSheet('Es fehlen noch Schätzungen', `${missing.join(', ')}. Ohne Schätzung ist diese Hand vorbei.`,
      choice('Trotzdem aufdecken', () => next(true), 'btn-red'));
    return;
  }
  $('next').disabled = true;
  officeOpen = false;
  await next();
  $('next').disabled = false;
});
$('swap').addEventListener('click', () => openSheet('Andere Frage?',
  'Alle Schätzungen gehen zurück, Dealer und Blinds bleiben.',
  choice('Frage tauschen', () => act('swap'), 'btn-gold')));
$('rest').addEventListener('click', () => act('reveal_rest'));

// --- Tisch einrichten --------------------------------------------------------------

function showOffice() {
  const visible = officeOpen || state.phase === 'lobby';
  $('office').hidden = !visible;
  $('stage').inert = visible;
  $('office-open').hidden = visible;
  $('office-close').hidden = state.phase === 'lobby';
}
$('office-open').addEventListener('click', () => { officeOpen = true; showOffice(); $('office').scrollTop = 0; });
$('office-close').addEventListener('click', () => { officeOpen = false; showOffice(); });

$('add').addEventListener('submit', async (event) => {
  event.preventDefault();
  const input = event.target.elements.name;
  if (input.value.trim() && await act('add', { name: input.value })) input.value = '';
  input.focus();
});

const GRIP = '<svg viewBox="0 0 12 20" aria-hidden="true"><circle cx="3" cy="3" r="1.700"/><circle cx="9" cy="3" r="1.700"/><circle cx="3" cy="10" r="1.700"/><circle cx="9" cy="10" r="1.700"/><circle cx="3" cy="17" r="1.700"/><circle cx="9" cy="17" r="1.700"/></svg>';

function renderRoster() {
  if (dragging) return;
  const focused = document.activeElement?.closest?.('#roster li')?.dataset.id;
  $('roster').replaceChildren(...state.players.map((player) => {
    const row = el('li', player.out ? 'out' : '');
    row.dataset.id = player.id;
    const grip = el('button', 'grip');
    grip.type = 'button';
    grip.innerHTML = GRIP;
    grip.setAttribute('aria-label', `${player.name} umsetzen, Pfeiltasten hoch und runter`);
    grip.addEventListener('pointerdown', (event) => startDrag(event, row));
    grip.addEventListener('keydown', (event) => {
      const step = { ArrowUp: -1, ArrowDown: 1 }[event.key];
      if (!step) return;
      event.preventDefault();
      const ids = state.players.map((p) => p.id);
      const from = ids.indexOf(player.id);
      const to = from + step;
      if (to < 0 || to >= ids.length) return;
      ids.splice(to, 0, ids.splice(from, 1)[0]);
      act('order', { ids });
    });
    const who = el('button', 'who', player.name);
    who.type = 'button';
    who.append(el('small', '', player.out ? 'ausgeschieden' : player.id === state.me?.id ? 'an diesem Gerät'
      : player.phone ? 'mit Handy' : 'ohne Handy'));
    who.addEventListener('click', () => openSeat(player.id));
    row.append(grip, who, ...player.roles.map((role) => el('span', 'mini', role)));
    return row;
  }));
  if (focused) $('roster').querySelector(`[data-id="${focused}"] .grip`)?.focus();
}

function startDrag(event, row) {
  event.preventDefault();
  dragging = true;
  row.classList.add('dragging');
  const grip = event.currentTarget;
  grip.setPointerCapture(event.pointerId);
  let origin = event.clientY;
  const move = ({ clientY }) => {
    const before = row.previousElementSibling;
    const after = row.nextElementSibling;
    const top = row.offsetTop;
    if (before && clientY - origin < -before.offsetHeight / 2 - 4) before.before(row);
    else if (after && clientY - origin > after.offsetHeight / 2 + 4) after.after(row);
    origin += row.offsetTop - top;
    row.style.translate = `0 ${clientY - origin}px`;
  };
  const end = () => {
    grip.removeEventListener('pointermove', move);
    row.classList.remove('dragging');
    row.style.translate = '';
    dragging = false;
    const ids = [...$('roster').children].map((item) => item.dataset.id);
    if (ids.join() !== state.players.map((p) => p.id).join()) act('order', { ids }).then((ok) => ok || renderRoster());
    else renderRoster();
  };
  grip.addEventListener('pointermove', move);
  grip.addEventListener('lostpointercapture', end, { once: true });
}

const settings = $('settings');
const checked = (name) => [...settings.elements[name]].filter((box) => box.checked).map((box) => box.value);

function renderSettings() {
  const { categories, difficulties, blind_mode, blind_base, blind_interval } = state.host.settings;
  for (const box of settings.elements.categories) box.checked = !categories.length || categories.includes(box.value);
  for (const box of settings.elements.difficulties) box.checked = difficulties.includes(Number(box.value));
  settings.elements.blind_mode.value = blind_mode;
  if (document.activeElement !== settings.elements.blind_base) settings.elements.blind_base.value = blind_base;
  if (document.activeElement !== settings.elements.blind_interval) settings.elements.blind_interval.value = blind_interval;
  $('interval').hidden = blind_mode === 'off';
  $('interval').querySelector('span').textContent = blind_mode === 'hands' ? 'Hände je Stufe' : 'Minuten je Stufe';
  $('ladder').textContent = `Small Blinds: ${LADDER.map((step) => formatNumber(step * blind_base)).join(', ')}. Der Big Blind ist immer doppelt so hoch.`;
  $('level').hidden = state.phase === 'lobby';
  $('clock').hidden = blind_mode !== 'time';
  $('clock').textContent = state.blinds.running ? 'Uhr anhalten' : 'Uhr weiterlaufen lassen';
  const total = [...settings.elements.categories].filter((box) => box.checked).reduce((sum, box) => {
    const counts = JSON.parse(box.dataset.counts);
    return sum + difficulties.reduce((part, level) => part + counts[level], 0);
  }, 0);
  $('question-count').textContent = `${formatNumber(total)} Fragen in der Auswahl.`;
}

settings.addEventListener('submit', (event) => event.preventDefault());
settings.addEventListener('change', async ({ target }) => {
  let data;
  if (target.name === 'categories') {
    data = { categories: checked('categories') };
    if (!data.categories.length) { toast('Mindestens eine Kategorie muss dabei sein.'); renderSettings(); return; }
  } else if (target.name === 'difficulties') data = { difficulties: checked('difficulties').map(Number) };
  else data = { [target.name]: target.value };
  if (!await act('settings', data)) renderSettings();
});
settings.addEventListener('click', ({ target }) => {
  if (target.dataset.level) act('level', { up: target.dataset.level === 'up' });
});
$('clock').addEventListener('click', () => act('clock', { run: !state.blinds.running }));

let soundOn = false;
$('sound').addEventListener('click', () => {
  soundOn = !soundOn;
  setSound(soundOn);
  $('sound').textContent = soundOn ? 'Ton am Tablet aus' : 'Ton am Tablet an';
  if (soundOn) play('chip');
});
$('handover').addEventListener('click', () => {
  const image = el('img');
  image.src = `/qr/${code}.svg?fuer=leitung`;
  image.alt = 'QR-Code zum Übergeben der Spielleitung';
  openSheet('Leitung übergeben', 'Mit dem anderen Gerät scannen. Beide können den Tisch dann steuern.', image);
});
$('flag').addEventListener('click', async () => {
  if (await act('flag')) toast('Gemeldet. Du findest die Frage in der Fragenverwaltung.');
});
function confirmFinish() {
  openSheet('Partie beenden?', 'Danach seht ihr, wer wie viele Pötte gewonnen hat.',
    choice('Partie beenden', () => { officeOpen = false; act('finish'); }, 'btn-red'));
}
$('finish').addEventListener('click', confirmFinish);

// --- Zustand -------------------------------------------------------------------------

keepAwake();
const reconnect = connect(code, 'host', (next) => {
  const previous = state;
  state = next;
  showOffice();
  table.render(state);
  renderMine();
  renderRoster();
  renderSettings();
  const { host, phase } = state;
  const alone = phase === 'showdown' && !host.ready;
  $('next').textContent = alone ? 'Partie beenden' : host.next;
  $('next').classList.toggle('btn-gold', true);
  $('notice').textContent = host.missing.length
    ? `Es ${host.missing.length === 1 ? 'fehlt' : 'fehlen'} noch: ${host.missing.join(', ')}` : host.notice;
  $('swap').hidden = !host.can_swap;
  $('rest').hidden = !host.can_reveal_rest;
  $('flag').hidden = !state.cards;
  $('finish').hidden = ['lobby', 'finished'].includes(phase);
  playChange(previous, state);
});
