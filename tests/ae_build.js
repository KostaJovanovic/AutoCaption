// Checks the After Effects panel's Add captions without After Effects: node tests/ae_build.js (from the app folder).
// The panel's script runs against small fakes of After Effects' objects, in a context without the JavaScript that
// ExtendScript doesn't have. What only After Effects can show (fonts, motion, drawing) is in ae_test.jsx.
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const read = (name) => fs.readFileSync(path.join(__dirname, '../ae', name), 'utf8');
const SOURCE = read('AutoCaption.jsx').replace('__APP__', 'X:\\\\app');

// any After Effects property: a tree made as it is asked for, with values and keys
class Prop {
  constructor(name) { this.name = name; this.kids = {}; this.keys = []; this.value = [0, 0]; }
  property(name) { return this.kids[name] ||= new Prop(name); }
  addProperty(name) { return this.property(name); }
  setValue(v) { this.value = v; }
  get numKeys() { return this.keys.length; }
  setValueAtTime(time, value) { this.keys.push({ time, value }); }
  valueAtTime() { return this.value; }
  keyInTemporalEase() { return Array(this.name === 'ADBE Scale' ? 2 : 1).fill({}); }     // one for Position too
  setTemporalEaseAtKey(i, into, out) {
    if (into.length !== this.keyInTemporalEase().length || out.length !== into.length) throw new Error('eases');
    this.keys[i - 1].eased = true;
  }
  setInterpolationTypeAtKey() {}
}

class CompItem {
  constructor() {
    this.id = 1; this.width = 1920; this.height = 1080; this.duration = 100; this.frameDuration = 0.04;
    this.list = [];
    this.layers = { addText: (text) => new Layer(this, { text }), addShape: () => new Layer(this, { shape: true }) };
  }
  openInViewer() {}
  get numLayers() { return this.list.length; }
  layer(i) { return this.list[i - 1]; }
  get selectedLayers() { return this.list.filter((l) => l.selected); }
}

class Layer extends Prop {
  constructor(comp, props) {
    super();
    Object.assign(this, { containingComp: comp, comment: '', startTime: 0, inPoint: 0, outPoint: 100, stretch: 100,
      timeRemapEnabled: false, hasVideo: true, hasAudio: true, enabled: true, audioEnabled: true }, props);
    this.property('ADBE Text Properties').property('ADBE Text Document').value = { resetCharStyle() {}, resetParagraphStyle() {} };
    comp.list.unshift(this);
  }
  get index() { return this.containingComp.list.indexOf(this) + 1; }
  remove() {
    if (this.locked) throw new Error('locked');
    this.containingComp.list.splice(this.index - 1, 1);
  }
  moveBefore(other) { this.remove(); this.containingComp.list.splice(other.index - 1, 0, this); }
  moveAfter(other) { this.remove(); this.containingComp.list.splice(other.index, 0, this); }
  setParentWithJump(other) { this.parent = other; }
  sourceRectAtTime() { return { left: 0, top: -50, width: this.containingComp.textWidth || 400, height: 60 }; }
}

function motion(changes) {
  return { in: 'fade', out: 'fade', during: 'none', easing: 'smooth', frames: 6, highlight: '#FFD84D', ...changes };
}

function captionsFile(times, changes) {
  return {
    version: 1,
    style: {
      font: 'F', size: 64, fill: '#FFFFFF', line_spacing: 1.15, align: 'center', all_caps: false,
      outline: { on: true, color: '#000000', width: 6 }, shadow: { on: false, color: '#000000', opacity: 60, distance: 4, softness: 12 },
      box: { on: false, color: '#000000', opacity: 60, padding: 16, radius: 10 },
      place: { edge: 'bottom', margin: 7, max_width: 80 }, motion: motion(),
    },
    captions: times.map(([start, end], i) => ({ start, end, speaker: 'S1', name: 'Ana', rows: ['say "\\' + i + '", [{}]'],
      words: [{ w: 'x', s: start, e: end }] })),
    ...changes,
  };
}

