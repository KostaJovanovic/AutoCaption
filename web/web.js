// The website: the app's page (ui/) in an ordinary browser, for correcting a Transcript or making a simple one. Runs before app.js and
// gives it the bridge that pywebview gives it in the app; Python runs in python.js. The files stay in the browser.
'use strict';
{
  const at = s => document.querySelector(s);

  /* ---------- The page: what only the app has goes, what only the website has comes ---------- */
  ['#b-tidy', '#b-ae', '#b-settings', '.top .sep', '.winbtns', '.recent', '#p-export .note'].forEach(s => { at(s).hidden = true; });
  at('#b-export').disabled = at('#b-transcribe').disabled = true;        // until app.js looks after them
  at('#b-open').dataset.tip ='Open a video or audio file, a transcript, or both';
  at('#b-open2').dataset.tip = 'Pick the files';
  at('#ex-go').dataset.tip = 'Download the ticked files';
  at('#drop p').textContent = 'Drop a video or audio file, with its transcript if there is one';
  at('#drop small').innerHTML = 'The transcript’s name ends in <b>.autocaption.json</b>. Nothing is uploaded.';
  at('#drop').insertAdjacentHTML('beforeend', '<p id="web-note" role="status"></p>');
  // in a tab of its own (which closes again), so the browser doesn't ask about leaving this page
  at('#b-export').insertAdjacentHTML('beforebegin', '<a class="btn" id="b-app" href="https://github.com/KostaJovanovic/AutoCaption/releases/latest/download/AutoCaption-Setup.exe" target="_blank" rel="noopener" data-tip="AutoCaption for Windows: also tells speakers apart and makes captions for After Effects">Download the full app</a>');
  at('#b-export').insertAdjacentHTML('afterend', '<button class="btn primary" id="b-save" data-tip="Download the corrected transcript" data-key="Ctrl+S" disabled><svg class="i"><use href="#i-export"/></svg>Download transcript</button>');
  at('#video').insertAdjacentHTML('beforebegin', '<div id="web-add" hidden><button class="btn"><span></span></button></div>');
  // of what can be set for transcribing, only the language: first, so that the keyboard starts there. On a PC the model comes before it
  const language = at('#tr-lang').parentElement;
  at('#p-tr .group').prepend(language);
  const phone = matchMedia('(pointer: coarse)').matches;        // or a tablet: too little memory for the big speech model
  at('#p-tr .body').insertAdjacentHTML('beforeend', phone
    ? '<p class="note" id="web-warn">On a phone it uses a much smaller speech model, which is bad at languages other than English. For those, use this page on a PC.</p><p class="note">The first time, it downloads the model (about 80 MB). Keep the page open while it works.</p>'
    : '<p class="note"><span id="web-size"></span> It doesn’t tell speakers apart; the full app does.</p>');
  let model = 'phone';
  if (!phone) {
    language.insertAdjacentHTML('beforebegin', '<div class="f"><label for="web-model">Speech model</label><select id="web-model"><option value="english">Small, only English</option><option value="large">Large, all languages</option></select></div>');
    const pick = () => {
      model = at('#web-model').value;
      language.hidden = model === 'english';
      at('#web-size').textContent = model === 'english' ? 'The first time, it downloads the speech model (about 80 MB).'
        : 'The first time, it downloads the speech model (about 600 MB). It runs on this computer’s graphics card.';
    };
    at('#web-model').addEventListener('change', pick); pick();
  }
  const picker = document.createElement('input');
  picker.type = 'file'; picker.multiple = true; picker.hidden = true;
  document.body.append(picker);

  /* ---------- Python, on its own thread ---------- */
  const CANT_LOAD = 'AutoCaption couldn’t load. It needs cdn.jsdelivr.net: check the connection and what may block it, then reload the page.';
  let state = 'loading';        // then 'ready' or 'failed'
  let dirty = false;            // changed since the last download
  let keeps = false;            // the browser keeps the changes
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
      dirty = d.dirty; keeps = d.keeps;
      const [ok, no] = waiting.get(d.id); waiting.delete(d.id);
      if ('err' in d) no(new Error(d.err)); else ok(d.ok);
    }
  };
  const ask = (name, ...args) => new Promise((ok, no) => {
    if (state === 'failed') { no(new Error(CANT_LOAD)); return; }
    waiting.set(++calls, [ok, no]); python.postMessage({ id: calls, name, args });
  });

  /* ---------- The files ---------- */
  let media = null, plays = null, address = null;       // the open Transcript's video, what is played for it, and its address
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
    // a video alone belongs to the open Transcript, unless that has its own and this one has another name
    const stem = name => name.replace(/\.[^.]*$/, '');
    const other = f.media && (!S.view || media && stem(f.media.name) !== stem(wanted || media.name) && (keeps || !dirty));
    if (f.json || other) {
      given = {};
      const opened = await openFile(f).then(() => S.file?.path === f, () => false);
      if (!opened) { if (f.json) given = { media: f.media, ...given }; }        // it is still good for the right Transcript
      else if (S.file.restored) toast('Your earlier changes are back. Ctrl+Z goes to the file as it was.', 8000);
      else if (S.file.made) toast('The transcript you made here is back.', 5000);
    } else if (f.media) {
      given = {};
      await setMedia(f.media);
      setPlaying(false);
      S.file.video = isVideo(); choosePlayer(S.file); loadPlayer(S.file, false);
    }
    note();
  }
  async function setMedia(file) {
    let ready = file;
    if (file && /\.aac$/i.test(file.name)) ready = await import('./aac.js').then(m => m.withIndex(file)).catch(() => file);
    if (address) URL.revokeObjectURL(address);
    media = file; plays = ready; address = plays && URL.createObjectURL(plays);
  }
  // by the name too: browsers call an .ogg video, and don't know every kind of sound file (the endings are those of gui.py)
  const isVideo = () => !!media && !media.type.startsWith('audio/') && !/\.(mp3|wav|m4a|aac|flac|ogg|opus|wma|aiff|amr)$/i.test(media.name);
  function note() {
    at('#web-note').textContent = state === 'failed' ? CANT_LOAD : given.json ? `Opening ${given.json.name}…`
      : given.media ? `Opening ${given.media.name}…`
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
      const r = f.json ? await ask('open', f.json) : await ask('blank', f.media);
      await setMedia(f.media || (media && (media.name === r.media || !S.view) ? media : null));
      wanted = r.media;
      at('#web-add span').textContent = wanted ? `Add ${wanted}` : 'Add the video or audio';
      return { ...r, path: f, name: f.json ? `${r.stem}.autocaption.json` : r.media, video: isVideo(), tracks: [], playable: true };
    },
    play_url() { at('#web-add').hidden = !!media; return address; },
    async transcribe({ language }) {
      const adapter = model === 'large' && await navigator.gpu?.requestAdapter().catch(() => null);
      if (model === 'large' && (!adapter || adapter.info?.isFallbackAdapter)) throw new Error('The large speech model needs a graphics card that this browser can use (WebGPU). Try Chrome or Edge, or download the full app.');
      listen(model === 'english' ? 'en' : language);
    },
    async cancel() { if (job) end('stopped', { view: S.view, note: 'Nothing was changed.' }); },
    async export(kinds) {
      const files = await ask('export', kinds);
      files.forEach(download);
      AC.event('note', `Downloaded ${files.length} file${files.length > 1 ? 's' : ''}`);
    },
  };
  /* ---------- Transcribing (listen.js) ---------- */
  let job = null;         // its thread
  let awake = null;       // keeps a phone's screen on: the page stops working when it goes off
  function end(kind, data) {
    job.terminate(); job = null;        // this also frees the graphics card's memory
    awake?.then(lock => lock?.release()); awake = null;
    AC.event(kind, data); AC.event('idle', {});
  }
  async function listen(language) {
    const mine = job = new Worker('listen.js', { type: 'module' }), fail = message => { if (job === mine) end('error', { message }); };
    const stage = name => AC.event('stage', { label: 'Transcribing', stage: name }), words = [];
    mine.onerror = () => fail(CANT_LOAD);
    if (phone) awake = navigator.wakeLock?.request('screen').catch(() => null);
    stage('Reading the sound');
    // shortcut: the whole file is read into memory, so one over 2 GB fails; read it in parts if that turns up
    let sound;
    try {
      const all = await new OfflineAudioContext(1, 1, 16000).decodeAudioData(await plays.arrayBuffer());
      sound = all.getChannelData(0);
      for (let c = 1; c < all.numberOfChannels; c++) all.getChannelData(c).forEach((x, i) => { sound[i] += x; });
    } catch { fail(`This browser can’t read the sound of ${media.name}. Save its sound as an .mp3 and drop that.`); return; }
    if (job !== mine) return;           // stopped meanwhile
    const duration = sound.length / 16000;
    mine.onmessage = async ({ data: d }) => {
      if (job !== mine) return;
      if (d.stage) stage(d.stage);
      else if ('download' in d) stage(`Loading the speech model, ${d.download}%`);
      else if (d.words) { words.push(...d.words); if (d.words.length) AC.event('words', d.words); AC.event('progress', d.done); }
      else if (d.error) fail(`Transcribing failed: ${d.error}`);
      else if (!words.length) fail('No speech was heard in this file.');
      else {
        try { const view = await ask('heard', words, d.language, duration); if (job === mine) end('transcribed', view); }
        catch (e) { fail(e.message); }
      }
    };
    mine.postMessage({ sound, language, model }, [sound.buffer]);
  }

  window.pywebview = { api: new Proxy(own, { get: (o, name) => o[name] || ((...args) => ask(name, ...args)) }) };
  window.AC_WEB = {
    cantPlay: () => media ? `This browser can’t play ${media.name}. Editing still works.` : `Add ${wanted || 'the video or audio'} to play it.`,
    changed() { at('#b-save').disabled = !S.view || S.phase === 'tr'; if (!media) at('#b-transcribe').disabled = true; },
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
    if (dirty || unsaved.size || job) e.preventDefault();
    flush(true).catch(() => { });
  });
  document.addEventListener('visibilitychange', () => { if (document.hidden) flush().catch(() => { }); });       // the browser may end a page it doesn't show
}
