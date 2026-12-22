// Run by the app's "Add in After Effects" (AfterFX.exe -r): open the video's project (unless the open one has the
// composition, e.g. after Save As), find its layer in the composition the panel's Open in AutoCaption was clicked in, and
// add the captions there. The app fills in the four values.
(function () {
    var panel = __PANEL__, media = __MEDIA__, project = __PROJECT__, compId = __COMP__;
    $.global.AUTOCAPTION_NO_UI = true;
    $.evalFile(new File(panel));
    $.global.AUTOCAPTION_NO_UI = false;

    function same(a, b) { return new File(a).fsName.toLowerCase() === new File(b).fsName.toLowerCase(); }

    // the composition in the open project (its id survives Save As), and the video's layer in it
    var comp, pick;
    function look() {
        comp = pick = null;
        try { comp = app.project.itemByID(compId); } catch (e) {}
        if (!(comp instanceof CompItem)) { comp = null; return; }
        for (var i = 1; i <= comp.numLayers; i++) {
            var L = comp.layer(i);
            if (!L.source || !L.source.file || !same(L.source.file.fsName, media)) continue;
            var plain = L.stretch === 100 && !L.timeRemapEnabled;       // captions can't be placed on the others
            if (!pick || plain) pick = L;
            if (plain) break;
        }
    }

    look();
    if (!pick && (!app.project.file || !same(app.project.file.fsName, project))) {
        if (!new File(project).exists) { alert("AutoCaption: the project isn't there any more:\n" + project); return; }
        if (app.project.file || app.project.numItems) {
            if (!app.project.close(CloseOptions.PROMPT_TO_SAVE_CHANGES)) return;     // Cancel in the save question
        }
        app.open(new File(project));
        look();
    }
    if (!comp) { alert("AutoCaption: the composition isn't in this project any more."); return; }
    if (!pick) { alert("AutoCaption: " + comp.name + " has no layer of\n" + media); return; }
    comp.openInViewer();
    AutoCaption.addCaptions(pick);
})();
