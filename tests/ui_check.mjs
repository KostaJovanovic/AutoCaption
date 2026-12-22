// Contrast, names for screen readers, the keyboard and small windows, in headless Edge (see ui_harness.mjs).
// Screenshots go to cache/headless/new, named check-*. Run: node tests/ui_check.mjs   (--ratios prints every colour pair)
import { failures, ok, open, sleep } from './ui_harness.mjs';

const ed = await open();
const { js, key, type, click, shot, rpc, feed, toasts, until, load, media } = ed;

// Every colour pair on screen, from the computed styles: text on its background (4.5:1), and what shows a control, its
// state or a sign (3:1). What is disabled or behind an open panel doesn't count, nor what lies over a video.
const CONTRAST = `(() => {
  const c = new OffscreenCanvas(1, 1).getContext('2d', { willReadFrequently: true });
  const rgba = s => { c.clearRect(0, 0, 1, 1); c.fillStyle = s; c.fillRect(0, 0, 1, 1); const d = [...c.getImageData(0, 0, 1, 1).data]; return [d[0], d[1], d[2], d[3] / 255]; };
  const over = (a, b) => [0, 1, 2].map(i => a[i] * a[3] + b[i] * (1 - a[3])).concat(1);
  const lum = a => [0.2126, 0.7152, 0.0722].reduce((s, k, i) => { const v = a[i] / 255; return s + k * (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4); }, 0);
  const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
  const hex = a => '#' + a.slice(0, 3).map(v => Math.round(v).toString(16).padStart(2, '0')).join('');
  const css = (el, pseudo) => getComputedStyle(el, pseudo), found = new Map();
  const behind = el => { const seen = []; for (; el; el = el.parentElement) { const b = rgba(css(el).backgroundColor); if (b[3]) seen.push(b); if (b[3] === 1) break; } return seen.reduceRight((under, b) => over(b, under), [255, 255, 255, 1]); };
  const add = (what, need, fg, bg) => { const f = over(rgba(fg), bg), r = ratio(f, bg), at = need + hex(f) + hex(bg); if (!found.has(at)) found.set(at, { what, need, pair: hex(f) + ' on ' + hex(bg), ratio: Math.floor(r * 100) / 100 }); };
  const name = el => el.id ? '#' + el.id : [...el.classList].map(k => '.' + k).join('') || (el.parentElement ? name(el.parentElement) + ' ' : '') + el.tagName.toLowerCase();
  const all = [...document.querySelectorAll('body *')].filter(e => e.checkVisibility({ visibilityProperty: true, opacityProperty: true }) && !e.closest('[inert], .frame, .video, .transport > .grow, :disabled, svg') && e.getClientRects().length);
  for (const e of all) {
    if (e.closest('#start, #work') && document.querySelector('.panel.open')) continue;
    const s = css(e), own = behind(e), out = e.parentElement ? behind(e.parentElement) : own;
    if ([...e.childNodes].some(n => n.nodeType === 3 && n.data.trim()) || (e.matches('input:not([type="range"], [type="checkbox"], [type="color"]), select, textarea'))) add(name(e) + ' text', 4.5, s.color, own);
    if (e.placeholder) add(name(e) + ' placeholder', 4.5, css(e, '::placeholder').color, own);
    if (e.matches('.btn:not(.quiet), .round, .help, input:not(.switch, [type="range"]), select, textarea')) add(name(e) + ' edge', 3, s.borderTopColor, out);
    if (e.matches('.switch')) { const on = rgba(s.backgroundColor); add(name(e) + (e.checked ? ' on' : ' off'), 3, s.backgroundColor, out); add(name(e) + ' knob', 3, css(e, '::after').backgroundColor, on); }
    if (e.matches('input[type="range"]:not(#seekbar)')) add('slider bar', 3, probeColor('--line-strong'), out);        // what app.css gives it: no computed style tells
    if (e.matches('.seek')) { add('seek bar', 3, css(e, '::before').backgroundColor, own); add('seek bar, played part', 3, css(e.firstElementChild).backgroundColor, rgba(css(e, '::before').backgroundColor)); }
    if (e.matches('.flag')) add('marked dot', 3, s.backgroundColor, out);
    if (e.matches('.u1, .u2')) add(e.matches('.u1') ? 'unsure word' : 'very unsure word', 3, s.textDecorationColor, own);
    if (e.matches('.seg [aria-pressed="true"]')) add('picked button of a row', 3, s.boxShadow.match(/^\\S+\\([^)]*\\)/)?.[0] || 'transparent', out);
    if (e === document.activeElement && e.matches('.text')) add('ring of the Line being edited', 3, s.boxShadow.match(/^\\S+\\([^)]*\\)/)?.[0] || 'transparent', own);
  }
  function probeColor(v) { probe.style.color = 'var(' + v + ')'; return css(probe).color; }
  // not on screen by themselves: hovered rows, the focus ring, the progress bar's filled part, a file dragged over the window
  const token = (what, need, fg, bg) => add(what, need, probeColor(fg), rgba(probeColor(bg)));
  for (const [fg, bg] of [['--ink', '--hover'], ['--muted', '--hover'], ['--ok', '--hover'], ['--danger', '--hover'], ['--muted', '--sunken'], ['--muted', '--blue-soft'], ['--on-blue', '--blue']]) token(fg + ' text, ' + bg, 4.5, fg, bg);
  for (const bg of ['--canvas', '--surface', '--sunken']) token('focus ring', 3, '--blue', bg);
  add('progress bar, filled part', 3, COL.fill, rgba(COL.bg)); add('progress bar, filled part and rest', 3, COL.fill, rgba(COL.track));
  return [...found.values()];
})()`;

