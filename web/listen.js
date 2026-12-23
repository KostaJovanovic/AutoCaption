// Whisper in the browser, on a thread of its own: a small one on the processor, or a large one on the visitor's graphics card.
// Takes {sound, language, model}: 16,000 samples a second, a code like "sr" or "auto", and a key of MODELS. Posts {stage}, {download: percent},
// {words: [[word, start, end, p]], done: 0..1}, then {language} or {error}.

const CDN = 'https://cdn.jsdelivr.net/npm/', ORT = 'onnxruntime-web@1.31.0-dev.20260914-8d85527a0/dist/ort-wasm-simd-threaded';
// `openssl dgst -sha384 -binary <file> | openssl base64 -A`. The onnxruntime version is the one that this transformers.js asks for.
const FILES = {
  lib: ['@huggingface/transformers@4.3.2/dist/transformers.min.js', 'xFDNfwR3J/vPYzGjMr1VSM8LHIcA+ii2Ha4x+6WAuISKpT9I0dxgF/mVQW+I0kSd'],
  mjs: [ORT + '.asyncify.mjs', 'ik7L7J2uXfXmGuWHh3yOUDPpUslz/dJjcvZgdX5hcItLjxlkEpUF7mpCcATr3Dg8'],
  wasm: [ORT + '.asyncify.wasm', 'JuzrCV6BUmTUbsgNhgU94qo0vZ4l3w0VqgQAKPm0La2hXL9kmv8P9pGenfsWJY9c'],
  smallMjs: [ORT + '.mjs', 'rwgdUeIyqfd2lxMuhdqXYPnZiluDqSM5liz/q+ulIt4vYtB52NCoTVWBkm1KFOeN'],         // without WebGPU, which older iPhones can't load
  smallWasm: [ORT + '.wasm', 'LrOPe1yNsLVzhsriuQfxO06RWx/XakR0S8uiOMx7HVJP6N/IEaR1EAgJMFeTanif'],
};
const MODELS = {        // each with its revision
  english: ['onnx-community/whisper-base.en_timestamped', 'fa239a41836c3305f6beec180e5940f3823ff5b8'],
  phone: ['onnx-community/whisper-base_timestamped', '608c49e61301901684bc36cac8f74b95ff6b5a8e'],
  large: ['onnx-community/whisper-large-v3-turbo_timestamped', 'b3f77bf9a8c4d5ea3415827033d1ffea7955fd9a'],
};
const BYTES = { q4f16: 564e6, q4: 759e6, q8: 77e6 };
const RATE = 16000, FRAME = 320;        // samples: 0.02 s. All the lengths below are in frames
const LONGEST = 1400;       // Whisper hears 30 s at a time
const PAUSE = 15, BREAK = 150;
const LATE = 0.1;           // seconds that its words start too late (measured at pauses)

/** Which frames have speech, or something else as loud. */
export function loud(sound) {
  const level = new Float32Array(Math.ceil(sound.length / FRAME));
  for (let i = 0; i < level.length; i++) {
    const part = sound.subarray(i * FRAME, (i + 1) * FRAME);
    let sum = 0; for (const x of part) sum += x * x;
    level[i] = Math.max(-70, 10 * Math.log10(sum / part.length + 1e-12));
  }
  const sorted = level.slice().sort(), low = sorted[sorted.length * .05 | 0], high = sorted[sorted.length * .95 | 0];
  const from = high - low < 12 ? low : low + .3 * (high - low);       // as good as no quiet in it: all of it counts, unless it is silent
  return { level, talk: Uint8Array.from(level, x => x >= from && x > -65) };
}

/** [from, to] of the pieces to listen to: no longer than Whisper takes, cut in pauses, without the silence between them. */
export function pieces({ level, talk }) {
  const spans = [], out = [];
  for (let i = 0; i < talk.length; i++) {
    if (!talk[i]) continue;
    if (spans.length && i - spans.at(-1)[1] < PAUSE) spans.at(-1)[1] = i + 1; else spans.push([i, i + 1]);
  }
  for (let i = 0; i < spans.length;) {
    const start = spans[i][0];
    if (spans[i][1] - start > LONGEST) {        // no pause: cut where it is quietest
      let cut = start + 1000, least = Infinity;
      for (let k = cut; k < start + LONGEST - 10; k++) { let sum = 0; for (let n = 0; n < 10; n++) sum += level[k + n]; if (sum < least) { least = sum; cut = k + 5; } }
      out.push([start, cut]); spans[i] = [cut, spans[i][1]];
      continue;
    }
    let last = i, widest = -1;        // the piece ends after span `last`: at a real break, else at the widest pause of its second half
    for (let k = i; k < spans.length && spans[k][1] - start <= LONGEST; k++) {
      const pause = k + 1 < spans.length ? spans[k + 1][0] - spans[k][1] : Infinity;
      if (pause >= BREAK) { last = k; break; }
      if (spans[k][1] - start < LONGEST * .4 || pause >= widest) { last = k; widest = spans[k][1] - start < LONGEST * .4 ? -1 : pause; }
    }
    out.push([start, spans[last][1]]);
    i = last + 1;
  }
  return out;
}

