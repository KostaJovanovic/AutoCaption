// The frame and the editor, with real clicks and keys in headless Edge (see ui_harness.mjs). Screenshots go to
// cache/headless/new. Run: node tests/ui_editor.mjs
import { failures, ok, open, sleep } from './ui_harness.mjs';

const ed = await open();
const { js, key, type, click, shot, rpc, feed, toasts, until, load, media } = ed;
const state = () => rpc('_state');
const texts = () => js('lines().map(lineText)');
const line = n => js(`(() => { document.querySelectorAll('.line')[${n}].dataset.t = 1; return '.line[data-id="' + lines()[${n}].id + '"]'; })()`);
const caretIn = (n, start = false) => js(`focusLine(lines()[${n}].id, ${start})`);
const focus = () => js(`(() => { const a = document.activeElement, l = a.closest('.line'); return (l ? lines().findIndex(x => x.id === l.dataset.id) + 1 : 0) + ':' + (a.dataset.acc ? 'accept' : a.id || a.className.split(' ')[0] || a.tagName); })()`);
const caretAt = () => js(`caretOffset(document.activeElement)`);
const shown = () => js(`[...document.querySelectorAll('.line .text')].map(typed)`);
const menu = () => js(`document.querySelector('#menu:popover-open') ? [...document.querySelectorAll('#menu button')].map(b => b.innerText.split('\\n')[0]) : null`);
const pick = async n => click(await js(`(() => { const r = document.querySelectorAll('#menu button')[${n}].getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()`));
const clearToasts = () => js(`document.querySelectorAll('.toast').forEach(t => t.remove())`);
const off = sel => js(`document.querySelector('${sel}').disabled`);
const rest = async () => { await js('changed'); await sleep(80); };      // until Python has done the split, undo...
const again = async (n = 12) => { await rpc('_talk', 'talk', n); await load('talk.mp4'); await clearToasts(); };

