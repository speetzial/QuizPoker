// Verbindung zum Tisch: Server-Sent Events, bei Problemen regelmäßiges Nachfragen.

const SILENCE = 40_000; // der Server meldet sich spätestens alle 15 Sekunden
const POLL = 1_500;

export function connect(code, role, onState) {
  const base = `/api/${code}`;
  let source = null;
  let version = -1;
  let lastSign = Date.now();
  let failures = 0;
  let pollTimer = null;

  const banner = document.createElement('div');
  banner.className = 'offline';
  banner.setAttribute('role', 'status');
  banner.textContent = 'Verbindung weg, neuer Versuch läuft';
  banner.hidden = true;
  document.body.append(banner);

  function receive(state) {
    lastSign = Date.now();
    failures = 0;
    banner.hidden = true;
    if (state.version === version) return;
    version = state.version;
    onState(state);
  }

  function open() {
    source?.close();
    source = new EventSource(`${base}/stream?als=${role}`);
    lastSign = Date.now();
    source.onmessage = (event) => { stopPolling(); receive(JSON.parse(event.data)); };
    source.addEventListener('da', () => { lastSign = Date.now(); banner.hidden = true; });
    source.addEventListener('weg', () => location.reload());
    source.onerror = () => {
      failures += 1;
      if (failures > 1 || source.readyState === EventSource.CLOSED) startPolling();
    };
  }

  function startPolling() {
    if (pollTimer) return;
    source?.close();
    let rounds = 0;
    pollTimer = setInterval(async () => {
      await refresh();
      rounds += 1;
      if (rounds % 20 === 0) { stopPolling(); open(); }
    }, POLL);
  }

  function stopPolling() {
    clearInterval(pollTimer);
    pollTimer = null;
  }

  async function refresh() {
    try {
      const response = await fetch(`${base}/state?als=${role}`);
      if (response.status === 403 || response.status === 404) { location.reload(); return; }
      if (!response.ok) throw new Error(response.status);
      receive(await response.json());
    } catch {
      banner.hidden = false;
    }
  }

  setInterval(() => {
    if (!pollTimer && Date.now() - lastSign > SILENCE) { refresh(); open(); }
  }, 5_000);
  // Handys kappen die Verbindung im Ruhezustand.
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) { refresh(); if (!pollTimer) open(); }
  });

  refresh();
  open();

  /** Neu verbinden, wenn das Gerät einen Platz bekommen oder abgegeben hat. */
  return () => {
    version = -1;
    refresh();
    if (!pollTimer) open();
  };
}

export async function send(path, data) {
  let response;
  try {
    response = await fetch(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    });
  } catch {
    throw new Error('Keine Verbindung zum Tisch.');
  }
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(result.error || 'Das hat nicht geklappt.');
  return result;
}

let toastTimer;
export function toast(message) {
  let element = document.querySelector('.toast');
  if (!element) {
    element = document.createElement('div');
    element.className = 'toast';
    element.setAttribute('role', 'status');
    document.body.append(element);
  }
  // In einem offenen Dialog läge die Meldung sonst dahinter.
  (document.querySelector('dialog[open]') ?? document.body).append(element);
  element.textContent = message;
  requestAnimationFrame(() => element.classList.add('show'));
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => element.classList.remove('show'), 3500);
}

export async function keepAwake() {
  const request = () => navigator.wakeLock?.request('screen').catch(() => {});
  document.addEventListener('visibilitychange', () => { if (!document.hidden) request(); });
  document.addEventListener('pointerdown', request, { once: true });
  request();
}

export function el(tag, className = '', text = '') {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== '') node.textContent = text;
  return node;
}

export function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('aria-hidden', 'true');
  const use = document.createElementNS('http://www.w3.org/2000/svg', 'use');
  use.setAttribute('href', `#${name}`);
  svg.append(use);
  return svg;
}

export const formatNumber = (value) => new Intl.NumberFormat('de-DE').format(value);
