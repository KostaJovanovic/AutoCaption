// AutoCaption panel for After Effects (ScriptUI). Installed by `autocaption panel install`, which fills in APP.
// Open in AutoCaption: opens the selected footage layer's file in AutoCaption.
// Add captions: reads <video>.captions.json (written by AutoCaption on every save, docs/adr/0002) and builds one text
// layer per Caption above the footage, for every piece of it in the composition, replacing captions added before for it.
// ExtendScript groups a ? b : c ? d : e and a || b && c from the left: always put parentheses in those.
(function (thisObj) {
    var APP = "__APP__";
    var TAG = "autocaption";

    function footageLayer() {
        var comp = app.project.activeItem;
        if (!(comp instanceof CompItem)) { alert("Open a composition first."); return null; }
        var sel = comp.selectedLayers;
        if (sel.length !== 1 || !sel[0].source || !sel[0].source.file) {
            alert("Select one video or audio layer in the composition.");
            return null;
        }
        return sel[0];
    }

    function networkAllowed() {
        try {
            if (app.preferences.getPrefAsLong("Main Pref Section", "Pref_SCRIPTING_FILE_NETWORK_SECURITY") === 1) return true;
        } catch (e) {}
        alert("Turn on Edit > Preferences > Scripting & Expressions > \"Allow Scripts to Write Files and Access Network\", then try again.");
        return false;
    }

    function openInApp() {
        var layer = footageLayer();
        if (!layer || !networkAllowed()) return;
        if (!app.project.file && confirm("Save this project first? Without a saved project, AutoCaption can't add the captions back here by itself.")) {
            app.project.saveWithDialog();       // cancelled: the file opens anyway
        }
        // hands the file to the open AutoCaption window, or starts one. Not system.callSystem: After Effects waits
        // for that and freezes; File.execute returns at once. The path goes through a file (any letters survive).
        var folder = Folder.userData.fsName + "\\AutoCaption";      // %APPDATA%: the app's own folder may be read-only
        new Folder(folder).create();
        var req = new File(folder + "\\open.txt");
        req.encoding = "UTF-8";
        if (!req.open("w")) { alert("AutoCaption can't write " + req.fsName); return; }
        req.write(layer.source.file.fsName);
        // where it sits, so the app's "Add in After Effects" can come back here after After Effects was closed
        // (Folder.appPackage: in this version of it, if more than one is installed)
        if (app.project.file) {
            req.write("\n" + app.project.file.fsName + "\n" + layer.containingComp.id + "\n" + new Folder(Folder.appPackage).fsName);
        }
        req.close();
        if (new File(APP + "\\ae\\open.vbs").execute()) status.text = "Opening in AutoCaption\u2026";
        else alert("AutoCaption couldn't start: " + APP + "\\ae\\open.vbs");
    }

    function hex(c) {
        c = c.replace("#", "");
        return [parseInt(c.substr(0, 2), 16) / 255, parseInt(c.substr(2, 2), 16) / 255, parseInt(c.substr(4, 2), 16) / 255];
    }

    function readCaptions(layer) {
        var path = layer.source.file.fsName.replace(/\.[^.\\]+$/, "") + ".captions.json";
        var f = new File(path);
        if (!f.exists) {
            alert("No captions yet for this video:\n" + path + "\n\nTranscribe it in AutoCaption first.");
            return null;
        }
        f.encoding = "UTF-8";
        if (!f.open("r")) { alert("AutoCaption can't read " + path); return null; }
        var text = f.read();
        f.close();
        var data = null;
        try { if (isJson(text)) data = eval("(" + text + ")"); } catch (e) {}      // ExtendScript has no JSON object
        if (usable(data)) return data;
        alert("This captions file is damaged, or from another version of AutoCaption:\n" + path +
              "\n\nSave it again from AutoCaption (any edit there saves it), then try again.");
        return null;
    }

    // json2's test: with the strings and numbers taken out, only JSON's punctuation may be left, so eval can't run code.
    // Line by line (a JSON string can't hold a line break), as the old regex engine may struggle with one long text.
    function isJson(text) {
        if (text.indexOf('"""') >= 0) return false;     // ExtendScript's own long strings, which hide code from this test
        var lines = text.split("\n");
        for (var i = 0; i < lines.length; i++) {
            var left = lines[i].replace(/\\(?:["\\\/bfnrt]|u[0-9a-fA-F]{4})/g, "@")
                .replace(/"[^"\\\r]*"|true|false|null|-?\d+(?:\.\d+)?(?:[eE][+\-]?\d+)?/g, "]")
                .replace(/(?:^|:|,)(?:\s*\[)+/g, "");
            if (!/^[\],:{}\s]*$/.test(left)) return false;
        }
        return true;
    }

    // what build() reads from a Caption style: every key must be there, with the same type
    var STYLE = {
        font: "", size: 0, fill: "", line_spacing: 0, align: "",
        outline: { color: "", width: 0 },
        shadow: { color: "", opacity: 0, distance: 0, softness: 0 },
        box: { color: "", opacity: 0, padding: 0, radius: 0 },
        place: { edge: "", margin: 0, max_width: 0 },
        motion: { "in": "", out: "", during: "", easing: "", frames: 0, highlight: "" }
    };

    function fits(value, shape) {
        if (!value) return false;
        for (var k in shape) {
            if (typeof value[k] !== typeof shape[k]) return false;
            if (typeof shape[k] === "object" && !fits(value[k], shape[k])) return false;
        }
        return true;
    }

    function usable(data) {
        if (!data || data.version !== 1 || !(data.captions instanceof Array) || !fits(data.style, STYLE)) return false;
        for (var i = 0; i < data.captions.length; i++) {
            var c = data.captions[i];
            if (!fits(c, { start: 0, end: 0 }) || !(c.rows instanceof Array)) return false;
            for (var j = 0; c.words && j < c.words.length; j++) if (!fits(c.words[j], { s: 0, e: 0 })) return false;
        }
        return true;
    }

    function ease(prop, kind) {
        // smooth: ease in and out; snappy: fast start, long settle; bouncy keeps the overshoot keys the caller adds
        var n = prop.numKeys, i, inf = kind === "snappy" ? 85 : 50;
        for (i = 1; i <= n; i++) {
            // as many as the key has: Scale one per dimension, but Position only one, along its path
            var e = [], k, count = prop.keyInTemporalEase(i).length;
            for (k = 0; k < count; k++) e.push(new KeyframeEase(0, inf));
            try { prop.setTemporalEaseAtKey(i, e, e); } catch (err) {}
        }
    }

    function keys(prop, times, values, kind) {
        for (var i = 0; i < times.length; i++) prop.setValueAtTime(times[i], values[i]);
        ease(prop, kind);
    }

    function animator(layer, propName, value) {
        var a = layer.property("ADBE Text Properties").property("ADBE Text Animators").addProperty("ADBE Text Animator");
        var p = a.property("ADBE Text Animator Properties").addProperty(propName);
        try { p.setValue(value); } catch (e) { if (value.length === 3) p.setValue(value.concat([1])); }
        var sel = a.property("ADBE Text Selectors").addProperty("ADBE Text Selector");
        return { animator: a, prop: p, sel: sel };
    }

    function basedOnWords(sel, indexUnits) {
        var adv = sel.property("ADBE Text Range Advanced");
        adv.property("ADBE Text Range Type2").setValue(3);              // based on: words
        if (indexUnits) adv.property("ADBE Text Range Units").setValue(2); // units: index
        return adv;
    }

    function motionIn(L, kind, t0, d, base, st, side) {
        // side: 1 for coming in, -1 for going out (times then run backwards from the out point)
        var tr = L.property("ADBE Transform Group");
        var pos = tr.property("ADBE Position"), sc = tr.property("ADBE Scale"), op = tr.property("ADBE Opacity");
        var ez = st.motion.easing;
        var a = side > 0 ? t0 : t0 - d, b = side > 0 ? t0 + d : t0;
        function pair(from, to) { return side > 0 ? [from, to] : [to, from]; }
        // the resting values, read mid-caption (the in-motion's keys may already exist when the out-motion is made)
        var mid = (L.inPoint + L.outPoint) / 2;
        var p0 = pos.valueAtTime(mid, false), s0 = sc.valueAtTime(mid, false);
        function size(percent) { return [percent * s0[0] / 100, percent * s0[0] / 100]; }      // of the size that fits Max width
        var withFade = { fade: 1, slide_up: 1, pop: 1, blur_in: 1, drop_in: 1, land: 1, tracking: 1, focus_pull: 1, unfold: 1 };
        if (kind === "unfold") {
            var flat = s0.slice();
            flat[1] = 0;
            keys(sc, [a, b], pair(flat, s0), ez);
        }
        if (withFade[kind]) keys(op, [a, b], pair(0, 100), ez);
        if (kind === "slide_up") keys(pos, [a, b], pair([p0[0], p0[1] + 0.05 * base], p0), ez);
        if (kind === "drop_in") keys(pos, [a, b], pair([p0[0], p0[1] - 0.06 * base], p0), ez);
        if (kind === "pop" || kind === "land") {
            var from = size(kind === "pop" ? 60 : 130);
            if (ez === "bouncy" && side > 0) {
                var over = size(kind === "pop" ? 108 : 94);
                keys(sc, [a, a + d * 0.65, b], [from, over, s0], "smooth");
            } else {
                keys(sc, [a, b], pair(from, s0), ez);
            }
        }
        if (kind === "blur_in" || kind === "focus_pull") {
            var blur = L.property("ADBE Effect Parade").addProperty("ADBE Gaussian Blur 2");
            keys(blur.property(1), [a, b], pair(kind === "blur_in" ? 30 : 14, 0), ez);
            if (kind === "focus_pull") keys(sc, [a, b], pair(size(104), s0), ez);
        }
        if (kind === "tracking") {
            var tk = animator(L, "ADBE Text Tracking Amount", 60);
            keys(tk.prop, [a, b], pair(60, 0), ez);
        }
        if (kind === "typewriter" || kind === "wipe" || kind === "rise_words" || kind === "letter_wave") {
            if (side < 0) { keys(op, [a, b], [100, 0], ez); return; }      // these leave with a plain fade
            var an = animator(L, "ADBE Text Opacity", 0);
            if (kind === "rise_words" || kind === "letter_wave") {
                an.animator.property("ADBE Text Animator Properties").addProperty("ADBE Text Position 3D").setValue([0, 0.04 * base, 0]);
                if (kind === "rise_words") basedOnWords(an.sel, false);
            }
            if (kind !== "typewriter") an.sel.property("ADBE Text Range Advanced").property("ADBE Text Selector Smoothness").setValue(100);
            var start = an.sel.property("ADBE Text Percent Start");
            start.setValueAtTime(a, 0);
            start.setValueAtTime(b, 100);
            if (kind === "typewriter") {
                start.setInterpolationTypeAtKey(1, KeyframeInterpolationType.LINEAR);
                start.setInterpolationTypeAtKey(2, KeyframeInterpolationType.LINEAR);
            } else {
                ease(start, ez);
            }
        }
    }

    function during(L, c, kind, off, st, base) {
        if (kind === "none" || !c.words || !c.words.length) return;
        var value = { karaoke: hex(st.motion.highlight), word_reveal: 0, dim_unsaid: 40, word_pop: [118, 118, 100],
                      word_lift: [0, -0.012 * base, 0] }[kind];
        var name = { karaoke: "ADBE Text Fill Color", word_reveal: "ADBE Text Opacity", dim_unsaid: "ADBE Text Opacity",
                     word_pop: "ADBE Text Scale 3D", word_lift: "ADBE Text Position 3D" }[kind];
        if (!name) return;
        var an = animator(L, name, value);
        basedOnWords(an.sel, true);
        var s = an.sel.property("ADBE Text Index Start"), e = an.sel.property("ADBE Text Index End");
        var n = c.words.length, i, t, ahead = kind === "word_reveal" || kind === "dim_unsaid";
        // reveal/dim act on the words from the next one to the end; the others mark just the word being spoken
        s.setValueAtTime(off + c.start, 0);
        e.setValueAtTime(off + c.start, ahead ? n : 0);
        for (i = 0; i < n; i++) {
            t = Math.max(off + c.words[i].s, off + c.start);
            s.setValueAtTime(t, ahead ? i + 1 : i);
            e.setValueAtTime(t, ahead ? n : i + 1);
            if (!ahead && i === n - 1) {
                s.setValueAtTime(Math.max(t + 0.01, off + c.words[i].e), n);
                e.setValueAtTime(Math.max(t + 0.01, off + c.words[i].e), n);
            }
        }
        for (i = 1; i <= s.numKeys; i++) s.setInterpolationTypeAtKey(i, KeyframeInterpolationType.HOLD);
        for (i = 1; i <= e.numKeys; i++) e.setInterpolationTypeAtKey(i, KeyframeInterpolationType.HOLD);
    }

    function addBox(comp, L, st, k) {
        var b = st.box, box = comp.layers.addShape();
        box.name = L.name + " box";
        box.comment = L.comment;
        box.inPoint = L.inPoint;
        box.outPoint = L.outPoint;
        var grp = box.property("ADBE Root Vectors Group").addProperty("ADBE Vector Group");
        var vecs = grp.property("ADBE Vectors Group");
        var rect = vecs.addProperty("ADBE Vector Shape - Rect");
        // by parent, not by name: two clips' captions can share a name ("CAP 001 · Speaker 1")
        var ref = "var r = thisLayer.parent.sourceRectAtTime(time, false); ";
        rect.property("ADBE Vector Rect Size").expression = ref + "[r.width + " + 2 * b.padding * k + ", r.height + " + 2 * b.padding * k + "]";
        rect.property("ADBE Vector Rect Position").expression = ref + "[r.left + r.width / 2, r.top + r.height / 2]";
        rect.property("ADBE Vector Rect Roundness").setValue(b.radius * k);
        var fill = vecs.addProperty("ADBE Vector Graphic - Fill");
        fill.property("ADBE Vector Fill Color").setValue(hex(b.color));
        fill.property("ADBE Vector Fill Opacity").setValue(b.opacity);
        // in the text layer's own space, so it follows the text's position, scale and motion
        // without the jump, AE rescales the box to cancel the text's scale at the current time (e.g. 60% mid-pop)
        try { box.setParentWithJump(L); } catch (e) { box.parent = L; box.property("ADBE Transform Group").property("ADBE Scale").setValue([100, 100]); }
        box.property("ADBE Transform Group").property("ADBE Anchor Point").setValue([0, 0]);
        box.property("ADBE Transform Group").property("ADBE Position").setValue([0, 0]);
        box.property("ADBE Transform Group").property("ADBE Opacity").expression = "thisLayer.parent.transform.opacity";
        box.moveAfter(L);
    }

    function pad(n) { return n > 999 ? String(n) : ("00" + n).slice(-3); }

    // Where the layer's footage plays in its composition: spans of comp time with the footage's own time 0 (off), the
    // uppermost of its layers, and how many were skipped.
    function pieces(layer) {
        var comp = layer.containingComp, near = comp.frameDuration / 2, all = [], i, j;
        var found = { spans: [], top: null, skipped: 0 };
        for (i = 1; i <= comp.numLayers; i++) {
            var L = comp.layer(i);
            if (!L.source || L.source.id !== layer.source.id) continue;
            var on = (L.hasVideo && L.enabled) || (L.hasAudio && L.audioEnabled);
            if (!on || L.stretch !== 100 || L.timeRemapEnabled) { found.skipped++; continue; }
            if (!found.top) found.top = L;
            all.push({ off: L.startTime, tin: Math.max(L.inPoint, 0), tout: Math.min(L.outPoint, comp.duration) });
        }
        all.sort(function (a, b) { return a.tin - b.tin; });
        // a copy in the same place (a blurred background) or the other half of a split in place joins the span before
        // it, so a Caption is made once and doesn't break at a cut nobody sees
        for (i = 0; i < all.length; i++) {
            for (j = 0; j < found.spans.length; j++) {
                var s = found.spans[j];
                if (Math.abs(s.off - all[i].off) < near && all[i].tin < s.tout + near) break;
            }
            if (j < found.spans.length) s.tout = Math.max(s.tout, all[i].tout);
            else found.spans.push(all[i]);
        }
        return found;
    }

    // Builds the captions in `data` (a parsed captions.json) on every piece of the layer's footage; returns
    // { made: captions, skipped: layers }. Throws on failure.
    function build(layer, data) {
        var comp = layer.containingComp, st = data.style, i;
        var W = comp.width, H = comp.height, base = H;
        var k = W / 1920;                   // style sizes are pixels at 1920 wide, as the app's preview draws them
        var fd = comp.frameDuration, found = pieces(layer);
        var mine = TAG + " " + layer.source.id;     // per footage, so captions of other clips in the comp stay
        for (i = comp.numLayers; i >= 1; i--) {
            var old = comp.layer(i).comment;
            if (old === mine || old === TAG) {      // TAG alone: made before per-footage tags
                comp.layer(i).locked = false;       // remove() may refuse a locked layer
                comp.layer(i).remove();
            }
        }
        var made = 0, above = found.top;
        for (var n = 0; n < found.spans.length; n++) {
            var span = found.spans[n], off = span.off;
            for (i = 0; i < data.captions.length; i++) {
                var c = data.captions[i];
                var tin = Math.max(off + c.start, span.tin), tout = Math.min(off + c.end, span.tout);
                if (tout - tin < 1.99 * fd) continue;       // under 2 frames to see
                var d = Math.min(Math.max(st.motion.frames, 0) * fd, (tout - tin) / 2);     // in and out never overlap
                var body = c.rows.join("\r");
                if (st.all_caps) body = body.toUpperCase();
                var L = comp.layers.addText(body);
                L.name = "CAP " + pad(i + 1) + " \u00B7 " + (c.name || c.speaker);
                L.comment = mine;
                L.inPoint = tin;
                L.outPoint = tout;

                var src = L.property("ADBE Text Properties").property("ADBE Text Document");
                var doc = src.value;
                doc.resetCharStyle();
                doc.resetParagraphStyle();
                doc.font = st.font;
                try {       // AE 24+: the exact font by family and style, whatever its PostScript name
                    var fonts = app.fonts.getFontsByFamilyNameAndStyleName(st.font_family, st.font_style);
                    if (fonts && fonts.length) doc.font = fonts[0].postScriptName;
                } catch (e) {}
                doc.fontSize = st.size * k;
                doc.applyFill = true;
                doc.fillColor = hex(c.color || st.fill);
                doc.applyStroke = !!st.outline.on;
                if (st.outline.on) {
                    doc.strokeColor = hex(st.outline.color);
                    doc.strokeWidth = st.outline.width * k;
                    doc.strokeOverFill = false;
                }
                doc.justification = st.align === "left" ? ParagraphJustification.LEFT_JUSTIFY
                    : (st.align === "right" ? ParagraphJustification.RIGHT_JUSTIFY : ParagraphJustification.CENTER_JUSTIFY);
                try { doc.autoLeading = false; doc.leading = st.size * k * st.line_spacing; } catch (e) {}
                src.setValue(doc);

                // anchor at the middle of the text's bottom (or top) edge, then place it in the frame
                var r = L.sourceRectAtTime(L.inPoint, false);
                var maxW = W * st.place.max_width / 100;
                var scale = r.width > maxW ? 100 * maxW / r.width : 100;
                var bottom = st.place.edge !== "top";
                var ax = st.align === "left" ? r.left : (st.align === "right" ? r.left + r.width : r.left + r.width / 2);
                var px = st.align === "left" ? (W - maxW) / 2 : (st.align === "right" ? (W + maxW) / 2 : W / 2);
                var tr = L.property("ADBE Transform Group");
                tr.property("ADBE Anchor Point").setValue([ax, bottom ? r.top + r.height : r.top]);
                tr.property("ADBE Position").setValue([px, bottom ? H * (1 - st.place.margin / 100) : H * st.place.margin / 100]);
                tr.property("ADBE Scale").setValue([scale, scale]);

                if (st.shadow.on) {
                    var sh = L.property("ADBE Effect Parade").addProperty("ADBE Drop Shadow");
                    sh.property("ADBE Drop Shadow-0001").setValue(hex(st.shadow.color));
                    sh.property("ADBE Drop Shadow-0002").setValue(st.shadow.opacity * 2.55);
                    sh.property("ADBE Drop Shadow-0004").setValue(st.shadow.distance * k);
                    sh.property("ADBE Drop Shadow-0005").setValue(st.shadow.softness * k);
                }
                // during first: a later text animator's opacity overrides an earlier one, and the entrance
                // (letter wave, typewriter...) must keep letters that haven't arrived hidden under Dim unsaid
                during(L, c, st.motion.during, off, st, base);
                if (d > 0 && st.motion["in"] !== "none") motionIn(L, st.motion["in"], L.inPoint, d, base, st, 1);
                if (d > 0 && st.motion.out !== "none") motionIn(L, st.motion.out, L.outPoint, d, base, st, -1);

                L.moveBefore(above);
                above = L;
                if (st.box.on) addBox(comp, L, st, k);
                made++;
            }
        }
        return { made: made, skipped: found.skipped };
    }

    function addCaptions(layer) {
        layer = layer || footageLayer();
        if (!layer) return;
        if (layer.stretch !== 100 || layer.timeRemapEnabled) {
            alert("This layer is time-stretched or time-remapped, so the captions can't be placed exactly.\nPlace them on an un-stretched copy of the footage.");
            return;
        }
        if (!pieces(layer).top) {
            alert("This layer's video and audio are both switched off. Switch one on, then try again.");
            return;
        }
        var data = readCaptions(layer);
        if (!data) return;
        app.beginUndoGroup("AutoCaption: add captions");
        try {
            var r = build(layer, data);
            if (status) {       // no status when run from the app
                status.text = r.made + " captions added." + (r.skipped ? " Skipped " + r.skipped + (r.skipped === 1 ? " layer" : " layers") +
                    " of this footage (time-stretched, time-remapped or switched off)." : "");
            }
        } catch (err) {
            alert("Adding captions stopped: " + err.toString() + (err.line ? " (line " + err.line + ")" : "") +
                  "\n\nPress Ctrl+Z to bring the earlier captions back.");
        } finally {
            app.endUndoGroup();
        }
    }

    // scripts (and tests) can call the builder without the panel: set $.global.AUTOCAPTION_NO_UI before evalFile
    $.global.AutoCaption = { build: build, readCaptions: readCaptions, addCaptions: addCaptions };
    if (!(thisObj instanceof Panel) && $.global.AUTOCAPTION_NO_UI) return;

    var win = (thisObj instanceof Panel) ? thisObj : new Window("palette", "AutoCaption", undefined, { resizeable: true });
    win.orientation = "column";
    win.alignChildren = ["fill", "top"];
    var row = win.add("group");
    row.orientation = "row";
    row.alignChildren = ["fill", "center"];
    var bT = row.add("button", undefined, "Open in AutoCaption");
    var bA = row.add("button", undefined, "Add captions");
    bT.helpTip = "Open the selected layer's video in AutoCaption.";
    bA.helpTip = "Build the finished captions on every piece of the selected layer's footage (replaces captions added before).";
    var status = win.add("statictext", undefined, "Select a footage layer.", { truncate: "end" });
    bT.onClick = openInApp;
    bA.onClick = function () { addCaptions(); };
    win.onResizing = win.onResize = function () { this.layout.resize(); };
    if (win instanceof Window) { win.center(); win.show(); } else { win.layout.layout(true); }
})(this);
