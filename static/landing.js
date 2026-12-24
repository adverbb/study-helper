const still = matchMedia('(prefers-reduced-motion: reduce)').matches;

// Highlighter strokes draw themselves when they come into view.
const seen = new IntersectionObserver(entries => {
  for (const e of entries) if (e.isIntersecting) { e.target.classList.add('in'); seen.unobserve(e.target); }
}, { threshold: 0.8 });
document.querySelectorAll('.sweep').forEach(m => seen.observe(m));

// Example player: the playhead scrubs to the matching chapter.
const EXAMPLES = [
  { length: 2830, hit: 3, chapters: [[0, 'Intro'], [270, 'What a node is'], [665, 'Walking the list'],
    [1180, 'Inserting a node'], [1635, 'Deleting a node'], [2280, 'Practice']] },
  { length: 1920, hit: 3, chapters: [[0, 'Intro'], [190, 'Power rule'], [585, 'Product rule'],
    [1040, 'Chain rule'], [1490, 'Practice']] },
  { length: 3260, hit: 3, chapters: [[0, 'Intro'], [360, 'The cell cycle'], [870, 'Copying DNA'],
    [1785, 'Stages of mitosis'], [2470, 'Meiosis']] },
];
const player = document.getElementById('player');
const find = s => player.querySelector(s);
const [track, names, clock, now, total] = ['.track', '.names', '.clock', '.now', '.total'].map(find);
const picks = [...player.querySelectorAll('.picks button')];
const time = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
let frame, timer, autoplay, position = 0, width = innerWidth;

function show(index, animate = !still) {
  cancelAnimationFrame(frame);
  const { length, hit, chapters } = EXAMPLES[index];
  picks.forEach((b, i) => b.setAttribute('aria-pressed', i === index));
  total.textContent = `${Math.round(length / 60)}-minute`;
  const head = document.createElement('b');
  head.className = 'head';
  const bars = chapters.map(([start], i) => {
    const bar = document.createElement('i');
    bar.style.flexGrow = (chapters[i + 1]?.[0] ?? length) - start;
    if (i === hit) bar.className = 'hit';
    return bar;
  });
  track.replaceChildren(...bars, head);
  const items = chapters.map(([start, label]) => {
    const li = document.createElement('li');
    li.textContent = `${time(start)} ${label}`;
    return li;
  });
  names.replaceChildren(...items);

  const target = chapters[hit][0];
  const from = position * length;
  const place = s => {
    position = s / length;
    clock.textContent = time(s);
    const at = chapters.findLastIndex(([start]) => start <= s);
    const end = chapters[at + 1]?.[0] ?? length;
    const { offsetLeft, offsetWidth } = bars[at];
    head.style.left = `${offsetLeft + offsetWidth * (s - chapters[at][0]) / (end - chapters[at][0])}px`;
    if (now.textContent !== chapters[at][1]) now.textContent = chapters[at][1];
  };
  const land = () => {
    place(target);
    bars[hit].classList.add('lit');
    items[hit].className = 'hit';
  };
  if (!animate) return land();
  const begin = performance.now();
  const step = t => {
    const p = Math.min(1, Math.max(0, (t - begin) / 1500));
    place(from + (target - from) * (1 - (1 - p) ** 4));
    if (p < 1) frame = requestAnimationFrame(step); else land();
  };
  frame = requestAnimationFrame(step);
}

picks.forEach((button, i) => button.addEventListener('click', () => { clearInterval(timer); autoplay?.disconnect(); show(i); }));
let current = 0;
addEventListener('resize', () => {
  if (innerWidth === width) return; // phone address bars change only the height
  width = innerWidth;
  show(picks.findIndex(b => b.getAttribute('aria-pressed') === 'true'), false);
});
show(0, false);
if (!still) {
  // Play each example once when the player appears, then rest on the first.
  autoplay = new IntersectionObserver(([e]) => {
    if (!e.isIntersecting) return;
    autoplay.disconnect();
    position = 0;
    show(0);
    let left = EXAMPLES.length;
    timer = setInterval(() => {
      current = (current + 1) % EXAMPLES.length;
      show(current);
      if (--left === 0) clearInterval(timer);
    }, 3800);
  }, { threshold: 0.4 });
  autoplay.observe(player);
}

// Scroll story: the whole lecture zooms into the one part you need.
const story = document.getElementById('story');
if (!still && innerHeight > 320) {
  story.classList.add('run');
  const update = () => {
    const box = story.getBoundingClientRect();
    const p = Math.min(1, Math.max(0, -box.top / (box.height - innerHeight)));
    story.dataset.step = p < 0.25 ? 0 : p < 0.62 ? 1 : 2;
    const z = Math.min(1, Math.max(0, (p - 0.45) / 0.4));
    story.style.setProperty('--zoom', (z * z * (3 - 2 * z)).toFixed(3));
  };
  addEventListener('scroll', () => requestAnimationFrame(update), { passive: true });
  addEventListener('resize', update);
  update();
}
