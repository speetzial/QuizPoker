// Zeichnet den Tisch für Fernseher und Tablet.

import { el, formatNumber, icon } from './live.js';

const CARDS = [
  { id: 'question', index: 'Q', suit: 'spade', title: 'Frage' },
  { id: 'hint1', index: '1', suit: 'heart', title: 'Hinweis 1', red: true },
  { id: 'hint2', index: '2', suit: 'club', title: 'Hinweis 2' },
  { id: 'solution', index: 'A', suit: 'diamond', title: 'Lösung', red: true },
];
const ROLE_TITLES = { D: 'Dealer', SB: 'Small Blind', BB: 'Big Blind' };

export class Table {
  /** @param {{onSeat?: (player) => void, onCard?: (id) => void, code: string, joinLabel: string}} options */
  constructor(wrap, options) {
    this.wrap = wrap;
    this.options = options;
    this.stage = el('div', 'stage');
    this.stage.innerHTML = `
      <div class="table-top"><div class="table-felt felt"></div></div>
      <div class="corner corner-tl">QuizPoker</div>
      <div class="corner corner-tr"></div>
      <div class="corner corner-bl"></div>
      <div class="seats"></div>
      <div class="prompt" aria-live="polite"><h1></h1><p></p></div>
      <div class="cards"></div>
      <div class="center-panel" hidden></div>
      <div class="blinds"><div class="amount"></div><div class="clock"></div></div>`;
    wrap.append(this.stage);
    this.$ = (selector) => this.stage.querySelector(selector);
    this.seats = new Map();
    this.cards = Object.fromEntries(CARDS.map((card, i) => [card.id, this.buildCard(card, i)]));
    this.ledger = el('div', 'ledger');
    this.ledger.hidden = true;
    this.cards.question.after(this.ledger);
    this.hand = null;
    new ResizeObserver(() => this.resize()).observe(wrap);
    this.resize();
    setInterval(() => this.tick(), 500);
  }

  resize() {
    const { clientWidth: width, clientHeight: height } = this.wrap;
    if (!width || !height) return;
    const ratio = width / height;
    this.tall = ratio < 1.15;
    this.stage.classList.toggle('tall', this.tall);
    this.stage.classList.toggle('felt', this.tall);
    this.units = Math.min(Math.max(90 * ratio, 136), 164);
    const unit = this.tall ? width / 100 : Math.min(width / this.units, height / 90);
    this.stage.style.setProperty('--u', `${unit}px`);
    this.stage.style.setProperty('--w', this.units);
    this.stage.style.setProperty('--c', Math.min((this.units - 46) / 102, 1.03));
    if (this.state) this.placeSeats(this.state.players.filter((p) => !p.out));
  }

  buildCard({ id, index, suit, title, red }, position) {
    const card = el(this.options.onCard ? 'button' : 'div', `card${red ? ' red' : ''}`);
    card.dataset.card = id;
    card.style.setProperty('--i', position);
    if (this.options.onCard) {
      card.type = 'button';
      card.style.cssText += 'border:0;background:none;padding:0;text-align:inherit';
      card.addEventListener('click', () => card.classList.contains('open') && this.options.onCard(id));
    }
    const corner = (extra = '') => {
      const node = el('span', `index${extra}`, index);
      node.append(icon(suit));
      return node;
    };
    const front = el('div', 'card-front');
    const head = el('div', 'card-head');
    head.append(corner(), el('div', 'card-title', title));
    const foot = el('div', 'card-foot');
    foot.append(el('p'), corner(' flip'));
    front.append(head, el('div', 'card-body'), foot);
    const back = el('div', 'card-back');
    back.append(el('span', '', title));
    const inner = el('div', 'card-inner');
    inner.append(front, back);
    card.append(inner);
    this.$('.cards').append(card);
    return card;
  }

