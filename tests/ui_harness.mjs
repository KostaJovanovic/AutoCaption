// The page in headless Edge, connected to the real gui.Api with a stand-in for the window: no window opens, no model
// runs. The jobs are faked: a test sends their events with feed(). Settings, videos and the browser's profile are in a
// temporary folder. Used by the other tests/ui_*.mjs. Needs Windows' Edge, FFmpeg and `py`; Node 22 or newer.
import { spawn, spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';

const APP = join(import.meta.dirname, '..');
const EDGE = 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';
const SHOTS = join(APP, 'cache/headless/new');
export const sleep = ms => new Promise(r => setTimeout(r, ms));

// for the servers: Transcripts and videos to work with
export const MAKE = String.raw`
import json, os, queue, subprocess, sys, threading, time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from autocaption import captions as C, config, gui, media as M, models, panels, tidy, transcribe, transcript as T

UI, DIR = config.APP / "ui", Path(sys.argv[1])
CALLS, EVENTS, FEED, SLOW = [], queue.Queue(), queue.Queue(), {}
SAY = ["Welcome back, today we talk about how the old bridge was built and who paid for it.",
       "Thanks for having me.", "So, where did it start?",
       "It started with a letter from the town council in the spring, and nobody expected an answer before the winter came around again.",
       "They got one in two weeks.", "That is quick, even now.", "The first drawings were done by hand.",
       "Do any of them still exist?", "Two of them hang in the town hall, the rest burned with the mill.",
       "What a shame.", "We think so too, but the builders kept notes about every stone.", "Every single one?"]


def ff(*args):
    subprocess.run(["ffmpeg", "-y", "-v", "error", *args], check=True)


def make(media, n, tag="", step=4.0):
    rows, words = [], []
    for i in range(n):
        ws = (tag + SAY[i % len(SAY)]).split()
        d = (step - 0.2) / max(len(ws), 8)
        for k, w in enumerate(ws):
            p = 0.1 if i % 5 == 1 and k == 1 else 0.5 if i % 4 == 0 and k == 3 else 0.95
            words.append([w, round(i * step + k * d, 3), round(i * step + k * d + d * 0.9, 3), p])
            rows.append(i % 3 // 2)
    lines, ids = T.build_lines(words, rows)
    return T.new(media, lines, ids, {"transcribed": datetime.now().isoformat(), "duration": n * step, "language": "en",
                                     "model": "whisper-large-v3", "options": {}})


def suggest(t):
    ls = t["lines"]
    out = [dict(kind="text", line=ls[i]["id"], base=T.text(ls[i]), text=new) for i, new in
           ((2, "So where did it all start?"), (6, "The first drawings were made by hand."))]
    out.append(dict(kind="text", line=ls[4]["id"], base="They got one in too weeks.", text="They got one within two weeks."))
    return out + [dict(kind="speaker", speaker="S2", name="Ana", gender="female", quote="Thanks, Ana, for having us.")]
`;

const SERVER = MAKE + String.raw`

def talk(name="talk", n=12):
    media = DIR / f"{name}.mp4"
    C.commit(media, make(media, n), config.load())
    return str(media)


ff("-f", "lavfi", "-i", "testsrc2=s=640x360:r=25:d=60", "-f", "lavfi", "-i", "sine=f=220:d=60", "-pix_fmt", "yuv420p", "-c:v", "libx264",
   "-preset", "ultrafast", str(DIR / "talk.mp4"))
for name in ("other.mp4", "damaged.mp4", "talk.mov"):
    (DIR / name).write_bytes((DIR / "talk.mp4").read_bytes())
(DIR / "damaged.autocaption.json").write_text("{")
talk()


def fake_job(result):
    """A job that does what the test feeds it: [kind, data] events, ["fail", {Problem's arguments}] or ["done"]."""
    def run(*a, on_event=None, force=False, **k):
        on = on_event or a[2]
        CALLS.append(["job", force if on_event else a[3], None if on_event else a[1]])
        while True:
            if api._stop:
                raise gui.Stop()
            try:
                kind, *data = FEED.get(timeout=0.05)
            except queue.Empty:
                continue
            if kind == "done":
                return result(a[0])
            if kind == "fail":
                raise config.Problem(**data[0])
            on(kind, data[0])
    return run


def transcribed(media):
    if T.path_for(media).exists():
        T.backup(media)
    t = make(media, 12, "Again: ")
    C.commit(media, t, config.load())
    return t


transcribe.run, tidy.suggest = fake_job(transcribed), fake_job(suggest)
panels.close_ae = lambda tick: tick()
panels.install_ae = panels.add_in_ae = lambda *a: CALLS.append(["ae", *map(str, a)]) or ["After Effects"]
commit = C.commit


# ---- models: a folder with one of each, a card, and downloads that do what the test feeds them
GETS = queue.Queue()


def there(m, programs=True):
    folder = Path(config.load()["models"])
    names = {"speech": [f"{m['key']}/model.bin", f"{m['key']}/vocabulary.json"], "text": [m["key"]], "denoise": [f"uvr/{f}" for f in models.DENOISE_FILES],
             "speaker": [f"pyannote-community-1/{f}" for f in models.SPEAKER_FILES]}[m["kind"]]
    env = {"speech": "whisper-venv", "denoise": "whisper-venv", "speaker": "diarize-venv"}.get(m["kind"])
    names += ["runtimes/llama/llama-server.exe"] if not env else [f"runtimes/{env}/Scripts/python.exe",
             *(f"runtimes/{env}/Lib/site-packages/{p}/x" for p in models.PROGRAMS[m["kind"]][1])]
    for n in names:
        (folder / n).parent.mkdir(parents=True, exist_ok=True)
        (folder / n).touch()


def fake_get(key, token=None, on_event=None):
    CALLS.append(["get", key, token])
    at = 0
    while True:
        try:
            kind, *data = GETS.get(timeout=0.05)
        except queue.Empty:
            on_event("progress", at)
            continue
        if kind == "done":
            there(models.find(key))
            return models._make_usual(models.find(key))
        if kind == "fail":
            raise config.Problem(data[0])
        at = data[0] if kind == "progress" else at
        on_event(kind, data[0])


models.get, models.graphics_card = fake_get, lambda: ("NVIDIA GeForce RTX 4070", 8.9, 591, 12)
config.save({**config.load(), "models": str(DIR / "models have")})
for k in ("whisper-large-v3", "gemma-4-12B-it-qat-UD-Q4_K_XL"):
    there(models.find(k))


class Window:
    pick = None

    def evaluate_js(self, script):
        EVENTS.put(script)

    def create_file_dialog(self, *a, **k):
        CALLS.append(["dialog"])
        return [self.pick] if self.pick else None

    def destroy(self):
        CALLS.append(["closed", [T.text(x) for x in T.load(api._media)["lines"]] if api._t else None])
        api._quit = False           # the test goes on

    def minimize(self):
        pass


class Control:
    """What a test may ask for besides the Api."""
    def state(self):
        return {"calls": CALLS, "settings": config.load(), "saved": [T.text(x) for x in T.load(api._media)["lines"]] if api._t else []}

    def feed(self, *event):
        FEED.put(event)

    def feed_model(self, *event):           # ["stage", str], ["progress", 0..1], ["fail", message] or ["done"]
        GETS.put(event)

    def outside(self, line, text):         # as an AI does it through MCP
        with config.edit_lock():
            t = T.load(api._media)
            T.set_text(t, t["lines"][line]["id"], text)
            commit(api._media, t, config.load())

    def track(self, name, n):               # a Transcript made from that sound track, as the command line makes it
        with config.edit_lock():
            t = make(DIR / name, 4)
            t["options"]["track"] = n
            commit(DIR / name, t, config.load())

    def restyle(self, name, chars):         # as an AI does it: a new Caption style, used for this video, and the cutting
        with config.edit_lock():
            C.save_style(name, C.style("Default"))
            s, t = config.load(), T.load(api._media)
            s["captions"]["max_chars"], t["style"] = chars, name
            config.save(s)
            commit(api._media, t, s)

    def slow(self, name, seconds):         # Python takes that long to answer this call
        SLOW[name] = seconds

    def ids(self, line, speaker, suggestion):       # a Transcript made by hand, with these ids
        t = T.load(api._media)
        t["speakers"][speaker] = t["speakers"].pop("S1")
        for x in t["lines"]:
            x["speaker"] = speaker
        t["lines"][0]["id"] = line
        t["suggestions"] = [dict(kind="text", id=suggestion, line=line, base="another text", text="x")]
        return gui.view(t, config.load())

    def suggest(self):
        tidy.merge_into(api._t, suggest(api._t), tidy.kinds_of(True, True))
        commit(api._media, api._t, config.load())
        api._mtime = api._file_time()

    def disk(self, full):
        def fail(*a):
            raise OSError(28, "No space left on device")
        C.commit = fail if full else commit

    def pick(self, path):
        Window.pick = path

    def drop(self, path):                   # a file sent by After Effects or a second start
        api._take(path)

    def alt_f4(self):
        return api._closing()

    def fail_init(self, on):
        api.init = (lambda: 1 / 0) if on else gui.Api.init.__get__(api)

    def talk(self, *a):
        return talk(*a)

    def mcp(self, address, problem=None):
        api._mcp, api._mcp_problem = address, problem

    def ae_panel(self, state):
        panels.ae_state = lambda: state

    def ae_place(self, media):
        panels.remember_place(Path(media).resolve(), "C:/film.aep", 1)

    def styles(self):
        return C.styles()

    def rows(self, cutting):                # what the captions file has for this cutting
        return [c["rows"] for c in C.cut(api._t, {**config.load()["captions"], **cutting})]

    def long(self, n):
        media = DIR / "long.m4a"
        ff("-f", "lavfi", "-i", f"sine=f=220:r=16000:d={n * 2}", "-b:a", "24k", str(media))
        C.commit(media, make(media, n, step=2.0), config.load())
        return str(media)


class Page(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/events"):
            Page.latest = self.path             # one address per page: an earlier page, reloaded since, gets none
            out = []
            while not out and Page.latest == self.path:
                try:
                    out.append(EVENTS.get(timeout=0.1))
                except queue.Empty:
                    pass
            while out and not EVENTS.empty():
                out.append(EVENTS.get())
            return self.send(json.dumps(out).encode())
        f = UI / (self.path.strip("/") or "index.html")
        kind = {".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css"}.get(f.suffix)
        self.send(f.read_bytes() if kind and f.exists() else b"", kind or "image/x-icon")

    def do_POST(self):
        name, args = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        to = Control() if name.startswith("_") else api
        if to is api:
            CALLS.append([name, args])
            time.sleep(SLOW.get(name, 0))
        try:
            out = {"ok": getattr(to, name.lstrip("_"))(*args)}
        except Exception as e:
            out = {"err": f"{type(e).__name__}: {e}"}
        self.send(json.dumps(out).encode())

    def send(self, body, kind="application/json"):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        try:
            self.end_headers()
            self.wfile.write(body)
        except ConnectionError:
            pass                # the page was reloaded meanwhile

    def log_message(self, *a):
        pass


api = gui.Api()
api._window = Window()
media_srv = ThreadingHTTPServer(("127.0.0.1", 0), gui._Media)
api._media_port = media_srv.server_address[1]
page = ThreadingHTTPServer(("127.0.0.1", 0), Page)
for work in (media_srv.serve_forever, api._watch):
    threading.Thread(target=work, daemon=True).start()
print(page.server_address[1], flush=True)
page.serve_forever()
`;

// runs in the page before its own scripts: pywebview's bridge, over HTTP
const BRIDGE = `
  // busy: calls without an answer, for quiet(). Not those a test made slow on purpose, or making a playable copy
  const slow = {}; window.busy = 0;
  window.rpc = async (name, ...args) => {
    if (name === '_slow') slow[args[0]] = args[1];
    const counts = name !== 'play_url' && !slow[name];
    if (counts) busy++;
    try {
      const r = await (await fetch('/', { method: 'POST', body: JSON.stringify([name, args]) })).json();
      if ('err' in r) throw new Error(r.err);
      return r.ok;
    } finally { if (counts) busy--; }
  };
  window.pywebview = { api: new Proxy({}, { get: (_, name) => (...a) => rpc(name, ...a) }) };
  (async () => { const from = '/events?' + Math.random(); for (;;) for (const s of await (await fetch(from)).json()) (0, eval)(s); })();`;

const VK = { Escape: 27, Enter: 13, F8: 119, ArrowLeft: 37, ArrowUp: 38, ArrowRight: 39, ArrowDown: 40, Tab: 9, End: 35, Home: 36,
             Backspace: 8, Delete: 46, ' ': 32, ',': 188 };

export async function open(size) {
  const ed = await browser(SERVER, BRIDGE, size), { js, until, quiet, rpc, media, cdp, url } = ed;
  const reload = async () => { await cdp('Page.navigate', { url }); await until('typeof S === "object" && !!S.init'); await sleep(300); };
  try { await reload(); } catch (e) { await ed.close(); throw e; }
  return { ...ed, reload, feed: (...e) => rpc('_feed', ...e),
           load: async name => { await js(`openFile(${JSON.stringify(media + '/' + name)})`); await sleep(355); await quiet(); } };
}

// Edge, with tools to drive it, and a Python server: its code gets a folder for media (as argv[1]) and prints its port.
// `script` runs in each page before the page's own scripts, and must set window.busy.
export async function browser(python, script, { width = 1360, height = 880, args = [] } = {}) {
  mkdirSync(SHOTS, { recursive: true });
  const dir = mkdtempSync(join(APP, 'cache/ui-test-'));      // not in %TEMP%: C: can stall for seconds when memory is short
  const media = dir.replace(/\\/g, '/') + '/media';
  mkdirSync(media);
  const server = spawn('py', ['-3.14', '-u', '-c', python, media], { cwd: APP, stdio: ['ignore', 'pipe', 'inherit'],
    env: { ...process.env, AUTOCAPTION_DATA: join(dir, 'data') } });
  const port = await new Promise((r, no) => { server.stdout.once('data', d => r(+String(d))); server.once('exit', () => no(new Error('the server ended'))); });
  const profile = join(dir, 'profile');
  const edge = spawn(EDGE, ['--headless=new', '--remote-debugging-port=0', '--no-first-run', '--mute-audio', '--disable-gpu',
    '--autoplay-policy=no-user-gesture-required', '--user-data-dir=' + profile, ...args, 'about:blank'], { stdio: 'ignore' });
  const kill = p => spawnSync('taskkill', ['/PID', String(p.pid), '/T', '/F'], { stdio: 'ignore' });
  const close = async () => {
    kill(edge); kill(server); await sleep(500);
    try { rmSync(dir, { recursive: true, force: true, maxRetries: 5, retryDelay: 300 }); } catch { console.log('left behind:', dir); }
  };
  try {
    const active = join(profile, 'DevToolsActivePort');
    for (let i = 0; i < 100 && !existsSync(active); i++) await sleep(100);
    await sleep(200);
    const devtools = readFileSync(active, 'utf8').split('\n')[0];
    const tab = (await (await fetch(`http://127.0.0.1:${devtools}/json`)).json()).find(t => t.type === 'page');
    const ws = new WebSocket(tab.webSocketDebuggerUrl); await new Promise(r => ws.addEventListener('open', r));
    let id = 0; const wait = new Map(), errors = [];
    ws.addEventListener('message', m => {
      m = JSON.parse(m.data);
      if (m.id) { wait.get(m.id)(m); wait.delete(m.id); }
      else if (m.method === 'Runtime.exceptionThrown') errors.push(m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text);
    });
    const cdp = (method, params = {}) => new Promise((r, no) => { wait.set(++id, m => m.error ? no(new Error(method + ': ' + m.error.message)) : r(m.result)); ws.send(JSON.stringify({ id, method, params })); });
    const js = async e => {
      const r = await cdp('Runtime.evaluate', { expression: e, awaitPromise: true, returnByValue: true });
      if (r.exceptionDetails) throw new Error(e + ' -> ' + r.exceptionDetails.exception?.description);
      return r.result.value;
    };
    const until = async (e, what = e) => { for (let i = 0; i < 100; i++) { if (await js(e)) return; await sleep(100); } throw new Error('never: ' + what); };
    // Until Python has answered everything a key or click started: a fixed wait is too short on a busy PC
    const quiet = () => js(`(async () => { for (let n = 0, end = performance.now() + 8000; n < 3 && performance.now() < end; n = busy ? 0 : n + 1) await new Promise(r => setTimeout(r, 15)); })()`);
    // mods: c Ctrl, s Shift, a Alt
    async function key(k, mods = '') {
      const m = (mods.includes('a') ? 1 : 0) | (mods.includes('c') ? 2 : 0) | (mods.includes('s') ? 8 : 0);
      const p = { key: k, code: k === ' ' ? 'Space' : VK[k] ? k : 'Key' + k.toUpperCase(), windowsVirtualKeyCode: VK[k] || k.toUpperCase().charCodeAt(0), modifiers: m };
      const text = m & 3 ? {} : k === 'Enter' ? { text: '\r' } : k.length === 1 ? { text: k } : {};
      const commands = m === 2 ? { z: ['undo'], y: ['redo'], a: ['selectAll'], v: ['paste'] }[k] || [] : [];
      await cdp('Input.dispatchKeyEvent', { type: text.text ? 'keyDown' : 'rawKeyDown', ...text, commands, ...p });
      await cdp('Input.dispatchKeyEvent', { type: 'keyUp', ...p });
      await sleep(75); await quiet();
    }
    const type = async text => { await cdp('Input.insertText', { text }); await sleep(60); };
    const at = sel => js(`(() => { const r = (typeof ${JSON.stringify(sel)} === 'string' && document.querySelector(${JSON.stringify(sel)})).getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()`);
    const mouse = (type, x, y, o = {}) => cdp('Input.dispatchMouseEvent', { type, x, y, button: 'left', buttons: type === 'mouseReleased' ? 0 : 1, clickCount: 1, ...o });
    async function click(target, mods = '') {       // a selector, or [x, y]
      const [x, y] = typeof target === 'string' ? await at(target) : target;
      const modifiers = (mods.includes('c') ? 2 : 0) | (mods.includes('s') ? 8 : 0);
      await mouse('mouseMoved', x, y, { button: 'none', buttons: 0 });
      await mouse('mousePressed', x, y, { modifiers }); await mouse('mouseReleased', x, y, { modifiers });
      await sleep(155); await quiet();
    }
    const shot = async name => writeFileSync(join(SHOTS, name + '.png'), Buffer.from((await cdp('Page.captureScreenshot')).data, 'base64'));
    const size = (w, h) => cdp('Emulation.setDeviceMetricsOverride', { width: w, height: h, deviceScaleFactor: 1, mobile: false });
    const rpc = (name, ...args) => js(`rpc(${JSON.stringify(name)}, ...${JSON.stringify(args)})`);
    await cdp('Runtime.enable'); await cdp('Page.enable'); await cdp('Emulation.setFocusEmulationEnabled', { enabled: true });
    await size(width, height);
    await cdp('Page.addScriptToEvaluateOnNewDocument', { source: script });
    return { cdp, js, until, quiet, key, type, click, mouse, at, shot, size, rpc, close, errors, media, dir, url: `http://127.0.0.1:${port}/`,
             on: (method, act) => ws.addEventListener('message', m => { m = JSON.parse(m.data); if (m.method === method) act(m.params); }),
             toasts: () => js(`[...document.querySelectorAll('.toast')].map(t => t.textContent)`) };
  } catch (e) { await close(); throw e; }
}

let bad = 0;
export function ok(name, got, want = true) {
  const right = JSON.stringify(got) === JSON.stringify(want);
  if (!right) bad++;
  console.log(right ? 'ok   ' : 'BAD  ', name, right ? '' : `\n      got  ${JSON.stringify(got)}\n      want ${JSON.stringify(want)}`);
}
export const failures = () => bad;
