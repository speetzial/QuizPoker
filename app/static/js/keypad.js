// Zahlenfeld für Schätzungen. Zeigt deutsches Format, liefert "1250000" oder "3.5".

import { el, formatNumber } from './live.js';

const KEYS = ['1', '2', '3', '4', '5', '6', '7', '8', '9', ',', '0', 'back'];
const MAX_DIGITS = 15;

export class Keypad {
  constructor(root, onChange) {
    this.root = root;
    this.onChange = onChange;
    this.raw = '';
    this.year = false;
    root.classList.add('keypad');
    root.replaceChildren(...KEYS.map((key) => {
      const button = el('button', 'key', key === 'back' ? '' : key);
      button.type = 'button';
      if (key === 'back') {
        button.setAttribute('aria-label', 'Löschen');
        button.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"><path d="M8.500 5H21v14H8.500L2.500 12Z"/><path d="m11.500 9 6 6m0-6-6 6"/></svg>';
      }
      if (key === ',') button.setAttribute('aria-label', 'Komma');
      button.addEventListener('click', () => this.press(key));
      return button;
    }));
    const zeros = el('button', 'key key-wide', '000');
    zeros.type = 'button';
    zeros.addEventListener('click', () => { for (let i = 0; i < 3; i += 1) this.press('0'); });
    root.append(zeros);
    document.addEventListener('keydown', (event) => {
      if (!root.offsetParent || event.target.matches('input, textarea, select')) return;
      if (/^\d$/.test(event.key)) this.press(event.key);
      if (event.key === ',' || event.key === '.') this.press(',');
      if (event.key === 'Backspace') this.press('back');
    });
  }

  reset(kind) {
    this.raw = '';
    this.year = kind === 'year';
    this.root.querySelector('[aria-label="Komma"]').disabled = this.year;
    this.onChange();
  }

  press(key) {
    const [whole, decimals] = this.raw.split('.');
    if (key === 'back') this.raw = this.raw.slice(0, -1);
    else if (key === ',') { if (!this.year && decimals === undefined) this.raw = `${whole || '0'}.`; }
    else if (decimals !== undefined) { if (decimals.length < 2) this.raw += key; }
    else if (whole === '0') this.raw = key;
    else if (whole.length < MAX_DIGITS && !(whole === '' && key === '0' && this.year)) this.raw += key;
    this.onChange();
  }

  get value() { return this.raw.replace(/\.$/, ''); }

  get text() {
    if (!this.raw) return '';
    const [whole, decimals] = this.raw.split('.');
    return (this.year ? whole : formatNumber(Number(whole))) + (decimals === undefined ? '' : `,${decimals}`);
  }

  /** Ausgeschriebene Größenordnung, damit niemand eine Null zu viel tippt. */
  get words() {
    const number = Number(this.value);
    for (const [limit, label] of [[1e12, 'Billionen'], [1e9, 'Milliarden'], [1e6, 'Millionen']]) {
      if (!this.year && number >= limit) return `rund ${formatNumber(Math.round((number / limit) * 100) / 100)} ${label}`;
    }
    return '';
  }
}