// What is on screen but outside its window, panel or row, runs over its neighbour, or has less room than its words need
const CUT_OFF = `(() => {
  const bad = [], name = e => (e.id && '#' + e.id) || e.className || e.tagName, box = e => e.getBoundingClientRect(), seen = e => e.checkVisibility() && box(e).width;
  if (document.documentElement.scrollWidth > innerWidth) bad.push('the page scrolls sideways');
  for (const row of ['.top', '.etools', '.find', '.progress', '.panel.open > header', '.panel.open > footer', '.menu:popover-open']) for (const el of document.querySelectorAll(row)) {
    if (!seen(el)) continue;
    const kids = [...el.querySelectorAll('button, input, select, .marked, .count, .lbl, .pct, .left, h2, .note')].filter(seen), r = box(el);
    if (r.left < -1 || r.right > innerWidth + 1 || r.bottom > innerHeight + 1) bad.push(row + ' is outside the window');
    kids.forEach((k, i) => { const a = box(k);
      if (a.left < r.left - 1 || a.right > r.right + 1 || a.right > innerWidth + 1 || a.top < r.top - 1 || (a.bottom > r.bottom + 1 && row !== '.menu:popover-open')) bad.push(name(k) + ' is outside ' + row);
      if (k.matches('button, .lbl, h2, .note') && !k.closest('.menu') && k.scrollWidth > k.clientWidth + 1) bad.push(name(k) + ' is cut off');
      if (kids.slice(i + 1).some(o => { const b = box(o); return a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1; })) bad.push(name(k) + ' overlaps'); });
  }
  for (const b of document.querySelectorAll('.winbtns button')) if (box(b).width < 40 || box(b).right > innerWidth + 1) bad.push(name(b) + ' is not there'); else if (box(b).top || Math.abs(box(b).width - box(b).height) > 1) bad.push(name(b) + ' is not a square from the top');
  const body = document.querySelector('.panel.open .body'); if (body && body.clientHeight < 140) bad.push('only ' + body.clientHeight + 'px for the controls');
  const side = document.querySelector('.side'); if (side.scrollWidth > side.clientWidth + 1) bad.push('the side column scrolls sideways');
  if (body && body.scrollWidth > body.clientWidth + 1) bad.push('the panel scrolls sideways');
  const text = document.querySelector('.line .text'); if (seen(document.querySelector('#work')) && text && box(text).width < 250) bad.push('only ' + box(text).width + 'px for the text');
  return bad;
})()`;