  render(state) {
    const newHand = state.cards && state.hand !== this.hand;
    this.state = state;
    this.received = performance.now();
    this.stage.dataset.phase = state.phase;

    const active = Boolean(state.cards);
    for (const selector of ['.prompt', '.cards', '.blinds']) this.$(selector).hidden = !active;
    this.$('.center-panel').hidden = active;
    this.$('.corner-bl').textContent = active ? `Hand ${state.hand}` : '';
    const corner = this.$('.corner-tr');
    corner.replaceChildren(document.createTextNode('Tisch '), el('b', '', state.code));

    this.renderSeats(state);
    if (active) {
      this.$('.prompt h1').textContent = state.prompt.title;
      this.$('.prompt p').textContent = state.prompt.detail;
      if (newHand) this.deal(state);
      this.renderCards(state);
      this.renderLedger(state);
      this.renderBlinds(state.blinds);
      this.tick();
    } else if (state.phase === 'lobby') {
      this.renderLobby(state);
    } else {
      this.renderFinish(state);
    }
    this.hand = active ? state.hand : null;
  }

  // Neue Hand: Karten kommen vom Dealer und liegen erst einmal verdeckt.
  deal(state) {
    const dealer = this.seats.get(state.players.find((p) => p.roles.includes('D'))?.id);
    const box = this.$('.cards').getBoundingClientRect();
    const from = dealer?.getBoundingClientRect();
    for (const card of Object.values(this.cards)) {
      card.classList.remove('enter', 'open');
      if (from && !this.tall) {
        card.style.setProperty('--dx', `${from.left + from.width / 2 - box.left - box.width / 2}px`);
        card.style.setProperty('--dy', `${from.top + from.height / 2 - box.top - box.height / 2}px`);
      }
      void card.offsetWidth; // Animation neu starten
      card.classList.add('enter');
    }
    this.flipAfter = performance.now() + (this.hand === null && state.phase !== 'question' ? 0 : 900);
  }

  renderCards(state) {
    const wait = Math.max((this.flipAfter ?? 0) - performance.now(), 0);
    for (const { id } of CARDS) {
      const data = state.cards[id];
      const card = this.cards[id];
      card.classList.toggle('current', id === state.phase || (state.phase === 'showdown' && id === 'solution'));
      card.disabled = !data.open;
      if (data.open) this.fillCard(id, card, data);
      const flip = () => card.classList.toggle('open', this.state.cards?.[id].open ?? false);
      if (wait && id === 'question') setTimeout(flip, wait); else flip();
    }
  }

  fillCard(id, card, data) {
    const key = JSON.stringify(data);
    if (card.dataset.key === key) return;
    card.dataset.key = key;
    fillCardFace(card, id, data);
  }

  renderLedger(state) {
    const ranking = state.result?.ranking ?? [];
    this.stage.classList.toggle('ranked', ranking.length > 0);
    this.ledger.hidden = !ranking.length;
    const key = JSON.stringify([state.hand, ranking]);
    if (this.ledger.dataset.key === key) return;
    this.ledger.dataset.key = key;
    this.ledger.classList.toggle('dense', ranking.length > 6);
    this.ledger.replaceChildren(...ranking.map((entry, i) => {
      const row = el('div', `ledger-row${entry.rank === 1 ? ' best' : ''}`);
      row.style.setProperty('--i', Math.min(ranking.length - 1 - i, 6)); // schlechteste zuerst
      const value = el('span', 'ledger-value', entry.text);
      value.append(el('small', '', entry.diff));
      row.append(el('span', 'ledger-rank', `${entry.rank}.`), el('span', 'ledger-name', entry.name), value);
      return row;
    }));
  }

