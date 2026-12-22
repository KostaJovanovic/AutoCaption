// AutoCaption window, the page side. Every action goes to the Python side (window.pywebview.api), which uses the
// same functions as the command line and MCP; Python pushes progress and outside changes in through AC.event().
'use strict';
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const fmt = (t, tenth) => {
  t = Math.max(0, t); const m = Math.floor(t / 60), s = t - m * 60;
  return String(m).padStart(2, '0') + ':' + (tenth ? s.toFixed(1).padStart(4, '0') : String(Math.floor(s)).padStart(2, '0'));
};
const icon = id => `<svg class="i"><use href="#i-${id}"/></svg>`;

/* ---------- State and the bridge ---------- */
// On the website (web/web.js): {cantPlay(), changed()}. There is no FFmpeg there, so no copy of a video can be made.
const WEB = window.AC_WEB;
// view: {lines: [{id, spk, s, e, words: [[text, start, end, unsure 0-2]], marked, sug}], speakers, suggestions, style, undo, redo}
// sel: the picked Lines; anchor: where a Shift+click starts from; next: a file to open when the job has ended
const S = { init: null, file: null, view: null, live: [], t: 0, dur: 0, playing: false, cur: -1, curW: -1,
            sel: new Set(), anchor: null, phase: 'idle', videoHidden: false, next: null };
let readyResolve; const ready = new Promise(r => { readyResolve = r; });
async function call(name, ...args) {
  try { return await window.pywebview.api[name](...args); }
  catch (e) { toast(String(e?.message || e).replace(/^\w*(Problem|Error): /, ''), 0); throw e; }
}
// What Python knows (settings, recent files, models...), after anything that may have changed it
function setInit(init) { S.init = init; init.warnings.forEach(w => toast(w, 0)); renderRecent(); }
// A job failed. When it may go on anyway, the choices open under the button that started it.
function failed({ message, force, ae, job }) {
  const why = toast(message, 0);
  if (!force) return;
  const [button, retry] = job === 'tidy' ? ['#b-tidy', startTidy] : ['#b-transcribe', startTranscribe];
  openMenu($(button), [
    ...(ae ? [{ label: 'Close After Effects and go on', run: () => { why.remove(); retry(false, true); } }] : []),
    { label: 'Go ahead anyway', run: () => { why.remove(); retry(true); } }, { label: 'Not now', run: () => why.remove() }],
  document.activeElement.matches(TYPING));      // it comes by itself: the next typed space must not pick something
}
const lines = () => (S.phase === 'tr' ? S.live : S.view?.lines) || [];
const lineText = l => l.words.map(w => w[0]).join(' ');
const spkOf = id => S.view?.speakers.find(p => p.id === id);
const spkColor = p => p ? `var(--spk-${p.c})` : 'var(--spk-none)';
function setView(v) {
  if (v === undefined) return;
  S.view = v; renderAll();
  if (S.file && S.file.track !== (v?.track ?? null)) loadPlayer(S.file, S.file.retried);      // it was made from another sound track
}

/* ---------- Screens and files ---------- */
function show(screen) {
  $('#start').hidden = screen !== 'start';
  $('#work').hidden = screen === 'start';
  $('#fname').textContent = screen === 'start' || !S.file ? '' : S.file.name;
  buttons();
}
function buttons() {
  const busy = S.phase !== 'idle', none = !S.view || S.phase === 'tr';     // during a Tidy-up the transcript stays usable
  $('#b-transcribe').disabled = !S.file || busy;
  $('#b-transcribe').classList.toggle('primary', !!S.file && !S.view);
  $('#b-tidy').disabled = none || busy;
  ['#b-export', '#b-ae', '#e-split', '#e-merge', '#e-confirm'].forEach(b => { $(b).disabled = none; });
  $('#e-undo').disabled = none || !(S.view.undo || unsaved.size);
  $('#e-redo').disabled = none || !S.view.redo;
  WEB?.changed();
}
function renderRecent() {
  const r = S.init.recent;
  $('#recent').innerHTML = r.length ? r.map((x, i) => `<li><button data-r="${i}">
    ${icon(x.audio ? 'audio' : 'file')}
    <span><span>${esc(x.name)}</span><span class="path">${esc(x.dir)}</span></span><span></span>
    <span>${x.has ? `<span class="has">${icon('check')}Transcript</span>` : ''}</span></button></li>`).join('')
    : '<p class="empty">Files you open show up here</p>';
}
$('#recent').addEventListener('click', e => { const b = e.target.closest('[data-r]'); if (b) openFile(S.init.recent[+b.dataset.r].path); });
// Two players: the video element while the video shows, a sound-only one otherwise (audio files, video hidden), so
// a hidden video is unloaded and no frames are decoded.
const video = $('#player'), sound = new Audio();
sound.preload = 'auto';
let player = video;
function unload(m) { m.removeAttribute('src'); m.load(); }
function usePlayer(to) {
  if (to === player) return;
  const src = player.getAttribute('src'), was = S.playing;
  setPlaying(false);
  unload(player);
  player = to;
  if (src) { player.src = src; player.currentTime = S.t; if (was) setPlaying(true); }
}
function choosePlayer(f) {
  unload(video); unload(sound);
  player = f.video && !S.videoHidden ? video : sound;
  $('#video').hidden = !f.video || S.videoHidden; $('#t-video').hidden = !f.video;
}
function loadPlayer(f, failed) {      // failed: the file itself didn't play, so a copy is made
  const track = S.view?.track ?? null;          // the sound track the Transcript was made from, when it isn't the first
  f.retried = failed; f.failed = false; f.track = track;
  const mine = () => S.file === f && f.track === track;
  call('play_url', failed).then(u => {
    if (!mine()) return;
    if (!u) { f.failed = true; return; }        // the website, without the video
    const was = S.playing; setPlaying(false);
    player.src = u; player.currentTime = S.t; if (was) setPlaying(true);
  }).catch(() => { if (mine()) f.failed = true; });
}
const languages = new Intl.DisplayNames('en', { type: 'language' });
const languageName = code => { try { return code && languages.of(code); } catch { return code; } };      // a file can hold any text there
let opening = 0;        // files being opened: nothing can be typed meanwhile, as the Lines are about to go
async function openFile(path, lose) {        // lose: also when typed text can't be saved
  await ready;
  if (!path) return;
  while (changing) await changed;
  const back = keepFocus(), typing = document.activeElement.matches(TYPING);
  opening++; workInert();
  let f;
  try {
    await flush(true).catch(() => {});
    if (S.phase !== 'idle') toast('Wait until the current job has finished');
    else if (!unsaved.size || lose) f = await call('open', path);
  } finally { opening--; workInert(); if (!f) back(); }
  if (!f) {
    if (S.phase === 'idle') openMenu($('#b-open'), [{ label: 'Open without saving', run: () => openFile(path, true) }, { label: 'Keep working', run: () => {} }], typing);
    return;
  }
  closePanels(); closeFind(); setPlaying(false);
  ['#tr-hint', '#a-from', '#a-to'].forEach(id => { $(id).value = ''; });     // these belong to one video
  $('#tr-spk').value = 'auto';
  $('#tr-track').innerHTML = f.tracks.map(t => `<option value="${t.n}">${esc([t.n, languageName(t.language), t.title,
    { 1: 'Mono', 2: 'Stereo' }[t.channels] || (t.channels && `${t.channels} channels`)].filter(Boolean).join(' · '))}</option>`).join('');
  if (f.view?.track) $('#tr-track').value = f.view.track;
  $('#tr-trackrow').hidden = f.tracks.length < 2;
  S.file = f; S.view = f.view; S.sel.clear(); S.anchor = null; S.t = 0; S.dur = f.duration; S.live = [];
  unsaved.clear(); drawn.clear(); linesEl.replaceChildren(); linesEl.scrollTop = 0;       // the next file's Lines have the same ids
  choosePlayer(f);
  show('editor'); renderAll(); update(true);
  if (!f.playable) toast('Making a copy the player can play…', 4000);
  if (f.problem) toast(f.problem, 0);
  loadPlayer(f, false);
  if (!f.view) openPanel('p-tr');
  setInit(await call('init'));
}
async function pickAndOpen() { const p = await call('pick_file'); if (p) openFile(p); }
$('#b-open2').addEventListener('click', pickAndOpen);
$('#b-open').addEventListener('click', () => {
  const recent = S.file ? S.init.recent.filter(r => r.path !== S.file.path) : [];       // the start screen lists them itself
  if (!recent.length) { pickAndOpen(); return; }
  openMenu($('#b-open'), [{ label: 'Browse…', key: 'Ctrl+O', run: pickAndOpen },
    ...recent.map(r => ({ label: r.name, sub: r.dir, run: () => openFile(r.path) }))]);
});
// dropping a file anywhere: Python gets its full path (pywebview) and sends it back as an 'open' event
const drop = $('#drop');
document.addEventListener('dragover', e => { e.preventDefault(); drop.classList.add('over'); });
document.addEventListener('dragleave', e => { if (!e.relatedTarget) drop.classList.remove('over'); });
document.addEventListener('drop', e => { e.preventDefault(); drop.classList.remove('over'); });

