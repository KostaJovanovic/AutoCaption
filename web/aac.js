// An .aac file is only sound frames, one after the other: no length and no index. Browsers guess both, and then say the wrong
// length and jump to the wrong place. This puts an MP4 index in front of the same bytes, so every frame has its exact time.
const RATES = [96000, 88200, 64000, 48000, 44100, 32000, 24000, 22050, 16000, 12000, 11025, 8000, 7350];

/** The file as an MP4, or the file itself when it isn't the plain kind of .aac. */
export async function withIndex(file) {
  const b = new Uint8Array(await file.arrayBuffer()), at = [], sizes = [];
  let kind = -1;                // profile, sample rate and channels: the same in every frame
  for (let i = 0; i + 7 <= b.length;) {
    if (b[i] !== 0xff || (b[i + 1] & 0xf6) !== 0xf0) { i++; continue; }        // a tag, or something damaged
    const size = (b[i + 3] & 3) << 11 | b[i + 4] << 3 | b[i + 5] >> 5, head = b[i + 1] & 1 ? 7 : 9;
    const next = i + size, k = (b[i + 2] & 0xfd) << 8 | b[i + 3] & 0xc0;
    // two bytes can look like a frame's start by chance: the next frame has to follow (or the end)
    if (size <= head || next > b.length || next + 1 < b.length && (b[next] !== 0xff || (b[next + 1] & 0xf6) !== 0xf0)) { i++; continue; }
    if (kind < 0) kind = k;
    if (k !== kind || b[i + 6] & 3) return file;
    at.push(i + head); sizes.push(size - head);
    i = next;
  }
  const profile = (kind >> 14) + 1, rate = kind >> 10 & 15, channels = kind >> 6 & 7;
  if (at.length < 2 || !RATES[rate] || !channels) return file;
  // a recording cut out of a stream can begin with half a frame, and Chrome then plays nothing: the second one, 0.02 s, twice
  // shortcut: a damaged frame further on still stops Chrome there, test-decode with WebCodecs if that turns up
  at[0] = at[1]; sizes[0] = sizes[1];
  const start = index(at, sizes, profile, rate, channels, 0).length;      // the index is as long whatever the places in it are
  return new Blob([index(at, sizes, profile, rate, channels, start), file], { type: 'audio/mp4' });
}

const u16 = n => [n >> 8 & 255, n & 255], u32 = n => [...u16(n >>> 16), ...u16(n)], zeros = n => Array(n).fill(0);
const list = numbers => { const v = new DataView(new ArrayBuffer(4 * numbers.length)); numbers.forEach((n, i) => v.setUint32(4 * i, n)); return new Uint8Array(v.buffer); };
function box(name, ...parts) {
  const out = new Uint8Array(8 + parts.reduce((n, p) => n + p.length, 0));
  out.set(u32(out.length)); out.set([...name].map(c => c.charCodeAt(0)), 4);
  let i = 8;
  for (const p of parts) { out.set(p, i); i += p.length; }
  return out;
}

// Everything before the .aac's own bytes: each frame is a sample of 1024 steps, at its place in the file
function index(at, sizes, profile, rate, channels, start) {
  const hz = RATES[rate], n = sizes.length, length = u32(n * 1024);
  const matrix = [1, 0, 0, 0, 1, 0, 0, 0, 0x4000].flatMap(x => u32(x * 0x10000));
  const setup = u16(profile << 11 | rate << 7 | channels << 3);
  const esds = box('esds', zeros(4), [3, 25, 0, 1, 0, 4, 17, 0x40, 0x15, ...zeros(11), 5, 2, ...setup, 6, 1, 2]);
  const mp4a = box('mp4a', zeros(6), u16(1), zeros(8), u16(channels === 7 ? 8 : channels), u16(16), zeros(4), u16(hz % 65536), zeros(2), esds);
  const stbl = box('stbl', box('stsd', zeros(4), u32(1), mp4a), box('stts', zeros(4), u32(1), u32(n), u32(1024)),
    box('stsc', zeros(4), u32(1), u32(1), u32(1), u32(1)), box('stsz', zeros(8), u32(n), list(sizes)),
    box('stco', zeros(4), u32(n), list(at.map(i => i + start))));
  const minf = box('minf', box('smhd', zeros(8)), box('dinf', box('dref', zeros(4), u32(1), box('url ', u32(1)))), stbl);
  const mdia = box('mdia', box('mdhd', zeros(12), u32(hz), length, u16(0x55c4), zeros(2)),
    box('hdlr', zeros(8), [...'soun'].map(c => c.charCodeAt(0)), zeros(13)), minf);
  const trak = box('trak', box('tkhd', u32(7), zeros(8), u32(1), zeros(4), length, zeros(12), u16(0x100), zeros(2), matrix, zeros(8)), mdia);
  const moov = box('moov', box('mvhd', zeros(12), u32(hz), length, u32(0x10000), u16(0x100), zeros(10), matrix, zeros(24), u32(2)), trak);
  const ftyp = box('ftyp', [...'isom'].map(c => c.charCodeAt(0)), u32(0x200), [...'isommp41'].map(c => c.charCodeAt(0)));
  // the last box, "mdat", runs to the end of the file (size 0)
  const out = new Uint8Array(ftyp.length + moov.length + 8);
  out.set(ftyp); out.set(moov, ftyp.length); out.set([0, 0, 0, 0, 0x6d, 0x64, 0x61, 0x74], ftyp.length + moov.length);
  return out;
}