try {
  await rpc('_mcp', 'http://127.0.0.1:8765/mcp?key=Zk3v_9QwX-aB7cD1eF2gHg');
  await rpc('_suggest').catch(() => {});
  const panel = async id => { await js(`openPanel('${id}')`); await sleep(500); };
  const worst = {};
  for (const theme of ['light', 'dark']) {
    const pairs = new Map(), look = async () => { for (const p of await js(CONTRAST)) if (!pairs.has(p.need + p.pair)) pairs.set(p.need + p.pair, p); };
    await ed.reload(); await js(`applyTheme('${theme}')`); await look();
    await load('talk.mp4'); await rpc('_suggest'); await load('talk.mp4'); await sleep(300); await js(`toast('A message', 0); focusLine(lines()[1].id)`); await sleep(100); await look();
    await key('f', 'c'); await type('th'); await look(); await key('Escape');
    await click('.line .who'); await look(); await key('Escape');
    await panel('p-tr'); await js(`document.querySelector('.adv').open = true`); await sleep(400); await look();
    await panel('p-style'); await sleep(500); await js(`['#s-sh', '#s-box'].forEach(b => { const s = document.querySelector(b); if (!s.checked) s.click(); })`); await sleep(400); await look();
    await panel('p-export'); await look();
    await rpc('get_model', 'whisper-large-v3-turbo'); await panel('p-models'); await look(); await rpc('stop_model', 'whisper-large-v3-turbo'); await sleep(200);
    await panel('p-set'); await js(`document.querySelector('[data-help="mcp"]').click()`); await look();
    await js(`closePanels(); tip.innerHTML = '<span>Undo</span><kbd>Ctrl+Z</kbd>'; tip.classList.add('show')`); await sleep(300); await look();
    const rows = [...pairs.values()].sort((a, b) => a.ratio / a.need - b.ratio / b.need);
    if (process.argv.includes('--ratios')) rows.forEach(r => console.log(`  ${theme}  ${String(r.ratio.toFixed(2)).padStart(5)}  (${r.need})  ${r.pair}  ${r.what}`));
    ok(`${theme}: every colour pair has enough contrast (${rows.length} pairs)`, rows.filter(r => r.ratio < r.need).map(r => `${r.what}: ${r.pair} ${r.ratio}, needs ${r.need}`), []);
  }

  // ---- the whole way with the keyboard, from the start screen
  const focus = () => js(`(() => { const a = document.activeElement, l = a.closest('.line'); return (l ? lines().findIndex(x => x.id === l.dataset.id) + 1 + ':' : '') + (a.dataset.acc ? 'accept' : a.dataset.rej ? 'reject' : a.id && !l ? a.id : 'rename' in a.dataset ? 'rename ' + a.closest('li').dataset.spk : a.className.split(' ')[0] || a.tagName); })()`);
  const texts = async () => (await rpc('_state')).saved, shows = () => js(`[...document.querySelectorAll('.toast')].at(-1)?.textContent`);
  const tabTo = async want => { for (let i = 0; i < 60; i++) { if (await focus() === want) return true; await key('Tab'); } return 'never came to ' + want; };
  const marks = () => js(`lines().filter(l => l.marked || l.sug).length`);
  // the names, roles and values a screen reader gets
  const spoken = async role => (await ed.cdp('Accessibility.getFullAXTree')).nodes.filter(n => !n.ignored && n.role?.value === role).map(n => n.name?.value || '');
  const unnamed = async () => { const bad = []; for (const r of ['button', 'textbox', 'combobox', 'slider', 'switch', 'checkbox', 'progressbar', 'menuitem', 'menuitemradio', 'dialog', 'menu', 'ColorWell']) if ((await spoken(r)).includes('')) bad.push(r); return bad.concat(await js(`[...document.querySelectorAll('.seg')].filter(s => !s.ariaLabel || s.role !== 'group').map(s => s.outerHTML)`)); };

  await ed.reload(); await js(`applyTheme('light')`);
  await tabTo('b-settings'); await key('Tab'); await key('Tab'); await key('Tab'); ok('Tab goes through the window buttons too', await focus(), 'w-close');
  await key('Tab'); ok('and on to Open…', await focus(), 'b-open2'); await sleep(500); await shot('check-start-focus');
  ok('with its tooltip', await js(`[tip.classList.contains('show'), tip.innerText.replace(/\\s+/g, ' ')]`), [true, 'Pick a file Ctrl+O']);
  await key('Tab'); await sleep(200); await shot('check-start-recent'); await key('Enter'); await until('S.file'); await sleep(500);
  await load('other.mp4');
  ok('a file without a Transcript: its panel has the focus, what is behind it can\'t be reached', [await focus(), await js(`document.querySelector('#work').inert`), await spoken('dialog')], ['tr-model', true, ['Transcribe']]);
  ok('every control in it has a name', await unnamed(), []);
  await key('Tab'); await key('Tab'); ok('Tab stays in the panel', await focus(), 'tr-lang'); await key('Tab'); ok('and comes to the ?', await focus(), 'help');
  await key('Enter'); ok('Enter opens it', await js(`help.matches(':popover-open') && help.textContent.startsWith('Language')`)); await shot('check-help'); await key('Escape');
  ok('Esc closes only the text', [await focus(), await js(`!!document.querySelector('.panel.open')`)], ['help', true]);
  await key('Escape'); ok('and then the panel: its button gets the focus', [await focus(), await js(`document.querySelector('#work').inert`)], ['b-transcribe', false]);
  await key('Enter'); await sleep(400); await key('Enter', 'c'); await sleep(300);
  await feed('stage', 'Loading the speech model'); await feed('stage', 'Listening'); await feed('words', [['Hello', 0, 0.5, 0.9], ['there.', 0.5, 1, 0.9]]); await feed('progress', 0.4); await sleep(1200);
  ok('the progress bar says what runs and how far it is', [await spoken('progressbar'), await js(`[pcanvas.ariaValueNow, plbl.role]`)], [['Transcribing'], ['40', 'status']]); await shot('check-transcribing');
  await feed('done'); await until(`S.phase === 'idle'`); await sleep(300); ok('the Transcript', (await texts()).length, 12);

  // listen, correct, split, merge
  await key(' ', 'c'); await sleep(700); ok('Ctrl+Space plays', [await js('S.playing && S.t > 0.3'), await js(`document.querySelector('#t-play').ariaLabel`)], [true, 'Pause']); await key(' ', 'c');
  await js(`document.querySelector('#seekbar').focus()`); await key('ArrowRight'); await sleep(100);
  ok('the seek bar is a slider with the time', [(await spoken('slider'))[0], await js(`/^00:0\\d of 01:00$/.test(document.querySelector('#seekbar').ariaValueText)`)], ['Position', true]);
  ok('a Line\'s text is a text box, named by its time and speaker', (await spoken('textbox'))[0], '00:00 Speaker 1');
  ok('every control has a name', await unnamed(), []); await key('F8');
  ok('F8 goes to a marked Line', await focus(), '2:text'); await key('ArrowUp'); await key('Home'); await type('Well, '); await sleep(100); await shot('check-typing');
  await key('t', 'c'); await until(`document.querySelector('.panel.open')`); await sleep(100); await key('Escape'); await sleep(200);
  ok('a panel opened and closed: saved, and the caret is where it was', [(await texts())[0].slice(0, 12), await focus(), await js('caretOffset(document.activeElement)')], ['Well, Again:', '1:text', 6]);
  await key('ArrowRight'); for (let i = 0; i < 5; i++) await key('ArrowRight'); await key('Enter'); await js('changed'); ok('Enter splits', [(await texts())[0], await focus()], ['Well, Again:', '2:text']);
  await key('Backspace'); await js('changed'); ok('Backspace merges', [(await texts()).length, await focus()], [12, '1:text']);
  for (let i = 0; i < 3; i++) await key('z', 'c'); await js('changed'); ok('three times Ctrl+Z', (await texts())[0].slice(0, 8), 'Again: W');
  await key('f', 'c'); await type('zzz'); await key('Escape'); ok('Find without a match gives the caret back', await focus(), '1:text');
  await key('f', 'c'); await type('Again:'); await key('Tab'); await key('Tab'); await key('Tab'); ok('Tab goes on to Replace with', await focus(), 'f-repl'); await type('Then'); await key('Tab'); await key('Enter'); await js('changed');
  ok('Replace all', [await shows(), (await texts())[5].slice(0, 9)], ['12 replaced', 'Then That']); await key('Escape');

  // speakers: a menu with the arrow keys, picking Lines, a name
  await js(`document.querySelectorAll('.line .time')[2].focus()`); await key(' ', 's'); await key('Tab', 's'); await key('Tab', 's'); await key('Tab', 's'); await key(' ', 's');
  ok('Shift+Space on a time picks Lines', await js('S.sel.size'), 2); await key('Tab'); ok('then the speaker', await focus(), '2:who');
  await key('Enter'); await sleep(100); const item = () => js(`document.activeElement.textContent`);
  ok('Enter opens the menu', [await item(), await js(`document.querySelectorAll('.line .who')[1].ariaExpanded`), await spoken('menuitemradio')], ['Speaker 1', 'true', ['Speaker 1', 'Speaker 2']]); await shot('check-menu');
  await key('ArrowUp'); ok('↑ goes round to the last', await item(), 'New speaker'); await key('ArrowDown'); await key('ArrowDown'); ok('↓', await item(), 'Speaker 2'); await key('Home'); ok('Home', await item(), 'Speaker 1');
  await key('Escape'); ok('Esc gives the focus back', [await focus(), await js(`document.querySelectorAll('.line .who')[1].ariaExpanded`)], ['2:who', null]);
  await key('Enter'); await key('End'); await key('Enter'); await sleep(500); ok('New speaker: its name can be typed', await js(`document.activeElement.matches('[data-spk="S3"] input')`));
  await key('a', 'c'); await type('Mina'); await key('Enter'); await sleep(300); ok('and the focus stays there', [await focus(), await js('S.view.speakers[2].name')], ['rename S3', 'Mina']); await shot('check-speakers');
  await key('Tab'); await key('Enter'); await sleep(200); await key('Enter'); await sleep(300); ok('merged from its menu', await js(`[S.view.speakers.length, !!document.activeElement.closest('#speakers')]`), [2, true]);

  // a Tidy-up, and its Suggestions without the mouse
  await key('t', 'cs'); await feed('stage', 'Tidying wording (1/2)'); await sleep(200); await feed('done'); await until(`S.phase === 'idle'`); await sleep(300);
  await js(`document.activeElement.blur(); seek(0)`); const n = await marks(); let seen = 0;
  for (; seen < 30 && await marks(); seen++) { await key('F8'); if ((await focus()).endsWith('accept')) await key(seen % 2 ? 'Enter' : ' '); else await key('Enter', 'c'); await sleep(250); if (seen === 1) await shot('check-review'); }
  ok('F8, Enter and Ctrl+Enter go through all marked Lines and Suggestions', [n > 3, await marks(), await js(`document.activeElement.closest('.line') !== null`)], [true, 0, true]);
  await rpc('_suggest'); await load('other.mp4'); await sleep(300); const waiting = await js('S.view.suggestions.length');
  await js(`document.querySelector('#suggs [data-acc]').focus()`); await key('Enter'); await until(`S.view.suggestions.length < ${waiting}`);
  ok('answered in the side column: the focus goes to the next one', [await js('S.view.suggestions.length'), await js(`document.querySelector('#suggs').contains(document.activeElement) || !document.querySelector('#suggs button')`)], [waiting - 1, true]);
  await key('Backspace', 'cs'); await sleep(300);

  // the look, export, settings, an earlier transcript
  await js(`focusLine(lines()[3].id)`); await key('a', 'cs'); await until(`document.querySelector('#p-style.open')`); await sleep(500); ok('the Captions panel', [await focus(), await unnamed()], ['st-name', []]);
  await key('Escape'); await sleep(200); ok('back to the Line', await focus(), '4:text');
  await key('e', 'c'); await sleep(500); ok('Export', [await focus(), await unnamed(), (await spoken('checkbox')).length], ['INPUT', [], 5]); await key(' '); await key('Enter', 'c'); await until(`[...document.querySelectorAll('.toast')].some(t => t.textContent.startsWith('Saved'))`); ok('without the first file', await shows(), 'Saved 3 files next to the video');
  ok('messages are read out', await js(`[toasts.role, document.querySelectorAll('.toast').length]`), ['status', 1]);
  await key(',', 'c'); await sleep(600); ok('Settings', [await unnamed(), await js(`document.activeElement.textContent`)], [[], 'Auto']); await key('Tab'); await key('Tab'); await key('Enter'); await sleep(400); ok('Dark', (await rpc('_state')).settings.theme, 'dark'); await shot('check-settings-focus');
  await key('Escape'); await key('t', 'c'); await sleep(400); await key('Enter', 'c'); await sleep(200); await feed('done'); await until(`S.phase === 'idle'`); await sleep(200);
  ok('transcribed again', (await texts())[0].slice(0, 6), 'Again:'); await key('t', 'c'); await sleep(500); ok('to Earlier transcripts', await tabTo('tr-restore')); await sleep(500); await shot('check-restore'); await key('Enter'); await sleep(500);
  ok('restored', [await shows(), (await texts())[5].slice(0, 9), await focus()], ['Earlier transcript restored', 'Then That', 'b-transcribe']);

  // closing during a job, and a job that fails while something is typed
  await key('t', 'cs'); await feed('stage', 'Naming speakers'); await sleep(200); await rpc('_alt_f4'); await sleep(300); ok('Alt+F4 during a job asks', await item(), 'Stop and close'); await shot('check-closing'); await key('ArrowDown'); await key('Enter'); ok('Keep working', await js('S.phase'), 'tidy');
  await js(`focusLine(lines()[0].id)`); await type(' and'); await feed('fail', { message: 'The graphics card has 1.0 GB free; this needs about 4.9 GB.', force: true, ae: true }); await sleep(400);
  ok('no memory: the choices open, but the next key isn\'t an answer', [await focus(), await js(`document.querySelectorAll('#menu:popover-open button').length`)], ['1:text', 3]); await shot('check-memory'); await key('Escape'); await key('Escape'); await sleep(100); ok('Esc closes them, and then the message', await toasts(), []);
  await key('t', 'cs'); await feed('fail', { message: 'llama-server stopped. Details: llama-server.log' }); await sleep(400); ok('another error: only its message, until it is closed', [await toasts(), await js(`!!document.querySelector('#menu:popover-open')`)], [['llama-server stopped. Details: llama-server.log'], false]); await key('Escape');
  await load('damaged.mp4'); await sleep(300); ok('a damaged Transcript', [(await shows()).includes('is damaged'), await focus()], [true, 'tr-model']); await shot('check-damaged'); await key('Escape');

  // ---- small windows: the smallest one, and both sizes with the page zoomed to 150%
  for (const [w, h, name] of [[1000, 640, '1000'], [907, 587, '1360-zoomed'], [667, 427, '1000-zoomed']]) {
    const fits = async what => ok(`${name}, ${what}: nothing is cut off`, await js(CUT_OFF), []);
    await ed.size(w, h); await ed.reload(); await js(`applyTheme('${w === 907 ? 'light' : 'dark'}')`); await fits('start'); await shot(`check-${name}-start`);
    await load('talk.mp4'); await rpc('_suggest'); await load('talk.mp4'); await sleep(400); await js(`document.querySelectorAll('.toast').forEach(t => t.remove())`); await fits('editor'); await shot(`check-${name}-editor`);
    await key('f', 'c'); await type('the'); await fits('find'); await shot(`check-${name}-find`); await key('Escape');
    await js(`S.view.language = 'sr'; renderScript(); lines().slice(2, 6).forEach(l => S.sel.add(l.id)); showPicked()`); await fits('picked Lines'); await shot(`check-${name}-picked`); await key('Escape');
    await click('#b-open'); await sleep(200); await fits('menu'); await shot(`check-${name}-menu`); await key('Escape');
    for (const id of ['p-tr', 'p-style', 'p-export', 'p-set']) { await panel(id); await sleep(400); await fits(id); await shot(`check-${name}-${id}`); }
    await key('Escape'); await click('#b-tidy'); await feed('stage', 'Listening on the processor (slow)'); await feed('progress', 0.3); await sleep(1500);
    await fits('a job'); await click('#w-close'); await sleep(200); await fits('closing'); await shot(`check-${name}-closing`); await key('Escape'); await click('#pcancel'); await until(`S.phase === 'idle'`); await sleep(200);
    await shot(`check-${name}-stopped`);
  }
  await ed.size(1360, 880);
  ok('no errors in the page', ed.errors, []);
} catch (e) { ok('the test ran to its end: ' + e.stack, false); await shot('crash'); }
finally { await ed.close(); }
console.log(failures() ? `${failures()} BAD` : 'all ok');
process.exit(failures() ? 1 : 0);