/* ---------- Editor rendering ---------- */
const linesEl = $('#lines'), TEXT = '.text[contenteditable]';      // a Line with a Suggestion has a .text that can't be edited
const TYPING = `input[type="text"], input.n, textarea, ${TEXT}`;
const drawn = new Map();        // Line id -> {el, parts}: what is on screen. A part is null when the DOM no longer matches it
const unsaved = new Map();      // Line id -> 'typed' (not saved yet) | 'saving' | 'failed'
const textOf = id => drawn.has(id) ? $(TEXT, drawn.get(id).el) : null;
// the five columns of a Line: mark, time, speaker, text, buttons
function lineParts(l) {
  const live = S.phase === 'tr', p = live ? null : spkOf(l.spk);
  const text = l.sug
    ? l.sug.diff.map(([op, s]) => op === 'eq' ? esc(s) : op === 'del' ? `<del>${esc(s)}</del>` : `<ins>${esc(s)}</ins>`).join(' ')
    : l.words.map((w, k) => `<span class="w${w[3] ? ' u' + w[3] : ''}" data-k="${k}">${esc(w[0])}</span>`).join(' ');
  return [l.marked ? '<span class="flag" role="img" aria-label="Marked" data-tip="Marked: a very unsure word" data-key="F8"></span>' : '<span></span>',
    `<button class="time" id="at-${esc(l.id)}" data-tip="Play from here · Ctrl+click or Shift+click to select">${fmt(l.s)}</button>`,
    `<button class="who" id="by-${esc(l.id)}" aria-haspopup="menu" data-tip="${live ? 'Speakers come after listening' : 'Give to another speaker'}" ${live ? 'disabled' : ''}><i class="dot" style="--c:${spkColor(p)}"></i><span>${live || !p ? '…' : esc(p.name)}</span></button>`,
    `<div class="text${l.sug ? ' locked' : ''}" ${l.sug ? 'tabindex="-1"' : live ? '' : `contenteditable="plaintext-only" role="textbox" aria-labelledby="at-${esc(l.id)} by-${esc(l.id)}"`} spellcheck="false">${text}</div>`,
    `<span class="acts">${l.sug ? answers(l.sug.id) : ''}</span>`];
}
const yes = id => `<button class="round yes" data-acc="${esc(id)}" aria-label="Accept" data-tip="Accept">${icon('check')}</button>`;
const no = id => `<button class="round no" data-rej="${esc(id)}" aria-label="Reject" data-tip="Reject">${icon('x')}</button>`;
const answers = id => yes(id) + no(id);
const TEXT_AT = 3;
const lineHtml = (l, parts, fresh) => `<div class="line${fresh ? ' fresh' : ''}" role="listitem" data-id="${esc(l.id)}">${parts.join('')}</div>`;
// Draws only what changed, so an edit in a long transcript is quick and the caret stays where it is.
function renderLines() {
  const ls = lines(), ids = new Set(ls.map(l => l.id));
  $('.empty', linesEl)?.remove();
  for (const [id, d] of drawn) if (!ids.has(id)) {
    if (unsaved.delete(id)) lost(typed($('.text', d.el)));
    d.el.remove(); drawn.delete(id);
  }
  let at = linesEl.firstElementChild, fresh = [];       // at: where the next Line belongs; fresh: new Lines that go before it
  const insert = () => {
    if (!fresh.length) return;
    const html = fresh.map(([l, parts]) => lineHtml(l, parts)).join('');
    if (at) at.insertAdjacentHTML('beforebegin', html); else linesEl.insertAdjacentHTML('beforeend', html);
    let el = at ? at.previousElementSibling : linesEl.lastElementChild;
    for (const [l, parts] of fresh.reverse()) { drawn.set(l.id, { el, parts }); el = el.previousElementSibling; }
    fresh = [];
  };
  for (const l of ls) {
    const d = drawn.get(l.id), parts = lineParts(l);
    if (!d) { fresh.push([l, parts]); continue; }
    insert();
    if (d.el === at) at = at.nextElementSibling; else linesEl.insertBefore(d.el, at);
    parts.forEach((p, i) => { if (p !== d.parts[i]) redrawPart(l, d, i, p); });
  }
  insert();
  if (!ls.length && S.file && S.phase === 'idle') linesEl.innerHTML = `<p class="empty">${WEB && S.view ? 'No Lines left. Ctrl+Z brings them back.' : 'No transcript yet. Press Transcribe.'}</p>`;
  linesEl.classList.toggle('waiting', S.phase === 'tr');
  update(true);
  renderMarked();
}
function redrawPart(l, d, i, html) {
  const was = d.el.children[i], caret = i === TEXT_AT && was === document.activeElement;
  // what is being typed stays, and a Suggestion doesn't lock the Line under the caret: drawn when the caret leaves
  const back = changing?.some(p => p.id === l.id);        // the caret is about to come back here
  if (i === TEXT_AT && (unsaved.has(l.id) || ((caret || back) && l.sug))) { d.parts[i] = null; return; }
  const at = caret ? caretOffset(was) : 0, focused = was.contains(document.activeElement);
  d.parts[i] = html;
  was.outerHTML = html;
  if (caret) putCaret(d.el.children[i], at); else if (focused) d.el.children[i].focus({ preventScroll: true });
}
function renderMarked() {
  const n = lines().filter(l => l.marked).length;
  $('#markedcount').textContent = n ? `${n} marked` : 'Nothing marked';
  $('#e-next').disabled = !lines().some(l => l.marked || l.sug);
}
// Sets innerHTML only when it differs, so an open list or a focused button in it stays as it is. When it differs the
// focus goes to the button now in that place: after an answer to a Suggestion, to the next one.
function put(el, html) {
  if (el.put === html) return;
  const at = $$('button', el).indexOf(document.activeElement);
  el.put = html; el.innerHTML = html;
  if (at >= 0) { const bs = $$('button', el); bs[Math.min(at, bs.length - 1)]?.focus(); }
}
let renaming = false;       // the box for a speaker's name is open: the list is drawn again when it closes
function renderSpeakers() {
  if (renaming) return;
  if (S.phase === 'tr' || !S.view) { put($('#speakers'), '<p class="empty">Found after listening</p>'); return; }
  const all = S.view.speakers;
  put($('#speakers'), all.map(p => `<li data-spk="${esc(p.id)}"><i class="dot" style="--c:${spkColor(p)}"></i>
      <span class="n">${esc(p.name)}</span><span class="cnt" data-tip="Lines">${p.n}</span>
      <button class="btn quiet icon small" data-rename aria-label="Rename ${esc(p.name)}" data-tip="Rename">${icon('pen')}</button>
      ${all.length > 1 ? `<button class="btn quiet icon small" data-merge ${all.length > 2 ? 'aria-haspopup="menu"' : ''} aria-label="Merge ${esc(p.name)} into another speaker" data-tip="Merge into ${all.length > 2 ? 'another speaker' : esc(all.find(q => q !== p).name)}">${icon('people')}</button>` : ''}</li>`).join(''));
}
// The list has what the Lines don't show themselves: speakers' names, and Suggestions for Lines edited since then
function renderSuggs() {
  const gs = S.phase === 'tr' ? [] : S.view?.suggestions || [], inLine = new Set(lines().map(l => l.sug?.id));
  $('#sugs').hidden = !gs.length;
  $('#sugcount').textContent = gs.length;
  put($('#suggs'), gs.filter(g => !inLine.has(g.id)).map(g => {
    if (g.kind === 'speaker') {
      const byContext = !g.quote || /^(Woman|Man) \d+$/.test(g.name);
      return `<li><span class="what"><span class="at">${byContext ? 'Speaker, by context' : 'Speaker name'}</span>${esc(g.from)} → <ins>${esc(g.name)}</ins></span>${answers(g.id)}${g.quote ? `<q>${esc(g.quote)}</q>` : ''}</li>`;
    }
    const del = g.diff.filter(d => d[0] === 'del').map(d => d[1]).join(' … '), ins = g.diff.filter(d => d[0] === 'ins').map(d => d[1]).join(' … ');
    // no Accept: the Line was edited, so accepting would only drop it
    return `<li data-line="${esc(g.line)}"><button class="what"><span class="at">${fmt(g.at)} · edited since</span>${del ? `<del>${esc(del)}</del>` : ''}${del && ins ? ' → ' : ''}${ins ? `<ins>${esc(ins)}</ins>` : ''}</button><span></span>${no(g.id)}</li>`;
  }).join(''));
}
function renderGive() {
  const n = S.sel.size;
  $('#give').hidden = !n;
  if (!n || !S.view) return;
  $('#givecount').textContent = `Give ${n} Line${n > 1 ? 's' : ''} to`;
  put($('#giveto'), '<option value="">Speaker…</option>' + S.view.speakers.map(p => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join('') + '<option value="new">New speaker</option>');
}
function showPicked() { drawn.forEach((d, id) => d.el.classList.toggle('sel', S.sel.has(id))); renderGive(); }
function renderScript() {   // Serbian (and its neighbours) or anything in Cyrillic: offer the other alphabet
  const b = $('#e-script'), v = S.view, cyr = v?.script === 'cyrillic';
  b.hidden = !v || S.phase === 'tr' || !(cyr || ['sr', 'hr', 'bs', 'sh', 'me'].includes(v.language));
  b.textContent = cyr ? 'Latinica' : 'Ћирилица';
  b.dataset.tip = `Convert the whole transcript to ${cyr ? 'Latin' : 'Cyrillic'} letters (word timing stays)`;
}
$('#e-script').addEventListener('click', () => change(async () => setView(await call('to_script', S.view.script === 'cyrillic' ? 'latin' : 'cyrillic'))));
function renderAll() {
  const ids = new Set(lines().map(l => l.id));
  S.sel.forEach(id => { if (!ids.has(id)) S.sel.delete(id); });
  renderLines(); renderSpeakers(); renderSuggs(); showPicked(); renderScript(); buttons(); refind();
}

/* ---------- Playback ---------- */
function seek(t) { S.t = Math.max(0, Math.min(S.dur || 0, t)); S.until = null; if (player.src) player.currentTime = S.t; update(); }
const cantPlay = () => WEB ? WEB.cantPlay() : 'This file can\u2019t play here. Transcribing and editing still work.';
function setPlaying(on, until = null) {       // until: stop there (F8 plays one Line)
  if (on && !player.src) {
    if (S.file?.failed) toast(cantPlay(), 0);
    else if (S.file) toast(S.file.playable && !S.file.retried ? 'The player is still loading' : 'Still making a copy the player can play…');
    on = false;
  }
  S.playing = on; S.until = until;
  if (on) player.play().catch(() => setPlaying(false)); else player.pause();
  $('#t-play use').setAttribute('href', '#i-' + (on ? 'pause' : 'play'));
  $('#t-play').ariaLabel = on ? 'Pause' : 'Play';
}
[video, sound].forEach(m => {
  m.addEventListener('ended', () => setPlaying(false));
  m.addEventListener('loadedmetadata', () => { if (m.duration) S.dur = m.duration; update(true); });
  m.addEventListener('error', () => {
    if (!m.getAttribute('src')) return;
    setPlaying(false); unload(m);
    if (S.file.retried || WEB) { S.file.failed = true; toast(cantPlay(), 0); }
    else { toast('Making a copy the player can play\u2026', 4000); loadPlayer(S.file, true); }
  });
});
// Scrolls a Line into view: smoothly when it is near, at once from far. The Lines out of view have only guessed heights,
// so after a far jump it is kept in its place for the few frames in which the ones around it get their real ones.
function reveal(el) {
  const r = el.getBoundingClientRect(), box = linesEl.getBoundingClientRect();
  if (r.top >= box.top && r.bottom <= box.bottom) return;
  if (Math.abs(r.top - box.top) < 2 * box.height) { el.scrollIntoView({ block: 'center', behavior: 'smooth' }); return; }
  const go = frames => { el.scrollIntoView({ block: 'center' }); if (frames) requestAnimationFrame(() => go(frames - 1)); };
  go(10);
}
let nowEl, nowWord;      // the playing Line's element and its Word's
function update(force) {
  const t = S.t, ls = lines();
  let li = -1;
  for (let i = 0; i < ls.length; i++) if (ls[i].s <= t + 0.001) li = i;
  if (li >= 0 && t > ls[li].e + 0.3) li = -1;
  const l = ls[li];
  let wi = -1;
  if (l) for (let k = 0; k < l.words.length; k++) if (l.words[k][1] <= t && t < l.words[k][2]) wi = k;
  if (li !== S.cur || wi !== S.curW || force) {
    const el = l && drawn.get(l.id)?.el, word = el && wi >= 0 ? $(`.w[data-k="${wi}"]`, el) : null;
    if (el !== nowEl) {
      nowEl?.classList.remove('now'); el?.classList.add('now'); nowEl = el;
      if (S.playing && el && !el.contains(document.activeElement)) reveal(el);
    }
    if (word !== nowWord) { nowWord?.classList.remove('on'); word?.classList.add('on'); nowWord = word; }
    const now = $('#nowline');
    if (l) {
      const p = S.phase === 'tr' ? null : spkOf(l.spk);
      now.innerHTML = `<div class="who"><i class="dot" style="--c:${spkColor(p)}"></i>${p ? esc(p.name) : '…'}</div>` +
        l.words.map((w, k) => `<span class="${k === wi ? 'on' : ''}">${esc(w[0])}</span>`).join(' ');
    } else now.innerHTML = '<span class="muted">—</span>';
    S.cur = li; S.curW = wi;
  }
  $('#tc').textContent = fmt(t, true);
  const clock = `${fmt(t)} / ${fmt(S.dur)}`;
  if (clock !== $('#clock').textContent) { $('#clock').textContent = clock; $('#seekbar').ariaValueText = clock.replace('/', 'of'); }
  const at = S.dur ? t / S.dur : 0;
  $('#seekfill').style.width = at * 100 + '%'; $('#seekbar').value = at;
}
$('#seekbar').addEventListener('input', e => seek(e.target.value * S.dur));
$('#t-play').addEventListener('click', () => setPlaying(!S.playing));
$('#video').addEventListener('click', () => setPlaying(!S.playing));
$('#t-back').addEventListener('click', () => seek(S.t - 3));
$('#t-fwd').addEventListener('click', () => seek(S.t + 3));
$('#t-video').addEventListener('click', () => {
  S.videoHidden = !S.videoHidden;
  $('#video').hidden = S.videoHidden;
  usePlayer(S.videoHidden ? sound : video);
  $('#t-video use').setAttribute('href', S.videoHidden ? '#i-eye' : '#i-eyeoff');
  $('#t-video').ariaLabel = $('#t-video').dataset.tip = S.videoHidden ? 'Show the video' : 'Hide the video';
});

/* ---------- Editing (every change is saved by Python at once) ---------- */
const lineById = id => lines().find(l => l.id === id);
function activeLine() {
  const el = document.activeElement?.closest?.('.line');
  return el ? lineById(el.dataset.id) : lines()[S.cur];
}
// not innerText: that is empty for a Line out of view, and an empty text deletes the Line
function typed(el) {
  const c = el.cloneNode(true);
  $$('br', c).forEach(b => b.replaceWith(' '));
  return c.textContent.replace(/\s+/g, ' ').trim();
}
const lost = text => toast(`The Line you were typing in is gone. You typed: “${text}”`, 0);
const activeText = () => document.activeElement?.closest?.('.line ' + TEXT);
// Saves what is typed in a Line, when something is. When that fails the text stays on screen, to be tried again.
async function saveLine(id) {
  const el = textOf(id), l = lineById(id);
  if (!unsaved.has(id) || !el || !l) return;
  const text = typed(el);
  if (text !== lineText(l)) {
    unsaved.set(id, 'saving');
    try { S.view = await call('set_text', id, text); }
    catch (e) { if (unsaved.get(id) === 'saving') unsaved.set(id, 'failed'); throw e; }
    if (unsaved.get(id) !== 'saving') return;       // more was typed meanwhile
  }
  unsaved.delete(id);
}
function caretOffset(el, { anchorNode, anchorOffset } = getSelection()) {
  if (!el.contains(anchorNode)) return -1;
  const r = new Range(); r.selectNodeContents(el); r.setEnd(anchorNode, anchorOffset);
  return r.toString().length;
}
function putCaret(el, off) {
  const walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  while (walk.nextNode() && off > walk.currentNode.length) off -= walk.currentNode.length;
  el.focus({ preventScroll: true });
  if (walk.currentNode !== el) getSelection().collapse(walk.currentNode, Math.min(off, walk.currentNode.length));
}
// Remembers what has the focus, the caret's place included, and returns what gives it back. A Line may be drawn again
// meanwhile, so it is found by its id.
function keepFocus() {
  const el = document.activeElement, { id, at } = el === held ? changing.at(-1) : el.matches(TEXT) ? { id: el.closest('.line').dataset.id, at: caretOffset(el) } : {};
  return () => { if (!id) el.focus(); else if (textOf(id)) putCaret(textOf(id), at); };
}
// While Python changes the text of Lines (a split, an undo...) nothing is typed in them: it would be saved over the new
// text. It goes into a hidden box instead, which takes a paste and an input method too, and then to where the caret ends up.
const held = $('#held');
let changing = null;        // meanwhile: [{id, at, text}], each place the caret was in and what was typed there
let changed;                // resolves when that is over
let composing = false;      // an input method is in the middle of a word in the box
held.addEventListener('compositionstart', () => { composing = true; });
held.addEventListener('compositionend', () => { composing = false; });
held.addEventListener('keydown', e => { if (e.key === 'Tab' || (e.key === 'Enter' && !e.shiftKey)) e.preventDefault(); });      // a repeated key
function hold(el, at) {
  held.blur();              // an input method writes down what it has
  if (changing.length) changing.at(-1).text = held.value;
  changing.push({ id: el.closest('.line').dataset.id, at: Math.max(0, at) });
  held.value = ''; held.hidden = false;
  held.style.top = el.getBoundingClientRect().top + 'px';        // an input method shows its list there
  held.focus({ preventScroll: true });
}
// act(id, at) gets the Line with the caret and the caret's place in it, once what is typed is saved. It may return a new
// place for the caret, else that stays. When its Line is gone, the caret goes to the Line now in its place.
// A second press meanwhile does nothing (a repeated key), except for undo and redo: those are done one after the other.
const steps = [];
async function change(act, isStep) {
  if (changing) { if (isStep) steps.push(act); return; }
  const run = async () => {
    const was = document.activeElement, el = activeText(), i = el ? lines().findIndex(l => l.id === el.closest('.line').dataset.id) : -1;
    let to;
    if (el) hold(el, caretOffset(el));
    try {
      await save(true);
      for (steps.unshift(act); steps.length;) { const from = to || changing[0]; to = await steps.shift()(from?.id, from?.at) || to; }
    } finally {
      steps.length = 0;
      while (composing) await new Promise(r => held.addEventListener('compositionend', r, { once: true }));
      const elsewhere = ![was, held, document.body].includes(document.activeElement) && keepFocus();      // the user went on there
      if (changing.length) changing.at(-1).text = held.value;
      const places = changing; changing = null;
      held.blur(); held.value = ''; held.hidden = true;
      if (to) { if (el) Object.assign(places[0], to); else places.unshift(to); }
      for (const { id, at, text } of places) {
        const t = textOf(id);
        if (t) {
          if (to) t.focus();        // scrolls to it
          putCaret(t, at);
          if (text) document.execCommand('insertText', false, text);
        } else {
          if (text) lost(text);
          goLine(lineById(id) || lines()[Math.max(0, Math.min(i, lines().length - 1))], true);
        }
      }
      if (elsewhere) elsewhere();
    }
  };
  changing = [];
  const p = run();
  changed = p.catch(() => {});
  return p;
}
// a click or a key that puts the caret in a Line meanwhile
linesEl.addEventListener('mousedown', e => {
  const el = changing && e.target.closest(TEXT); if (!el) return;
  e.preventDefault();
  const p = document.caretPositionFromPoint(e.clientX, e.clientY);
  hold(el, p ? caretOffset(el, { anchorNode: p.offsetNode, anchorOffset: p.offset }) : 0);
});
linesEl.addEventListener('focusin', e => { if (changing && e.target.matches(TEXT)) hold(e.target, caretOffset(e.target)); });
function focusLine(id, atStart) {
  const t = textOf(id); if (!t) return;
  t.focus();
  putCaret(t, atStart ? 0 : Infinity);
}
// The caret goes to that Line; when it has a Suggestion the focus goes to its ✓
function goLine(l, atStart) {
  if (l?.sug) $('[data-acc]', drawn.get(l.id).el).focus(); else if (l) focusLine(l.id, atStart);
}
const stepLine = (id, by) => goLine(lines()[lines().findIndex(x => x.id === id) + by], by > 0);
const answerFirst = () => toast('Accept or reject the Suggestion first');
function splitFromCaret() {
  if (!activeText()) {
    const l = lines()[S.cur], k = S.curW;
    if (l?.sug) answerFirst(); else if (l && k > 0) change(async () => setView(await call('split', l.id, k)));
    return;
  }
  change(async (id, off) => {
    const i = lines().findIndex(l => l.id === id), l = lines()[i]; if (!l) return;       // it was emptied, so it is gone
    let n = 0, k = 0;
    for (; k < l.words.length; k++) { if (n >= off) break; n += l.words[k][0].length + 1; }
    if (k > 0 && k < l.words.length) setView(await call('split', id, k));       // at the end: only on to the next Line
    const next = k > 0 && lines()[i + 1]; if (next) return { id: next.id, at: 0 };
  });
}
function mergeUp(id) {
  change(async (caretId, off) => {
    const i = lines().findIndex(l => l.id === id), l = lines()[i], above = lines()[i - 1];
    if (i <= 0) return;
    if (above.sug || l.sug) { answerFirst(); return; }
    const at = lineText(above).length + 1 + (caretId === id ? off : 0);       // before the same letter as now
    setView(await call('merge', id));
    return { id: above.id, at };
  });
}
// Undo and redo. When a split is taken back the caret's Line is part of the one above again, and so is the caret.
const step = name => change(async (id, at) => {
  const i = lines().findIndex(l => l.id === id), above = lines()[i - 1], text = above && `${lineText(above)} `;
  setView(await call(name));
  if (above && !lineById(id) && lineById(above.id) && lineText(lineById(above.id)).startsWith(text)) return { id: above.id, at: text.length + at };
}, true);
// The next marked or suggested Line after number `from`: plays it and puts the caret or focus where it's needed.
// Without `from`: after the Line with the caret, else after the playhead (from Line 1 when nothing was played yet).
function nextMarked(from) {
  const ls = lines(), el = document.activeElement?.closest?.('.line');
  from ??= el ? ls.findIndex(l => l.id === el.dataset.id) : S.t > 0 ? ls.findLastIndex(l => l.s <= S.t) : -1;
  for (let j = 1; j <= ls.length; j++) {
    const l = ls[(from + j) % ls.length];
    if (l.marked || l.sug) {
      seek(l.s);
      if (player.src) setPlaying(true, l.e);
      const el = drawn.get(l.id).el; reveal(el);
      if (l.sug) { $('[data-acc]', el).focus({ preventScroll: true }); return true; }
      const ws = $(`.w[data-k="${l.words.findIndex(w => w[3] === 2)}"]`, el);
      textOf(l.id).focus({ preventScroll: true });
      if (ws) getSelection().selectAllChildren(ws);
      return true;
    }
  }
  return false;
}
async function suggestion(id, yes) { setView(await call(yes ? 'accept' : 'reject', id)); }

// Give Lines to a speaker, or to a new one, whose name can be typed right away
async function give(ids, to) {
  const had = S.view.speakers.length;
  setView(await call('assign', ids, to));
  S.sel.clear(); showPicked();
  if (S.view.speakers.length > had && !activeText()) startRename(S.view.speakers.at(-1).id);      // not while a Line is being typed in
}
linesEl.addEventListener('mousedown', e => { if ((e.ctrlKey || e.shiftKey) && e.target.closest('.time')) e.preventDefault(); });     // no text selected on the way
linesEl.addEventListener('click', async e => {
  const lineEl = e.target.closest('.line'); if (!lineEl) return;
  const l = lineById(lineEl.dataset.id); if (!l) return;
  if (e.target.closest('.time')) {
    const from = lines().findIndex(x => x.id === S.anchor), to = lines().indexOf(l);
    if (S.phase !== 'tr' && e.shiftKey && from >= 0) {
      if (!e.ctrlKey) S.sel.clear();
      lines().slice(Math.min(from, to), Math.max(from, to) + 1).forEach(x => S.sel.add(x.id));
    } else {
      S.anchor = l.id;
      if (S.phase !== 'tr' && (e.ctrlKey || e.shiftKey || e.metaKey)) { if (!S.sel.delete(l.id)) S.sel.add(l.id); }
      else { S.sel.clear(); seek(l.s); setPlaying(true); }
    }
    showPicked();
    return;
  }
  if (e.target.closest('.who')) {
    const ids = S.sel.has(l.id) ? [...S.sel] : [l.id], all = p => ids.every(id => lineById(id)?.spk === p.id);
    openMenu(e.target.closest('.who'), [...S.view.speakers.map(p => ({ label: p.name, dot: spkColor(p), current: all(p),
      run: () => { if (!all(p)) give(ids, p.id); } })), { label: 'New speaker', run: () => give(ids, 'new') }]);
    return;
  }
  const acc = e.target.closest('[data-acc]'), rej = e.target.closest('[data-rej]');
  if (acc || rej) {
    const i = lines().indexOf(l);
    await suggestion((acc || rej).dataset[acc ? 'acc' : 'rej'], !!acc);
    if (!e.detail && !activeText() && !nextMarked(i)) focusLine(l.id);       // answered with the keyboard: on to the next one
    return;
  }
  const w = e.target.closest('.w');
  if (w) seek(l.words[+w.dataset.k][1] + 0.001);
  else if (e.target.closest('.text')) seek(l.s);
});
// Saves what is typed so far. Resolves once Python has it, also when a click just took the caret out of the Line.
// A save that failed was reported then, and is tried again only when it is asked for (again), or in that Line.
let saving = Promise.resolve();
const track = p => { saving = Promise.all([saving.catch(() => {}), p]); return p; };
async function flush(again) {
  while (changing) await changed;
  await save(again);
}
async function save(again) {
  if (renaming) document.activeElement.blur();
  if (restyle) track(saveStyle());
  const ids = [...unsaved].filter(([, s]) => s === 'typed' || (again && s === 'failed')).map(([id]) => id);
  const p = track(Promise.all(ids.map(saveLine)));
  const all = saving;
  try { await p; await all; } finally { if (saving === all) saving = Promise.resolve(); }      // until then another flush() waits for these too
  if (ids.length) renderAll();
}
linesEl.addEventListener('focusout', e => {
  if (e.relatedTarget === held) return;         // change() saves it, and the caret comes back
  const id = e.target.closest?.(TEXT)?.closest('.line')?.dataset.id;
  if (['typed', 'failed'].includes(unsaved.get(id))) track(saveLine(id)).then(renderAll);
  else if (id && drawn.get(id)?.parts[TEXT_AT] === null) setTimeout(renderAll);      // a Suggestion waited for the caret to leave
});
linesEl.addEventListener('input', e => {
  const id = e.target.closest(TEXT)?.closest('.line').dataset.id; if (!id) return;
  unsaved.set(id, 'typed'); drawn.get(id).parts[TEXT_AT] = null;
  $('#e-undo').disabled = false;
});
linesEl.addEventListener('keydown', e => {
  const line = e.target.closest('.line'), el = e.target.closest(TEXT), k = e.key; if (!line || e.ctrlKey || e.altKey || e.metaKey || e.isComposing) return;
  const id = line.dataset.id;
  if ((k === 'ArrowDown' || k === 'ArrowUp') && !e.shiftKey) {
    // from the first or last row of the text (or a Suggestion's buttons) to the Line above or below
    const down = k === 'ArrowDown', { focusNode: n, focusOffset: at } = getSelection(), box = el?.getBoundingClientRect();
    // after the space that ends a row the caret shows at the start of the next row, but measures as this one
    const r = el && ((n.data === ' ' && at === 1 && n.nextSibling) || getSelection().getRangeAt(0)).getClientRects()[0];
    if (el && (r ? (down ? r.bottom + r.height < box.bottom : r.top - r.height > box.top) : down !== caretOffset(el) > 0)) return;
    e.preventDefault(); stepLine(id, down ? 1 : -1);
  } else if (e.target.closest('.locked')) {
    if (k.length === 1 || ['Enter', 'Backspace', 'Delete'].includes(k)) { e.preventDefault(); answerFirst(); }
  } else if (!el) return;
  else if (k === 'Enter' && !e.shiftKey) { e.preventDefault(); splitFromCaret(); }
  else if (k === 'Backspace' && caretOffset(el) === 0 && getSelection().isCollapsed) {
    e.preventDefault();
    if (!e.repeat && typed(el)) mergeUp(id);      // an emptied Line waits for new text until the caret leaves
  }
});
$('#giveto').addEventListener('change', e => { const to = e.target.value; e.target.value = ''; if (to) give([...S.sel], to); });
function startRename(id) {
  const p = spkOf(id), n = $(`[data-spk="${id}"] .n`);
  n.outerHTML = `<input class="n" value="${esc(p.name)}">`;
  const inp = $('#speakers input.n');
  renaming = true; inp.focus(); inp.select();
  const finish = async ok => {
    if (!renaming) return;
    renaming = false; $('#speakers').put = null;
    const v = inp.value.trim();
    try { if (ok && v && v !== p.name) setView(await call('rename', p.id, v)); }
    finally { renderSpeakers(); }
  };
  const back = () => { if (document.activeElement === document.body) $(`[data-spk="${id}"] [data-rename]`)?.focus(); };
  inp.addEventListener('keydown', k => {
    if (k.key === 'Enter') track(finish(true).finally(back));
    if (k.key === 'Escape') { k.stopPropagation(); finish(false).then(back); }
  });
  inp.addEventListener('blur', () => track(finish(true)));
}
$('#speakers').addEventListener('click', e => {
  const li = e.target.closest('[data-spk]'), merge = e.target.closest('[data-merge]'); if (!li) return;
  const p = spkOf(li.dataset.spk);
  if (e.target.closest('[data-rename], span.n')) startRename(p.id);
  if (merge) {
    const into = S.view.speakers.filter(q => q.id !== p.id).map(q => ({ label: 'Merge into ' + q.name, dot: spkColor(q),
      run: async () => setView(await call('merge_speakers', p.id, q.id)) }));
    if (into.length > 1) openMenu(merge, into); else into[0].run();
  }
});
$('#suggs').addEventListener('click', e => {
  const acc = e.target.closest('[data-acc]'), rej = e.target.closest('[data-rej]'), id = e.target.closest('[data-line]')?.dataset.line;
  if (acc || rej) suggestion((acc || rej).dataset[acc ? 'acc' : 'rej'], !!acc);
  else if (id) { seek(lineById(id).s); reveal(drawn.get(id).el); focusLine(id); }
});
[['#s-all', 'accept_all'], ['#s-none', 'reject_all']].forEach(([b, name]) => $(b).addEventListener('click', async e => {
  const was = document.activeElement, at = lines().findIndex(l => l.id === was.closest('.line')?.dataset.id);
  await change(async () => setView(await call(name)));
  // pressed with the keyboard, and what had the focus is gone now
  if (!e.detail && was !== document.body && !was.checkVisibility() && !activeText()) goLine(lines()[Math.max(0, at)], true);
}));
$('#e-undo').addEventListener('click', () => step('undo'));
$('#e-redo').addEventListener('click', () => step('redo'));
['#e-split', '#e-merge', '#e-confirm'].forEach(b => $(b).addEventListener('mousedown', e => e.preventDefault()));   // keep the caret in the Line
$('#e-split').addEventListener('click', splitFromCaret);
$('#e-merge').addEventListener('click', () => { const l = activeLine(); if (l) mergeUp(l.id); });
$('#e-confirm').addEventListener('click', async () => {
  while (changing) await changed;
  const l = activeLine(); if (!l) return;
  const i = lines().indexOf(l);
  await saveLine(l.id);
  const now = lineById(l.id);
  if (now) setView(await call('confirm', l.id)); else renderAll();      // emptied: the Line is gone
  if (l.marked) nextMarked(now ? i : i - 1);
});
$('#e-next').addEventListener('click', () => nextMarked());

/* ---------- Find and replace (Ctrl+F) ---------- */
// at: every match as [Line number, which match in that Line]; now: the current one's number in `at`
const F = { at: [], now: -1, back: null };
const findPattern = s => new RegExp(s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/ /g, '\\s+'), 'giu');     // \s: a Suggestion's words have wider gaps
const firstShown = () => {
  const top = linesEl.getBoundingClientRect().top, els = linesEl.children; let a = 0, b = els.length;
  while (a < b) { const m = (a + b) >> 1; if (els[m].getBoundingClientRect().bottom > top) b = m; else a = m + 1; }
  return a;
};
function openFind() {
  if (!S.view || S.phase === 'tr') return;
  if ($('#find').hidden) F.back = keepFocus();
  $('#find').hidden = false;
  $('#f-find').focus(); $('#f-find').select();
  if (F.now < 0) refind(firstShown());
}
function closeFind(toMatch) {
  if ($('#find').hidden) return;
  $('#find').hidden = true;
  const [i, nth] = F.at[F.now] || [], el = toMatch && i >= 0 && textOf(lines()[i].id);
  F.at = []; F.now = -1; CSS.highlights.clear();
  if (!el) { if (toMatch) F.back(); return; }
  const r = matchesIn(el)[nth]; el.focus({ preventScroll: true });
  if (r) getSelection().setBaseAndExtent(r.startContainer, r.startOffset, r.endContainer, r.endOffset);
}
// Look again after a change. from: the Line number to go on from; without it the current match stays, or the one now in its place.
function refind(from) {
  if ($('#find').hidden) return;
  if (!S.view || S.phase === 'tr') { closeFind(); return; }
  const text = $('#f-find').value, was = from === undefined ? F.at[F.now] : [from, 0];
  F.at = [];
  if (text) {
    const re = findPattern(text);
    lines().forEach((l, i) => { const n = lineText(l).match(re)?.length || 0; for (let k = 0; k < n; k++) F.at.push([i, k]); });
  }
  F.now = F.at.length ? Math.max(0, was ? F.at.findIndex(([i, k]) => i > was[0] || (i === was[0] && k >= was[1])) : 0) : -1;
  showFound();
}
function showFound() {
  $('#f-count').textContent = F.at.length ? `${F.now + 1} of ${F.at.length}` : $('#f-find').value ? 'No matches' : '';
  $('#f-prev').disabled = $('#f-next').disabled = $('#f-all').disabled = !F.at.length;
  paintFound();
}
function goFound(by) {
  if (!F.at.length) return;
  F.now = (F.now + by + F.at.length) % F.at.length;
  reveal(drawn.get(lines()[F.at[F.now][0]].id).el);
  showFound();
}
// The matches as ranges in a Line's text on screen; the new words of a Suggestion aren't the Line's text yet
function matchesIn(el) {
  const nodes = [], walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT); let text = '';
  while (walk.nextNode()) if (!walk.currentNode.parentElement.closest('ins')) { nodes.push([text.length, walk.currentNode]); text += walk.currentNode.data; }
  const place = at => { const [start, node] = nodes.findLast(([s]) => s <= at); return [node, Math.min(at - start, node.length)]; };
  return [...text.matchAll(findPattern($('#f-find').value))].map(m => {
    const [startContainer, startOffset] = place(m.index), [endContainer, endOffset] = place(m.index + m[0].length - 1);
    return new StaticRange({ startContainer, startOffset, endContainer, endOffset: endOffset + 1 });
  });
}
// Only the Lines in view are marked: a letter has tens of thousands of matches in a long transcript
function paintFound() {
  if ($('#find').hidden) return;
  const all = [], bottom = linesEl.getBoundingClientRect().bottom, [now, nth] = F.at[F.now] || [];
  let current = [];
  if (F.at.length) for (let i = firstShown(), el = linesEl.children[i]; el && el.getBoundingClientRect().top < bottom; el = el.nextElementSibling, i++) {
    const found = matchesIn(el.children[TEXT_AT]);
    if (i === now) current = found.splice(nth, 1);
    all.push(...found);
  }
  CSS.highlights.set('found', new Highlight(...all)); CSS.highlights.set('found-now', new Highlight(...current));
}
linesEl.addEventListener('scroll', paintFound);
new ResizeObserver(paintFound).observe(linesEl);
$('#f-find').addEventListener('input', () => {
  const from = F.at[F.now]?.[0] ?? firstShown();
  refind(from);
  if (F.at.length) goFound(0);
});
$('#find').addEventListener('keydown', e => { if (e.key === 'Enter' && e.target.matches('input')) { e.preventDefault(); goFound(e.shiftKey ? -1 : 1); } });
$('#f-next').addEventListener('click', () => goFound(1));
$('#f-prev').addEventListener('click', () => goFound(-1));
$('#f-close').addEventListener('click', () => closeFind(true));
$('#f-all').addEventListener('click', () => change(async () => {
  const r = await call('replace', $('#f-find').value, $('#f-repl').value, false);
  setView(r.view);
  toast(`${r.changed} replaced` + (r.skipped ? `. ${r.skipped} Line${r.skipped > 1 ? 's' : ''} skipped: accept or reject the Suggestion first` : ''), 5000);
}));

