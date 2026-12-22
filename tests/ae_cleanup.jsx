// Removes what ae_test.jsx added to the open project (items it marked "autocaption test").
(function () {
    app.beginUndoGroup("AutoCaption test cleanup");
    for (var i = app.project.numItems; i >= 1; i--) {
        var it = app.project.item(i);
        if (it.comment === "autocaption test") it.remove();
    }
    app.endUndoGroup();
})();
