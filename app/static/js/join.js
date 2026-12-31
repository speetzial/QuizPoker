import { send } from './live.js';

const { code } = document.body.dataset;
const form = document.getElementById('join');
const error = form.querySelector('.error');

async function join(data) {
  error.hidden = true;
  try {
    await send(`/api/${code}/join`, data);
    location.reload();
  } catch (problem) {
    error.textContent = problem.message;
    error.hidden = false;
    error.scrollIntoView({ block: 'center' });
  }
}

form.addEventListener('submit', (event) => {
  event.preventDefault();
  join({ name: form.elements.name.value });
});
for (const button of document.querySelectorAll('[data-claim]')) {
  button.addEventListener('click', () => join({ claim: button.dataset.claim }));
}