/** The parts of a piece that are loud but got no words: Whisper sometimes leaves a whole question out. */
export function missed(talk, [from, to], words) {
  const out = [];
  let at = from;
  for (const [, s, e] of [...words, [, to * FRAME / RATE, 0]]) {
    const next = Math.min(to, Math.round(s * RATE / FRAME));
    let n = 0; for (let i = at; i < next; i++) n += talk[i];
    if (n >= 75) out.push([at, next]);
    at = Math.max(at, Math.round(Math.min(e, s + 1.2) * RATE / FRAME));
  }
  return out;
}

/** Whether Whisper is stuck: the last of the words it said goes on with three times the same one, two or three. */
export function stuck(said) {
  return [1, 2, 3].some(n => said.length > 3 * n && said.slice(-2 * n - 1).every((w, i) => w === said.at(i - 3 * n - 1)));
}

async function get(name, type) {
  const [path, hash] = FILES[name], r = await fetch(CDN + path, { integrity: 'sha384-' + hash });
  if (!r.ok) throw new Error(`${path}: ${r.status}`);
  return URL.createObjectURL(new Blob([await r.arrayBuffer()], { type }));
}

const sum = o => Object.values(o).reduce((a, b) => a + b, 0);
async function load(name) {
  const large = name === 'large';
  const [lib, mjs, wasm] = await Promise.all([get('lib', 'text/javascript'), get(large ? 'mjs' : 'smallMjs', 'text/javascript'),
    get(large ? 'wasm' : 'smallWasm', 'application/wasm')]);
  const { pipeline, env, Tensor } = await import(lib);
  env.backends.onnx.wasm.wasmPaths = { mjs, wasm };
  const kind = !large ? 'q8' : (await navigator.gpu.requestAdapter()).features.has('shader-f16') ? 'q4f16' : 'q4';
  const size = BYTES[kind], came = {};         // the library's own total counts files that it doesn't load
  const [model, revision] = MODELS[name];
  const whisper = await pipeline('automatic-speech-recognition', model, { device: large ? 'webgpu' : 'wasm', revision,
    dtype: { encoder_model: kind, decoder_model_merged: kind },
    progress_callback: p => {
      if (p.status !== 'progress' || !p.file.endsWith('.onnx')) return;
      const before = Math.floor(100 * sum(came) / size); came[p.file] = p.loaded;
      const now = Math.floor(100 * sum(came) / size); if (now !== before) postMessage({ download: Math.min(100, now) });
    } });
  return { whisper, Tensor };
}

async function languageOf({ whisper: { processor, model }, Tensor }, sound) {
  const { input_features } = await processor(sound), c = model.generation_config;
  const { logits } = await model({ input_features, decoder_input_ids: new Tensor('int64', [BigInt(c.decoder_start_token_id)], [1, 1]) });
  const [token] = Object.entries(c.lang_to_id).reduce((a, b) => logits.data[b[1]] > logits.data[a[1]] ? b : a);
  return token.slice(2, -2);
}

async function hear({ whisper }, sound, [from, to], language) {
  const a = Math.max(0, from - 10) * FRAME, z = Math.min(sound.length, (to + 10) * FRAME), end = z / RATE;
  const { chunks } = await whisper(sound.slice(a, z), { return_timestamps: 'word',
    ...(whisper.model.generation_config.is_multilingual ? { language, task: 'transcribe' } : {}) });       // the English one refuses both
  const words = [], said = [];
  for (const { text, timestamp: [s, e] } of chunks) {
    const word = text.trim();
    if (!word) continue;
    said.push(word);
    if (stuck(said)) continue;
    const start = Math.min(end, Math.max(words.at(-1)?.[1] ?? 0, a / RATE, a / RATE + s - LATE));
    const stop = Math.max(start + .05, Math.min(end, start + 1.5, e == null ? Infinity : a / RATE + e - LATE));
    if (words.length && !/^\s/.test(text)) { words.at(-1)[0] += word; words.at(-1)[2] = stop; }       // "30" and "-ak"
    else words.push([word, start, stop, null]);
  }
  return words.map(([w, s, e, p]) => [w, +s.toFixed(3), +e.toFixed(3), p]);
}

globalThis.onmessage = async ({ data: { sound, language, model: name } }) => {
  try {
    const heard = loud(sound), todo = pieces(heard);
    if (!todo.length) { postMessage({ language: null }); return; }
    postMessage({ stage: 'Loading the speech model' });
    const model = await load(name);
    if (language === 'auto') language = await languageOf(model, sound.slice(todo[0][0] * FRAME, todo[0][0] * FRAME + 30 * RATE));
    postMessage({ stage: 'Listening' });
    for (const piece of todo) {
      const words = await hear(model, sound, piece, language);
      if (words.length) for (const gap of missed(heard.talk, piece, words)) words.push(...await hear(model, sound, gap, language));
      postMessage({ words: words.sort((a, b) => a[1] - b[1]), done: piece[1] / heard.talk.length });
    }
    postMessage({ language });
  } catch (e) { console.error(e); postMessage({ error: String(e?.message || e) }); }
};