try {
  // ---- the start
  await rpc('_fail_init', true); await ed.reload();
  ok('a failed start still shows the start screen', [await js(`!document.querySelector('#start').hidden`), (await toasts())[0]], [true, 'division by zero']);
  await shot('start-failed');
  await rpc('_fail_init', false); await ed.reload();
  await load('other.mp4');
  ok('a file without a Transcript: Transcribe is the main button, its panel is open', await js(`[document.querySelector('#b-transcribe').classList.contains('primary'), document.querySelector('.panel.open')?.id]`), [true, 'p-tr']);
  await key('Escape');
  await shot('no-transcript');
  await load('talk.mp4'); await sleep(600);
  ok('with a Transcript it is an ordinary one', await js(`document.querySelector('#b-transcribe').classList.contains('primary')`), false);
  ok('nothing to undo or redo yet', [await off('#e-undo'), await off('#e-redo')], [true, true]);
  await shot('editor');

  // ---- the Open button
  await click('#b-open');
  ok('Open lists Browse and the recent files', await menu(), ['Browse…', 'other.mp4']);
  await shot('open-menu');
  await click('#b-open'); ok('a second click closes it', await menu(), null);
  await click('#b-open'); await pick(1); await until(`S.file.name === 'other.mp4'`); await sleep(300);
  ok('a recent file opens', await js('S.file.name'), 'other.mp4');
  await rpc('_pick', media + '/talk.mp4'); await key('Escape'); await key('o', 'c'); await sleep(600);
  ok('Ctrl+O browses', await js('S.file.name'), 'talk.mp4');

  // ---- problems with the Transcript file
  await load('damaged.mp4');
  ok('a damaged Transcript is reported when the file opens', (await toasts()).some(t => t.includes('is damaged and can')), true);
  await shot('damaged');
  await clearToasts(); await load('talk.mov');
  ok('and so is one of a same-named file', (await toasts()).some(t => t.includes('belongs to talk.mp4')), true);
  await clearToasts(); await load('talk.mp4');

  // ---- moving around
  const time = await line(3) + ' .time';
  await click(time); await sleep(400);
  ok('a click on the time plays the Line', await js('[S.playing, S.cur, S.t > 12 && S.t < 14]'), [true, 3, true]);
  await shot('playing');
  await click('#video'); ok('a click on the video pauses', await js('[S.playing, player.paused]'), [false, true]);
  await click('#video'); ok('and plays again', await js('S.playing')); await click('#video');
  const bar = await js(`(() => { const r = document.querySelector('.seek').getBoundingClientRect(); return [r.x, r.y, r.width, r.height]; })()`);
  await ed.mouse('mousePressed', bar[0] + bar[2] * 0.25, bar[1] + 2);
  const t1 = await js('S.t');
  await ed.mouse('mouseMoved', bar[0] + bar[2] * 0.75, bar[1] + 60);
  const t2 = await js('S.t'); await ed.mouse('mouseReleased', bar[0] + bar[2] * 0.75, bar[1] + 60);
  ok('the seek bar is 20px to hit and can be dragged', [bar[3], Math.round(t1), Math.round(t2), await js(`Math.round(document.querySelector('#seekfill').getBoundingClientRect().width)`) - Math.round(bar[2] * 0.75)], [20, 15, 45, 0]);
  await key('F8'); ok('F8 works after dragging it', (await focus()).endsWith('accept') || (await focus()).endsWith('text'));
  await js('setPlaying(false)');
  await caretIn(3); await key('ArrowDown'); ok('↓ at the end goes to the next Line', [await focus(), await caretAt()], ['5:text', 0]);
  await key('ArrowUp'); ok('↑ at the start goes back', await focus(), '4:text');
  await caretIn(3); await key('Enter'); ok('Enter at the end goes on, and splits nothing', [await focus(), (await texts()).length], ['5:text', 12]);
  await ed.size(1000, 640); await sleep(200);
  await caretIn(3, true); await key('ArrowDown'); ok('↓ in a long Line first goes through its own rows', (await focus()), '4:text');
  let rows = 1; for (; rows < 9 && await focus() === '4:text'; rows++) await key('ArrowDown');
  ok('and then to the next', [await focus(), rows], ['5:text', await js(`Math.round(document.querySelectorAll('.line .text')[3].offsetHeight / 24.8)`)]);
  await shot('editor-1000');
  await ed.size(1360, 880);

  // ---- typing, undo, keys in other boxes
  await caretIn(1); await type(' Really.');
  ok('typing makes Undo available', await off('#e-undo'), false);
  await click(await line(4) + ' .text'); await sleep(500);
  ok('it is saved when the caret leaves, which stays where it was put', [(await state()).saved[1], await focus()], ['Thanks for having me. Really.', '5:text']);
  await js(`document.querySelector('[data-spk="S2"] .n').id = 'n2'`); await click('#n2');
  await js(`document.activeElement.value = 'Ivan'`);
  await key('z', 'c'); await key('y', 'c'); await key('F8');
  ok('Ctrl+Z, Ctrl+Y and F8 leave the Transcript alone in a box', [(await texts())[1], await focus()], ['Thanks for having me. Really.', '0:n']);
  await rpc('_outside', 7, 'An AI wrote this.'); await until(`lineText(lines()[7]).startsWith('An AI')`);
  ok('an outside change leaves the box and what is typed in it', await js(`[document.activeElement.value, document.querySelector('#speakers input') === document.activeElement]`), ['Ivan', true]);
  await key('Enter'); await sleep(300);
  ok('a click on a name renames it', await js(`S.view.speakers.map(s => s.name)`), ['Speaker 1', 'Ivan']);

  // ---- an outside change while a Line is being edited
  await caretIn(2); await key('ArrowLeft'); await key('ArrowLeft'); const at = await caretAt();
  await rpc('_outside', 8, 'Changed elsewhere.'); await until(`lineText(lines()[8]) === 'Changed elsewhere.'`); await sleep(200);
  ok('the caret stays in its place', [await focus(), await caretAt()], ['3:text', at]);
  await type('XX');
  await rpc('_outside', 9, 'And again.'); await until(`lineText(lines()[9]) === 'And again.'`); await sleep(200);
  await type('Y');
  ok('and so does what is being typed', [(await shown())[2], await caretAt()], ['So, where did it starXXYt?', at + 3]);
  await rpc('_outside', 2, 'The same Line.'); await until(`lineText(lines()[2]) === 'The same Line.'`); await sleep(200);
  ok('also when the same Line changed', (await shown())[2], 'So, where did it starXXYt?');
  await key('a', 'c'); await type('Mine.'); await rpc('undo'); await js('flush()'); await sleep(200);
  ok('the typed text wins when it is saved', (await state()).saved[2], 'Mine.');

  // ---- split, merge, undo with the caret
  await again();
  await js(`(() => { const w = document.querySelectorAll('.line')[3].querySelectorAll('.w')[5].firstChild; focusLine(lines()[3].id); getSelection().collapse(w, 0); })()`);
  await key('Enter'); await rest();
  ok('Enter splits',[(await state()).saved.slice(3, 5), await focus(), await caretAt()], [['It started with a letter', 'from the town council in the spring, and nobody expected an answer before the winter came around again.'], '5:text', 0]);
  await key('z', 'c'); await rest(); ok('Ctrl+Z joins it again', [(await texts()).length, (await state()).saved.length], [12, 12]);
  ok('now there is something to redo', [await off('#e-undo'), await off('#e-redo')], [true, false]);
  await caretIn(2, true); await key('Backspace'); await rest();
  ok('Backspace at the start merges', (await state()).saved[1], 'Thanks for having me. So, where did it start?');
  await click('#e-undo'); await rest(); ok('the Undo button takes it back', (await texts()).length, 12);
  await caretIn(4); await type(' x'); await key('z', 'c'); await key('z', 'c');
  ok('Ctrl+Z takes back typing first', (await shown())[4], 'They got one in two weeks.');

  // ---- typing while Python still works on the last action: nothing is lost, doubled or put in another Line
  const LONG = 'from the town council in the spring, and nobody expected an answer before the winter came around again.';
  const at4 = off => js(`putCaret(textOf(lines()[3].id), ${off})`);        // 24: after "It started with a letter"
  const slow = (name, s) => rpc('_slow', name, s);
  const saved = async () => { await js('flush()'); return (await state()).saved; };
  await again(); await slow('split', 1.5); await at4(25);
  await key('Enter'); await key('x'); await key('Enter'); await key('q'); await key('Backspace'); await key('y');
  ok('meanwhile the Line stays as it is', (await shown())[3], 'It started with a letter ' + LONG);
  await rest(); await slow('split', 0.7); ok('letters after Enter go to the new Line, a second Enter does nothing', [(await saved()).slice(3, 6), await focus(), await caretAt(), await toasts()], [['It started with a letter', 'xy' + LONG, 'They got one in two weeks.'], '5:text', 2, []]);
  await slow('split', 0); await slow('undo', 0.7); await key('z', 'c'); await rest(); await key('Home'); await key('z', 'c'); await key('Q'); await rest();
  ok('after taking the split back they go where the caret was', [(await saved())[3], (await texts()).length], ['It started with a letter Q' + LONG, 12]);
  await again(); await slow('undo', 0); await at4(25); await key('Enter'); await rest(); await slow('undo', 0.7); await js(`putCaret(textOf(lines()[3].id), 24)`); await key('z', 'c'); await key('Q'); await rest();
  ok('also from its first half', [(await saved())[3], (await texts()).length], ['It started with a letterQ ' + LONG, 12]);
  await key('y', 'c'); await sleep(50); await slow('undo', 0);
  await again(); await at4(25); await slow('split', 0.4); await slow('undo', 0.4);
  await caretIn(1); await type(' One'); await saved(); await caretIn(2); await type(' Two'); await saved(); await at4(25); await key('Enter'); for (let i = 0; i < 3; i++) await key('z', 'c'); await key('Q'); await rest();
  ok('Ctrl+Z three times in a row, right after Enter: all three are done', (await saved()).slice(1, 5), ['Thanks for having me.', 'So, where did it start?', 'It started with a letter Q' + LONG, 'They got one in two weeks.']); await slow('undo', 0);
  // an input method, and a paste
  await again(); await slow('split', 0.7); await at4(25); await key('Enter');
  await ed.cdp('Input.imeSetComposition', { text: 'に', selectionStart: 1, selectionEnd: 1 }); await sleep(900);
  await ed.cdp('Input.imeSetComposition', { text: 'にほ', selectionStart: 2, selectionEnd: 2 }); await ed.cdp('Input.insertText', { text: '日本' }); await rest(); await key('k');
  ok('a word that is still being composed', (await saved()).slice(3, 5), ['It started with a letter', '日本k' + LONG]);
  await again(); await ed.cdp('Browser.grantPermissions', { permissions: ['clipboardReadWrite', 'clipboardSanitizedWrite'] }); await js(`navigator.clipboard.writeText('Pasted text. ')`);
  await at4(25); await key('Enter'); await key('v', 'c'); await rest(); ok('a paste', (await saved()).slice(3, 5), ['It started with a letter', 'Pasted text. ' + LONG]);
  // it fails, another Line is clicked, another box is opened, the window is closed
  await again(); await clearToasts(); await rpc('_disk', true); await at4(24); await key('Enter'); await key('x'); await rest(); await rpc('_disk', false); await sleep(200);
  ok('a split that fails: they stay in the Line', [(await saved()).slice(3, 5), await focus()], [['It started with a letterx ' + LONG, 'They got one in two weeks.'], '4:text']);
  await again(); await clearToasts(); await at4(25); await key('Enter'); await key('x'); await click(await line(6) + ' .text'); await key('End'); await key('z'); await rest();
  ok('each to the Line it was typed in', [(await saved())[4], (await saved())[7].includes('z'), await focus()], ['x' + LONG, true, '8:text']);
  await again(); await at4(25); await key('Enter'); await key('x'); await key('f', 'c'); await type('mill'); await rest();
  ok('Find keeps the focus and its own letters', [(await saved())[4], await focus(), await js(`document.querySelector('#f-find').value`)], ['x' + LONG, '0:f-find', 'mill']); await key('Escape');
  await slow('split', 0);
  // merging
  await again(); await caretIn(2); await type(' TYPED'); await slow('merge', 0.7); await click('#e-merge'); await key('x'); await rest();
  ok('Merge saves what was typed, and the caret stays behind the same letter', (await saved())[1], 'Thanks for having me. So, where did it start? TYPEDx');
  await again(); await clearToasts(); await caretIn(2, true);
  for (let i = 0; i < 6; i++) await ed.cdp('Input.dispatchKeyEvent', { type: 'rawKeyDown', key: 'Backspace', code: 'Backspace', windowsVirtualKeyCode: 8, autoRepeat: i > 0 });
  await rest(); await slow('merge', 0); await key('x'); ok('Backspace held down merges and doesn\'t eat the end of the Line: the caret is where they join', [(await saved())[1], await toasts()], ['Thanks for having me. xSo, where did it start?', []]);
  await again(); await caretIn(2); await key('a', 'c'); await key('Backspace'); await key('Backspace'); await type('New words here');
  ok('Backspace once too often in an emptied Line: it waits for new text', [(await saved())[2], (await texts()).length], ['New words here', 12]);
  await key('a', 'c'); await key('Backspace'); await key('Enter'); await rest(); ok('Enter in an emptied Line: the caret goes to the one now there', [await focus(), (await state()).saved.length], ['3:text', 11]);
  await slow('set_text', 0.7); await key('a', 'c'); await key('Backspace'); await key('Enter'); await key('x'); await rest(); await slow('set_text', 0);
  ok('what was typed for a Line that is gone is shown', [await toasts(), await focus(), (await saved())[2]], [['The Line you were typing in is gone. You typed: “x”'], '3:text', 'They got one in two weeks.']); await clearToasts();
  // actions that change many Lines, or none of the text
  await again(); await key('f', 'c'); await type('letter'); await click('#f-repl'); await type('note'); await slow('replace', 0.7); await click('#f-all'); await click(await line(3) + ' .text'); await key('Home'); await key('x'); await rest();
  ok('Replace all', (await saved())[3].replace(/x/g, '').slice(0, 22), 'It started with a note'); ok('and what was typed meanwhile', (await saved())[3].includes('x')); await slow('replace', 0); await key('f', 'c'); await key('Escape'); await js(`document.querySelector('#f-find').value = document.querySelector('#f-repl').value = ''`);
  await again(); await rpc('_suggest'); await load('talk.mp4'); await slow('accept', 0.7); await js(`document.querySelector('.line [data-acc]').focus()`); await key('Enter'); await caretIn(8); await key('x'); await sleep(900); await key('y');
  ok('answering a Suggestion with the keyboard doesn\'t take the caret out of a Line', [(await saved())[2], (await saved())[8].endsWith('xy'), await focus()], ['So where did it all start?', true, '9:text']); await slow('accept', 0);
  await slow('assign', 0.7); await click(await line(5) + ' .who'); await pick(2); await caretIn(8); await key('x'); await sleep(900); await key('z');
  ok('nor does a new speaker\'s name', [(await saved())[8].endsWith('xyxz'), await js('S.view.speakers.length')], [true, 3]); await slow('assign', 0);
  for (const b of ['#s-all', '#s-none']) { await again(); await rpc('_suggest'); await load('talk.mp4'); await js(`document.querySelector('${b}').focus()`); await key('Enter'); await rest(); ok(b + ' with the keyboard: the focus goes to the Lines', await focus(), '1:text'); }

  await again(); await js(`document.querySelectorAll('.line .time')[9].focus()`); await key('Enter', 'cs'); await rest(); ok('Accept all without Suggestions: the focus stays', await focus(), '10:at-L10');
  // a file arrives while typed text is still being saved
  await again(); await slow('set_text', 0.7); await caretIn(1); await type(' Late'); js('flush()'); await js(`openFile('${media}/other.mp4')`); await slow('set_text', 0);
  ok('it is saved first, and nothing is asked', [await js('S.file.name'), await menu()], ['other.mp4', null]); await load('talk.mp4'); ok('and it is there', (await texts())[1].endsWith(' Late'));

  // ---- shortcuts on a Cyrillic keyboard
  await again(); await caretIn(1); await type(' x'); await saved();
  const cyrillic = async (key, vk) => { await ed.cdp('Input.dispatchKeyEvent', { type: 'rawKeyDown', key, windowsVirtualKeyCode: vk, modifiers: 2 }); await sleep(200); };
  await cyrillic('з', 90); ok('Ctrl+З is Ctrl+Z', (await state()).saved[1], 'Thanks for having me.'); await cyrillic('ф', 70); ok('Ctrl+Ф is Ctrl+F', await focus(), '0:f-find'); await key('Escape');

  // ---- odd ids in a Transcript made by hand
  const odd = '"><img src=x onerror=alert(1)>';
  ok('ids are no HTML', await js(`(async () => { const v = await rpc('_ids', ${JSON.stringify('L' + odd)}, ${JSON.stringify('S' + odd)}, ${JSON.stringify('G' + odd)}), was = S.view; setView(v); S.sel.add(v.lines[0].id); showPicked(); const n = document.querySelectorAll('img').length; S.sel.clear(); setView(was); return n; })()`), 0);

  // ---- marked Lines
  await again();
  await js(`document.activeElement.blur(); seek(0)`); await key('F8'); ok('F8 goes to the first marked Line', await focus(), '2:text');
  await key('Enter', 'c'); await until('!lines()[1].marked'); ok('Ctrl+Enter confirms and goes on', [await focus(), await js('lines()[1].marked')], ['7:text', false]);
  await js('setPlaying(false)');

  // ---- picking Lines, speakers
  await click(await line(2) + ' .time', 'c'); await click(await line(6) + ' .time', 's');
  ok('Ctrl+click and Shift+click pick a range', await js(`[S.sel.size, document.querySelectorAll('.line.sel').length, document.querySelector('#givecount').textContent]`), [5, 5, 'Give 5 Lines to']);
  await shot('picked');
  await key('Escape'); ok('Esc lets go of them', await js(`[S.sel.size, document.querySelectorAll('.line.sel').length]`), [0, 0]);
  await click(await line(2) + ' .time', 'c'); await click(await line(4) + ' .time', 's');
  await rpc('_outside', 3, ''); await until('lines().length === 11');
  ok('a Line that is gone is no longer picked', await js('S.sel.size'), 2);
  await click(await line(2) + ' .who'); ok('the speaker menu', await menu(), ['Speaker 1', 'Speaker 2', 'New speaker']);
  await pick(2); await sleep(400);
  ok('gives all picked Lines to a new speaker, and asks its name', [await js(`lines().map(l => l.spk).join(' ')`), await js(`document.activeElement.matches('[data-spk="S3"] input')`), await js('S.sel.size')], ['S1 S1 S3 S3 S2 S1 S1 S2 S1 S1 S2', true, 0]);
  await shot('new-speaker');
  await key('a', 'c'); await type('Mina'); await key('Enter'); await sleep(300); ok('its name', await js('S.view.speakers[2].name'), 'Mina');
  await click('[data-spk="S3"] [data-merge]'); ok('merging asks into whom', await menu(), ['Merge into Speaker 1', 'Merge into Speaker 2']);
  await pick(0); await sleep(300);
  ok('with two speakers left Merge needs no menu', await js(`document.querySelector('[data-spk="S1"] [data-merge]').dataset.tip`), 'Merge into Speaker 2');
  await click('[data-spk="S2"] [data-merge]'); await sleep(300);
  ok('and with one there is no Merge', await js(`[S.view.speakers.length, document.querySelectorAll('[data-merge]').length]`), [1, 0]);

  // ---- Suggestions
  await again(); await rpc('_suggest'); await load('talk.mp4'); await sleep(300);
  ok('the list has only what the Lines do not show', await js(`[...document.querySelectorAll('#suggs li .at')].map(x => x.textContent)`), ['00:16 · edited since', 'Speaker name']);
  ok('the count has all of them', await js(`document.querySelector('#sugcount').textContent`), '4');
  await shot('suggestions');
  await click('#suggs [data-line] .what'); ok('a click goes to the Line', await focus(), '5:text');
  await clearToasts(); await click(await line(2) + ' .text'); await type(''); await key('k');
  ok('typing in a Line with a Suggestion says why it does not work', await toasts(), ['Accept or reject the Suggestion first']);
  await caretIn(1); await key('ArrowDown'); ok('↓ goes to its ✓', await focus(), '3:accept');
  await key('ArrowDown'); ok('and on', await focus(), '4:text');
  await click('#s-none'); await rest(); ok('without Suggestions there is no section for them', await js(`document.querySelector('#sugs').hidden`));

  // ---- find and replace
  await again(); await rpc('_suggest'); await load('talk.mp4');
  await key('f', 'c'); await type('the');
  ok('Ctrl+F counts the matches', [await focus(), await js(`document.querySelector('#f-count').textContent`)], ['0:f-find', '1 of 12']);
  await key('Enter'); await key('Enter'); ok('Enter goes on', await js(`document.querySelector('#f-count').textContent`), '3 of 12');
  await key('Enter', 's'); ok('Shift+Enter goes back', await js(`document.querySelector('#f-count').textContent`), '2 of 12');
  await shot('find');
  ok('matches in view are marked, one of them as the current one', await js(`[CSS.highlights.get('found').size + CSS.highlights.get('found-now').size, CSS.highlights.get('found-now').size]`), [12, 1]);
  await ed.size(1000, 640); await sleep(200); await shot('find-1000'); await ed.size(1360, 880);
  await js(`document.querySelector('#f-find').select()`); await type('by hand'); ok('across words', await js(`document.querySelector('#f-count').textContent`), '1 of 1');
  await js(`document.querySelector('#f-find').select()`); await type('zzz'); ok('no matches', [await js(`document.querySelector('#f-count').textContent`), await off('#f-all')], ['No matches', true]);
  await js(`document.querySelector('#f-find').select()`); await type('drawings'); await key('Escape'); await sleep(100);
  ok('Esc closes it, and a Suggestion keeps the caret out', [await js(`document.querySelector('#find').hidden`), await js('CSS.highlights.size')], [true, 0]);
  await key('f', 'c'); await type('stone'); await key('Escape'); ok('or puts the match under the caret', [await focus(), await js('getSelection().toString()')], ['11:text', 'stone']);
  await key('f', 'c'); await type('it'); await click('#f-repl'); await type('this'); await clearToasts(); await click('#f-all'); await sleep(400);
  ok('Replace all, but not where a Suggestion waits', [(await toasts())[0], (await state()).saved[3].slice(0, 12), (await state()).saved[2]], ['4 replaced. 1 Line skipped: accept or reject the Suggestion first', 'this started', 'So, where did it start?']);
  await shot('replaced');
  await key('z', 'c'); await sleep(300); ok('one Ctrl+Z takes it back', (await state()).saved[3].slice(0, 10), 'It started');
  await key('Escape');

  // ---- a job
  await rpc('_talk', 'other', 0).catch(() => {}); await again(); await clearToasts();
  const start = async () => { await key('t', 'c'); await sleep(350); await click('#tr-start'); await sleep(300); };
  await start();
  ok('Stop, no Cancel', await js(`document.querySelector('#pcancel').textContent`), 'Stop');
  await feed('stage', 'Loading the speech model'); await sleep(200); ok('the stage in words', await js(`document.querySelector('#plbl').textContent`), 'Loading the speech model');
  await feed('stage', 'Listening on the processor (slow)'); await sleep(200); ok('says that it is slow', await js(`document.querySelector('#plbl').textContent`), 'Listening on the processor (slow)');
  await feed('stage', 'Listening'); await sleep(3500);
  await feed('words', [['Hello', 0, 0.5, 0.9], ['there.', 0.5, 1, 0.9]]); await feed('words', [['More', 2, 2.5, 0.9], ['words.', 2.5, 3, 0.9]]); await feed('progress', 0.45); await sleep(1500);
  ok('heard words show', await shown(), ['Hello there.', 'More words.']);
  ok('the bar and the time left', [Math.round(await js('P.shown') * 100), /^00:0\d left$/.test(await js(`document.querySelector('#pleft').textContent`))], [45, true]);
  await shot('transcribing');
  await rpc('_drop', media + '/other.mp4'); await sleep(200);
  ok('a file sent now waits', (await toasts()).at(-1), 'other.mp4 opens when the current job has finished.');
  await click('#w-close'); ok('the X asks', await menu(), ['Stop and close', 'Keep working']); await shot('close-asks');
  await pick(1); ok('Keep working', [await js('S.phase'), (await state()).calls.some(c => c[0] === 'closed')], ['tr', false]);
  await rpc('_alt_f4'); await sleep(300); ok('Alt+F4 asks too', await menu(), ['Stop and close', 'Keep working']);
  ok('and Python knows that the page answers', (await state()).calls.some(c => c[0] === 'close_seen'));
  await pick(0); ok('Stop and close closes', (await state()).calls.at(-1)[0], 'closed');      // the stand-in window stays, and so does the job
  await click('#pcancel'); await until(`S.file.name === 'other.mp4'`).catch(() => {}); await sleep(200);
  ok('stopped: says what is kept', (await toasts())[0], 'Stopped. What was heard so far is kept. Transcribe again with the same settings to go on from there.');
  ok('then the waiting file opens', await js('S.file.name'), 'other.mp4');
  await clearToasts(); await load('talk.mp4'); ok('and the old Transcript is as it was', (await texts()).length, 12);

  // short of memory: the menu is under the button that started the job
  await start(); await feed('fail', { message: 'The graphics card has 1.0 GB free; this needs about 4.9 GB.', force: true, ae: true }); await sleep(400);
  const under = id => js(`(() => { const a = document.querySelector('${id}').getBoundingClientRect(), m = document.querySelector('#menu').getBoundingClientRect(); return Math.abs(a.x + a.width / 2 - m.x - m.width / 2) < 2 && m.y > a.bottom; })()`);
  ok('short of memory: the choices, under Transcribe', [await menu(), await under('#b-transcribe'), (await toasts()).length], [['Close After Effects and go on', 'Go ahead anyway', 'Not now'], true, 1]);
  await shot('memory');
  await pick(1); await sleep(300); ok('Go ahead anyway starts it again with force', [(await state()).calls.at(-1).slice(0, 2), await toasts(), await js('S.phase')], [['job', true], [], 'tr']);
  await feed('progress', 0.6); await feed('stage', 'Loading the speech model'); await feed('stage', 'Listening'); await sleep(1000); await feed('progress', 0.7); await sleep(300);
  const left = await js(`document.querySelector('#pleft').textContent`);
  ok('going on from an earlier run: the time left comes from this one', ['00:03 left', '00:04 left'].includes(left) || left);
  await feed('progress', 0.9); await feed('stage', 'Telling speakers apart'); await sleep(1500); ok('speakers: held at 90%', [await js(`document.querySelector('#ppct').textContent`), await js(`document.querySelector('#plbl').textContent`)], ['89%', 'Telling speakers apart']);
  await feed('done'); await sleep(600); ok('the new Transcript', [(await texts())[0].slice(0, 6), await js('S.phase'), await js(`document.querySelector('#progress').hidden`), await off('#e-undo')], ['Again:', 'idle', true, false]);

  // ---- a Tidy-up: everything else stays usable
  await clearToasts(); await click('#b-tidy');
  await feed('stage', 'Tidying wording (1/2)'); await sleep(200);
  ok('Export and Captions work meanwhile, Transcribe not', [await off('#b-export'), await off('#b-ae'), await off('#b-transcribe'), await off('#b-tidy')], [false, false, true, true]);
  ok('and it starts its own bar', await js('P.p'), 0);
  await caretIn(0); await type(' Mine'); const c0 = await caretAt();
  await rpc('export', ['plain']); await sleep(500);
  ok('a finished export leaves the caret and the typing', [await focus(), await caretAt(), (await shown())[0].endsWith(' Mine')], ['1:text', c0, true]);
  await shot('tidying');
  await clearToasts();
  await js(`window.seen = []; new MutationObserver(m => m.forEach(r => r.addedNodes.forEach(n => seen.push(n.textContent)))).observe(document.querySelector('#toasts'), { childList: true })`);
  await key('e', 'c'); await sleep(400); await shot('export-tidying'); await click('#ex-go'); await sleep(800);
  ok('Exporting…, then the result, and the result stays', [await js('seen'), await toasts()], [['Exporting…', 'Saved 4 files next to the video'], ['Saved 4 files next to the video']]);
  await caretIn(2);
  await feed('done'); await until(`S.phase === 'idle'`); await sleep(200);
  ok('Suggestions arrive; the Line under the caret is not locked', [await js('S.view.suggestions.length'), await focus(), (await shown())[0].endsWith(' Mine')], [4, '3:text', true]);
  await key('ArrowUp'); await sleep(300); ok('until the caret leaves', [await focus(), await js(`document.querySelectorAll('.line')[2].querySelector('.text').matches('.locked')`)], ['2:text', true]);
  await click('#b-tidy'); await feed('fail', { message: 'The graphics card has 1.0 GB free.', force: true }); await sleep(400);
  ok('a Tidy-up short of memory: under Tidy up', [await menu(), await under('#b-tidy')], [['Go ahead anyway', 'Not now'], true]);
  await pick(1); ok('Not now closes the reason too', await toasts(), []);
  await click('#b-tidy'); await feed('stage', 'Naming speakers'); await sleep(200); await click('#pcancel'); await sleep(500);
  ok('stopping a Tidy-up', (await toasts()).at(-1), 'Stopped. The transcript is kept. The Tidy-up made no Suggestions.');

  // ---- a full disk, and closing
  await again(); await clearToasts();
  await rpc('_disk', true); await caretIn(0); await type(' Kept'); await click(await line(5) + ' .text'); await sleep(600);
  ok('a save that fails says so, and the text stays on screen', [(await toasts()).some(t => t.includes('No space left')), (await shown())[0].endsWith(' Kept'), (await state()).saved[0].endsWith(' Kept')], [true, true, false]);
  await shot('disk-full');
  await click('#w-close'); await sleep(300); ok('closing then asks', await menu(), ['Close without saving', 'Keep working']); await pick(1);
  await rpc('_disk', false); await click('#w-close'); await sleep(500);
  ok('with room again closing saves it first', (await state()).calls.at(-1).flat()[1].endsWith(' Kept'));
  await caretIn(3); await type(' Last'); await rpc('_alt_f4'); await sleep(600);
  ok('Alt+F4 saves what is typed too', (await state()).calls.at(-1)[1][3].endsWith(' Last'));

  await again(); await slow('split', 0.7); await at4(25); await key('Enter'); await key('x'); const n = (await state()).calls.length; await click('#w-close');
  let done; for (let i = 0; !done && i < 50; i++) { await sleep(100); done = (await state()).calls.slice(n).find(c => c[0] === 'closed'); } await slow('split', 0);
  ok('and waits for a split, with what was typed since', done?.[1].slice(3, 5), ['It started with a letter', 'x' + LONG]);
  await again(60); await clearToasts(); await rpc('_disk', true); await caretIn(0); await type(' Kept'); await key('ArrowDown'); await sleep(300); await js('linesEl.scrollTop = 1e6'); await sleep(300);
  await click('#b-open'); await pick(1); await sleep(400); ok('opening another file asks as well', [await menu(), await js('S.file.name')], [['Open without saving', 'Keep working'], 'talk.mp4']); await shot('open-asks'); await pick(1);
  ok('and the page can be used again', await js(`document.querySelector('#work').inert`), false);
  await rpc('_disk', false); await load('other.mp4'); await load('talk.mp4'); ok('with room again it is saved first, also out of view', [(await texts()).length, (await texts())[0].endsWith(' Kept')], [60, true]);
  await rpc('_disk', true); await caretIn(0); await type(' Gone'); await click('#b-open'); await pick(1); await sleep(400); await pick(0); await sleep(400); ok('Open without saving opens it', await js('S.file.name'), 'other.mp4');
  await rpc('_disk', false); await clearToasts(); await load('talk.mp4');
  await rpc('_slow', 'open', 0.7); await caretIn(0); const opened = js(`openFile('${media}/other.mp4')`); await sleep(200); ok('nothing can be typed while a file opens', await js(`document.querySelector('#work').inert`)); await opened; await rpc('_slow', 'open', 0);

  // ---- a file the player can't play, an audio file, two panels at once
  await load('talk.mp4'); await sleep(400); await js(`S.file.retried = true; player.src = '/nothing.mp4'`); await sleep(400); await clearToasts(); await click('#t-play');
  ok('Play says that it can\'t, not that a copy is being made', await toasts(), ['This file can’t play here. Transcribing and editing still work.']); await clearToasts();
  await js(`document.querySelector('#t-video').hidden = true`); await key('h', 'c'); ok('Ctrl+H does nothing without a video', await js('S.videoHidden'), false);
  await load('talk.mp4'); await js(`document.querySelector('#b-export').click(); document.querySelector('#b-settings').click()`); await sleep(500); ok('only one panel opens', await js(`document.querySelectorAll('.panel.open').length`), 1); await key('Escape');
  ok('and Esc closes it', await js(`[document.querySelectorAll('.panel.open').length, document.querySelector('#work').inert]`), [0, false]);
  await js(`openPanel('p-tr')`); await click('#b-tidy'); ok('Tidy up closes the Transcribe panel', await js(`!document.querySelector('.panel.open')`));
  await js('startTranscribe(false)'); ok('and nothing else starts meanwhile', [await js('S.phase'), await js(`document.querySelector('#progress').hidden`)], ['tidy', false]); await click('#pcancel'); await until(`S.phase === 'idle'`);

  // ---- a small window, and the light theme (the screenshots above follow Windows)
  await ed.size(1000, 640); await click(await line(0) + ' .time', 'c'); await click(await line(3) + ' .time', 's');
  const fits = () => js(`[...document.querySelectorAll('.etools > *, .top > *')].every(e => e.getBoundingClientRect().right <= innerWidth && e.scrollWidth <= e.clientWidth + 1)`);
  await js(`S.view.language = 'sr'; renderScript()`);
  ok('everything fits in 1000px while Lines are picked', await fits()); await shot('picked-1000'); await key('Escape'); await sleep(100);
  ok('and without', await fits()); await shot('serbian-1000');
  await clearToasts(); await js(`applyTheme('light')`); await rpc('_suggest'); await load('talk.mp4'); await sleep(400);
  await shot('light-1000'); await click('#b-open'); await shot('light-1000-open'); await key('Escape');
  await ed.size(1360, 880); await click(await line(3) + ' .text'); await shot('light');
  await key('f', 'c'); await type('th'); await shot('light-find'); await key('Escape');
  await start(); await feed('stage', 'Listening'); await feed('progress', 0.3); await sleep(1200); await click('#w-close'); await shot('light-close'); await pick(1); await click('#pcancel'); await sleep(500);
  await shot('light-stopped');
  await ed.reload(); await js(`applyTheme('light')`); await shot('light-start');
  const unexpected = ed.errors.filter(e => !/division by zero|No space left|couldn't be saved/.test(e));
  ok('no errors in the page', unexpected, []);
} catch (e) { ok('the test ran to its end: ' + e.stack, false); await shot('crash'); }
finally { await ed.close(); }
console.log(failures() ? `${failures()} BAD` : 'all ok');
process.exit(failures() ? 1 : 0);
