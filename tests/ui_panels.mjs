// The four panels (Transcribe, Captions, Export, Settings), with real clicks and keys in headless Edge (see
// ui_harness.mjs). Screenshots go to cache/headless/new, named panel-*. Run: node tests/ui_panels.mjs
import { spawnSync } from 'node:child_process';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { failures, ok, open, sleep } from './ui_harness.mjs';

const ed = await open();
const { js, key, type, click, shot, rpc, feed, toasts, until, load, media } = ed;
const state = () => rpc('_state');
const ff = (...a) => { const r = spawnSync('ffmpeg', ['-y', '-v', 'error', ...a]); if (r.status) throw new Error(String(r.stderr)); };
const shown = sel => js(`[...document.querySelectorAll(${JSON.stringify(sel)})].filter(e => e.checkVisibility()).map(e => e.textContent.trim())`);
const labels = panel => shown(`#${panel} .f > label`);
const clearToasts = () => js(`document.querySelectorAll('.toast').forEach(t => t.remove())`);
const panel = async (button, id) => { await click(button); await until(`document.querySelector('#${id}').classList.contains('open')`); await sleep(500); };
const top = sel => js(`(() => { const e = document.querySelector(${JSON.stringify(sel)}); e.scrollIntoView({ block: 'center' }); return e.getBoundingClientRect().top; })()`);
const reach = async sel => { await top(sel); await sleep(50); await click(sel); };
const slide = async (sel, v) => { await js(`(() => { const e = document.querySelector('${sel}'); e.value = ${v}; e.dispatchEvent(new Event('input', { bubbles: true })); })()`); await sleep(600); await ed.quiet(); };
const choose = async (sel, v) => { await js(`(() => { const e = document.querySelector('${sel}'); e.value = ${JSON.stringify(v)}; e.dispatchEvent(new Event('change', { bubbles: true })); })()`); await sleep(600); await ed.quiet(); };
// text cut off or running out of an open panel
const overflows = () => js(`[...document.querySelectorAll('.panel.open *')].filter(e => { const r = e.getBoundingClientRect(), p = e.closest('.panel').getBoundingClientRect();
  return e.checkVisibility() && r.width && !e.closest('.frame, select') && (r.right > p.right + 1 || r.left < p.left - 1 || (e.matches('label, .btn, .note, .fn, small, .seg button, .f > span') && (e.scrollWidth > e.clientWidth + 1 || e.scrollHeight > e.clientHeight + 1) && getComputedStyle(e).display !== 'inline')); }).map(e => e.id || e.className || e.textContent)`);
const rowsShown = () => js(`[...document.querySelectorAll('#cap .box > div')].map(d => [...d.querySelectorAll('.wd')].map(w => w.textContent).join(' '))`);
const box = sel => js(`(() => { const r = document.querySelector('${sel}').getBoundingClientRect(); return { x: r.x, y: r.y, w: r.width, h: r.height, right: r.right }; })()`);
const near = (a, b, by = 1.5) => Math.abs(a - b) <= by || [a, b];

