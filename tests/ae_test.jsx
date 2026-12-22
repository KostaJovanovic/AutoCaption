// After Effects check for the panel's caption builder. Run in a running After Effects:
//   "C:\Program Files\Adobe\Adobe After Effects 2025\Support Files\AfterFX.exe" -r <app folder>\tests\ae_test.jsx
// Needs cache\sample\talk.mp4 transcribed (talk.captions.json). Adds a comp "AutoCaption test" plus the footage,
// builds the captions twice (the second run must replace the first), writes cache\ae_result.txt and two frames, then
// cuts the footage in two (the second half 10 s later, with a copy behind it) and builds once more.
// ae_cleanup.jsx removes what it added.
(function () {
    var root = new File($.fileName).parent.parent.fsName.replace(/\\/g, "/") + "/";
    var out = {};
    var logFile = new File(root + "cache/ae_steps.txt");
    function step(s) {      // written as it goes, so a run that stops on a dialog shows where
        logFile.open("a");
        logFile.writeln(s);
        logFile.close();
    }
    logFile.remove();
    step("start");
    app.beginUndoGroup("AutoCaption test");
    try {
        for (var k = app.project.numItems; k >= 1; k--) {      // leftovers of an earlier run
            if (app.project.item(k).comment === "autocaption test") app.project.item(k).remove();
        }
        step("cleaned");
        $.global.AUTOCAPTION_NO_UI = true;
        $.evalFile(new File(root + "ae/AutoCaption.jsx"));
        $.global.AUTOCAPTION_NO_UI = false;
        step("panel loaded");
        var item = app.project.importFile(new ImportOptions(new File(root + "cache/sample/talk.mp4")));
        item.comment = "autocaption test";
        var comp = app.project.items.addComp("AutoCaption test", 1280, 720, 1, 40, 25);
        comp.comment = "autocaption test";
        var footage = comp.layers.add(item);
        step("comp made");
        var data = AutoCaption.readCaptions(footage);
        out.captions_in_file = data.captions.length;
        step("captions read: " + data.captions.length);
        out.made_first = AutoCaption.build(footage, data).made;
        step("built " + out.made_first);
        out.made_second = AutoCaption.build(footage, data).made;
        step("rebuilt " + out.made_second);
        var texts = 0, boxes = 0, first = null, i;
        for (i = 1; i <= comp.numLayers; i++) {
            var L = comp.layer(i);
            if (L.comment !== "autocaption " + footage.source.id) continue;
            if (L instanceof TextLayer) { texts++; if (L.name.indexOf("CAP 001") === 0) first = L; } else boxes++;
        }
        out.text_layers = texts;
        out.box_layers = boxes;
        out.footage_index = footage.index;
        var doc = first.property("ADBE Text Properties").property("ADBE Text Document").value;
        var tr = first.property("ADBE Transform Group");
        out.first = {
            name: first.name, index: first.index, inPoint: first.inPoint, outPoint: first.outPoint, text: doc.text,
            font: doc.font, size: doc.fontSize, fill: doc.fillColor.toString(), stroke: doc.applyStroke,
            position: tr.property("ADBE Position").valueAtTime(0.6, false).toString(),
            opacity_keys: tr.property("ADBE Opacity").numKeys, scale_keys: tr.property("ADBE Scale").numKeys,
            position_keys: tr.property("ADBE Position").numKeys,
            animators: first.property("ADBE Text Properties").property("ADBE Text Animators").numProperties,
            effects: first.property("ADBE Effect Parade").numProperties
        };
        step("inspected");
        comp.saveFrameToPng(3.0, new File(root + "cache/ae_frame_3s.png"));
        comp.saveFrameToPng(9.6, new File(root + "cache/ae_frame_9s.png"));
        step("frames asked for");
        var half = footage.duplicate();
        footage.outPoint = 5;
        half.startTime = 10;
        half.inPoint = 15;
        half.duplicate().moveToEnd();
        out.cut = AutoCaption.build(footage, data);
        out.cut_layers = [];
        for (i = 1; i <= comp.numLayers; i++) {
            L = comp.layer(i);
            if (L instanceof TextLayer || L.source) out.cut_layers.push(L.name + " " + L.inPoint + "-" + L.outPoint);
        }
        step("cut in two: " + out.cut.made);
    } catch (e) {
        out.error = e.toString() + " (line " + e.line + ")";
    } finally {
        app.endUndoGroup();
    }
    var f = new File(root + "cache/ae_result.txt");
    f.encoding = "UTF-8";
    f.open("w");
    f.write(out.toSource());
    f.close();
})();
