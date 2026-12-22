// The progress bar's styles (from the approved mockup). Each draws one frame: (ctx, width, height, progress 0..1, seconds, filled x).
'use strict';
const probe = document.createElement('i'); probe.style.display = 'none'; document.body.append(probe);
let COL = {};
function readColors() {
  const get = v => { probe.style.color = `var(${v})`; return getComputedStyle(probe).color; };
  COL = { fill: get('--blue'), track: get('--track'), bg: get('--surface') };
}
const TAU = Math.PI * 2;
const hash = n => { const x = Math.sin(n * 127.1) * 43758.5453; return x - Math.floor(x); };
const ease = x => x < 0.5 ? 2 * x * x : 1 - (-2 * x + 2) ** 2 / 2;
function rr(c, x, y, w, h, r) { c.beginPath(); c.roundRect(x, y, Math.max(0, w), h, r); }
function bar(c, x, w, h, th, col) { rr(c, x, h / 2 - th / 2, w, th, th / 2); c.fillStyle = col; c.fill(); }
function thinTrack(c, from, w, h) {
  if (from < w - 10) { c.strokeStyle = COL.track; c.lineWidth = 4; c.lineCap = 'round'; c.beginPath(); c.moveTo(from, h / 2); c.lineTo(w - 9, h / 2); c.stroke(); }
  c.fillStyle = COL.fill; c.beginPath(); c.arc(w - 3, h / 2, 2, 0, TAU); c.fill();   // the stop dot, as in Material 3
}
const worm = { step: -1, base: 0 };
const PSTYLES = [
  ['Wave', (c, w, h, p, t, fx) => {
    const amp = h * 0.3 * (1 - 0.85 * p);
    c.strokeStyle = COL.fill; c.lineWidth = 4; c.lineCap = 'round'; c.beginPath();
    for (let x = 3; x <= fx; x++) { const y = h / 2 + amp * Math.sin(x / 22 * TAU - t * 5); x === 3 ? c.moveTo(x, y) : c.lineTo(x, y); }
    c.stroke(); thinTrack(c, fx + 9, w, h);
  }],
  ['Stripes', (c, w, h, p, t, fx) => {
    bar(c, 0, w, h, 10, COL.track); bar(c, 0, fx, h, 10, COL.fill);
    c.save(); rr(c, 0, h / 2 - 5, fx, 10, 5); c.clip(); c.fillStyle = COL.bg; c.globalAlpha = 0.35;
    for (let x = -24 + (t * 28) % 12; x < fx + 12; x += 12) { c.beginPath(); c.moveTo(x, h / 2 + 5); c.lineTo(x + 5, h / 2 + 5); c.lineTo(x + 15, h / 2 - 5); c.lineTo(x + 10, h / 2 - 5); c.fill(); }
    c.restore();
  }],
  ['Audio bars', (c, w, h, p, t, fx) => {
    bar(c, fx + 4, w - fx - 4, h, 3, COL.track);
    c.fillStyle = COL.fill;
    for (let x = 1; x < fx - 2; x += 5) {
      const bh = h * (0.18 + 0.82 * Math.abs(Math.sin(t * 7 + x * 0.31) * Math.sin(t * 2.1 + x * 0.07)));
      rr(c, x, h / 2 - bh / 2, 3, bh, 1.5); c.fill();
    }
  }],
  ['Bouncing dots', (c, w, h, p, t, fx) => {
    // the bar sits low so the dots have the height above it to bounce in
    const yb = h - 5;
    rr(c, 0, yb - 2, w, 4, 2); c.fillStyle = COL.track; c.fill();
    rr(c, 0, yb - 2, fx, 4, 2); c.fillStyle = COL.fill; c.fill();
    for (let k = 0; k < 3; k++) {
      const d = (t * 50 + k * fx / 3) % fx;
      const y = yb - 5 - Math.abs(Math.sin(d / 18)) * (yb - 12);
      c.beginPath(); c.arc(d, y, 3, 0, TAU); c.fill();
    }
  }],
  ['Pixels', (c, w, h, p, t, fx) => {
    const cs = 4, top = h / 2 - 7;
    for (let x = 0; x < w; x += cs + 1) for (let r = 0; r < 3; r++) {
      const rnd = hash(x * 0.71 + r * 13.3);
      let a = 0, col = COL.track;
      if (x < fx - 22 * rnd) { a = 1; col = COL.fill; }
      else if (x < fx) { a = 0.25 + 0.3 * (0.5 + 0.5 * Math.sin(t * 9 + rnd * 20)); col = COL.fill; }
      else a = 0.55;
      c.globalAlpha = a; c.fillStyle = col; c.fillRect(x, top + r * (cs + 1), cs, cs);
    }
    c.globalAlpha = 1;
  }],
  ['Inchworm', (c, w, h, p, t, fx) => {
    const yb = h - 5;
    rr(c, 0, yb - 1.5, w, 3, 1.5); c.fillStyle = COL.track; c.fill();
    c.globalAlpha = 0.3; rr(c, 0, yb - 1.5, fx, 3, 1.5); c.fillStyle = COL.fill; c.fill(); c.globalAlpha = 1;
    // each step: the head reaches forward one body length, then the tail catches up. It remembers where it is (the
    // filled part grows under it), crawls to the filled edge, fades out there and fades back in at the start
    const L = 26, sp = 1.1, step = Math.floor(t * sp), f = t * sp - step;
    if (step !== worm.step) {
      worm.base = worm.step < 0 || worm.base + 2 * L + 10 > fx - 2 ? 0 : worm.base + L;
      worm.step = step;
    }
    const base = worm.base;
    const tail = base + L * ease(Math.max(0, f * 2 - 1)), head = base + 10 + L * ease(Math.min(1, f * 2));
    const hump = 1 - Math.min(1, (head - tail - 10) / L);
    const last = base + 2 * L + 10 > fx - 2;
    c.globalAlpha = Math.min(base === 0 ? f : 1, last ? 1 - f : 1);
    c.strokeStyle = COL.fill; c.lineWidth = 5; c.lineCap = 'round'; c.beginPath();
    c.moveTo(tail + 3, yb); c.quadraticCurveTo((tail + head) / 2, yb - 4 - hump * (yb - 10), head, yb); c.stroke();
    c.globalAlpha = 1;
  }],
  ['Helix', (c, w, h, p, t, fx) => {
    const amp = h * 0.3;
    c.lineWidth = 2.5; c.lineCap = 'round'; c.strokeStyle = COL.fill;
    for (const [sgn, a] of [[-1, 0.4], [1, 1]]) {
      c.globalAlpha = a; c.beginPath();
      for (let x = 3; x <= fx; x++) { const y = h / 2 + sgn * amp * Math.sin(x / 26 * TAU - t * 4); x === 3 ? c.moveTo(x, y) : c.lineTo(x, y); }
      c.stroke();
    }
    c.globalAlpha = 1; thinTrack(c, fx + 9, w, h);
  }],
  ['Comet', (c, w, h, p, t, fx) => {
    bar(c, 0, w, h, 4, COL.track);
    c.globalAlpha = 0.35; bar(c, 0, fx, h, 4, COL.fill);
    const hx = (t * 110) % (fx + 30) - 10;
    c.fillStyle = COL.fill;
    for (let k = 14; k >= 0; k--) { const x = hx - k * 4; if (x < 0 || x > fx) continue; c.globalAlpha = 1 - k / 15; c.beginPath(); c.arc(x, h / 2, 4.5 - k * 0.22, 0, TAU); c.fill(); }
    c.globalAlpha = 1;
  }],
  ['Rain', (c, w, h, p, t, fx) => {
    rr(c, 0, h - 7, w, 5, 2.5); c.fillStyle = COL.track; c.fill();
    rr(c, 0, h - 7, fx, 5, 2.5); c.fillStyle = COL.fill; c.fill();
    for (let k = 0; k < 8; k++) {
      const v = t * 1.3 + k * 0.137, ph = v % 1, x = hash(Math.floor(v) * 31 + k) * (fx - 4) + 2;
      if (ph < 0.85) { c.globalAlpha = 0.9; rr(c, x, ph / 0.85 * (h - 13), 2.4, 5, 1.2); c.fill(); }
      else { c.globalAlpha = 1 - (ph - 0.85) / 0.15; c.strokeStyle = COL.fill; c.lineWidth = 1.2; c.beginPath(); c.ellipse(x + 1, h - 8, 2 + (ph - 0.85) * 40, 1.5, 0, Math.PI, TAU); c.stroke(); }
    }
    c.globalAlpha = 1;
  }],
  ['Stitch', (c, w, h, p, t, fx) => {
    bar(c, 0, w, h, 2, COL.track);
    c.strokeStyle = COL.fill; c.lineWidth = 2.4; c.lineCap = 'round'; c.setLineDash([5, 3]); c.lineDashOffset = -t * 18;
    c.beginPath(); c.moveTo(2, h / 2);
    for (let x = 2, k = 0; x < fx; x += 6, k++) c.lineTo(Math.min(x + 6, fx), h / 2 + (k % 2 ? 5 : -5));
    c.stroke(); c.setLineDash([]);
    c.fillStyle = COL.fill; c.beginPath(); c.arc(fx, h / 2, 3, 0, TAU); c.fill();
  }],
  ['Rolling ball', (c, w, h, p, t, fx) => {
    const yb = h - 4;
    rr(c, 0, yb - 1.5, w, 3, 1.5); c.fillStyle = COL.track; c.fill();
    rr(c, 0, yb - 1.5, fx, 3, 1.5); c.fillStyle = COL.fill; c.fill();
    const r = 4.5, b = Math.abs(Math.sin(t * 4.5)), squash = b < 0.18 ? 1 - (0.18 - b) * 1.6 : 1;
    const cx = Math.max(fx, r), cy = yb - 1.5 - r * squash - b * (yb - 2 * r - 3);
    c.fillStyle = COL.fill; c.beginPath(); c.ellipse(cx, cy, r / squash, r * squash, 0, 0, TAU); c.fill();
    const a = t * 7; c.fillStyle = COL.bg; c.beginPath(); c.arc(cx + Math.cos(a) * 2.4, cy + Math.sin(a) * 2.4 * squash, 1.3, 0, TAU); c.fill();
  }],
  ['Ribbon', (c, w, h, p, t, fx) => {
    bar(c, 0, w, h, 3, COL.track);
    c.fillStyle = COL.fill; c.beginPath();
    for (let x = 0; x <= fx; x += 2) c.lineTo(x, h / 2 - 2 - 3 * Math.abs(Math.sin(x / 30 - t * 3)));
    for (let x = fx; x >= 0; x -= 2) c.lineTo(x, h / 2 + 2 + 3 * Math.abs(Math.sin(x / 30 - t * 3)));
    c.fill();
  }],
];
