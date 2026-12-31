// Die eigene Schätzung: liegt verdeckt und zeigt sich nur, solange man hält.

export function fillHole(card, me, cards) {
  const [value, unit, diff] = card.querySelectorAll('.face > *');
  value.textContent = me.estimate ?? '';
  value.style.setProperty('--length', me.estimate?.length || 1);
  unit.textContent = cards?.question.unit ?? '';
  diff.textContent = me.diff ?? '';
}

export function holdToPeek(card) {
  const show = (on) => card.classList.toggle('peek', on);
  card.addEventListener('pointerdown', () => show(true));
  for (const event of ['pointerup', 'pointercancel', 'pointerleave', 'blur']) card.addEventListener(event, () => show(false));
  card.addEventListener('contextmenu', (event) => event.preventDefault());
  card.addEventListener('keydown', (event) => { if (event.key === ' ' || event.key === 'Enter') { event.preventDefault(); show(true); } });
  card.addEventListener('keyup', () => show(false));
}