// a composition with an open panel, and the files on disk
function afterEffects(files) {
  const comp = new CompItem(), alerts = [], started = [];
  class Panel { constructor() { this.made = []; this.layout = { layout() {}, resize() {} }; }
    add(type, _, text) { const w = type === 'group' ? new Panel() : { text }; this.made.push(w); return w; } }
  class File {
    constructor(p) { this.fsName = p; this.exists = p in files; }
    open(mode) { if (mode === 'w') files[this.fsName] = ''; return true; }
    read() { return files[this.fsName]; }
    write(s) { files[this.fsName] += s; }
    close() {}
    execute() { started.push(this.fsName); return true; }
  }
  class Folder { constructor(p) { this.fsName = p.fsName || p; } create() { return true; } }
  Folder.userData = new Folder('C:\\Users\\u\\AppData\\Roaming');
  Folder.appPackage = new Folder('C:\\AE 2025\\Support Files');
  const panel = new Panel();
  const world = vm.createContext({
    panel, CompItem, Panel, File, Folder, alert: (m) => alerts.push(m), confirm: () => false,
    Window: class Window {}, KeyframeEase: class {}, KeyframeInterpolationType: {}, ParagraphJustification: {},
    app: { project: { activeItem: comp, file: new File('P:\\p.aep') }, beginUndoGroup() {}, endUndoGroup() {},
      preferences: { getPrefAsLong: () => 1 }, fonts: { getFontsByFamilyNameAndStyleName: () => [] } },
  });
  vm.runInContext(`var $ = { global: this }; JSON = undefined;
    ["indexOf", "forEach", "map", "filter", "some", "every", "reduce", "includes"].forEach(function (n) { delete Array.prototype[n]; });
    delete String.prototype.trim; Object.keys = undefined;
    (function () {${SOURCE}
    }).call(panel);`, world);
  // ExtendScript also has """long strings""", with single quotes and line breaks in them
  world.eval = (code) => vm.runInContext(code.replace(/"""([^]*?)"""/g, (_, s) => JSON.stringify(s)), world);
  const [open, add] = panel.made[0].made, status = panel.made[1];
  return { comp, world, alerts, files, started, status, open: () => open.onClick(),
    add(layer) { comp.list.forEach((l) => { l.selected = l === layer; }); add.onClick(); },
    captions: (tag) => comp.list.filter((l) => l.comment === `autocaption ${tag}` && l.text !== undefined)
      .map((l) => [l.name.slice(4, 7), +l.inPoint.toFixed(3), +l.outPoint.toFixed(3)])
      .sort((a, b) => a[1] - b[1] || a[0].localeCompare(b[0])) };
}

const VIDEO = { id: 7, file: { fsName: 'V:\\talk.v2.mp4' } };
const JSON_PATH = 'V:\\talk.v2.captions.json';
const file = (...times) => ({ [JSON_PATH]: JSON.stringify(captionsFile(times), null, 1) });

// the first caption's layer, built with this motion; `make` changes the composition first
function built(changes, make = () => {}) {
  const data = captionsFile([[1, 2]]);
  data.style.motion = motion(changes);
  const ae = afterEffects({ [JSON_PATH]: JSON.stringify(data) });
  make(ae.comp);
  ae.add(new Layer(ae.comp, { source: VIDEO }));
  assert.deepEqual(ae.alerts, []);
  return ae.comp.list.find((l) => l.text !== undefined);
}

// what the app's Add in After Effects runs, for the composition 1 of P:\p.aep
function addFromApp(ae, media) {
  vm.runInContext('$.evalFile = function () {};' + read('add_captions.jsx').replace('__PANEL__', '"p"')
    .replace('__MEDIA__', JSON.stringify(media)).replace('__PROJECT__', JSON.stringify('P:\\p.aep')).replace('__COMP__', '1'), ae.world);
}