/* ---------- Keyboard ---------- */
document.addEventListener('keydown', e => {
  const c = e.ctrlKey || e.metaKey;
  // Ctrl with a letter of another alphabet: that key's Latin letter (not e.code, which is the place of the key)
  const k = c && /^[^\x00-\x7f]$/.test(e.key) && e.keyCode >= 65 && e.keyCode <= 90 ? String.fromCharCode(e.keyCode).toLowerCase() : e.key;
  const panel = $('.panel.open');
  if (k === 'Escape') {
    if ($('#help:popover-open, #menu:popover-open, :is(select:open)')) return;       // those close by themselves (:is: not every browser knows :open)
    if (panel) closePanels(); else if (!$('#find').hidden) closeFind(true); else if (S.sel.size) { S.sel.clear(); showPicked(); }
    else $$('.toast.stay').at(-1)?.remove();
    return;
  }
  if (panel && c && (k === 'Enter' || k.toLowerCase() === 's')) { e.preventDefault(); $('footer .btn.primary', panel)?.click(); return; }
  if (c && k.toLowerCase() === 'o') { e.preventDefault(); pickAndOpen(); return; }
  if (c && k === ',' && !$('#b-settings').hidden) { e.preventDefault(); openPanel('p-set'); return; }
  if (!$('#work').hidden && c && !panel) {
    const map = { t: e.shiftKey ? '#b-tidy' : '#b-transcribe', e: '#b-export', a: e.shiftKey ? '#b-ae' : null, h: '#t-video' };
    const sel = map[k.toLowerCase()];
    if (sel) { e.preventDefault(); if (!$(sel).disabled && !$(sel).hidden) $(sel).click(); return; }
  }
  if (!$('#work').hidden && !panel) {
    // Ctrl+Z and Ctrl+Y undo typing while there is some in the Line, else the last change
    const el = activeText(), l = el && lineById(el.closest('.line').dataset.id);
    const typing = l && typed(el) !== lineText(l);
    const undo = c && !e.shiftKey && k.toLowerCase() === 'z', redo = c && (k.toLowerCase() === 'y' || (e.shiftKey && k.toLowerCase() === 'z'));
    if (c && (k === ' ' || e.code === 'Space')) { e.preventDefault(); setPlaying(!S.playing); }
    else if (e.altKey && !c && k === 'ArrowLeft') { e.preventDefault(); seek(S.t - 3); }
    else if (e.altKey && !c && k === 'ArrowRight') { e.preventDefault(); seek(S.t + 3); }
    else if (c && !e.shiftKey && k.toLowerCase() === 'f') { e.preventDefault(); openFind(); }
    else if (document.activeElement?.matches('input:not([type="range"]), textarea, select')
      && !(document.activeElement === held && !held.value && (undo || redo))) return;      // these keys are the box's own there
    else if (k === 'F8') { e.preventDefault(); nextMarked(); }
    else if (c && e.shiftKey && k === 'Enter') { e.preventDefault(); $('#s-all').click(); }
    else if (c && e.shiftKey && k === 'Backspace') { e.preventDefault(); $('#s-none').click(); }
    else if (c && k === 'Enter') { e.preventDefault(); (document.activeElement?.closest?.('.line [data-acc], .line [data-rej]') || $('#e-confirm')).click(); }
    else if (undo && !typing) { e.preventDefault(); if (changing) step('undo'); else $('#e-undo').click(); }      // meanwhile the button may still be off
    else if (redo && !typing) { e.preventDefault(); if (changing) step('redo'); else $('#e-redo').click(); }
  }
});

