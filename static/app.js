// The calendar link lives in localStorage only. Storage can be blocked, so guard it.
const store = {
  get: () => { try { return localStorage.getItem('feed') || ''; } catch { return ''; } },
  set: v => { try { localStorage.setItem('feed', v); } catch {} },
  clear: () => { try { localStorage.removeItem('feed'); } catch {} },
};

// Random ID for anonymous weekly counts. None if the visitor opted out.
const visitor = () => {
  try {
    if (navigator.globalPrivacyControl || localStorage.getItem('nocount')) return '';
    let id = localStorage.getItem('visitor');
    if (!id) localStorage.setItem('visitor', id = crypto.randomUUID());
    return id;
  } catch { return ''; }
};
const nocount = document.getElementById('nocount');
if (nocount) {
  try { nocount.checked = !!localStorage.getItem('nocount') || !!navigator.globalPrivacyControl; } catch {}
  nocount.addEventListener('change', () => {
    try {
      if (nocount.checked) { localStorage.setItem('nocount', '1'); localStorage.removeItem('visitor'); }
      else localStorage.removeItem('nocount');
    } catch {}
  });
}

const load = document.getElementById('load');
if (load) {
  const feed = document.getElementById('feed');
  feed.value = store.get();
  load.addEventListener('submit', () => store.set(feed.value));
  load.addEventListener('formdata', e => e.formData.set('visitor', visitor()));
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

// Flag anything due within three days.
for (const t of document.querySelectorAll('time[data-local]')) {
  const hours = (new Date(t.dateTime) - Date.now()) / 36e5;
  if (hours < 0 || hours > 72) continue;
  const tag = document.createElement('span');
  tag.className = 'soon';
  tag.textContent = hours < 24 ? 'in under a day' : `in ${Math.round(hours / 24)} days`.replace('in 1 days', 'in 1 day');
  t.after(tag);
}

document.addEventListener('submit', async e => {
  const form = e.target;
  if (!form.matches('.find')) return;
  e.preventDefault();
  const out = form.nextElementSibling;
  const button = form.querySelector('button');
  button.disabled = true;
  out.innerHTML = '<span class="sr">Searching for videos</span><div class="wait"></div>';
  const body = new URLSearchParams(new FormData(form));
  if (location.pathname !== '/demo') body.set('visitor', visitor());
  try {
    const r = await fetch('/videos', { method: 'POST', body });
    if (r.ok || r.status === 429) out.innerHTML = await r.text();
    else out.textContent = 'The search failed. Try again in a minute.';
  } catch {
    out.textContent = 'No connection. Check your internet and try again.';
  } finally {
    button.disabled = false;
    if (document.activeElement === document.body) button.focus({ preventScroll: true });
  }
});

document.addEventListener('click', async e => {
  const button = e.target.closest('.vote button');
  if (!button) return;
  const box = button.parentElement;
  const say = box.querySelector('span');
  const { query, moment, position } = box.dataset;
  box.querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', b === button));
  const body = new URLSearchParams({ query, moment, position, helpful: button.value, visitor: visitor() });
  const r = await fetch('/vote', { method: 'POST', body }).catch(() => null);
  if (!r?.ok) button.setAttribute('aria-pressed', false);
  say.setAttribute('role', 'status');
  say.textContent = r?.ok ? 'Thanks, that helps.' : 'Could not save that. Try again.';
});

if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {});