  renderSeats(state) {
    const visible = state.players.filter((p) => !p.out || p.playing);
    const ids = new Set(visible.map((p) => p.id));
    for (const [id, seat] of this.seats) {
      if (!ids.has(id)) { seat.remove(); this.seats.delete(id); }
    }
    for (const player of visible) {
      let seat = this.seats.get(player.id);
      if (!seat) {
        seat = el(this.options.onSeat ? 'button' : 'div', 'seat');
        seat.append(el('span', 'seat-card'), el('span', 'seat-name'), el('span', 'discs'));
        if (this.options.onSeat) {
          seat.type = 'button';
          seat.addEventListener('click', () => this.options.onSeat(player.id));
        }
        this.seats.set(player.id, seat);
      }
      this.$('.seats').append(seat);
      const waiting = Boolean(state.cards) && !player.playing;
      seat.className = 'seat';
      seat.classList.toggle('has-card', player.estimated && !player.folded);
      seat.classList.toggle('folded', player.folded);
      seat.classList.toggle('waiting', waiting);
      seat.classList.toggle('starts', player.starts);
      seat.classList.toggle('winner', player.winner);
      seat.querySelector('.seat-card').hidden = !state.cards || waiting;

      const name = seat.querySelector('.seat-name');
      const status = player.folded ? 'passt' : waiting ? 'ab nächster Hand'
        : player.winner ? 'gewinnt' : player.starts ? 'beginnt' : '';
      name.style.setProperty('--length', player.name.length);
      name.replaceChildren(document.createTextNode(player.name));
      if (status) name.append(el('small', '', status));

      const discs = seat.querySelector('.discs');
      if (discs.dataset.key !== player.roles.join()) {
        discs.dataset.key = player.roles.join();
        discs.replaceChildren(...player.roles.map((role) => {
          const disc = el('span', `disc disc-${role}`, role);
          disc.title = ROLE_TITLES[role];
          return disc;
        }));
      }
    }
    this.placeSeats(visible);
  }

  // Verteilt die Plätze in gleichen Abständen auf dem Holzrand, im
  // Uhrzeigersinn und von unten in der Mitte aus.
  placeSeats(players) {
    if (this.tall || !players.length) return;
    const [inset, radius] = [6.2, 33];
    const middle = this.units / 2;
    const straight = middle - 5.7 - radius; // halbe gerade Strecke oben und unten
    const upright = 45 - inset - radius; // halbe gerade Strecke an den Seiten
    const arc = (radius * Math.PI) / 2;
    // Ein Viertel des Randes: von der Mitte einer Längsseite zur Mitte einer Schmalseite.
    const quarter = straight + arc + upright;
    const point = (distance) => {
      if (distance <= straight) return [distance, upright + radius];
      if (distance <= straight + arc) {
        const angle = (distance - straight) / radius;
        return [straight + radius * Math.sin(angle), upright + radius * Math.cos(angle)];
      }
      return [straight + radius, quarter - distance];
    };
    players.forEach((player, i) => {
      const position = (i / players.length) * 4 * quarter;
      const side = Math.floor(position / quarter);
      const rest = position - side * quarter;
      const [dx, dy] = point(side % 2 ? quarter - rest : rest);
      const x = middle + (side < 2 ? -dx : dx);
      const y = 45 + (side === 0 || side === 3 ? dy : -dy);
      const seat = this.seats.get(player.id);
      if (!seat) return;
      seat.classList.toggle('upper', y < 44); // Knöpfe liegen immer auf der Filzseite
      seat.style.left = `calc(${Math.min(Math.max(x, 11.5), this.units - 11.5).toFixed(2)} * var(--u))`;
      seat.style.top = `calc(${y.toFixed(2)} * var(--u))`;
    });
  }

  renderBlinds(blinds) {
    const amount = this.$('.blinds .amount');
    amount.replaceChildren(el('small', '', 'Blinds'),
      document.createTextNode(`${formatNumber(blinds.small)} / ${formatNumber(blinds.big)}`));
  }

  tick() {
    const blinds = this.state?.blinds;
    if (!this.state?.cards) return;
    const clock = this.$('.blinds .clock');
    const next = blinds.next_small && `${formatNumber(blinds.next_small)} / ${formatNumber(blinds.next_small * 2)}`;
    clock.hidden = !next || blinds.mode === 'off';
    if (clock.hidden) return;
    let text;
    let due = blinds.due;
    if (blinds.mode === 'time') {
      const seconds = this.remaining();
      due = due || seconds <= 0;
      text = `in ${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, '0')}`;
      if (!blinds.running) text = 'Uhr steht';
    } else {
      text = blinds.hands_left === 1 ? 'nach 1 weiteren Hand' : `nach ${blinds.hands_left} weiteren Händen`;
      due = blinds.hands_left === 0;
    }
    if (due) text = 'ab der nächsten Hand';
    if (due && !clock.classList.contains('due')) this.options.onBlindsDue?.();
    clock.classList.toggle('due', due);
    clock.replaceChildren(document.createTextNode(`${next} `), el('b', '', text));
  }