/* ---------- Panels, menus, tooltips, help ---------- */
// The panel takes the focus, and what it covers can't be reached until it closes. The top bar stays usable.
let panelBack = null;       // gives the focus back to where it was before the panel
const workInert = () => { $('#work').inert = opening > 0 || !!$('.panel.open'); };
async function openPanel(id) {
  await flush();
  const back = document.activeElement.closest('.panel') ? panelBack : keepFocus();
  if (id === 'p-export') await renderOuts();       // before the open one closes: another may open meanwhile
  if (id === 'p-models') await fillModels();
  closePanels(true);
  if (id === 'p-tr') fillTranscribe();
  if (id === 'p-set') fillSettings();
  panelBack = back;
  $('#' + id).classList.add('open'); $('#scrim').classList.add('show');
  $('#start').inert = true; workInert();
  $('select, input, button:not([aria-pressed="false"])', $(`#${id} .body`)).focus();
  if (id === 'p-style') openStyle();
}
function closePanels(quiet) {
  const panel = $('.panel.open'), inside = panel?.contains(document.activeElement);
  panel?.classList.remove('open');
  $('#scrim').classList.remove('show'); $('#start').inert = false; workInert();
  if (restyle) saveStyle();       // a change made just now
  if (!quiet) stopPreview();
  try { $('#help').hidePopover(); $('#menu').hidePopover(); } catch { }
  if (quiet || !panel || !(inside || document.activeElement === document.body)) return;
  panelBack();
  // it came from what is gone now (the start screen's list, a Line): to the panel's own button
  if (inside && (panel.contains(document.activeElement) || document.activeElement === document.body)) $(`[aria-controls="${panel.id}"]`).focus();
}
$('#scrim').addEventListener('click', () => closePanels());
$$('[data-close]').forEach(b => b.addEventListener('click', () => closePanels()));
$$('.top [aria-controls]').forEach(b => b.addEventListener('click', () => openPanel(b.getAttribute('aria-controls'))));
$('#b-tidy').addEventListener('click', () => S.init.llms.length ? startTidy(false) : openPanel('p-models'));

