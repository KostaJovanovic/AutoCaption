// How the website cuts the sound for Whisper (web/listen.js), without the model. Run: node tests/listen.mjs
import assert from 'node:assert/strict';
import { loud, missed, pieces, stuck } from '../web/listen.js';

const RATE = 16000;
/** Sound with these [from, to, loudness] seconds in it, over a faint noise. */
function sound(seconds, ...parts) {
  const s = new Float32Array(seconds * RATE);
  for (let i = 0; i < s.length; i++) s[i] = 0.0005 * Math.sin(i * 1.7);
  for (const [a, z, v] of parts) for (let i = a * RATE; i < z * RATE; i++) s[i] = v * Math.sin(i * .2);
  return s;
}
const cut = s => pieces(loud(s)).map(p => p.map(x => +(x * .02).toFixed(1)));

assert.deepEqual(cut(sound(20, [2, 5, .3], [6, 9, .3])), [[2, 9]], 'a short pause stays inside');
assert.deepEqual(cut(sound(20, [2, 5, .3], [9, 12, .3])), [[2, 5], [9, 12]], 'a long one is left out');
assert.deepEqual(cut(sound(20, [1, 6, .3], [7, 10, .02])), [[1, 10]], 'a quiet speaker counts');
assert.deepEqual(cut(sound(50, [0, 10, .3], [10.5, 20, .3], [21.5, 26, .3], [26.5, 45, .3])), [[0, 20], [21.5, 45]], 'cut at the widest pause that fits');
const long = cut(sound(90, [0, 24, .3], [24.2, 90, .3]));
assert.ok(long.every(([a, z]) => z - a <= 28) && long[0][0] === 0 && long.at(-1)[1] === 90, 'nothing is longer than Whisper hears');
assert.ok(long.every(([a], i) => !i || a === long[i - 1][1]), 'and nothing is lost when there is no pause');
assert.ok(Math.abs(long[0][1] - 24.1) < .2, 'cut where it is quietest');
assert.deepEqual(cut(sound(20)), [], 'noise alone');
assert.deepEqual(cut(new Float32Array(20 * RATE)), [], 'silence');

const { talk } = loud(sound(30, [1, 8, .3], [10, 14, .3], [16, 28, .3])), piece = [50, 1400];
const words = (a, z) => Array.from({ length: Math.round((z - a) * 2) }, (_, i) => ['w', a + i / 2, a + i / 2 + .4]);
assert.deepEqual(missed(talk, piece, [...words(1, 8), ...words(10, 14), ...words(16, 28)]), [], 'all heard');
assert.deepEqual(missed(talk, piece, [...words(1, 8), ...words(16, 28)]).length, 1, 'an answer was left out');
assert.deepEqual(missed(talk, piece, [['Yes.', 1, 27]]).map(p => p[1]), [1400], 'one word stretched over the rest');

const kept = said => said.split(' ').filter((w, i, all) => !stuck(all.slice(0, i + 1))).join(' ');
assert.equal(kept('no no no no no no way'), 'no no no way', 'one word over and over');
assert.equal(kept('and da je da je da je da je da je so'), 'and da je da je da je so', 'two words');
assert.equal(kept('a b c a b c a b c a b c d'), 'a b c a b c a b c d', 'three words');
assert.equal(kept('and you and me and them and us and all'), 'and you and me and them and us and all', 'a list');
console.log('all ok');
