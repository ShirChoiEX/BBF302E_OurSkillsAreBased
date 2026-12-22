// Send chat messages without reloading the page. If this script does not run, the form submits normally.
// Search results and older history pages have no data-send-in-place: sending there opens the latest messages.
const form = document.querySelector('[data-send-in-place]');

if (form) {
  const thread = document.querySelector('.msg-thread');
  const box = form.elements.message_text;
  const button = form.querySelector('button');
  const problem = form.querySelector('.msg-error');
  let sending = false;

  function showProblem(text) {
    problem.textContent = text;
    problem.hidden = !text;
    if (text) form.scrollIntoView({ block: 'nearest' });
  }

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    if (sending) return;
    const text = box.value;
    const bubbles = thread.querySelectorAll('[data-message-id]');
    const data = new FormData(form);
    data.set('after_id', bubbles.length ? bubbles[bubbles.length - 1].dataset.messageId : '');
    sending = true;
    button.disabled = true;
    showProblem('');
    try {
      const response = await fetch(form.action, {
        method: 'POST', body: data, headers: { Accept: 'application/json' },
      });
      if (response.redirected) {
        showProblem('You are signed out. Copy your message, then sign in again to send it.');
        return;
      }
      const reply = await response.json().catch(() => ({}));
      if (!response.ok) {
        showProblem(reply.error || 'Your message was not sent. Please try again.');
        return;
      }
      thread.querySelector('.msg-empty')?.remove();
      document.getElementById('latest')?.removeAttribute('id');
      thread.insertAdjacentHTML('beforeend', reply.html);
      if (box.value === text) box.value = '';  // keep anything typed while sending
      form.scrollIntoView({ block: 'nearest' });
    } catch {
      showProblem('Could not reach the site. Check your connection before sending again.');
    } finally {
      sending = false;
      button.disabled = false;
      box.focus({ preventScroll: true });
    }
  });
}