function place(pop, anchor, gap = 6) {
  const a = anchor.getBoundingClientRect(), p = pop.getBoundingClientRect();
  let x = a.left + a.width / 2 - p.width / 2, y = a.bottom + gap;
  if (y + p.height > innerHeight - 8) y = a.top - gap - p.height;
  x = Math.max(8, Math.min(x, innerWidth - p.width - 8));
  pop.style.left = x + 'px'; pop.style.top = y + 'px';
}
function openMenu(anchor, items, unfocused) {
  const m = $('#menu');
  if (m.for === anchor && performance.now() - m.shut < 100) return;       // this click on its button has just closed it
  m.innerHTML = items.map((it, i) => `<button data-i="${i}" ${'current' in it ? `role="menuitemradio" aria-checked="${it.current}"` : 'role="menuitem"'}>${it.dot ? `<i class="dot" style="--c:${it.dot}"></i>` : ''}<span>${esc(it.label)}${it.sub ? `<small>${esc(it.sub)}</small>` : ''}</span>${it.key ? `<kbd>${it.key}</kbd>` : ''}</button>`).join('');
  m.onclick = e => { const b = e.target.closest('[data-i]'); if (!b) return; m.hidePopover(); m.shut = 0; items[+b.dataset.i].run(); };      // which may open the next one here
  m.for = anchor; m.ariaLabel = anchor.ariaLabel || anchor.innerText;
  m.showPopover(); m.scrollTop = 0; place(m, anchor); anchor.ariaExpanded = true;
  if (!unfocused) $('button', m).focus();         // closing it gives the focus back by itself
}
$('#menu').addEventListener('beforetoggle', e => { if (e.newState === 'closed') { e.target.shut = performance.now(); e.target.for.ariaExpanded = null; } });
$('#menu').addEventListener('keydown', e => {
  const all = $$('button', e.currentTarget), at = all.indexOf(document.activeElement);
  if (e.key === 'Tab') e.currentTarget.hidePopover();       // and on from its button
  const to = { ArrowDown: (at + 1) % all.length, ArrowUp: at - 1, Home: 0, End: -1 }[e.key];
  if (to !== undefined) { e.preventDefault(); all.at(to).focus(); }
});

const tip = $('#tip'); let tipTimer, tipFor;
function showTip(el) {
  if (el === tipFor) return;
  hideTip(); if (!el || el.disabled) return;
  tipFor = el;
  const keys = el.dataset.key ? el.dataset.key.split(' / ').map(k => `<kbd>${esc(k)}</kbd>`).join('') : '';
  tip.innerHTML = `<span>${esc(el.dataset.tip)}</span>${keys}`;
  el.setAttribute('aria-describedby', 'tip');
  tipTimer = setTimeout(() => { tip.classList.add('show'); place(tip, el); }, 380);
}
document.addEventListener('pointerover', e => showTip(e.target.closest('[data-tip]')));
document.addEventListener('focusin', e => { if (e.target.matches('[data-tip]:focus-visible')) showTip(e.target); });
document.addEventListener('focusout', hideTip);
function hideTip() { clearTimeout(tipTimer); tip.classList.remove('show'); tipFor?.removeAttribute('aria-describedby'); tipFor = null; }
document.addEventListener('pointerdown', hideTip);
document.addEventListener('keydown', hideTip, true);
document.addEventListener('scroll', hideTip, true);

const HELP = {
  model: ['Which speech model listens.', 'whisper-large-v3 works for most languages.'],
  lang: ['Auto listens to the first 30 seconds and guesses the language. Pick it yourself when the start is music or a different language.', 'A Serbian vlog with an English intro: pick Serbian.'],
  track: ['The file has more than one sound track. This one is listened to.', 'A camera that puts its own microphone on track 1 and the clip-on one on track 2: pick 2.'],
  spk: ['How many different people talk. Auto lets it count; an exact number helps when two voices sound alike.', 'A podcast with two hosts: 2.'],
  vad: ['Cuts out the quiet parts before listening, so it runs faster and doesn\u2019t invent words in silence. Turn it off only if quiet speech goes missing.', 'A long pause between questions stays empty instead of turning into \u201cThank you.\u201d'],
  denoise: ['Before listening, an AI model pulls the voices out of the music, wind and room noise (the one that separates stems, so it beats plain noise removal). Adds about 4 minutes per hour of sound.', 'An interview next to a busy street, or a vlog with music under the talking.'],
  hint: ['Names and words it should spell your way, separated by commas.', '\u201cMarko, Jelena, AutoCaption\u201d so it doesn\u2019t write \u201cJelly Nah\u201d or \u201cauto caption\u201d.'],
  task: ['Transcribe writes what is said, in the language it is said in. To English translates it while listening.', 'A Spanish clip that needs English captions: To English.'],
  multi: ['Lets the language change partway through. Leave it off if the whole video is in one language; it\u2019s steadier.', 'An interview that switches between Serbian and English.'],
  clip: ['Only listens between two times (seconds or minutes:seconds), to save time on long files. Times stay true to the whole video.', '01:30 to 04:00 to caption a single answer.'],
  compute: ['How precisely the model does its maths on the graphics card. float16 is the most accurate. int8_float16 uses about half the memory.', 'Leave it on float16: when the card is short of memory, int8_float16 is used by itself.'],
  prev: ['Uses what it already wrote to understand what comes next, which keeps names and spelling consistent. Turn it off if it starts repeating the same sentence.', 'A ten-minute stretch where every line says \u201cand then we went\u201d: turn it off and run again.'],
  hal: ['If text appears during a silence longer than this, it\u2019s thrown away as made up. 0 turns it off.', '2 s removes a \u201cThanks for watching!\u201d it invents over the end music.'],
  sil: ['How long a pause must last before it counts as silence and gets skipped.', '500 ms skips the gaps between sentences; 2000 ms skips only long pauses.'],
  pad: ['Extra time kept around each piece of speech so the first and last sounds aren\u2019t cut off.', '400 ms. Raise it if words lose their first letter.'],
  chars: ['The most characters on one row of a Caption. Longer Lines are cut into several Captions.', '42 is the usual TV limit; 32 suits vertical video.'],
  rows: ['How many rows one Caption can have.', '1 row for short social clips, 2 for interviews.'],
  max: ['The longest a single Caption stays on screen before the next one takes over.', '6 s. Lower it for fast talkers.'],
  min: ['The shortest a Caption stays on screen, so quick words can still be read.', '1 s. A lone \u201cYes.\u201d still stays up for a second.'],
  mcp: ['While this window is open, an AI on this PC can use AutoCaption through this address (MCP): transcribe, read and edit the transcript, export. It ends with a key, so treat it like a password.', 'Press Copy, then tell Claude Code: \u201cconnect to the MCP server at\u201d and paste.'],
  aepanel: ['Copies the AutoCaption panel into After Effects (Windows asks for permission). In After Effects, turn on Edit \u2192 Preferences \u2192 Scripting & Expressions \u2192 \u201cAllow Scripts to Write Files and Access Network\u201d, then open Window \u2192 AutoCaption.jsx.', 'Select a footage layer, press Open in AutoCaption, transcribe and edit here, then press Add captions.'],
};
const help = $('#help'); let helpBtn = null;
document.addEventListener('click', e => {
  const b = e.target.closest('.help'); if (!b) return;
  const [text, ex] = HELP[b.dataset.help];
  const name = b.getAttribute('aria-label').replace(/^About (the )?/, '');
  help.showPopover();         // before it has its text, so that a screen reader says it
  help.innerHTML = `<b>${esc(name[0].toUpperCase() + name.slice(1))}</b><p>${esc(text)}</p><p class="ex">${esc(ex)}</p>`;
  if (helpBtn) helpBtn.setAttribute('aria-expanded', 'false');
  helpBtn = b; b.setAttribute('aria-expanded', 'true');
  place(help, b);
});
help.addEventListener('toggle', e => { if (e.newState === 'closed' && helpBtn) helpBtn.setAttribute('aria-expanded', 'false'); });

// segmented buttons and range outputs
document.addEventListener('click', e => {
  const b = e.target.closest('[data-seg] button'); if (!b) return;
  $$('button', b.parentElement).forEach(x => x.setAttribute('aria-pressed', x === b ? 'true' : 'false'));
  if (b.closest('#p-style')) styleChanged();
});
const UNIT = { size: ' px', lh: '', sw: ' px', shd: ' px', shs: ' px', bo: '%', bp: ' px', br: ' px', m: '%', mw: '%', len: ' fr' };
$$('input[type="range"]').forEach(r => {
  const out = r.parentElement.querySelector('output'); if (!out) return;
  const unit = r.dataset.v ? UNIT[r.dataset.v] : out.textContent.replace(/^[\d.]+/, '');
  const set = () => { r.ariaValueText = out.textContent = r.value + unit; };
  set(); r.addEventListener('input', set);
});
const segVal = el => $('[aria-pressed="true"]', el)?.dataset.val;
const setSeg = (el, v) => $$('button', el).forEach(b => b.setAttribute('aria-pressed', String(b.dataset.val === String(v))));

