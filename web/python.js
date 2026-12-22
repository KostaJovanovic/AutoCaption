// Python in the browser (Pyodide) with the app's own modules, on a thread of its own, so that the page can be used while it
// loads and works. Takes {id, name, args} and answers {id, ok or err, dirty}. It also keeps the changes in the browser.

const PYODIDE = 'https://cdn.jsdelivr.net/pyodide/v314.0.8/full/';
const HASHES = {        // of that version: `openssl dgst -sha384 -binary <file> | openssl base64 -A`
  'pyodide.mjs': 'sha384-VR+eYp8LZKGhhQ7Nql3TONJIMizM0VRxz87k6V7IyuQHElicjy7ULmkOuB2LFR3b',
  'pyodide.asm.mjs': 'sha384-zZV4ZBUhsbFzcmaHqwfipWI/BS8YH7Duesu1Rrtyx1HRqFAyz+Mt/HRiMtNyWdwU',
  'pyodide.asm.wasm': 'sha384-L3e25SSwmf8Q0I8qcgGD/PNkK1wyivO8lWFSko3xXQZ8uLNcYkZXJlX8LU3oVH/o',
  'python_stdlib.zip': 'sha384-ShW1Tjb4ytDLumQGuwRa/PTLxHcN6agBzp2wIRZSJNK8tEt2QMRDnG69N58KhHqM',
  'pyodide-lock.json': 'sha384-o8SQQvpVlZnOl04+3dFTJipKxul9GbViVusA379wlOrfHSgxbzt0yPiqCTxOiYES',
};
// Pyodide fetches some of its files itself, without a hash
const plainFetch = self.fetch;
self.fetch = (url, options) => plainFetch(url, { ...options, integrity: HASHES[String(url).replace(PYODIDE, '')] });

async function text(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url}: ${r.status}`);
  return r.text();
}
const script = async name => import(URL.createObjectURL(new Blob([await text(PYODIDE + name)], { type: 'text/javascript' })));

async function load() {
  const names = ['__init__', 'config', 'transcript', 'captions', 'export', 'view'].map(m => `autocaption/${m}.py`);
  const [{ loadPyodide }, asm, bridge, ...modules] = await Promise.all([
    script('pyodide.mjs'), script('pyodide.asm.mjs'), text('bridge.py'), ...names.map(n => text('../' + n))]);
  const py = await loadPyodide({ indexURL: PYODIDE, createPyodideModule: asm.default });
  py.FS.mkdirTree('/app/autocaption'); py.FS.mkdirTree('/files');
  names.forEach((n, i) => py.FS.writeFile('/app/' + n, modules[i]));
  py.runPython(bridge, { filename: 'bridge.py' });
  const call = py.globals.get('call');
  return { FS: py.FS, now: py.globals.get('now'), call(name, ...args) {
    const r = JSON.parse(call(name, JSON.stringify(args)));
    if ('err' in r) throw new Error(r.err);
    return r.ok;
  } };
}
const python = load();
python.then(() => postMessage({ ready: true }), e => { console.error(e); postMessage({ failed: true }); });

/* ---------- The changes, kept in the browser under the hash of the file they were made to ---------- */
// (a Transcript made here has no such file: under the name, size and time of its video)
// {json: the changed Transcript, saved: it was downloaded like that}
// shortcut: they stay there until undone or the browser's data is cleared; add a limit if that ever takes too much room
const answer = request => new Promise((ok, no) => { request.onsuccess = () => ok(request.result); request.onerror = () => no(request.error); });
const store = new Promise(ok => {
  const r = indexedDB.open('autocaption', 1);
  r.onupgradeneeded = () => r.result.createObjectStore('changes');
  ok(answer(r));
});
let keeps = false; store.then(() => { keeps = true; }, () => { });         // private windows may have none: editing works without
const changes = async (mode, act) => answer(act((await store).transaction('changes', mode).objectStore('changes')));

let key, original, downloaded, last;       // of the open file: its hash, and the Transcript as it was, as downloaded, as kept
let next, writing;
function keep() {           // the newest only, when several come during one write
  if (!key) return;
  next = [key, last === original ? null : { json: last, saved: last === downloaded }];
  writing ??= (async () => {
    while (next) { const [k, record] = next; next = null; await changes('readwrite', s => record ? s.put(record, k) : s.delete(k)).catch(() => { }); }
    writing = null;
  })();
}

async function open(file) {
  const py = await python, bytes = new Uint8Array(await file.arrayBuffer());
  py.FS.writeFile('/files/given', bytes);
  const r = py.call('open', file.name);
  original = downloaded = last = py.now();
  await writing;
  key = null;
  try {
    key = [...new Uint8Array(await crypto.subtle.digest('SHA-256', bytes))].map(b => b.toString(16).padStart(2, '0')).join('');
    const kept = await changes('readonly', s => s.get(key));
    const view = kept && py.call('bring_back', kept.json);
    if (view) {
      r.view = view; r.restored = view.undo; last = py.now();
      if (kept.saved) downloaded = last;
    }
  } catch { }
  return r;
}

async function blank(file) {
  const py = await python, r = py.call('blank', file.name);
  original = downloaded = last = undefined;
  await writing;
  key = [file.name, file.size, file.lastModified].join('|');
  try {
    const kept = await changes('readonly', s => s.get(key));
    r.view = kept ? py.call('bring_back', kept.json) : null;
    if (r.view) { r.made = true; last = py.now(); if (kept.saved) downloaded = last; }
  } catch { }
  return r;
}

let turn = Promise.resolve();         // one call after the other, also when one has to wait
onmessage = ({ data: { id, name, args } }) => {
  turn = turn.then(async () => {
    const out = { id };
    try {
      if (name === 'open') out.ok = await open(...args);
      else if (name === 'blank') out.ok = await blank(...args);
      else {
        const py = await python;
        out.ok = py.call(name, ...args);
        const now = py.now(), save = name === 'save';
        if (save) downloaded = now;
        if (now !== last || save) { last = now; keep(); }
      }
    } catch (e) { out.err = e.message; }
    out.dirty = last !== downloaded; out.keeps = keeps;
    postMessage(out);
  });
};