try {
  ff('-f', 'lavfi', '-i', 'testsrc2=s=360x640:r=25:d=8', '-f', 'lavfi', '-i', 'sine=d=8', '-pix_fmt', 'yuv420p', '-c:v', 'libx264', media + '/tall.mp4');
  ff('-f', 'lavfi', '-i', 'testsrc2=s=640x360:r=25:d=8', '-f', 'lavfi', '-i', 'sine=d=8', '-f', 'lavfi', '-i', 'sine=f=300:d=8', '-map', '0', '-map', '1', '-map', '2', '-pix_fmt', 'yuv420p', '-c:v', 'libx264',
    '-ac:a:1', '2', '-metadata:s:a:0', 'language=srp', '-metadata:s:a:0', 'title=Camera', '-metadata:s:a:1', 'title=Clip-on microphone of the second guest', media + '/tracks.mkv');
  await rpc('_ae_panel', 'missing');
  await ed.cdp('Browser.grantPermissions', { permissions: ['clipboardReadWrite', 'clipboardSanitizedWrite'] });

  // ---- Transcribe
  await load('talk.mp4'); await panel('#b-transcribe', 'p-tr');
  ok('the Transcribe panel is short', await labels('p-tr'), ['Model', 'Language', 'Speakers', 'Denoise with AI', 'Hint']);
  await click('#p-tr summary'); await sleep(200);
  ok('Advanced has what is left', (await labels('p-tr')).slice(5), ['Task', 'Multilingual', 'Clip range', 'Compute type', 'Use earlier text', 'Drop text in silence', 'Skip silence', 'Shortest silence', 'Speech padding']);
  ok('nothing is cut off', await overflows(), []); await shot('panel-tr-advanced');
  await click('#p-tr summary');
  await click('#tr-start'); await sleep(300); await feed('done'); await until(`S.phase === 'idle' && lineText(lines()[0]).startsWith('Again')`);
  const opts = (await state()).calls.find(c => c[0] === 'transcribe')[1][0];
  ok('one sound track: no choice, and none is sent', opts.track, null);
  ok('the options that left the panel are not sent', ['beam_size', 'hotwords', 'min_speakers', 'max_speakers'].filter(k => k in opts), []);

  await panel('#b-transcribe', 'p-tr'); await until(`!document.querySelector('#tr-earlier').hidden`);
  ok('earlier transcripts are listed', await js(`[...document.querySelector('#tr-backups').options].map(o => /^\\d+ \\w+, \\d\\d:\\d\\d · 12 Lines$/.test(o.textContent) || o.textContent)`), [true]);
  ok('nothing is cut off', await overflows(), []); await shot('panel-tr-earlier');
  await click('#tr-restore'); await until(`!document.querySelector('.panel.open')`);
  ok('Restore brings it back, on disk too', [await js(`lineText(lines()[0]).slice(0, 7)`), (await state()).saved[0].slice(0, 7), await js(`!!document.querySelector('.panel.open')`), await toasts()], ['Welcome', 'Welcome', false, ['Earlier transcript restored']]);
  await click('#e-undo'); await js('changed'); ok('Undo takes that back', (await state()).saved[0].slice(0, 5), 'Again');
  await panel('#b-transcribe', 'p-tr'); await sleep(300); ok('the replaced one is in the list now', await js(`document.querySelector('#tr-backups').options.length`), 2);
  await key('Escape'); await clearToasts();
  await load('damaged.mp4'); await sleep(500);
  ok('no earlier transcripts: no row', await js(`document.querySelector('#tr-earlier').hidden`));
  await key('Escape'); await clearToasts();

  await load('tracks.mkv'); await sleep(600);
  ok('more than one sound track: a choice', await js(`[...document.querySelector('#tr-track').options].map(o => o.textContent)`), ['1 · Serbian · Camera · Mono', '2 · Clip-on microphone of the second guest · Stereo']);
  await js(`document.querySelector('#tr-track').focus()`); await key('ArrowDown'); await sleep(200); await shot('panel-tr-list'); await key('ArrowDown'); await key('Enter'); await sleep(200);
  ok('picked with the keyboard', await js(`document.querySelector('#tr-track').value`), '2');
  ok('nothing is cut off', await overflows(), []); await clearToasts(); await shot('panel-tr-tracks');
  await ed.size(1000, 640); await sleep(200); await click('[data-help="track"]'); await shot('panel-tr-1000'); await key('Escape'); await ed.size(1360, 880);
  await click('#tr-start'); await sleep(300);
  ok('and sent', (await state()).calls.findLast(c => c[0] === 'transcribe')[1][0].track, 2);
  await click('#pcancel'); await until(`S.phase === 'idle'`); await clearToasts();

  // the player has the sound track the Transcript was made from: 440 Hz on the first, 300 Hz on the second
  const pitch = async () => {
    const r = spawnSync('ffmpeg', ['-v', 'error', '-i', await js('player.src'), '-t', '1', '-f', 's16le', '-ac', '1', '-ar', '8000', '-']).stdout, s = new Int16Array(r.buffer, r.byteOffset, r.length >> 1);
    return Math.round(s.reduce((n, v, i) => n + (i > 0 && v >= 0 && s[i - 1] < 0), 0) / 20) * 20;
  };
  const first = await js('player.src'); ok('the player starts with the first sound track', await pitch(), 440);
  await rpc('_track', 'tracks.mkv', 2); await until(`S.view?.track === 2`); await until(`player.src !== '${first}'`); await sleep(500);
  ok('a Transcript made from the second one: the player changes to it', await pitch(), 300);
  await load('talk.mp4'); await load('tracks.mkv'); await until('player.src'); await sleep(500);
  ok('also when the file is opened again', await pitch(), 300);
  await panel('#b-transcribe', 'p-tr'); ok('and the choice starts there', await js(`document.querySelector('#tr-track').value`), '2'); await key('Escape'); await clearToasts();

  // ---- Captions
  await rpc('_talk'); await load('talk.mp4'); await sleep(500);
  await panel('#b-ae', 'p-style'); await sleep(900);
  const cut = c => rpc('_rows', c);
  const isCut = async c => { const rows = JSON.stringify(await rowsShown()); return (await cut(c)).some(r => JSON.stringify(r) === rows) || rows; };
  ok('the preview has the rows of a real Caption', [await isCut({}), (await rowsShown()).length], [true, 2]);
  ok('and the video\'s shape', near((await box('#frame')).w / (await box('#frame')).h, 16 / 9, 0.02));
  ok('Shadow and Box are off: their controls are gone, and so is Highlight', (await labels('p-style')).filter(l => ['Distance', 'Softness', 'Opacity', 'Padding', 'Corners', 'Highlight'].includes(l)), []);
  ok('nothing is cut off', await overflows(), []); await shot('panel-captions');
  await js(`startPreview()`); await sleep(3830 + 1500);       // the middle of the second loop
  ok('the Caption is still there when the preview repeats', await js(`getComputedStyle(document.querySelector('#cap')).opacity`), '1');
  const y = (await box('#frame')).y;
  await slide('#c-chars', 24); await top('#c-min'); await sleep(300);
  ok('the preview stays while the rest scrolls', [(await box('#frame')).y, await js(`document.querySelector('#p-style .body').scrollTop > 300`)], [y, true]);
  ok('and follows the cutting', [await isCut({ max_chars: 24 }), (await rowsShown()).every(r => r.length <= 24)], [true, true]);
  await shot('panel-captions-cutting');
  await reach('#c-rows [data-val="1"]'); await sleep(700); ok('one row', [(await rowsShown()).length, await isCut({ max_chars: 24, max_rows: 1 })], [1, true]);
  ok('the cutting is saved', [(await state()).settings.captions.max_chars, (await state()).settings.captions.max_rows], [24, 1]);
  await reach('#c-rows [data-val="2"]'); await slide('#c-chars', 42);

  await reach('#s-sh'); await sleep(500); ok('Shadow on: its controls are back', (await labels('p-style')).filter(l => ['Distance', 'Softness'].includes(l)), ['Distance', 'Softness']);
  await reach('#s-box'); await sleep(500); await choose('#s-dur', 'karaoke');
  ok('and those of Box and Highlight', (await labels('p-style')).filter(l => ['Opacity', 'Padding', 'Corners', 'Highlight'].includes(l)), ['Opacity', 'Padding', 'Corners', 'Highlight']);
  await sleep(300); await shot('panel-captions-box');
  // wider than Max width: smaller, not another row
  await slide('#s-size', 140); await slide('#s-mw', 50); await sleep(300);
  const wide = await js(`(() => { const t = document.querySelector('#cap .box > div').getBoundingClientRect(), f = document.querySelector('#frame').getBoundingClientRect(); return [t.width / f.width, document.querySelectorAll('#cap .box > div').length]; })()`);
  ok('a Caption wider than Max width gets smaller', [near(wide[0], 0.5, 0.02), wide[1]], [true, 2]);
  await js(`document.querySelector('#s-in').value = 'none'`); await slide('#s-m', 8);
  for (const side of ['left', 'right']) {
    await reach(`[data-v="align"] [data-val="${side}"]`); await sleep(700);
    const e = await js(`(() => { const t = document.querySelector('#capwrap').getBoundingClientRect(), c = document.querySelector('#cap').getBoundingClientRect(), f = document.querySelector('#frame').getBoundingClientRect(); return { left: c.left - f.left, right: f.right - c.right, w: f.width }; })()`);
    ok(`and stays at the ${side}`, near(e[side], e.w * 0.25));
  }
  await reach('[data-v="align"] [data-val="center"]'); await slide('#s-size', 64); await slide('#s-mw', 80); await slide('#s-sh', 1);

  await reach('#st-saveas'); await shot('panel-captions-new');
  await key('Escape'); ok('Esc closes the name box, not the panel', await js(`[document.querySelector('#st-newrow').hidden, !!document.querySelector('.panel.open')]`), [true, true]);
  await click('#st-saveas'); await type('Default'); await key('Enter'); await sleep(200);
  ok('a new style does not replace one', [(await toasts()).at(-1), await js(`document.querySelector('#st-newrow').hidden`)], ['There is already a style called “Default”', false]);
  await key('a', 'c'); await type('Mine'); await key('Enter'); await until(`document.querySelector('#st-newrow').hidden`);
  ok('Enter saves', [await js(`document.querySelector('#st-name').value`), 'Mine' in await rpc('_styles'), await js(`document.querySelector('#st-newrow').hidden`)], ['Mine', true, true]);
  await key('Escape'); await clearToasts();

  // a style with another shadow opacity keeps it
  await rpc('save_style', 'Faint', { ...(await rpc('style', 'Default')), shadow: { on: true, color: '#000000', opacity: 25, distance: 4, softness: 12 } }, {});
  await load('talk.mp4'); await sleep(400); await panel('#b-ae', 'p-style');
  ok('this file uses it', await js(`document.querySelector('#st-name').value`), 'Faint');
  await slide('#s-size', 70); await sleep(300);
  ok('a change keeps the shadow\'s opacity', [(await rpc('style', 'Faint')).shadow.opacity, (await rpc('style', 'Faint')).size, await js(`document.querySelector('#cap').style.getPropertyValue('--shadow-css').endsWith('#00000040')`)], [25, 70, true]);
  await key('Escape'); await rpc('_restyle', 'By AI', 30); await until(`S.view.style === 'By AI'`); await panel('#b-ae', 'p-style');
  ok('what an AI set shows', await js(`[document.querySelector('#st-name').value, readCutting().max_chars]`), ['By AI', 30]); await slide('#s-size', 72); await sleep(300);
  ok('and a change here keeps it', [await js('S.view.style'), (await state()).settings.captions.max_chars, (await rpc('style', 'Default')).size, (await rpc('style', 'By AI')).size], ['By AI', 30, 64, 72]); await slide('#c-chars', 42);
  ok('After Effects unknown: no button for it', await js(`document.querySelector('#st-ae').hidden`));
  await key('Escape'); await rpc('_ae_place', media + '/talk.mp4'); await load('talk.mp4'); await panel('#b-ae', 'p-style');
  await ed.size(1000, 640); await sleep(700); ok('nothing is cut off at 1000x640', await overflows(), []); await shot('panel-captions-1000'); await ed.size(1360, 880);
  await click('#st-ae'); await sleep(400); ok('Add in After Effects', (await toasts()).at(-1), 'Adding the captions in After Effects'); await key('Escape'); await clearToasts();

  // vertical video, also with the video hidden
  await rpc('_talk', 'tall', 4); await load('tall.mp4'); await sleep(600); await panel('#b-ae', 'p-style'); await sleep(600);
  let f = await box('#frame'); ok('a vertical video: its shape, within the height limit', [near(f.w / f.h, 9 / 16, 0.01), near(f.h, 880 * 0.38)], [true, true]);
  await shot('panel-captions-tall'); await key('Escape');
  await click('#t-video'); await sleep(300); await panel('#b-ae', 'p-style'); await until(`!document.querySelector('#framecv').hidden`); await sleep(300);
  f = await box('#frame'); ok('also while the video is hidden', near(f.w / f.h, 9 / 16, 0.01)); await shot('panel-captions-tall-hidden');
  await key('Escape'); await click('#t-video');

  // ---- Export
  await load('talk.mp4'); await sleep(300); await panel('#b-export', 'p-export');
  const srt = () => js(`document.querySelector('[data-out="srt"]').closest('label').querySelector('small').textContent`);
  ok('.srt without speaker colours', await srt(), 'Captions for any player or editor'); await key('Escape');
  await panel('#b-ae', 'p-style'); await reach('#s-spk'); await key('Escape'); await sleep(500);
  await panel('#b-export', 'p-export'); ok('and with them', await srt(), 'Captions for any player or editor, with speaker colours');
  ok('nothing is cut off', await overflows(), []); await shot('panel-export');
  await click('#ex-go'); await until(`[...document.querySelectorAll('.toast')].some(t => t.textContent.startsWith('Saved'))`);
  ok('the file has them', readFileSync(media + '/talk.srt', 'utf8').includes('<font color=')); await clearToasts();

  // ---- Models: a PC without any
  const row = key => js(`(r => [r.querySelector('small').textContent, r.querySelector('button')?.textContent || r.lastElementChild.textContent])(document.querySelector('#p-models [data-m="${key}"]'))`);
  const get = key => reach(`#p-models [data-m="${key}"] button`), says = text => until(`[...document.querySelectorAll('.toast')].some(t => t.textContent.includes(${JSON.stringify(text)}))`);
  await rpc('save_settings', { models: media + '/no models' }); await ed.reload(); await load('other.mp4');
  ok('no speech model: the panel offers one', await js(`document.querySelector('#tr-start').textContent`), 'Get a speech model…'); await shot('panel-tr-none');
  await click('#tr-start'); await until(`document.querySelector('#p-models').classList.contains('open')`); await sleep(500);
  ok('what there is, for this card', [await js(`document.querySelector('#m-card').textContent`), await row('whisper-large-v3'), await row('gemma-4-26B-A4B-it-qat-UD-Q4_K_XL.gguf')],
    ['For this PC’s card: NVIDIA GeForce RTX 4070, 12 GB', [await js(`document.querySelector('[data-m="whisper-large-v3"] small').textContent`), 'Download'], [await js(`document.querySelector('[data-m^="gemma-4-26B"] small').textContent`), 'Needs a 16 GB card']]);
  ok('one is recommended of each kind', await shown('#p-models b span'), ['Recommended', 'Recommended']);
  ok('the programs come along', await shown('[data-programs]'), ['The first one also brings the programs that run it, 2.2 GB.', 'The first one also brings the programs that run it, 700 MB.']);
  ok('the keyboard starts at the first one', await js(`document.activeElement.closest('[data-m]').dataset.m`), 'whisper-large-v3');
  ok('nothing is cut off', await overflows(), []); await shot('panel-models');
  await get('whisper-large-v3'); await get('gemma-4-12B-it-qat-UD-Q4_K_XL.gguf');
  await rpc('_feed_model', 'stage', 'Getting the programs that run it'); await rpc('_feed_model', 'progress', 0.42); await until(`document.querySelector('[data-m="whisper-large-v3"] small').textContent.endsWith('42%')`);
  ok('one downloads, the other waits', [await row('whisper-large-v3'), await row('gemma-4-12B-it-qat-UD-Q4_K_XL.gguf')], [['Getting the programs that run it, 42%', 'Stop'], ['Waiting', 'Stop']]);
  ok('nothing is cut off', await overflows(), []); await js(`document.querySelector('#p-models .body').scrollTop = 0`); await shot('panel-models-running');
  ok('closing the window asks', await rpc('win_close'), { busy: 'download' });
  await get('gemma-4-12B-it-qat-UD-Q4_K_XL.gguf'); ok('off the list again', (await row('gemma-4-12B-it-qat-UD-Q4_K_XL.gguf'))[1], 'Download');
  await rpc('_feed_model', 'done'); await says('The model is ready');
  ok('there, and the usual one', [(await row('whisper-large-v3'))[1], (await state()).settings.whisper_model, await shown('[data-programs]')], ['Downloaded', 'whisper-large-v3', ['The first one also brings the programs that run it, 700 MB.']]);
  await clearToasts(); await get('whisper-large-v3-turbo'); await get('whisper-large-v3-turbo'); await until(`document.querySelector('[data-m="whisper-large-v3-turbo"] button').textContent === 'Download'`);
  ok('stopped, without a message', await toasts(), []);
  await get('whisper-large-v3-turbo'); await rpc('_feed_model', 'fail', 'Not enough space for it on J:'); await says('Not enough space');
  ok('failed: it can be tried again', (await row('whisper-large-v3-turbo'))[1], 'Download'); await clearToasts();
  await get('pyannote-community-1');
  ok('the speaker model needs a token', [(await toasts()).at(-1), await js(`document.activeElement.id`)], ['Paste the Hugging Face token first', 'm-tokenbox']); await shot('panel-models-token');
  await type(' hf_secret '); await key('Enter'); await until(`document.querySelector('#m-token').hidden`); await sleep(200);
  ok('which is handed over once', [(await state()).calls.findLast(c => c[0] === 'get'), await js(`document.querySelector('#m-tokenbox').value`)], [['get', 'pyannote-community-1', 'hf_secret'], '']);
  await rpc('_feed_model', 'done'); await says('The model is ready');
  await ed.size(1000, 640); await sleep(300); ok('nothing is cut off at 1000x640', await overflows(), []); await shot('panel-models-1000'); await ed.size(1360, 880);
  await key('Escape'); await clearToasts(); await panel('#b-transcribe', 'p-tr');
  ok('now it transcribes', await js(`[document.querySelector('#tr-start').textContent, document.querySelector('#tr-model').value]`), ['Transcribe', 'whisper-large-v3']); await key('Escape');
  await load('talk.mp4'); await click('#b-tidy'); await until(`document.querySelector('#p-models').classList.contains('open')`); ok('Tidy up without a text model: the same list', await js(`S.phase`), 'idle'); await key('Escape'); await clearToasts();
  await rpc('save_settings', { models: media + '/nothing' }); await ed.reload(); await load('talk.mp4');

  // ---- Settings
  await panel('#b-settings', 'p-set');
  ok('no models yet', [await js(`document.querySelector('#set-found').textContent`), await js(`document.querySelector('#set-tidy').selectedOptions[0].textContent`)], ['0 speech models, 0 text models found', 'None found']);
  ok('what is missing says so', (await js(`[...document.querySelectorAll('[data-run].missing')].map(r => r.dataset.run)`)), ['whisper_python', 'diarize_python', 'pyannote', 'llama_server']);
  await rpc('_mcp', null, 'Not running: port 8765 is in use');
  const models = media + '/models';
  for (const d of ['whisper-large-v3', 'whisper-large-v3-sr', 'pyannote-community-1', 'runtimes/whisper-venv/Scripts', 'runtimes/llama']) mkdirSync(`${models}/${d}`, { recursive: true });
  for (const p of ['whisper-large-v3/model.bin', 'whisper-large-v3/vocabulary.json', 'whisper-large-v3-sr/model.bin', 'whisper-large-v3-sr/vocabulary.json', 'gemma-4-12B-it-qat-UD-Q4_K_XL.gguf', 'Qwen3-8B-Q5_K_M.gguf', 'runtimes/whisper-venv/Scripts/python.exe', 'runtimes/llama/llama-server.exe']) writeFileSync(`${models}/${p}`, '');
  await click('#set-models'); await key('a', 'c'); await type(models); await key('Tab'); await sleep(600);
  ok('the models folder: counted in one line', await js(`document.querySelector('#set-found').textContent`), '2 speech models, 2 text models found');
  ok('the paths are the real ones', await js(`document.querySelector('#set-wpy').value.replace(/\\\\/g, '/')`), models + '/runtimes/whisper-venv/Scripts/python.exe');
  ok('only what is missing says so', (await js(`[...document.querySelectorAll('[data-run].missing')].map(r => r.dataset.run)`)), ['diarize_python']);
  ok('the MCP address that is not there', [await js(`document.querySelector('#set-mcp').textContent`), await js(`document.querySelector('#set-mcp-copy').hidden`)], ['Not running: port 8765 is in use', true]);
  ok('nothing is cut off', await overflows(), []); await shot('panel-settings');
  await reach('#set-dpy'); await key('a', 'c'); await type(models + '/runtimes/whisper-venv/Scripts/python.exe'); await key('Tab'); await sleep(500);
  ok('another path', [(await state()).settings.diarize_python.endsWith('whisper-venv/Scripts/python.exe'), await js(`document.querySelectorAll('[data-run].missing').length`)], [true, 0]);
  await reach('#set-dpy'); await key('a', 'c'); await key('Delete'); await key('Tab'); await sleep(500);
  ok('emptied: back to its usual place', [(await state()).settings.diarize_python, await js(`document.querySelector('#set-dpy').value.includes('diarize-venv')`)], ['', true]);
  await rpc('save_settings', { llm_model: 'old-model.gguf' });
  const address = 'http://127.0.0.1:8765/mcp?key=Zk3v_9QwX-aB7cD1eF2gHg'; await rpc('_mcp', address); await key('Escape');
  await load('talk.mp4'); await panel('#b-settings', 'p-set');
  ok('a Tidy-up model that is gone', await js(`[...document.querySelector('#set-tidy').options].map(o => [o.textContent, o.selected])`), [['old-model (not found)', true], ['gemma-4-12B-it-qat-UD-Q4_K_XL', false], ['Qwen3-8B-Q5_K_M', false]]);
  await top('#set-mcp'); ok('the address is whole on screen', [await js(`document.querySelector('#set-mcp').textContent`), await overflows()], [address, []]); await shot('panel-settings-end');
  await reach('#set-mcp-copy'); await sleep(200); ok('and when copied', [await js('navigator.clipboard.readText()'), (await toasts()).at(-1)], [address, 'Copied. Give it to any AI on this PC']);
  await click('[data-help="mcp"]'); await shot('panel-settings-help'); await key('Escape');
  await clearToasts(); await reach('#set-ae'); await sleep(400);
  ok('the panel is added: what to do next, until clicked', [(await toasts()).at(-1).includes('Allow Scripts to Write Files'), await js(`document.querySelectorAll('.toast.stay').length`)], [true, 1]);
  await shot('panel-settings-ae'); await clearToasts();
  await rpc('_ae_panel', 'current'); await js('call("init").then(i => { setInit(i); fillSettings(); })'); await sleep(300);
  ok('up to date: nothing to press', await js(`[document.querySelector('#set-ae').textContent, document.querySelector('#set-ae').disabled]`), ['Panel is up to date', true]);
  const theme = () => js(`[document.documentElement.dataset.theme || 'auto', document.querySelector('#set-theme [aria-pressed="true"]').dataset.val]`);
  ok('the theme follows Windows', await theme(), ['auto', 'auto']);
  await reach('#set-theme [data-val="light"]'); await sleep(400); ok('Light', [await theme(), (await state()).settings.theme], [['light', 'light'], 'light']); await shot('panel-settings-light');
  await ed.reload(); ok('is kept', await js('document.documentElement.dataset.theme'), 'light');

  // ---- the light theme, and a small window
  await load('talk.mp4'); await sleep(400);
  await panel('#b-transcribe', 'p-tr'); await choose('#tr-lang', 'sr');
  ok('Serbian picks its model', await js(`document.querySelector('#tr-model').value`), 'whisper-large-v3-sr'); await sleep(300); await shot('panel-tr-light'); await key('Escape');
  await panel('#b-export', 'p-export'); await shot('panel-export-light'); await key('Escape');
  await panel('#b-ae', 'p-style'); await sleep(900); await shot('panel-captions-light');
  await ed.size(1000, 640); await sleep(700); await shot('panel-captions-light-1000'); await key('Escape');
  await panel('#b-settings', 'p-set'); ok('nothing is cut off', await overflows(), []); await shot('panel-settings-light-1000');
  await click('#set-theme [data-val="dark"]'); await sleep(300); ok('Dark', await theme(), ['dark', 'dark']); await top('#set-mcp'); await shot('panel-settings-dark-1000');
  await click('#set-models'); await top('#set-theme'); await click('#set-theme [data-val="auto"]'); await sleep(300); ok('Auto again', [await theme(), (await state()).settings.theme], [['auto', 'auto'], 'auto']);

  // ---- every ? has a text, and every text a ?
  ok('help texts and their buttons match', await js(`(() => { const b = [...document.querySelectorAll('[data-help]')].map(x => x.dataset.help); return [b.filter(k => !HELP[k]), Object.keys(HELP).filter(k => !b.includes(k))]; })()`), [[], []]);
  ok('no errors in the page', ed.errors, []);
} catch (e) { ok('the test ran to its end: ' + e.stack, false); await shot('crash'); }
finally { await ed.close(); }
console.log(failures() ? `${failures()} BAD` : 'all ok');
process.exit(failures() ? 1 : 0);