/* ---------- Theme ---------- */
const mq = matchMedia('(prefers-color-scheme: dark)');
const isDark = () => (document.documentElement.dataset.theme || (mq.matches ? 'dark' : 'light')) === 'dark';
function themed() { readColors(); window.pywebview?.api?.set_dark(isDark()); }
// 'light', 'dark' or 'auto' (follows Windows)
function applyTheme(th) { if (th === 'light' || th === 'dark') document.documentElement.dataset.theme = th; else delete document.documentElement.dataset.theme; themed(); }
mq.addEventListener('change', themed);

/* ---------- Toast ---------- */
// ms 0: stays until clicked (errors), and its text can be selected
function toast(msg, ms = 2600) {
  $$('.toast').forEach(x => { if (x.textContent === msg || !x.matches('.stay')) x.remove(); });
  const t = document.createElement('div');
  t.className = ms ? 'toast' : 'toast stay'; t.textContent = msg;
  $('#toasts').append(t);
  if (ms) setTimeout(() => t.remove(), ms);
  else t.addEventListener('click', () => { if (getSelection().isCollapsed) t.remove(); });
  return t;
}

/* ---------- Transcribing, tidying and the progress bar ---------- */
const reduce = matchMedia('(prefers-reduced-motion: reduce)');
const P = { cur: 0, prev: -1, switched: 0, label: '', stage: '', from: 0, p0: 0, end: 0, p: 0, shown: 0 };
const BAR_H = 30;
function canvas2d(cv) {
  const dpr = devicePixelRatio || 1, w = cv.clientWidth || cv.width / dpr, h = BAR_H;
  if (cv.width !== Math.round(w * dpr) || cv.height !== h * dpr) { cv.width = Math.round(w * dpr); cv.height = h * dpr; }
  const c = cv.getContext('2d'); c.setTransform(dpr, 0, 0, dpr, 0, 0); c.clearRect(0, 0, w, h);
  return [c, w, h];
}
// the styles set their own opacity, so each is drawn on its own layer and the layers are faded into each other
const layers = [document.createElement('canvas'), document.createElement('canvas')];
function drawProgress(now) {
  const cv = $('#pcanvas'), [c, w, h] = canvas2d(cv);
  const p = P.shown, fx = Math.max(6, p * (w - 14)), t = now / 1000;
  if (reduce.matches) { bar(c, 0, w, h, 6, COL.track); bar(c, 0, fx, h, 6, COL.fill); return; }
  if (now - P.switched > 5000) { P.prev = P.cur; P.cur = (P.cur + 1) % PSTYLES.length; P.switched = now; }
  const a = Math.min(1, (now - P.switched) / 450);
  const layer = (k, style, alpha) => {
    const L = layers[k]; L.width = cv.width; L.height = cv.height;
    const lc = L.getContext('2d'); lc.setTransform(cv.width / w, 0, 0, cv.height / h, 0, 0);
    PSTYLES[style][1](lc, w, h, p, t, fx);
    c.save(); c.setTransform(1, 0, 0, 1, 0, 0); c.globalAlpha = alpha; c.drawImage(L, 0, 0); c.restore();
  };
  if (a < 1 && P.prev >= 0) layer(0, P.prev, 1 - a);
  layer(1, P.cur, a < 1 && P.prev >= 0 ? a : 1);
}
function runProgress(label) {
  Object.assign(P, { label, stage: '', from: performance.now(), p0: 0, end: 0, p: 0, shown: 0, switched: performance.now(), prev: -1, cur: Math.floor(Math.random() * PSTYLES.length) });
  $('#plbl').textContent = label; $('#pcancel').disabled = false; $('#progress').hidden = false;
}
// The time left is worked out when progress comes in and counts down in between. Measured from where the work itself
// starts: until the first progress, each new stage (loading a model...) moves that point forward. What an earlier run
// already did comes as progress before the first stage (p0) and says nothing about the speed.
function stageStarted({ label, stage }) {
  if (label !== P.label) Object.assign(P, { label, p0: 0, p: 0, shown: 0, end: 0 });
  P.stage = stage;
  if (P.p === P.p0) P.from = performance.now();
  if (!$('#pcancel').disabled) $('#plbl').textContent = stage === 'Listening' ? label : stage;
}
function progressed(p) {
  const now = performance.now();
  if (!P.stage) P.p0 = p;
  if (p > P.p) P.end = p - P.p0 > 0.03 ? now + (now - P.from) / (p - P.p0) * (1 - p) : 0;
  P.p = p;
}
function stopProgress() { $('#progress').hidden = true; }
function readTr() {
  const v = id => $(id).value, from = v('#a-from').trim(), to = v('#a-to').trim();
  return {
    model: v('#tr-model'), language: v('#tr-lang'), speakers: v('#tr-spk'), vad: $('#tr-vad').checked, denoise: $('#tr-denoise').checked, hint: v('#tr-hint').trim(),
    task: segVal($('#a-task')), multilingual: $('#a-multi').checked,
    clip: from || to ? `${from || '0'}-${to || Math.ceil(S.dur)}` : null,
    track: S.file.tracks.length > 1 ? +v('#tr-track') : null,
    compute_type: v('#a-compute'), condition_on_previous_text: $('#a-prev').checked,
    hallucination_silence_threshold: +v('#a-hal') || null,
    vad_min_silence_ms: +v('#a-sil'), vad_speech_pad_ms: +v('#a-pad'),
  };
}
async function fillEarlier() {
  const f = S.file, all = await call('backups'); if (S.file !== f) return;
  $('#tr-earlier').hidden = !all.length;
  const year = new Date().getFullYear();
  $('#tr-backups').innerHTML = all.map(b => {
    const when = new Date(b.time);
    const day = when.toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', year: when.getFullYear() === year ? undefined : 'numeric' });
    return `<option value="${esc(b.name)}">${day} · ${b.lines} Line${b.lines === 1 ? '' : 's'}</option>`;
  }).join('');
}
$('#tr-restore').addEventListener('click', async () => {
  setView(await call('restore', $('#tr-backups').value));
  closePanels(); toast('Earlier transcript restored');
});
const canTranscribe = () => WEB || S.init.whisper.length && S.init.runtimes.some(r => r.key === 'whisper_python' && r.found);
function fillTranscribe() {
  const now = $('#tr-model').value, model = S.init.whisper.includes(now) ? now : S.init.settings.whisper_model;
  $('#tr-model').innerHTML = S.init.whisper.map(m => `<option ${m === model ? 'selected' : ''}>${esc(m)}</option>`).join('') || '<option value="">None found</option>';
  if (S.view?.hint && !$('#tr-hint').value) $('#tr-hint').value = S.view.hint;
  const again = !!S.view;
  $('#tr-start').textContent = !canTranscribe() ? 'Get a speech model…' : again ? 'Transcribe again' : 'Transcribe';
  $('#tr-start').dataset.tip = !canTranscribe() ? 'Shows the models to download' : again ? 'Replaces the transcript. Ctrl+Z brings the old one back' : 'Start';
  $('#tr-earlier').hidden = true; fillEarlier();
}
// the Serbian model for Serbian and its neighbours (it only knows Serbian), another one for the rest
$('#tr-lang').addEventListener('change', e => {
  const lang = e.target.value, usual = S.init.settings.whisper_model, sr = ['sr', 'hr', 'bs'].includes(lang), isSr = m => /-sr$/i.test(m);
  const fits = S.init.whisper.filter(m => lang === 'auto' ? m === usual : isSr(m) === sr);
  if (fits.length && !fits.includes($('#tr-model').value)) $('#tr-model').value = fits.includes(usual) ? usual : fits[0];
});
$('#tr-tidy').addEventListener('change', e => call('save_settings', { tidy_after: e.target.checked }));
async function startTranscribe(force, closeAe) {
  const o = readTr(), tidy = $('#tr-tidy').checked;
  if (o.model) S.init.settings.whisper_model = o.model;      // Python saves it as the usual one
  await flush();
  if (S.phase !== 'idle') return;
  closePanels(); setPlaying(false);
  S.phase = 'tr'; S.live = []; S.sel.clear(); renderAll(); linesEl.scrollTop = 0; runProgress('Transcribing');
  try { await call('transcribe', o, tidy, !!force, !!closeAe); }
  catch { S.phase = 'idle'; stopProgress(); renderAll(); }
}
async function startTidy(force, closeAe) {
  await flush();
  if (S.phase !== 'idle' || !S.view) return;
  closePanels();
  S.phase = 'tidy'; buttons(); runProgress('Tidying up');
  try { await call('tidy', !!force, !!closeAe); }
  catch { S.phase = 'idle'; stopProgress(); buttons(); }
}
$('#tr-start').addEventListener('click', () => canTranscribe() ? startTranscribe(false) : openPanel('p-models'));
$('#pcancel').addEventListener('click', () => { call('cancel'); $('#plbl').textContent = 'Stopping…'; $('#pcancel').disabled = true; });

// Python -> page
window.AC = {
  event(kind, d) {
    if (kind === 'open') { if (S.phase === 'idle') openFile(d); else S.next = d; }
    else if (kind === 'stage') { if ($('#progress').hidden) runProgress(d.label); stageStarted(d); }
    else if (kind === 'progress') progressed(d);
    else if (kind === 'note') toast(d, 5000);
    else if (kind === 'warning') toast(d, 0);
    else if (kind === 'words' && S.phase === 'tr') {
      const l = { id: 'live' + S.live.length, s: d[0][1], e: d[d.length - 1][2], words: d.map(w => [w[0], w[1], w[2], 0]), marked: false };
      S.live.push(l);
      const parts = lineParts(l);
      linesEl.insertAdjacentHTML('beforeend', lineHtml(l, parts, true));
      drawn.set(l.id, { el: linesEl.lastElementChild, parts });
      if (!S.playing) linesEl.lastElementChild.scrollIntoView({ block: 'nearest' });
    }
    else if (kind === 'transcribed') { S.phase = 'tidy'; S.live = []; linesEl.scrollTop = 0; setView(d); }     // 'idle' follows when there is no Tidy-up
    else if (kind === 'tidied') { setView(d.view); toast(d.count ? `${d.count} Suggestion${d.count > 1 ? 's' : ''} to review` : 'Nothing to tidy up'); }
    else if (kind === 'stopped') { S.phase = 'idle'; S.live = []; setView(d.view); toast('Stopped. ' + d.note, 8000); }
    else if (kind === 'error') { S.phase = 'idle'; S.live = []; renderAll(); failed(d); }
    else if (kind === 'idle') { S.phase = 'idle'; stopProgress(); renderAll(); if (S.next) { openFile(S.next); S.next = null; } }
    else if (kind === 'model') modelProgress(d);
    else if (kind === 'models') modelEnded(d);
    else if (kind === 'exported') toast(`Saved ${d.length} file${d.length > 1 ? 's' : ''} next to the video`, 4000);
    else if (kind === 'export_failed') toast(d, 0);
    else if (kind === 'close') { call('close_seen'); closeWindow(); }
    else if (kind === 'view') { setView(d.view); toast(d.note, 4000); }
    else if (kind === 'maximized') { document.documentElement.classList.toggle('maxed', d); $('#w-max').setAttribute('aria-label', d ? 'Restore' : 'Maximise'); }
  },
};

/* ---------- Window controls (the top bar is the title bar) ---------- */
$('#w-top').addEventListener('pointerdown', e => { if (!e.button) call('win_top'); });
$('#w-min').addEventListener('click', () => call('win_min'));
$('#w-max').addEventListener('click', () => call('win_max'));
$('#w-close').addEventListener('click', closeWindow);
// Also for Alt+F4 and the taskbar: Python sends 'close'
async function closeWindow() {
  await flush(true).catch(() => {});
  const ask = (label, run) => openMenu($('#w-close'), [{ label, run }, { label: 'Keep working', run: () => {} }]);
  const close = async () => { if ((await call('win_close'))?.busy) ask('Stop and close', () => call('win_close', true)); };
  if (unsaved.size) ask('Close without saving', close); else close();
}

/* ---------- Caption style ---------- */
const IN_OPTS = [['none', 'None'], ['fade', 'Fade'], ['slide_up', 'Slide up'], ['pop', 'Pop'], ['blur_in', 'Blur in'], ['drop_in', 'Drop in'],
  ['typewriter', 'Typewriter'], ['wipe', 'Wipe'], ['tracking', 'Tracking in'], ['letter_wave', 'Letter wave'], ['unfold', 'Unfold'],
  ['rise_words', 'Word stack'], ['land', 'Land'], ['focus_pull', 'Focus pull']];
