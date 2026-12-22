// The website: the app's page (ui/) in an ordinary browser, for correcting a finished Transcript. Runs before app.js and
// gives it the bridge that pywebview gives it in the app; Python runs in python.js. The files stay in the browser.
'use strict';
{
  const at = s => document.querySelector(s);

  /* ---------- The page: what only the app has goes, what only the website has comes ---------- */
  ['#b-transcribe', '#b-tidy', '#b-ae', '#b-settings', '.top .sep', '.winbtns', '.recent', '#p-export .note'].forEach(s => { at(s).hidden = true; });
  at('#b-export').disabled = true;        // until app.js looks after it
  at('#b-open').dataset.tip ='Open a transcript, or its video or audio';
  at('#b-open2').dataset.tip = 'Pick the files';
  at('#ex-go').dataset.tip = 'Download the ticked files';
  at('#drop p').textContent = 'Drop the transcript and its video or audio';
  at('#drop small').innerHTML = 'The transcript’s name ends in <b>.autocaption.json</b>. Nothing is uploaded.';
  at('#drop').insertAdjacentHTML('beforeend', '<p id="web-note" role="status"></p>');
  // in a tab of its own (which closes again), so the browser doesn't ask about leaving this page
  at('#b-export').insertAdjacentHTML('beforebegin', '<a class="btn quiet" id="b-app" href="https://github.com/KostaJovanovic/AutoCaption/releases/latest/download/AutoCaption-Setup.exe" target="_blank" rel="noopener" data-tip="AutoCaption for Windows, which also transcribes">Download the full app</a>');
  at('#b-export').insertAdjacentHTML('afterend', '<button class="btn primary" id="b-save" data-tip="Download the corrected transcript" data-key="Ctrl+S" disabled><svg class="i"><use href="#i-export"/></svg>Download transcript</button>');
  at('#video').insertAdjacentHTML('beforebegin', '<div id="web-add" hidden><button class="btn"><span></span></button></div>');
  const picker = document.createElement('input');
  picker.type = 'file'; picker.multiple = true; picker.hidden = true;
  document.body.append(picker);

  /* ---------- Python, on its own thread ---------- */
  const CANT_LOAD = 'AutoCaption couldn’t load. It needs cdn.jsdelivr.net: check the connection and what may block it, then reload the page.';
  let state = 'loading';        // then 'ready' or 'failed'
  let dirty = false;            // changed since the last download
  let calls = 0; const waiting = new Map();       // call number -> [resolve, reject]
  const python = new Worker('python.js', { type: 'module' });
  function settle(to) {
    state = to; note();
    if (to === 'failed') { waiting.forEach(([, no]) => no(new Error(CANT_LOAD))); waiting.clear(); }
  }
  python.onerror = () => settle('failed');
  python.onmessage = ({ data: d }) => {
    if (d.ready) settle('ready');
    else if (d.failed) settle('failed');
    else if (waiting.has(d.id)) {
      dirty = d.dirty;
      const [ok, no] = waiting.get(d.id); waiting.delete(d.id);
      if ('err' in d) no(new Error(d.err)); else ok(d.ok);
    }
  };
  const ask = (name, ...args) => new Promise((ok, no) => {
    if (state === 'failed') { no(new Error(CANT_LOAD)); return; }
    waiting.set(++calls, [ok, no]); python.postMessage({ id: calls, name, args });
  });

  /* ---------- The files ---------- */
  let media = null, address = null;       // the open Transcript's video, and the address it plays from
  let wanted = '';                        // its name in the Transcript
  let given = {};                         // {json, media}: files to be opened next
  const isJson = f => /\.json$/i.test(f.name);
  function take(files) {
    if (!files.length) return;
    const json = files.find(f => /\.autocaption ?(\(\d+\))?\.json$/i.test(f.name)) || files.find(isJson);
    const film = files.find(f => /^(video|audio)\//.test(f.type)) || files.find(f => !isJson(f) && !f.type.startsWith('text/'));
    if (json) given.json = json;
    if (film) given.media = film;
    if (!json && !film) toast(`${files[0].name} isn’t a transcript, a video or audio`, 5000);
    note();
    taking = taking.then(use);
  }
  let taking = Promise.resolve();       // one after the other
  async function use() {
    await ready;                        // of app.js: Python is there
    const f = given;
    if (f.json) {
      given = {};
      const opened = await openFile(f).then(() => S.file?.path === f, () => false);
      if (!opened) given = { media: f.media, ...given };        // it is still good for the right Transcript
      else if (S.file.restored) toast('Your earlier changes are back. Ctrl+Z goes to the file as it was.', 8000);
    } else if (f.media && S.file) {
      given = {};
      await setMedia(f.media);
      setPlaying(false);
      S.file.video = isVideo(); choosePlayer(S.file); loadPlayer(S.file, false);
    }
    note();
  }
  async function setMedia(file) {
    let plays = file;
    if (file && /\.aac$/i.test(file.name)) plays = await import('./aac.js').then(m => m.withIndex(file)).catch(() => file);
    if (address) URL.revokeObjectURL(address);
    media = file; address = plays && URL.createObjectURL(plays);
  }
  // by the name too: browsers call an .ogg video, and don't know every kind of sound file (the endings are those of gui.py)
  const isVideo = () => !!media && !media.type.startsWith('audio/') && !/\.(mp3|wav|m4a|aac|flac|ogg|opus|wma|aiff|amr)$/i.test(media.name);
  function note() {
    at('#web-note').textContent = state === 'failed' ? CANT_LOAD : given.json ? `Opening ${given.json.name}…`
      : given.media ? `${given.media.name} is here. Its transcript is missing: the file that ends in .autocaption.json.`
      : state === 'loading' ? 'Loading… The first time takes a few seconds.' : '';
  }
  note();
  function download({ name, text }) {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([text], { type: name.endsWith('.json') ? 'application/json' : 'text/plain' }));
    a.download = name; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 60000);
  }

  /* ---------- What app.js asks for ---------- */
  const own = {
    init: () => ask('init').catch(() => new Promise(() => { })),      // no answer: the start screen stays and says why (note)
    set_dark() { },
    pick_file() { picker.click(); },
    async open(f) {
      const r = await ask('open', f.json);
      await setMedia(f.media || (media?.name === r.media ? media : null));
      wanted = r.media;
      at('#web-add span').textContent = wanted ? `Add ${wanted}` : 'Add the video or audio';
      return { ...r, path: f, name: `${r.stem}.autocaption.json`, video: isVideo(), tracks: [], playable: true };
    },
    play_url() { at('#web-add').hidden = !!media; return address; },
    async export(kinds) {
      const files = await ask('export', kinds);
      files.forEach(download);
      AC.event('note', `Downloaded ${files.length} file${files.length > 1 ? 's' : ''}`);
    },
  };
  window.pywebview = { api: new Proxy(own, { get: (o, name) => o[name] || ((...args) => ask(name, ...args)) }) };
  window.AC_WEB = {
    cantPlay: () => media ? `This browser can’t play ${media.name}. Editing still works.` : `Add ${wanted || 'the video or audio'} to play it.`,
    changed() { at('#b-save').disabled = !S.view; },
  };

  async function save() {
    if (at('#b-save').disabled) return;
    await flush(true);
    const file = await call('save');
    download(file); toast(`Downloaded ${file.name}`, 4000);
  }

  at('#b-save').addEventListener('click', save);
  at('#web-add button').addEventListener('click', () => picker.click());
  picker.addEventListener('change', () => { take([...picker.files]); picker.value = ''; });
  document.addEventListener('drop', e => take([...e.dataTransfer.files]));
  document.addEventListener('keydown', e => {
    if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.keyCode === 83 && !at('.panel.open')) { e.preventDefault(); save(); }
  });
  // the sound plays, but the browser doesn't know the picture (ProRes...)
  at('#player').addEventListener('loadedmetadata', e => {
    if (!e.target.videoWidth && isVideo()) toast(`This browser can’t show the picture of ${media.name}, only play its sound.`, 0);
  });
  addEventListener('beforeunload', e => {
    if (dirty || unsaved.size) e.preventDefault();
    flush(true).catch(() => { });
  });
  document.addEventListener('visibilitychange', () => { if (document.hidden) flush().catch(() => { }); });       // the browser may end a page it doesn't show
}
