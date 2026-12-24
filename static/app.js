// The calendar link lives in localStorage only. Storage can be blocked, so guard it.
const store = {
  get: () => { try { return localStorage.getItem('feed') || ''; } catch { return ''; } },
  set: v => { try { localStorage.setItem('feed', v); } catch {} },
  clear: () => { try { localStorage.removeItem('feed'); } catch {} },
};

const load = document.getElementById('load');
if (load) {
  const feed = document.getElementById('feed');
  feed.value = store.get();
  load.addEventListener('submit', () => store.set(feed.value));
  document.getElementById('forget').addEventListener('click', () => {
    store.clear();
    location.href = '/app';
  });
  if (load.dataset.auto && feed.value) load.requestSubmit();
}

// Show due times in the visitor's own time zone. All-day items stay as dates.
for (const t of document.querySelectorAll('time[data-local]')) {
  t.textContent = new Date(t.dateTime).toLocaleString([], {
    weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit',
  });
}

document.addEventListener('submit', async e => {
  const form = e.target;
  if (!form.matches('.find')) return;
  e.preventDefault();
  const out = form.nextElementSibling;
  const button = form.querySelector('button');
  button.disabled = true;
  out.textContent = 'Searching…';
  try {
    const r = await fetch('/videos', { method: 'POST', body: new URLSearchParams(new FormData(form)) });
    if (r.ok || r.status === 429) out.innerHTML = await r.text();
    else out.textContent = 'The search failed. Try again in a minute.';
  } catch {
    out.textContent = 'No connection. Check your internet and try again.';
  } finally {
    button.disabled = false;
  }
});

if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {});