const DURING_OPTS = [['none', 'Nothing'], ['karaoke', 'Highlight the spoken word'], ['word_reveal', 'Reveal word by word'],
  ['word_pop', 'Pop the spoken word'], ['dim_unsaid', 'Dim what\u2019s not said yet'], ['word_lift', 'Hop the spoken word']];
const OUT_NAME = n => n.replace(' in', ' out').replace('Drop out', 'Drop away').replace('Slide up', 'Slide down').replace('Unfold', 'Fold').replace('Land', 'Lift off');
$('#s-in').innerHTML = IN_OPTS.map(([v, n]) => `<option value="${v}">${n}</option>`).join('');
$('#s-out').innerHTML = IN_OPTS.map(([v, n]) => `<option value="${v}">${OUT_NAME(n)}</option>`).join('');
$('#s-dur').innerHTML = DURING_OPTS.map(([v, n]) => `<option value="${v}">${n}</option>`).join('');
const WEIGHT = { Regular: 400, Medium: 500, SemiBold: 600, Bold: 700, Black: 900 };

const usedStyle = () => S.init.styles.includes(S.view.style) ? S.view.style : 'Default';      // deleted since: as captions.style_of()
let style;      // the picked style as it was saved: the panel has no control for all of it (the shadow's opacity)
async function loadStyle(name) { style = await call('style', name); writeStyle(toUi(style)); }
// the panel's flat values <-> the saved style (captions.py DEFAULT_STYLE)
function toUi(b) {
  return { font: b.font_family, weight: b.font_style, size: b.size, fill: b.fill.toLowerCase(), caps: b.all_caps, lh: b.line_spacing, align: b.align,
    stroke: b.outline.color.toLowerCase(), sw: b.outline.on ? b.outline.width : 0, sh: b.shadow.on, shc: b.shadow.color.toLowerCase(),
    shd: b.shadow.distance, shs: b.shadow.softness, box: b.box.on, boxc: b.box.color.toLowerCase(), bo: b.box.opacity, bp: b.box.padding,
    br: b.box.radius, pos: b.place.edge, m: b.place.margin, mw: b.place.max_width, in: b.motion.in, out: b.motion.out,
    during: b.motion.during, len: b.motion.frames, ease: b.motion.easing, hl: b.motion.highlight.toLowerCase(), spk: b.speaker_colors };
}
function toBackend(u) {
  return { font_family: u.font, font_style: u.weight, font: `${u.font.replace(/ /g, '')}-${u.weight}`, size: u.size, fill: u.fill,
    all_caps: u.caps, line_spacing: u.lh, align: u.align, outline: { on: u.sw > 0, color: u.stroke, width: u.sw },
    shadow: { on: u.sh, color: u.shc, opacity: style.shadow.opacity, distance: u.shd, softness: u.shs },
    box: { on: u.box, color: u.boxc, opacity: u.bo, padding: u.bp, radius: u.br }, place: { edge: u.pos, margin: u.m, max_width: u.mw },
    motion: { in: u.in, out: u.out, frames: u.len, during: u.during, easing: u.ease, highlight: u.hl }, speaker_colors: u.spk };
}
function readStyle() {
  const st = {};
  $$('#p-style [data-v]').forEach(el => {
    const k = el.dataset.v;
    if (el.matches('[data-seg]')) st[k] = segVal(el);
    else if (el.type === 'checkbox') st[k] = el.checked;
    else if (el.type === 'range') st[k] = +el.value;
    else st[k] = el.value;
  });
  return st;
}
function writeStyle(st) {
  if (![...$('#s-font').options].some(o => o.value === st.font)) $('#s-font').insertAdjacentHTML('beforeend', `<option>${esc(st.font)}</option>`);
  $$('#p-style [data-v]').forEach(el => {
    const k = el.dataset.v, v = st[k];
    if (el.matches('[data-seg]')) setSeg(el, v);
    else if (el.type === 'checkbox') el.checked = v;
    else { el.value = v; el.dispatchEvent(new Event('input')); }
  });
}
const readCutting = () => ({ max_chars: +$('#c-chars').value, max_rows: +segVal($('#c-rows')), max_secs: +$('#c-max').value, min_secs: +$('#c-min').value });
function writeCutting(c) {
  [['#c-chars', c.max_chars], ['#c-max', c.max_secs], ['#c-min', c.min_secs]].forEach(([id, v]) => { $(id).value = v; $(id).dispatchEvent(new Event('input')); });
  setSeg($('#c-rows'), c.max_rows);
}
const px = n => `calc(${n} * 100cqw / 1920)`;
const SPKFILL = '#8DB6EA';
function applyStyle(st) {
  const cap = $('#cap'), wrap = $('#capwrap'), set = (k, v) => cap.style.setProperty(k, v);
  set('--font', `"${st.font}", sans-serif`); set('--weight', WEIGHT[st.weight] || 500); set('--size', st.size); set('--lh', st.lh);
  set('--fill', st.spk ? SPKFILL : st.fill); set('--case', st.caps ? 'uppercase' : 'none'); set('--align', st.align);
  set('--stroke', st.stroke); set('--stroke-w', px(st.sw * 2));
  const alpha = percent => Math.round(percent * 2.55).toString(16).padStart(2, '0');
  set('--shadow-css', st.sh ? `${px(st.shd)} ${px(st.shd)} ${px(st.shs)} ${st.shc}${alpha(style.shadow.opacity)}` : 'none');
  set('--box', st.box ? st.boxc + alpha(st.bo) : 'transparent'); set('--pad', st.box ? px(st.bp) : '0px'); set('--rad', px(st.br));
  cap.style.transformOrigin = `${st.align} ${st.pos}`;
  wrap.style.width = st.mw + '%';
  wrap.style.setProperty('--justify', { left: 'flex-start', center: 'center', right: 'flex-end' }[st.align]);
  wrap.style.top = st.pos === 'top' ? st.m + '%' : ''; wrap.style.bottom = st.pos === 'bottom' ? st.m + '%' : '';
}
const EASE = { smooth: 'cubic-bezier(.2,.8,.2,1)', snappy: 'cubic-bezier(.6,0,.1,1)', bouncy: 'cubic-bezier(.34,1.7,.64,1)' };
const KF = {
  fade: [{ opacity: 0 }, { opacity: 1 }],
  slide_up: [{ opacity: 0, transform: 'translateY(.6em)' }, { opacity: 1, transform: 'none' }],
  pop: [{ opacity: 0, transform: 'scale(.6)' }, { opacity: 1, transform: 'scale(1.06)', offset: 0.7 }, { opacity: 1, transform: 'scale(1)' }],
  blur_in: [{ opacity: 0, filter: 'blur(12px)' }, { opacity: 1, filter: 'blur(0)' }],
  drop_in: [{ opacity: 0, transform: 'translateY(-.8em)' }, { opacity: 1, transform: 'none' }],
  wipe: [{ clipPath: 'inset(-20% 100% -20% 0)' }, { clipPath: 'inset(-20% 0 -20% 0)' }],
  tracking: [{ opacity: 0, letterSpacing: '.45em' }, { opacity: 1, letterSpacing: '0em' }],
  unfold: [{ opacity: 0, transform: 'scaleY(0)' }, { opacity: 1, transform: 'scaleY(1)' }],
  land: [{ opacity: 0, transform: 'scale(1.3)' }, { opacity: 1, transform: 'scale(1)' }],
  focus_pull: [{ opacity: 0, filter: 'blur(8px)', transform: 'scale(1.04)' }, { opacity: 1, filter: 'blur(0)', transform: 'scale(1)' }],
};
let pv = { run: 0, timers: [] };
function stopPreview() { pv.run++; pv.timers.forEach(clearTimeout); pv.timers = []; }
function later(ms, fn) { const run = pv.run; pv.timers.push(setTimeout(() => { if (run === pv.run) fn(); }, ms)); }
async function startPreview() {
  stopPreview();
  const run = pv.run, rows = await call('sample_rows', readCutting()); if (run !== pv.run) return;
  const st = readStyle(); applyStyle(st); cycle(st, rows.length ? rows : ['We caption every interview before it goes out.']);
}
function cycle(st, rows) {
  const cap = $('#cap');
  cap.getAnimations().forEach(a => a.cancel());      // the last "out" would keep hiding it
  cap.innerHTML = `<div class="box">${rows.map(r => `<div>${r.split(' ').map(w => `<span class="wd">${[...w].map(ch => `<span class="l">${esc(ch)}</span>`).join('')}</span>`).join(' ')}</div>`).join('')}</div>`;
  // as in After Effects: the rows stay as they are cut, and a Caption wider than Max width gets smaller
  cap.style.scale = Math.min(1, $('#capwrap').clientWidth / cap.offsetWidth);
  const len = Math.max(1, st.len * 40), ez = EASE[st.ease];
  const wds = $$('.wd', cap), letters = $$('.l', cap);
  if (st.during === 'word_reveal') wds.forEach(w => { w.style.opacity = 0; });
  if (st.during === 'dim_unsaid') wds.forEach(w => { w.style.opacity = 0.4; });
  const animIn = (kind, reverse) => {
    const opt = { duration: len, easing: ez, fill: reverse ? 'forwards' : 'backwards', direction: reverse ? 'reverse' : 'normal' };
    if (kind === 'none') { if (reverse) cap.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 1, fill: 'forwards' }); return; }
    if (kind === 'typewriter' || kind === 'letter_wave') {
      const per = len / letters.length;
      letters.forEach((l, i) => l.animate(kind === 'typewriter' ? [{ opacity: 0 }, { opacity: 1 }] : [{ opacity: 0, transform: 'translateY(.5em)' }, { opacity: 1, transform: 'none' }],
        { ...opt, duration: kind === 'typewriter' ? 1 : Math.max(120, len / 2), delay: (reverse ? letters.length - 1 - i : i) * per * (kind === 'letter_wave' ? 0.6 : 1) }));
      return;
    }
    if (kind === 'rise_words') {
      const per = len / wds.length;
      wds.forEach((w, i) => w.animate([{ opacity: 0, transform: 'translateY(.4em) scale(.9)' }, { opacity: 1, transform: 'none' }], { ...opt, duration: Math.max(140, len / 2), delay: (reverse ? wds.length - 1 - i : i) * per * 0.5 }));
      return;
    }
    cap.animate(KF[kind], opt);
  };
  animIn(st.in, false);
  const hold = 2600, iv = hold / wds.length, start = len + 150;
  wds.forEach((w, i) => later(start + i * iv, () => {
    const prev = wds[i - 1];
    if (st.during === 'karaoke') { if (prev) prev.style.color = ''; w.style.color = st.hl; }
    if (st.during === 'word_reveal' || st.during === 'dim_unsaid') w.style.opacity = 1;
    if (st.during === 'word_pop') w.animate([{ transform: 'scale(1)' }, { transform: 'scale(1.18)' }, { transform: 'scale(1)' }], { duration: 300, easing: EASE.bouncy });
    if (st.during === 'word_lift') w.animate([{ transform: 'none' }, { transform: 'translateY(-.18em)' }, { transform: 'none' }], { duration: 280, easing: 'ease-out' });
  }));
  later(start + hold, () => { if (st.during === 'karaoke') wds.forEach(w => { w.style.color = ''; }); animIn(st.out, true); });
  later(start + hold + len + 600, () => cycle(st, rows));
}
// The preview's background: the video's current frame, in its shape. Without a picture: two tones, 16:9.
async function drawFrame() {
  const f = S.file, cv = $('#framecv'), box = $('#frame');
  cv.hidden = true; box.style.removeProperty('--ratio');
  if (!f.video || !player.src) return;
  let v = video;
  if (player !== video || video.readyState < 2) {       // hidden, or still loading: a player of its own, for this frame
    v = document.createElement('video'); v.muted = true; v.preload = 'auto'; v.src = player.src;
    v.currentTime = S.t || 0.001;       // there is nothing to draw before a first jump
    await new Promise(r => { v.onseeked = v.onerror = r; });
  }
  if (S.file === f && v.videoWidth) {
    cv.hidden = false; cv.width = v.videoWidth; cv.height = v.videoHeight; cv.getContext('2d').drawImage(v, 0, 0);
    box.style.setProperty('--ratio', v.videoWidth / v.videoHeight);
  }
  if (v !== video) unload(v);
}
async function openStyle() {
  setInit(await call('init'));        // an AI or the command line may have changed the styles or the cutting
  if (!$('#p-style').classList.contains('open')) return;
  const name = usedStyle();
  $('#st-name').innerHTML = S.init.styles.map(n => `<option ${n === name ? 'selected' : ''}>${esc(n)}</option>`).join('');
  $('#st-newrow').hidden = true;
  $('#st-ae').hidden = !S.init.settings.after_effects[S.file.path];      // only when the After Effects project is known
  drawFrame();
  writeCutting(S.init.settings.captions);
  await loadStyle(name);
  startPreview();
}
let restyle;
async function saveStyle(name) {
  clearTimeout(restyle); restyle = null;
  await call('save_style', name || $('#st-name').value, toBackend(readStyle()), readCutting());
  setInit(await call('init'));
  if (S.view) S.view.style = name || $('#st-name').value;
}
function styleChanged() {
  clearTimeout(restyle);
  restyle = setTimeout(() => { if ($('#p-style').classList.contains('open')) { startPreview(); saveStyle(); } }, 250);
}
$('#p-style').addEventListener('input', e => { if (e.target.closest('[data-v], #c-chars, #c-max, #c-min')) styleChanged(); });
$('#p-style').addEventListener('change', e => { if (e.target.closest('[data-v]')) styleChanged(); });
$('#st-name').addEventListener('change', async e => {
  await loadStyle(e.target.value);
  await saveStyle(e.target.value);       // this file now uses the picked style
  startPreview();
});
$('#st-saveas').addEventListener('click', () => { $('#st-newrow').hidden = false; $('#st-newname').focus(); });
$('#st-newname').addEventListener('keydown', e => {
  if (e.key === 'Enter') $('#st-save').click();
  if (e.key === 'Escape') { e.stopPropagation(); $('#st-newrow').hidden = true; $('#st-saveas').focus(); }
});
$('#st-save').addEventListener('click', async () => {
  const n = $('#st-newname').value.trim(); if (!n) return;
  if (S.init.styles.includes(n)) { toast(`There is already a style called \u201c${n}\u201d`); return; }
  await saveStyle(n);
  $('#st-name').insertAdjacentHTML('beforeend', `<option>${esc(n)}</option>`);
  $('#st-name').value = n; $('#st-newrow').hidden = true; $('#st-newname').value = ''; toast(`Saved \u201c${n}\u201d`);
});
$('#st-ae').addEventListener('click', async () => {
  await saveStyle();
  toast(await call('add_in_ae'), 6000);
});

