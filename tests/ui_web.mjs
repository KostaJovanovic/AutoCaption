// The website (web/) in headless Edge, from the files to the download, with real drops, clicks and keys. The repository is
// served as plain files, as Cloudflare does it, and Pyodide comes from its CDN, so this needs the internet. Screenshots go to
// cache/headless/new. Run: node tests/ui_web.mjs
import { existsSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { MAKE, browser, failures, ok, sleep } from './ui_harness.mjs';

const SITE = MAKE + String.raw`
from http.server import SimpleHTTPRequestHandler
from autocaption import export as E

ff("-f", "lavfi", "-i", "testsrc2=s=640x360:r=25:d=60", "-f", "lavfi", "-i", "sine=f=220:d=60", "-pix_fmt", "yuv420p", "-c:v", "libx264",
   "-preset", "ultrafast", str(DIR / "talk.mp4"))
(DIR / "fresh.mp4").write_bytes((DIR / "talk.mp4").read_bytes())
ff("-i", str(DIR / "talk.mp4"), "-t", "3", "-c:v", "prores_ks", "-c:a", "aac", str(DIR / "talk.mov"))
ff("-i", str(DIR / "talk.mp4"), "-t", "3", "-c:v", "mpeg4", "-c:a", "mp3", str(DIR / "talk.avi"))
ff("-i", str(DIR / "talk.mp4"), "-vn", "-b:a", "24k", str(DIR / "talk.m4a"))
ff("-i", str(DIR / "talk.mp4"), "-vn", "-c:a", "libvorbis", str(DIR / "talk.ogg"))
ff("-f", "lavfi", "-i", "aevalsrc='if(lt(t,5),0,0.4*sin(1400*t)+0.1*random(0))':s=48000:d=60", "-b:a", "128k", str(DIR / "talk.aac"))    # silent at first
b = bytearray((DIR / "talk.aac").read_bytes())
size = (b[3] & 3) << 11 | b[4] << 3 | b[5] >> 5
b[7:size] = b"\xff" * (size - 7)            # and its first frame is damaged
(DIR / "talk.aac").write_bytes(b)
t = make(DIR / "talk.mp4", 12)
t["suggestions"] = [{"id": f"G{i}", **g} for i, g in enumerate(suggest(t), 1)]
t["next_suggestion"], t["not known"] = 5, {"kept": [1.0, "Šta?"]}
T.save(DIR / "talk.mp4", t)
T.save(DIR / "long.mp4", make(DIR / "long.mp4", 3000, step=2.0))
(DIR / "damaged.autocaption.json").write_text("{")
(DIR / "newer.autocaption.json").write_text(json.dumps({**t, "version": 99}), "utf-8")
(DIR / "talk.captions.json").write_text("{}")
(DIR / "notes.txt").write_text("notes")
(DIR / "odd.autocaption.json").write_text(json.dumps({**t, "speakers": {'S1"><img src=x>': {"name": "x"}}}), "utf-8")
CHECK = DIR / "check"
CHECK.mkdir()


class Control:
    storage = True

    def put(self, text):                    # a downloaded file, over the owner's own
        (CHECK / "talk.autocaption.json").write_bytes(text.encode())
        return T._read(CHECK / "talk.autocaption.json") == T.load(CHECK / "talk.mp4")

    def made(self, text):                   # a Transcript made on the website, as the app opens it
        (CHECK / "fresh.autocaption.json").write_bytes(text.encode())
        t = T.load(CHECK / "fresh.mp4")
        return [t["media"], t["language"], round(t["duration"]), [T.text(line) for line in t["lines"]]]

    def edited(self, steps):               # the same edits, by the app's Python
        t = T.load(DIR / "talk.mp4")
        for name, *a in steps:
            getattr(T, name)(t, *a)
        return t

    def exported(self):
        return {p.name: p.read_bytes().decode() for p in E.run(CHECK / "talk.mp4", T.load(CHECK / "talk.mp4"), config.load(), list(E.SUFFIX))}

    def break_storage(self, broken):
        Control.storage = not broken


class Site(SimpleHTTPRequestHandler):
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript", ".py": "text/x-python"}

    def __init__(self, *a):
        super().__init__(*a, directory=str(config.APP))

    def do_GET(self):
        if self.path == "/web/python.js" and not Control.storage:
            return self.answer((config.APP / "web/python.js").read_text("utf-8").replace("indexedDB.open", "indexedDB.off"), "text/javascript")
        super().do_GET()

    def do_POST(self):
        name, args = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.answer(json.dumps(getattr(Control(), name)(*args)))

    def answer(self, text, kind="application/json"):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.end_headers()
        self.wfile.write(text.encode())

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def log_message(self, *a):
        pass


server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
print(server.server_address[1], flush=True)
server.serve_forever()
`;
// counts the calls to Python that have no answer yet, for quiet()
const COUNT = `
  window.busy = 0;
  // in the place of listen.js and its model, which need a graphics card: the test says what was heard
  Object.defineProperty(navigator, 'gpu', { configurable: true, value: { requestAdapter: async () => window.noGpu ? null : { info: {} } } });
  window.Worker = class extends Worker {
    constructor(...a) {
      if (a[0] === 'listen.js') return window.listener = { got: null, ended: false, postMessage(m) { this.got = [m.sound.length, m.language, m.model]; }, terminate() { this.ended = true; } };
      super(...a); this.addEventListener('message', e => { if (e.data.id) busy--; }); }
    postMessage(m) { busy++; super.postMessage(m); }
  };`;
const LOADED = `document.querySelector('#web-note')?.textContent === '' && !!S.init`;

async function site(size) {
  const ed = await browser(SITE, COUNT, size), { cdp, js, on, media, url } = ed;
  const down = join(ed.dir, 'down');
  await cdp('Browser.setDownloadBehavior', { behavior: 'allow', downloadPath: down });
  await cdp('Page.setInterceptFileChooserDialog', { enabled: true });
  let picks = [], asked = 0;
  on('Page.fileChooserOpened', p => cdp('DOM.setFileInputFiles', { backendNodeId: p.backendNodeId, files: picks.map(n => join(media, n)) }));
  on('Page.javascriptDialogOpening', () => { asked++; cdp('Page.handleJavaScriptDialog', { accept: true }); });
  const wait = async e => { for (let i = 0; i < 9; i++) try { return await ed.until(e); } catch (x) { if (i === 8) throw x; } };       // up to 90 s: the CDN
  return { ...ed, wait,
    go: () => cdp('Page.navigate', { url: url + 'web/' }),
    python: async (name, ...args) => (await fetch(url, { method: 'POST', body: JSON.stringify([name, args]) })).json(),
    drop: async (...names) => { for (const type of ['dragEnter', 'dragOver', 'drop']) await cdp('Input.dispatchDragEvent', { type, x: 600, y: 300, data: { items: [], files: names.map(n => join(media, n)), dragOperationsMask: 1 } }); },
    picks: (...names) => { picks = names; },
    asked: () => asked,
    downloaded: async name => {
      const f = join(down, name);
      for (let i = 0; i < 100 && !existsSync(f); i++) await sleep(50);
      const text = readFileSync(f, 'utf8'); rmSync(f); return text;
    } };
}

const ed = await site();
const { js, key, type, click, shot, until, wait, toasts, drop, python, quiet, media } = ed;
const texts = () => js('lines().map(lineText)');
const note = () => js(`document.querySelector('#web-note').textContent`);
const clearToasts = () => js(`document.querySelectorAll('.toast').forEach(t => t.remove())`);
const line = id => `.line[data-id="${id}"]`;
const caretIn = (id, start = false) => js(`focusLine(${JSON.stringify(id)}, ${start})`);
const rest = async () => { await js('changed'); await quiet(); };
const opened = name => until(`S.file?.name === ${JSON.stringify(name)} && !opening && document.querySelector('#web-note').textContent === ''`);
const disabled = s => js(`document.querySelector('${s}').disabled`);
const original = JSON.parse(readFileSync(join(media, 'talk.autocaption.json'), 'utf8'));
const TALK = 'talk.autocaption.json';

try {
  // ---- the first load, with the files already dropped
  let t0 = Date.now(); await ed.go(); await until(`!!document.querySelector('#web-note')`);
  await until(`document.querySelector('#web-note').textContent !== ''`);
  ok('it says that it is loading', await note(), 'Loading… The first time takes a few seconds.');
  await shot('web-loading');
  await drop(TALK, 'talk.mp4');
  ok('and already takes files', await note(), `Opening ${TALK}…`);
  await wait(`S.file && !opening`); console.log(`      first load, nothing cached, until the Transcript is open: ${Date.now() - t0} ms`);
  await until('player.readyState >= 2 && player.videoWidth === 640');
  ok('both dropped together: the Lines and the video', [await texts(), await js(`document.querySelector('#web-add').hidden`)], [original.lines.map(l => l.words.map(w => w.w).join(' ')), true]);
  ok('what only the app has is gone', await js(`['#b-tidy', '#b-ae', '#b-settings', '.winbtns'].filter(s => document.querySelector(s).checkVisibility())`), []);
  ok('the app can be downloaded', await js(`(a => [a.checkVisibility(), a.target, a.href])(document.querySelector('#b-app'))`), [true, '_blank', 'https://github.com/KostaJovanovic/AutoCaption/releases/latest/download/AutoCaption-Setup.exe']);
  ok('nothing asked, no error', [await toasts(), await js('S.view.undo')], [[], false]);
  await shot('web-editor');
  await click(line('L4') + ' .time'); await until('S.playing && S.t > 12.1'); await click('#t-play'); ok('it plays', await js('S.playing'), false);
  for (const [k, m] of [['t', 'cs'], [',', 'c'], ['a', 'cs']]) await key(k, m);
  ok('the keys of what is gone do nothing', await js(`[!!document.querySelector('.panel.open'), S.phase]`), [false, 'idle']);

  // ---- editing, with the same steps made by the app's own Python
  const steps = [];
  await caretIn('L2'); await type(' Ђорђе и Љиљана, čćžšđ.'); await click(line('L6') + ' .text'); await rest();
  steps.push(['set_text', 'L2', 'Thanks for having me. Ђорђе и Љиљана, čćžšđ.']);
  ok('typed text is saved when the caret leaves', (await texts())[1], steps[0][2]);
  await js(`(() => { const w = document.querySelectorAll('.line')[3].querySelectorAll('.w')[5].firstChild; focusLine('L4'); getSelection().collapse(w, 0); })()`);
  await key('Enter'); await rest(); steps.push(['split', 'L4', 5]);
  ok('Enter splits', (await texts()).slice(3, 5).map(x => x.slice(0, 23)), ['It started with a lette', 'from the town council i']);
  await caretIn('L9', true); await key('Backspace'); await rest(); steps.push(['merge', 'L9']);
  ok('Backspace merges', (await texts()).length, 12);
  await caretIn('L10', true); await key('Backspace'); await rest(); await key('z', 'c'); await rest();
  ok('Ctrl+Z', [(await texts()).length, await disabled('#e-redo')], [12, false]);
  await key('f', 'c'); await type('drawings'); await click('#f-repl'); await type('plans'); await click('#f-all'); await rest(); await key('Escape');
  ok('a Line with a Suggestion is left alone', (await toasts())[0], '0 replaced. 1 Line skipped: accept or reject the Suggestion first');
  await key('f', 'c'); await js(`document.querySelector('#f-find').select()`); await type('town'); await click('#f-repl'); await js(`document.querySelector('#f-repl').select()`); await type('city'); await click('#f-all'); await rest(); await key('Escape');
  steps.push(['replace_all', 'town', 'city']); ok('find and replace', (await toasts())[0], '2 replaced');
  await click('[data-spk="S1"] [data-rename]'); await key('a', 'c'); await type('Šćepan'); await key('Enter'); await rest(); steps.push(['rename', 'S1', 'Šćepan']);
  await click(`${line('L3')} [data-acc]`); steps.push(['accept', 'G1']);
  await click('#suggs [data-acc="G4"]'); steps.push(['accept', 'G4']);
  ok('a speaker renamed, Suggestions accepted', [await js('S.view.speakers.map(p => p.name)'), (await texts())[2]], [['Šćepan', 'Ana'], 'So where did it all start?']);
  await clearToasts(); await caretIn('L12'); await type(' Still typing.'); steps.push(['set_text', 'L12', 'Every single one? Still typing.']);

  // ---- the download
  await key('s', 'c'); let file = await ed.downloaded(TALK);
  ok('Ctrl+S downloads it, with what is being typed', [await toasts(), JSON.parse(file).lines.at(-1).words.at(-1).w], [[`Downloaded ${TALK}`], 'typing.']);
  ok('the app reads it', await python('put', file));
  ok('and it is what the app would have made of these edits', JSON.stringify(JSON.parse(file)), JSON.stringify(await python('edited', steps)));
  const now = JSON.parse(file), untouched = now.lines.filter(l => ['L1', 'L6', 'L7', 'L10', 'L11'].includes(l.id));
  ok('the rest is as it was', [untouched, now.media, now['not known'], now.transcribed], [original.lines.filter(l => untouched.some(u => u.id === l.id)), 'talk.mp4', original['not known'], original.transcribed]);
  ok('it is written as the app writes it', file.startsWith('{\r\n "version": 1,'));

  await key('e', 'c'); await until(`!!document.querySelector('#p-export.open')`); await sleep(350); await shot('web-export');
  ok('Export offers no subtitled video', await js(`[...document.querySelectorAll('#outs .fn')].map(x => x.textContent)`), ['talk.txt', 'talk.speakers.txt', 'talk.timed.txt', 'talk.srt']);
  await click('#ex-go'); const want = await python('exported'), got = {};
  for (const n of Object.keys(want)) got[n] = await ed.downloaded(n);
  ok('the exports are those of the app', [Object.keys(want).length, got], [4, want]); ok('and it says so', await toasts(), ['Downloaded 4 files']);

  // ---- closing, and coming back
  t0 = Date.now(); await ed.go(); await wait(LOADED); console.log(`      loading again, from the browser's cache: ${Date.now() - t0} ms`);
  ok('nothing changed since the download: it closes', ed.asked(), 0);
  await shot('web-start');
  await drop(TALK); await opened(TALK); await until('document.querySelector(".toast")');
  ok('the same file again brings the changes back', [(await toasts())[0], await js('JSON.stringify(S.view.speakers.map(p => p.name))'), (await texts()).at(-1)], ['Your earlier changes are back. Ctrl+Z goes to the file as it was.', '["Šćepan","Ana"]', 'Every single one? Still typing.']);
  ok('without the video there is a button for it', await js(`[document.querySelector('#web-add').innerText, document.querySelector('#video').checkVisibility()]`), ['Add talk.mp4', false]);
  await shot('web-transcript-only');
  await key('F8'); await quiet(); await clearToasts(); await click('#t-play'); ok('Play says what is missing', await toasts(), ['Add talk.mp4 to play it.']);
  await clearToasts(); await js('document.activeElement.blur()'); await key('z', 'c'); await rest();
  ok('Ctrl+Z goes to the file as it was', [await texts(), await js('[S.view.undo, S.view.redo]')], [original.lines.map(l => l.words.map(w => w.w).join(' ')), [false, true]]);
  await key('y', 'c'); await rest();
  ed.picks('talk.mp4'); await click('#web-add button'); await until('player.readyState >= 2');
  ok('the button takes the video', await js(`[player.videoWidth, document.querySelector('#web-add').hidden, document.querySelector('#video').checkVisibility()]`), [640, true, true]);
  await caretIn('L1'); await type(' More.'); await sleep(100);
  await ed.go(); await wait(LOADED); ok('typed since the download: the browser asks', ed.asked(), 1);
  await drop('talk.mp4'); await until(`document.querySelector('#p-tr.open')`); await sleep(350); await shot('web-video-only');
  ok('a video alone can be transcribed', await js(`[S.file.name, S.view, document.activeElement.id, [...document.querySelectorAll('#p-tr .f, #p-tr summary, #p-tr footer label')].filter(e => e.checkVisibility()).map(e => e.querySelector('label').textContent)]`), ['talk.mp4', null, 'web-model', ['Speech model']]);
  await key('Escape'); ed.picks(TALK); await key('o', 'c'); await opened(TALK); await until('player.readyState >= 2');
  ok('then the Transcript, with what was typed last', [(await texts())[0].endsWith(' More.'), await js('player.videoWidth')], [true, 640]);
  const mine = join(media, TALK); writeFileSync(join(media, 'talk.autocaption (1).json'), file);
  await clearToasts(); await drop('talk.autocaption (1).json'); await until(`S.view && lineText(lines()[0]).endsWith('paid for it.')`); await quiet();
  ok('a corrected file is a new one, also when the browser numbered it; its video stays', [await toasts(), await js('[S.file.name, S.view.undo, !!player.src]')], [[], [TALK, false, true]]);

  // ---- files that don't fit
  await clearToasts(); await drop('damaged.autocaption.json'); await until('document.querySelector(".toast")');
  ok('a damaged one', [await toasts(), await js('S.file.name')], [['damaged.autocaption.json is damaged and can\'t be read. Ask for the file again.'], TALK]); await shot('web-damaged');
  for (const [name, says] of [['odd.autocaption.json', 'odd.autocaption.json is damaged and can\'t be read. Ask for the file again.'],
    ['newer.autocaption.json', 'newer.autocaption.json was saved by a newer AutoCaption. Update AutoCaption to open it.'],
    ['talk.captions.json', 'talk.captions.json isn\'t a transcript. That is the file that ends in .autocaption.json.'],
    ['notes.txt', 'notes.txt isn’t a transcript, a video or audio']]) {
    await clearToasts(); await drop(name); await until('document.querySelector(".toast")'); ok(name, await toasts(), [says]);
  }
  ok('the open one can still be edited', [await js(`document.querySelector('#work').inert`), await js('!!S.view')], [false, true]);
  await clearToasts(); await drop('talk.avi'); await until('document.querySelector(".toast.stay")');
  ok('a video the browser can\'t play', [await toasts(), await js('S.file.failed')], [['This browser can’t play talk.avi. Editing still works.'], true]); await shot('web-cant-play');
  await clearToasts(); await drop('talk.mov'); await until('document.querySelector(".toast.stay")'); ok('one it can only hear, or not play', /^This browser can’t (show the picture of|play) talk\.mov/.test((await toasts())[0]) || await toasts()); console.log('      ProRes:', await toasts());
  await clearToasts(); await drop('talk.m4a'); await until('player === sound && player.readyState >= 2'); ok('only the sound: no picture', await js(`[document.querySelector('#video').checkVisibility(), document.querySelector('#web-add').hidden]`), [false, true]);
  await drop('talk.mp4'); await until('player === video && player.readyState >= 2');
  await clearToasts(); await drop(TALK, 'talk.ogg'); await until('player === sound && player.readyState >= 2'); await quiet();
  ok('a Transcript with its sound, of a kind that browsers call video', [(await toasts()).filter(t => t.includes('can’t')), await js(`document.querySelector('#video').checkVisibility()`)], [[], false]);
  await drop('talk.aac'); await until(`S.file.path.json && document.querySelector('#web-note').textContent === '' && Math.abs(S.dur - 60) < .1 && player.readyState >= 2`);
  ok('an .aac, which has no length of its own, gets its real one', await js(`[Math.round(player.duration), document.querySelector('#clock').textContent.slice(-5)]`), [60, '01:00']);
  await drop('talk.mp4'); await until('player === video && player.readyState >= 2');

  // ---- transcribing
  const panelOpen = async () => { if (!await js(`!!document.querySelector('#p-tr.open')`)) await click('#b-transcribe'); await until(`document.querySelector('#p-tr.open')`); await sleep(350); };
  const start = async () => { await panelOpen(); await click('#tr-start'); };
  const says = d => js(`listener.onmessage({ data: ${JSON.stringify(d)} })`), idle = () => until(`S.phase === 'idle'`);
  await clearToasts(); await drop('fresh.mp4'); await until(`S.file.name === 'fresh.mp4' && document.querySelector('#p-tr.open')`);
  ok('a video with another name is a new file', await js('[S.view, player.videoWidth >= 0]'), [null, true]);
  const panel = () => js(`[document.querySelector('#tr-lang').checkVisibility(), document.querySelector('#web-size').textContent.match(/\\d+ MB/)[0], document.activeElement.id]`);
  await sleep(350); await shot('web-small'); ok('the small speech model first, which has no language to pick', await panel(), [false, '80 MB', 'web-model']);
  await js('window.noGpu = true'); await start(); await until('window.listener?.got'); ok('it works without a graphics card', await js('listener.got.slice(1)'), ['en', 'english']);
  await click('#pcancel'); await idle(); await clearToasts(); await panelOpen(); await js(`document.querySelector('#web-model').focus()`); for (const k of ['ArrowDown', 'ArrowDown', 'Enter']) { await key(k); await sleep(200); } await shot('web-large');
  ok('the large one', await panel(), [true, '600 MB', 'web-model']);
  await start(); await until('document.querySelector(".toast")'); await idle();
  ok('without a graphics card', await toasts(), ['The large speech model needs a graphics card that this browser can use (WebGPU). Try Chrome or Edge, or download the full app.']);
  await js('window.noGpu = false'); await clearToasts(); await start(); await until('!listener.ended && listener.got');
  ok('the whole sound of the video, 16,000 a second', await js('[Math.round(listener.got[0] / 16000), ...listener.got.slice(1)]'), [60, 'auto', 'large']);
  await says({ stage: 'Loading the speech model' }); await says({ download: 43 }); ok('it says what it waits for', await js(`document.querySelector('#plbl').textContent`), 'Loading the speech model, 43%');
  await says({ stage: 'Listening' }); await says({ words: [['Добар', 1, 1.4, null], ['дан.', 1.5, 2, null]], done: .5 }); await shot('web-transcribing');
  ok('the words show while it listens', [await texts(), await disabled('#b-save')], [['Добар дан.'], true]);
  await click('#pcancel'); await idle(); ok('Stop', [await js('[listener.ended, S.view, document.querySelector("#progress").hidden]'), await toasts()], [[true, null, true], ['Stopped. Nothing was changed.']]);
  await clearToasts(); await start(); await until('!listener.ended && listener.got'); await says({ language: null }); await idle(); ok('nothing was said', await toasts(), ['No speech was heard in this file.']);
  await clearToasts(); await start(); await until('!listener.ended && listener.got');
  await says({ words: [['Добар', 1, 1.4, null], ['дан.', 1.5, 2, null]], done: .3 }); await says({ words: [['Kako', 3, 3.4, null], ['ste', 3.5, 4, null], ['danas?', 4.1, 5, null]], done: 1 }); await says({ language: 'sr' }); await idle();
  ok('the Transcript, in one alphabet', [await texts(), await js('S.view.speakers.map(p => p.name)'), await disabled('#b-save')], [['Dobar dan.', 'Kako ste danas?'], ['Speaker 1'], false]);
  await caretIn('L1'); await type(' Ispravka.'); await caretIn('L2'); await rest(); await shot('web-transcribed');
  await ed.go(); await wait(LOADED); await drop('fresh.mp4'); await until('S.view'); await quiet();
  ok('it comes back with its video', [await texts(), await toasts(), await js(`!!document.querySelector('#p-tr.open')`)], [['Dobar dan. Ispravka.', 'Kako ste danas?'], ['The transcript you made here is back.'], false]);
  await clearToasts(); await key('s', 'c'); ok('the app reads it', await python('made', await ed.downloaded('fresh.autocaption.json')), ['fresh.mp4', 'sr', 60, ['Dobar dan. Ispravka.', 'Kako ste danas?']]);
  await start(); await until('window.listener?.got'); await says({ words: [['Drugo.', 1, 2, null]], done: 1 }); await says({ language: 'sr' }); await idle(); const second = await texts(); await key('z', 'c'); await rest();
  ok('transcribed again, and Ctrl+Z', [second, (await texts()).length], [['Drugo.'], 2]);

  // ---- without the browser's storage
  await python('break_storage', true); await ed.go(); await wait(LOADED);
  await drop(TALK); await opened(TALK); await caretIn('L1'); await type(' X'); await caretIn('L2'); await rest();
  ok('without storage editing works', [(await texts())[0].endsWith(' X'), await toasts()], [true, []]); await python('break_storage', false);

  // ---- narrow windows and both themes
  const dark = on => ed.cdp('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: on ? 'dark' : 'light' }] });
  const fits = () => js(`document.documentElement.scrollWidth <= innerWidth && [...document.querySelectorAll('.top > *, .etools > *')].filter(e => e.checkVisibility()).every(e => e.getBoundingClientRect().right <= innerWidth + 1)`);
  await js('document.activeElement.blur()'); await drop('talk.mp4'); await until('player.readyState >= 2');
  for (const on of [false, true]) {
    await dark(on); const theme = on ? 'dark' : 'light';
    for (const [w, h] of [[1360, 880], [820, 700], [420, 800]]) { await ed.size(w, h); await sleep(150); ok(`it fits in ${w}px, ${theme}`, [await fits(), await js(`document.querySelector('#b-app').offsetWidth > 100`)], [true, w > 500]); await shot(`web-${theme}-${w}`); }
  }
  await ed.size(1360, 880);
  await ed.go(); await wait(LOADED); await dark(false); await shot('web-start-light'); await ed.size(420, 800); await sleep(150); await shot('web-start-420'); await ed.size(1360, 880);

  // ---- a phone: the small speech model, which needs no graphics card
  const touch = async on => { await ed.cdp('Emulation.setTouchEmulationEnabled', { enabled: on }); await ed.cdp('Emulation.setDeviceMetricsOverride', { width: on ? 390 : 1360, height: on ? 780 : 880, deviceScaleFactor: 1, mobile: on }); };
  await touch(true); await ed.go(); await wait(LOADED); await js('window.noGpu = true'); ed.picks('talk.mp4'); await click('#b-open2'); await until(`document.querySelector('#p-tr.open')`); await sleep(350); await shot('web-phone');
  ok('it warns about other languages', await js(`document.querySelector('#web-warn').checkVisibility() && document.querySelector('#web-warn').textContent`), 'On a phone it uses a much smaller speech model, which is bad at languages other than English. For those, use this page on a PC.');
  await click('#tr-start'); await until('window.listener?.got'); ok('it works without a graphics card', await js(`[listener.got[2], S.phase, document.querySelector('#web-model')]`), ['phone', 'tr', null]); await shot('web-phone-working');
  await click('#pcancel'); await idle(); await touch(false); await ed.go(); await wait(LOADED);

  // ---- 3,000 Lines
  t0 = Date.now(); await drop('long.autocaption.json'); await until('lines().length === 3000 && !opening'); console.log(`      3,000 Lines: open after ${Date.now() - t0} ms`);
  for (const [what, act] of [['typed text saved', `(async () => { const el = textOf('L1500'); el.scrollIntoView(); focusLine('L1500'); document.execCommand('insertText', false, ' x'); await flush(); })()`],
    ['a Line confirmed', `call('confirm', 'L1501').then(setView)`], ['undone', `step('undo')`], ['a Line split', `call('split', 'L1502', 2).then(setView)`]]) {
    console.log(`      3,000 Lines: ${what} in ${await js(`(async () => { const t = performance.now(); await ${act}; document.body.offsetHeight; return Math.round(performance.now() - t); })()`)} ms`);
  }
  ok('3,000 Lines can be edited', await js('lines().length'), 3001);
  ok('no errors in the page', ed.errors.filter(e => !/damaged and can't|newer AutoCaption|isn't a transcript/.test(e)), []);
} catch (e) { ok('the test ran to its end: ' + e.stack, false); await shot('web-crash'); console.log(await toasts().catch(() => ''), ed.errors); }
finally { await ed.close(); }

// ---- without Pyodide (offline, or the CDN is blocked)
const off = await site({ args: ['--host-resolver-rules=MAP cdn.jsdelivr.net ~NOTFOUND'] });
try {
  await off.go(); await off.until(`document.querySelector('#web-note')?.textContent.startsWith('AutoCaption couldn’t load.')`);
  ok('without Pyodide it says so, once', await off.toasts(), []); await off.shot('web-blocked');
  await off.drop(TALK); await sleep(200); ok('also when a file comes', await off.js(`document.querySelector('#web-note').textContent.startsWith('AutoCaption couldn’t load.')`));
} catch (e) { ok('the test ran to its end: ' + e.stack, false); await off.shot('web-crash-off'); }
finally { await off.close(); }
console.log(failures() ? `${failures()} BAD` : 'all ok');
process.exit(failures() ? 1 : 0);