const checks = {
  'one clip: every caption, above the footage, and again without doubling'() {
    const ae = afterEffects(file([1, 2], [2, 4], [99, 103]));
    const clip = new Layer(ae.comp, { source: VIDEO, outPoint: 100 });
    ae.add(clip);
    ae.add(clip);
    assert.deepEqual(ae.captions(7), [['001', 1, 2], ['002', 2, 4], ['003', 99, 100]]);
    assert.equal(clip.index, 4);
    assert.equal(ae.status.text, '3 captions added.');
    assert.deepEqual(ae.alerts, []);
  },

  'a clip cut in two, each piece with its own start time; captions crossing the cut are clamped'() {
    // source 0-10 stays; source 20-30 now plays at 10-20
    const ae = afterEffects(file([1, 2], [9, 11], [15, 16], [19.5, 21], [25, 26], [29.95, 31]));
    const first = new Layer(ae.comp, { source: VIDEO, outPoint: 10 });
    const second = new Layer(ae.comp, { source: VIDEO, startTime: -10, inPoint: 10, outPoint: 20 });
    for (const selected of [first, second]) {      // whichever piece is selected
      ae.add(selected);
      // 003 was cut out; 006 would show for just over a frame
      assert.deepEqual(ae.captions(7), [['001', 1, 2], ['002', 9, 10], ['004', 10, 11], ['005', 15, 16]]);
    }
    assert.ok(ae.comp.list.every((l) => l.source || l.index < second.index), 'captions are above both pieces');
  },

  'a split in place does not break a caption'() {
    const ae = afterEffects(file([9, 11]));
    new Layer(ae.comp, { source: VIDEO, outPoint: 10 });
    ae.add(new Layer(ae.comp, { source: VIDEO, inPoint: 10, outPoint: 20 }));
    assert.deepEqual(ae.captions(7), [['001', 9, 11]]);
  },

  'a duplicated background layer gets no second set, and captions stay above both'() {
    const ae = afterEffects(file([1, 2], [4, 6]));
    const back = new Layer(ae.comp, { source: VIDEO, outPoint: 50, audioEnabled: false });
    const front = new Layer(ae.comp, { source: VIDEO, outPoint: 5 });
    ae.add(back);
    assert.deepEqual(ae.captions(7), [['001', 1, 2], ['002', 4, 6]]);
    assert.equal(front.index, 3);
  },

  'a stretched, a remapped and a switched-off piece are skipped and mentioned'() {
    const ae = afterEffects(file([1, 2]));
    const clip = new Layer(ae.comp, { source: VIDEO, outPoint: 10 });
    const slow = new Layer(ae.comp, { source: VIDEO, startTime: 10, inPoint: 10, stretch: 200 });
    new Layer(ae.comp, { source: VIDEO, startTime: 20, inPoint: 20, timeRemapEnabled: true });
    new Layer(ae.comp, { source: VIDEO, startTime: 30, inPoint: 30, enabled: false, audioEnabled: false });
    ae.add(clip);
    assert.deepEqual(ae.captions(7), [['001', 1, 2]]);
    assert.match(ae.status.text, /^1 captions added\. Skipped 3 layers/);
    ae.add(slow);
    assert.match(ae.alerts[0], /time-stretched/);
    assert.deepEqual(ae.captions(7), [['001', 1, 2]]);
  },

  'a clip whose every layer is switched off keeps its captions'() {
    const ae = afterEffects(file([1, 2]));
    const clip = new Layer(ae.comp, { source: VIDEO });
    ae.add(clip);
    clip.enabled = clip.audioEnabled = false;
    ae.add(clip);
    assert.equal(ae.captions(7).length, 1);
    assert.equal(ae.alerts.length, 1);
  },

  "another footage's captions stay"() {
    const ae = afterEffects({ ...file([1, 2]), 'V:\\other.captions.json': JSON.stringify(captionsFile([[3, 4]])) });
    const other = new Layer(ae.comp, { source: { id: 8, file: { fsName: 'V:\\other.mp4' } } });
    const clip = new Layer(ae.comp, { source: VIDEO });
    ae.add(other);
    ae.add(clip);
    ae.add(clip);
    assert.deepEqual(ae.captions(8), [['001', 3, 4]]);
    assert.deepEqual(ae.captions(7), [['001', 1, 2]]);
  },

  'every motion, with the box and shadow, builds without an error'() {
    for (const kind of ['none', 'fade', 'slide_up', 'pop', 'blur_in', 'drop_in', 'typewriter', 'wipe', 'tracking',
      'letter_wave', 'unfold', 'rise_words', 'land', 'focus_pull']) {
      for (const during of ['none', 'karaoke', 'word_reveal', 'word_pop', 'dim_unsaid', 'word_lift']) {
        const data = captionsFile([[1, 2], [2, 2.2]]);
        data.style.motion = motion({ in: kind, out: kind, during, easing: 'bouncy' });
        data.style.box.on = data.style.shadow.on = true;
        const ae = afterEffects({ [JSON_PATH]: JSON.stringify(data) });
        ae.add(new Layer(ae.comp, { source: VIDEO }));
        assert.deepEqual(ae.alerts, []);
        assert.equal(ae.comp.numLayers, 5);
      }
    }
  },

  'a damaged, code-carrying or foreign captions.json is refused before anything is removed'() {
    const good = JSON.stringify(captionsFile([[1, 2]]), null, 1);
    const noStyle = captionsFile([[1, 2]]);
    delete noStyle.style.place;
    const bad = {
      empty: '',
      'cut short': good.slice(0, good.length - 20),
      'a call': good.replace('"version": 1', '"version": pwned()'),
      'a call after the data': good + ')\n(pwned()',
      'a function': `(function () { pwned(); return ${good}; })()`,
      'a getter': good.replace('"version": 1', 'get version() { pwned(); return 1; }'),
      "a call between ExtendScript's long strings": good.replace('"version": 1', '"version": """ " """ + pwned() + """ " """'),
      'an include': '#include "x.jsx"\n' + good,
      'another version': good.replace('"version": 1', '"version": 2'),
      'no captions': '{"version": 1}',
      'a caption without times': good.replace('"start": 1', '"start": null'),
      'a style without a place': JSON.stringify(noStyle),
      null: 'null',
    };
    for (const [what, text] of Object.entries(bad)) {
      const ae = afterEffects({ [JSON_PATH]: good });
      const clip = new Layer(ae.comp, { source: VIDEO });
      ae.add(clip);
      let ran = false;
      ae.world.pwned = () => { ran = true; };
      ae.files[JSON_PATH] = text;
      ae.add(clip);
      assert.equal(ae.captions(7).length, 1, what);
      assert.equal(ae.alerts.length, 1, what);
      assert.match(ae.alerts[0], /Save it again from AutoCaption/, what);
      assert.ok(!ran, what);
    }
  },

  "the app's Add in After Effects picks a piece that can take captions"() {
    const ae = afterEffects(file([1, 2]));
    new Layer(ae.comp, { source: VIDEO, outPoint: 10 });
    new Layer(ae.comp, { source: VIDEO, startTime: 10, inPoint: 10, stretch: 200 });
    ae.world.app.project.itemByID = () => ae.comp;
    addFromApp(ae, 'v:\\TALK.v2.mp4');
    assert.deepEqual(ae.alerts, []);
    assert.deepEqual(ae.captions(7), [['001', 1, 2]]);
  },

  "the app's Add in After Effects stays in the open project when it has the composition with this video"() {
    for (const [source, closed] of [[VIDEO, 0], [{ id: 8, file: { fsName: 'V:\\other.mp4' } }, 1]]) {
      const ae = afterEffects({ ...file([1, 2]), 'P:\\p.aep': '' });
      const { app } = ae.world, before = new CompItem(), done = [];
      new Layer(ae.comp, { source: VIDEO });
      new Layer(before, { source });
      ae.world.CloseOptions = {};
      app.project = { file: { fsName: 'P:\\p 2.aep' }, itemByID: () => before, close: () => done.push('closed') };
      app.open = () => { app.project = { itemByID: () => ae.comp }; };
      addFromApp(ae, 'V:\\talk.v2.mp4');
      assert.deepEqual(ae.alerts, []);
      assert.equal(done.length, closed);
      assert.equal((closed ? ae.comp : before).numLayers, 2);
    }
  },

  'locked captions are replaced too'() {
    const ae = afterEffects(file([1, 2], [3, 4]));
    const clip = new Layer(ae.comp, { source: VIDEO });
    ae.add(clip);
    ae.comp.layer(1).locked = true;
    ae.add(clip);
    assert.deepEqual(ae.alerts, []);
    assert.equal(ae.captions(7).length, 2);
  },

  'the 1000th caption keeps its number'() {
    const ae = afterEffects(file(...Array.from({ length: 1000 }, (_, i) => [i / 20, (i + 2) / 20])));
    ae.add(new Layer(ae.comp, { source: VIDEO }));
    assert.match(ae.comp.layer(1).name, /^CAP 1000 /);
  },

  'a caption made smaller to fit Max width moves around that size'() {
    const wide = (comp) => { comp.textWidth = 3072; };      // twice Max width: 50%
    for (const [changes, sizes] of [[{ in: 'pop', easing: 'bouncy' }, [30, 54, 50]], [{ in: 'land', easing: 'bouncy' }, [65, 47, 50]],
      [{ in: 'focus_pull' }, [52, 50]]]) {
      const scale = built({ ...changes, out: 'none' }, wide).property('ADBE Transform Group').property('ADBE Scale');
      assert.deepEqual(scale.keys.map((k) => k.value[0]), sizes);
    }
  },

  'Slide up and Drop in are eased'() {
    for (const kind of ['slide_up', 'drop_in']) {
      const tr = built({ in: kind }).property('ADBE Transform Group');
      assert.ok(tr.property('ADBE Position').keys.length && tr.property('ADBE Position').keys.every((k) => k.eased), kind);
    }
  },

  'Typewriter has typed everything within its length'() {
    const [, end] = built({ in: 'typewriter', frames: 20 }).property('ADBE Text Properties').property('ADBE Text Animators')
      .property('ADBE Text Animator').property('ADBE Text Selectors').property('ADBE Text Selector')
      .property('ADBE Text Percent Start').keys;
    assert.deepEqual(end, { time: 1.5, value: 100 });
  },

  "Open in AutoCaption writes the path, project, composition and After Effects' folder where open.vbs looks"() {
    const ae = afterEffects({});
    new Layer(ae.comp, { source: VIDEO }).selected = true;
    ae.open();
    assert.equal(ae.files['C:\\Users\\u\\AppData\\Roaming\\AutoCaption\\open.txt'], 'V:\\talk.v2.mp4\nP:\\p.aep\n1\nC:\\AE 2025\\Support Files');
    assert.deepEqual(ae.started, ['X:\\app\\ae\\open.vbs']);
  },
};

for (const [name, check] of Object.entries(checks)) {
  check();
  console.log('ok  ' + name);
}