/* ---------- Export ---------- */
async function renderOuts() {
  const f = S.file, colours = (await call('style', usedStyle())).speaker_colors;
  const ext = ['.mkv', '.mov'].includes(f.ext) ? f.ext : '.mp4';
  const items = [['plain', f.stem + '.txt', 'Plain text, no speakers'], ['speakers', f.stem + '.speakers.txt', 'One paragraph per speaker turn'],
    ['timed', f.stem + '.timed.txt', 'Speaker turns with timestamps'], ['srt', f.stem + '.srt', 'Captions for any player or editor' + (colours ? ', with speaker colours' : '')]];
  if (f.video && !WEB) items.push(['subtitled', f.stem + '.subtitled' + ext, `A copy with a subtitle track, on by default${S.view?.language ? `, tagged \u201c${S.view.language}\u201d` : ''}`]);
  const ticks = S.init.settings.export;
  $('#outs').innerHTML = items.map(([k, fn, d]) => `<li><label><input type="checkbox" data-out="${k}" ${ticks[k] ? 'checked' : ''}><span class="fn">${esc(fn)}</span><small>${esc(d)}</small></label></li>`).join('');
}
$('#ex-go').addEventListener('click', async () => {
  const picked = $$('#outs [data-out]').filter(c => c.checked).map(c => c.dataset.out);
  if (!picked.length) { toast('Nothing ticked'); return; }
  closePanels();
  toast('Exporting…', 1e9);       // until the next message: 'exported' or 'export_failed'
  await call('export', picked);
  S.init.settings.export = Object.fromEntries(['plain', 'speakers', 'timed', 'srt', 'subtitled'].map(k => [k, picked.includes(k)]));
});

/* ---------- Settings ---------- */
async function fillSettings() {
  const s = S.init.settings, { whisper, llms, runtimes, mcp } = S.init, count = (n, what) => `${n} ${what} model${n === 1 ? '' : 's'}`;
  setSeg($('#set-theme'), s.theme);
  $('#set-models').value = s.models;
  $('#set-found').textContent = `${count(whisper.length, 'speech')}, ${count(llms.length, 'text')} found`;
  // the setting may be a path; empty means the first one found
  const file = s.llm_model.split(/[\\/]/).at(-1), option = (name, on, more = '') => `<option value="${esc(name)}" ${on ? 'selected' : ''}>${esc(name.replace(/\.gguf$/i, ''))}${more}</option>`;
  const lost = file && !llms.some(m => m.name.toLowerCase() === file.toLowerCase());
  $('#set-tidy').innerHTML = (lost ? option(s.llm_model, true, ' (not found)') : '') + llms.map(m => option(m.name, !lost && m.name.toLowerCase() === file.toLowerCase())).join('')
    || '<option value="">None found</option>';
  runtimes.forEach(r => {
    const row = $(`[data-run="${r.key}"]`), inp = $('input', row);
    row.classList.toggle('missing', !r.found);
    if (inp) inp.value = inp.dataset.tip = r.path; else $('span', row).textContent = r.found ? r.path : '';
  });
  $('#set-mcp').textContent = mcp || S.init.mcp_problem;
  $('#set-mcp-copy').hidden = !mcp;
  $('#set-ae').textContent = { missing: 'Add panel to After Effects', old: 'Update panel', current: 'Panel is up to date' }[S.init.ae_panel];
  $('#set-ae').disabled = S.init.ae_panel === 'current';
  $('#set-cache').textContent = `${await call('cache')} GB`;
}
async function setting(values) { setInit(await call('save_settings', values)); fillSettings(); }
$('#set-models').addEventListener('change', e => setting({ models: e.target.value.trim() }));
$('#set-models-browse').addEventListener('click', async () => { const p = await call('pick_folder'); if (p) setting({ models: p }); });
$('#set-add').addEventListener('click', async () => { const p = await call('pick_model'); if (p) setting({ extra_models: p }); });
$('#set-tidy').addEventListener('change', e => setting({ llm_model: e.target.value }));
$$('[data-run] input').forEach(inp => inp.addEventListener('change', () => setting({ [inp.closest('[data-run]').dataset.run]: inp.value.trim() })));     // emptied: its usual place
$('#set-theme').addEventListener('click', e => { const v = e.target.closest('button')?.dataset.val; if (v) { applyTheme(v); setting({ theme: v }); } });
$('#set-clear').addEventListener('click', async () => { $('#set-cache').textContent = `${await call('cache', true)} GB`; toast('Cache cleared'); });
$('#set-mcp-copy').addEventListener('click', async () => { await navigator.clipboard.writeText(S.init.mcp); toast('Copied. Give it to any AI on this PC'); });
$('#set-ae').addEventListener('click', async () => {
  toast('Windows will ask for permission…', 4000);
  const dirs = await call('install_ae');
  setInit(await call('init')); fillSettings();
  toast(`Panel added (${dirs.length} After Effects). In After Effects, turn on Edit \u2192 Preferences \u2192 Scripting & Expressions \u2192 \u201cAllow Scripts to Write Files and Access Network\u201d. Then restart it and open Window \u2192 AutoCaption.jsx.`, 0);
});

/* ---------- Models to download ---------- */
const gb = n => n >= 1 ? `${n.toFixed(1)} GB` : `${Math.round(n * 1000)} MB`;
const modelRow = key => $(`#p-models [data-m="${CSS.escape(key)}"]`);
async function fillModels() {
  const { card, problem, models, waiting } = await call('models'), at = document.activeElement.closest('[data-m]')?.dataset.m;
  $('#m-card').textContent = problem || `For this PC’s card: ${card}`;
  $$('[data-programs]').forEach(p => {
    const size = models.find(m => m.kind === p.dataset.programs).programs;
    p.hidden = !size; p.textContent = `The first one also brings the programs that run it, ${gb(size)}.`;
  });
  const row = m => {
    const alone = !$(`[data-programs="${m.kind}"]`), size = m.size - m.programs, busy = waiting.includes(m.key);
    const about = [m.there ? '' : alone ? gb(m.size) : size ? gb(size) : `${gb(m.programs)}, only the programs`, m.about].filter(Boolean).join(' · ');
    return `<li data-m="${esc(m.key)}"><b>${esc(m.title)}${m.best ? '<span>Recommended</span>' : ''}</b><small>${busy ? 'Waiting' : esc(about)}</small>${busy ? `<progress max="1" value="0" aria-label="${esc(m.title)}"></progress>` : ''}
      ${m.there ? `<span class="has">${icon('check')}Downloaded</span>` : busy ? `<button class="btn small" data-stop aria-label="Stop downloading ${esc(m.title)}">Stop</button>`
        : problem ? '<span></span>' : m.fits ? `<button class="btn small" data-get aria-label="Download ${esc(m.title)}">Download</button>` : `<small>Needs a ${m.needs} GB card</small>`}</li>`;
  };
  $$('.models').forEach(ul => { ul.innerHTML = models.filter(m => m.kind === ul.dataset.kind).map(row).join(''); });
  const speaker = models.find(m => m.kind === 'speaker');
  $('#m-token').hidden = !!problem || speaker.there || waiting.includes(speaker.key);
  if (at) ($('button', modelRow(at)) || $('#p-models [data-close]')).focus();
}
async function getModel(key) {
  const needs = modelRow(key).parentElement.dataset.kind === 'speaker', token = $('#m-tokenbox').value.trim();
  if (needs && !token) { toast('Paste the Hugging Face token first'); $('#m-tokenbox').focus(); return; }
  await call('get_model', key, needs ? token : null);
  if (needs) $('#m-tokenbox').value = '';
  await fillModels();
}
$('#p-models').addEventListener('click', e => {
  const b = e.target.closest('[data-get], [data-stop]'); if (!b) return;
  const key = b.closest('[data-m]').dataset.m;
  if (b.matches('[data-get]')) getModel(key); else { b.disabled = true; call('stop_model', key).then(fillModels); }
});
$('#m-token').addEventListener('submit', e => { e.preventDefault(); getModel($('[data-kind="speaker"] [data-m]').dataset.m); });
$('#set-get').addEventListener('click', () => openPanel('p-models'));
function modelProgress({ key, stage, p }) {
  const row = modelRow(key), bar = row && $('progress', row); if (!bar) return;
  $('small', row).textContent = p === null ? stage : `${stage}, ${Math.floor(p * 100)}%`;
  if (p !== null) bar.value = p;
}
async function modelEnded({ key, error, stopped }) {
  setInit(await call('init'));
  if ($('#p-models').matches('.open')) await fillModels();
  if ($('#p-tr').matches('.open')) fillTranscribe();
  if (error) toast(error, 0); else if (!stopped) toast('The model is ready', 5000);
}

/* ---------- Main loop ---------- */
function frame(now) {
  if (S.playing && !$('#work').hidden) {
    S.t = player.currentTime; update();
    if (S.until !== null && S.t >= S.until) setPlaying(false);
  }
  if (!$('#progress').hidden) {
    P.shown += (P.p - P.shown) * 0.08;
    const left = Math.ceil((P.end - now) / 1000);
    $('#ppct').textContent = Math.floor(P.shown * 100) + '%'; $('#pcanvas').ariaValueNow = Math.floor(P.p * 100);
    $('#pleft').textContent = left > 0 ? `${fmt(left)} left` : '';
    drawProgress(now);
  }
  requestAnimationFrame(frame);
}

async function start() {
  // when it fails (call() says why) there is still the start screen, and opening a file asks again
  const nothing = { settings: { models: '', llm_model: '', export: {}, captions: {}, after_effects: {} }, recent: [], whisper: [], llms: [], runtimes: [], styles: [], warnings: [] };
  setInit(await call('init').catch(() => nothing));
  applyTheme(S.init.settings.theme);
  $('#tr-tidy').checked = S.init.settings.tidy_after;
  show('start'); renderAll();
  readyResolve();
}
readColors();
if (window.pywebview?.api?.init) start(); else window.addEventListener('pywebviewready', start, { once: true });
requestAnimationFrame(frame);