  remaining() {
    const { remaining, running } = this.state.blinds;
    return Math.max(remaining - (running ? (performance.now() - this.received) / 1000 : 0), 0);
  }

  renderLobby(state) {
    const panel = this.$('.center-panel');
    if (panel.dataset.view !== 'lobby') {
      panel.dataset.view = 'lobby';
      const qr = el('div', 'qr');
      const image = el('img');
      image.src = `/qr/${this.options.code}.svg`;
      image.alt = 'QR-Code zum Mitspielen';
      qr.append(image);
      const text = el('div');
      text.append(el('h1', '', 'Handy raus, Platz nehmen'), el('div', 'code', this.options.code),
        el('p', 'link', this.options.joinLabel), el('p', 'count'));
      panel.replaceChildren(qr, text);
    }
    panel.querySelector('.count').textContent = state.prompt.detail;
  }

  renderFinish(state) {
    const panel = this.$('.center-panel');
    panel.dataset.view = 'finish';
    const podium = el('div', 'podium');
    podium.append(el('h1', '', 'Gewonnene Pötte'));
    const ranked = [...state.players].sort((x, y) => y.pots - x.pots);
    ranked.slice(0, 6).forEach((player, i) => {
      const row = el('div', `ledger-row${player.pots && player.pots === ranked[0].pots ? ' best' : ''}`);
      row.style.setProperty('--i', Math.min(ranked.length, 6) - 1 - i);
      const rank = 1 + ranked.filter((other) => other.pots > player.pots).length;
      row.append(el('span', 'ledger-rank', `${rank}.`), el('span', 'ledger-name', player.name),
        el('span', 'ledger-value', String(player.pots)));
      podium.append(row);
    });
    panel.replaceChildren(podium);
  }
}

export function fillCardFace(card, id, data) {
  const body = card.querySelector('.card-body');
  const title = card.querySelector('.card-title');
  if (id === 'question') {
    title.replaceChildren(document.createTextNode('Frage'), el('small', '', `${data.category}, ${data.difficulty}`));
  }
  if (id === 'solution') {
    const value = el('div', 'solution-value', data.value);
    const parts = [value];
    if (data.unit) parts.push(el('div', 'solution-unit', data.unit));
    if (data.full) parts.push(el('div', 'solution-full', data.full));
    if (data.note) parts.push(el('div', 'solution-note', data.note));
    body.replaceChildren(...parts);
    card.querySelector('.card-foot p').textContent =
      [data.source, data.as_of && `Stand ${data.as_of}`].filter(Boolean).join(', ');
  } else {
    body.textContent = data.text;
  }
  fitCard(card);
}

// Passt die Schrift an die Karte an. Läuft noch einmal, sobald die Webschrift
// geladen ist, denn sie ist breiter als die Ersatzschrift.
function fitCard(card) {
  const body = card.querySelector('.card-body');
  const tooBig = () => body.scrollHeight > body.clientHeight + 1 || body.scrollWidth > body.clientWidth + 1;
  const value = body.querySelector('.solution-value');
  if (value) {
    shrink(value, 24, 8, () => value.scrollWidth > value.clientWidth + 1);
    const note = body.querySelector('.solution-note');
    if (note) shrink(note, 6.4, 4.4, tooBig);
  } else if (body.textContent) {
    // Erst kleiner werden, nur im Notfall Wörter trennen.
    body.classList.remove('hyphenate');
    shrink(body, 12.5, 7.8, tooBig);
    if (tooBig()) {
      body.classList.add('hyphenate');
      shrink(body, 10.5, 6, tooBig);
    }
  }
}

document.fonts?.addEventListener('loadingdone', () => {
  document.querySelectorAll('.card').forEach((card) => { if (card.querySelector('.card-body')) fitCard(card); });
});

// Schriftgröße in Kartenbreiten (cqi). Passt sie einmal, passt sie in jeder Größe.
function shrink(node, max, min, overflows) {
  let size = max;
  const apply = () => { node.style.fontSize = `${size}cqi`; };
  apply();
  while (size > min && overflows()) { size -= 0.4; apply(); }
}
