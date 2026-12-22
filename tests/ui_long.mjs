// How long the page itself works per action with 3,000 Lines (Python's own time is left out). Run: node tests/ui_long.mjs
import { open, sleep } from './ui_harness.mjs';

const ed = await open();
try {
  await ed.rpc('_long', 3000);
  await ed.js(`openFile(${JSON.stringify(ed.media + '/long.m4a')})`);
  await ed.until('S.view?.lines.length === 3000 && player.readyState >= 2');
  // runs `work` (its page part only) and returns [script and layout, until painted] in ms
  await ed.js(`window.timed = async work => {
    await new Promise(r => requestAnimationFrame(() => setTimeout(r)));
    const t = performance.now(); await work(); document.body.offsetHeight; const a = performance.now() - t;
    await new Promise(r => requestAnimationFrame(() => setTimeout(r)));
    return [Math.round(a), Math.round(performance.now() - t)];
  }`);
  const show = (what, r) => console.log(what.padEnd(34), 'work', String(r[0]).padStart(5), 'ms   painted after', String(r[1]).padStart(5), 'ms');
  show('first drawing', await ed.js(`timed(() => { linesEl.innerHTML = ''; if (typeof drawn !== 'undefined') drawn.clear(); renderAll(); })`));
  for (const n of [0, 1500, 2990]) {
    const id = await ed.js(`lines()[${n}].id`);
    await ed.js(`document.querySelector('.line[data-id="${id}"]').scrollIntoView({ block: 'center' })`); await sleep(300);
    const confirmed = `const v = await rpc('confirm', '${id}');`;
    show(`confirm Line ${n + 1}`, await ed.js(`(async () => { ${confirmed} return timed(() => setView(v)); })()`));
    // typing, then the save when the caret leaves the Line; the call to Python answers at once
    await ed.js(`focusLine('${id}', false)`);
    show(`type a letter in Line ${n + 1}`, await ed.js(`timed(() => document.execCommand('insertText', false, 'x'))`));
    show(`leave the edited Line ${n + 1}`, await ed.js(`(async () => {
      const el = document.activeElement, v = await rpc('set_text', '${id}', el.innerText), real = window.call;
      window.pywebview.api = { set_text: async () => v };
      const r = await timed(async () => { el.blur(); await flush(); });
      window.pywebview.api = new Proxy({}, { get: (_, name) => (...a) => rpc(name, ...a) });
      return r; })()`));
  }
  // jumping far: the Lines in between have only guessed heights
  const seen = n => ed.js(`(() => { const r = document.querySelectorAll('.line')[${n}].getBoundingClientRect(), b = linesEl.getBoundingClientRect(); return r.top >= b.top && r.bottom <= b.bottom || 'no: ' + Math.round(r.top - b.top) + ' of ' + b.height; })()`);
  for (const n of [2800, 40, 1200, 1215]) {
    await ed.js(`reveal(document.querySelectorAll('.line')[${n}])`); await sleep(800);
    console.log(`a jump to Line ${n + 1} lands there:`, await seen(n));
  }
  await ed.js(`seek(3000); setPlaying(true)`); await sleep(3000);       // it follows from the next Line on
  console.log('playing brings its Line into view:', await seen(await ed.js('S.cur')));
  console.log('playing: ', await ed.js(`(async () => {
    const took = [], real = update; let gap = 0, last = performance.now();
    update = f => { const t = performance.now(); real(f); document.body.offsetHeight; took.push(performance.now() - t); };
    const end = last + 5000;
    while (last < end) await new Promise(r => requestAnimationFrame(t => { const n = performance.now(); gap = Math.max(gap, n - last); last = n; r(); }));
    update = real; took.sort((a, b) => a - b);
    return 'a frame takes ' + took[took.length >> 1].toFixed(1) + ' ms, the slowest ' + took.at(-1).toFixed(1) + ' ms; longest wait between frames ' + gap.toFixed(0) + ' ms, ' + took.length + ' frames in 5 s';
  })()`));
  await ed.js('setPlaying(false)');
  if (await ed.js('typeof openFind === "function"')) {
    await ed.js('openFind()');
    for (const q of ['e', 'bridge']) show(`find "${q}"`, await ed.js(`timed(() => { const f = document.querySelector('#f-find'); f.value = '${q}'; f.dispatchEvent(new Event('input', { bubbles: true })); })`));
    show('next match', await ed.js(`timed(() => document.querySelector('#f-next').click())`));
  }
  if (ed.errors.length) console.log('page errors', ed.errors);
} finally { await ed.close(); }
process.exit(0);
