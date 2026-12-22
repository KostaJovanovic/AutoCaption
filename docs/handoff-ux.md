# Handoff: streamlining AutoCaption (usability plan)

Written 2026-12-21. "Do first" (1–11) was built the same day, 12–25 on 2026-12-22. All 25 items are built.

**All of it is checked with unit tests and with the page in headless Edge (`tests/ui_*.mjs`, see `CLAUDE.md`), but not in the real window, with a real screen reader, with real models or in After Effects.** The After Effects panel must be reinstalled for 7.

The rest of this document is the plan as it was written, so its "Now" and "Where" lines describe the app before it was built, and its line numbers are out of date.

Where 12–25 differ from the plan:
- **Settings (12):** Speaker model and FFmpeg are listed too. Theme and Cache are in a first group, "App".
- **Processor (14):** without a usable graphics card the job stops and asks. Only when told to go ahead it says "Listening on the processor (slow)".
- **Keyboard (16):** the top bar stays usable while a panel is open. When a job fails while something is being typed, its menu opens without taking the focus, so the next key isn't an answer. Esc also closes the newest message. Shift+Space on a Line's time picks it.
- **Speakers and Suggestions (19):** a Suggestion whose Line was edited since can only be rejected.
- **Moving around (20):** ↓ and ↑ leave a Line from its last and first row, not only from its very end and start.
- **Open (25):** without another recent file, and on the start screen, Open goes straight to Browse.

Contrast, in both themes (text needs 4.5:1; edges of controls, switches and signs need 3:1). What was too low, before → after, light | dark. All other pairs were high enough:

| What | Light | Dark |
|---|---|---|
| Edges of buttons, boxes and lists, off switches, slider bars (`--line-strong`) | 1.46–1.59 → 3.35–3.65 | 1.65–1.81 → 3.58–3.94 |
| The picked one of a row of buttons | 1.09 → 3.14 | 1.10 → 3.24 |
| Placeholders and small print (`--faint`) | 3.08 → 4.77 | 3.23 → 4.76 |
| Green text on a hovered row (`--ok`) | 4.30 → 4.60 | 7.31 |
| Knob of a switch that is on | 7.11 | 2.83 → 6.20 |
| Ring of the Line being edited | 1.59 → 5.75 | 1.65 → 6.19 |

Where 1–11 differ from the plan:
- **F8 (9):** with no caret in a Line, it starts at Line 1 only if nothing was played yet, otherwise after the playhead. It stops playing at the end of the Line. Accepting or rejecting a Line's suggestion with the keyboard also moves on.
- **Speakers (3):** if the speaker step fails, the note stays until clicked, and MCP returns it under `warnings`.
- **Undo during Tidy-up (4):** if "Transcribe again" is undone while the Tidy-up works, its Suggestions are dropped with a message (compared by the Transcript's `transcribed` time).
- **Extra fix:** splitting a Line with Enter used to save the full text back into the first half. The redraw no longer does that.

## Where things stand

- **App:** Python with pywebview; the UI is `ui/index.html`, `ui/app.css` and `ui/app.js`, and the window's Python side is `autocaption/gui.py`. Terms are in `GLOSSARY.md` and decisions in `docs/adr/`.
- **Git:** a repo since 2026-12-21; the first commit is the app before this plan. `.gitignore` leaves out `cache/` and `settings.json`.
- **Checks:** the commands are in `CLAUDE.md`.
- **The After Effects panel:** reinstall it after any change to `ae/AutoCaption.jsx` with `py -3.14 -m autocaption panel install`. Windows shows a UAC prompt, and After Effects must be restarted to load the new panel.

### Built recently and not yet checked in the real window or in After Effects

- **Freeing the card for Tidy-up:** when the graphics card is short of memory and After Effects is open, the error menu offers "Close After Effects and go on" (`panels.close_ae`). The panel's Transcribe records the project and comp. "Add in After Effects" (the Caption style panel; `panels.add_in_ae` runs `ae/add_captions.jsx`) reopens the project and builds the captions.
- **AE Transcribe freeze fix:** the panel's Transcribe now uses `File.execute` on `ae/open.vbs`, which replaces `system.callSystem`. The old call froze After Effects.
- **Hidden video:** hiding the video unloads it. Playback switches to a sound-only `Audio()` element (`usePlayer` in `app.js`).
- **Window GPU use:** the window runs with `--disable-gpu`, set through `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS` in `gui.main`.
- **Playback copies:** they are encoded with libx264 on the processor instead of NVENC (`media.preview`).
- **App icon:** `ui/icon.svg`, `ui/icon-small.svg` (16–32 px) and `ui/icon.ico`. It's set on the window (`webview.start(icon=…)`), the taskbar (AppUserModelID "AutoCaption") and `AutoCaption.lnk`.
- **Audit fixes (all 11, done earlier):**
  - Child processes are killed at exit (`config.CHILDREN`).
  - MCP can't change runtime paths.
  - Clearing the cache is refused while a job runs.
  - After Effects scales caption sizes by `W/1920` and tags captions per source.
  - `handle()` catches every exception.
  - `_step` syncs before undo.
  - Cancel works while the Tidy-up model loads.

## How the plan was made

The plan came from a workflow of 13 agents, all read-only:
- **Find:** six area audits covering first run, the core flow, the editor, captions and After Effects, feedback and errors, and layout and accessibility.
- **Verify:** one skeptic per area checked every finding against the code.
- **Synthesize:** one agent merged the results. 88 findings were kept and 2 were dropped as wrong or already handled. Merged, they came to 25 proposals.

The line numbers come from the findings; the agent that wrote the plan didn't reopen the code, so check them before editing.

---

# AutoCaption: streamlining plan

## The big picture

The app does a lot, but it often makes you do work it could do for you. Some keys do something you don't expect: Esc throws away a running job, and Ctrl+←/→ moves the video when you meant to move the caret. Some buttons promise more than they do, like "Save for After Effects", the panel's "Transcribe", and "Add in After Effects", which only works for some videos. When something goes wrong, the message names a command-line tool or a setting you can't find, and it disappears after 6 seconds. Several long jobs can lose your work in one step: a failed speaker step, a second "Transcribe again", or a stray Esc.

## Streamlined flow

**Today, from After Effects to captions in After Effects (about 9 clicks, plus 3 keys for each unsure Line):**
1. In After Effects, select the layer and click **Transcribe** in the panel. Nothing shows that it worked, so you may click again and get two windows.
2. In the Transcribe panel, pick the Serbian model again. Check Advanced, because the last video's clip range and speaker count are still set.
3. Press **Transcribe**. If the graphics card is short on memory, choose "Close After Effects and go on".
4. Wait. The bar sits at 0%, then at 100%, with no real time left shown.
5. Check unsure Lines: F8, Ctrl+Space, Ctrl+Enter, then F8 again, for each Line.
6. Click **After Effects** in the top bar, then **Save for After Effects**. That save already happened.
7. Switch to After Effects and press **Add captions**. If After Effects was closed, you reopen the project, find the comp and select the layer by hand.

**After the plan (about 4 clicks, plus 1 key for each unsure Line that is right):**
1. In After Effects, select the layer and click **Open in AutoCaption**. The panel says "Opening in AutoCaption…" and asks you to save the project if it is new.
2. The Transcribe panel opens with clean settings and your usual model. Press **Transcribe**.
3. Wait. The bar shows each stage honestly, and the taskbar button flashes when the job is done.
4. Press F8 to hear the next unsure Line, and Ctrl+Enter to confirm it and move on.
5. Switch to After Effects and press **Add captions**. The captions file is always up to date. If After Effects was closed, a note says that **Captions → Add in After Effects** reopens the project.

## Proposals

### Do first

1. **Esc no longer stops a running job (removes)**
   Now: during a transcription or a Tidy-up, an Esc meant for a rename, a Line or a menu cancels the whole job without asking. Esc on a "?" help or a list inside a panel also closes the whole panel.
   Change: remove the cancel part of the Esc key and the "Esc" hint on Cancel. Esc then only closes panels, and it does nothing while a popover or a list is open. Cancel stays one click away.
   Where: ui/app.js:366, ui/index.html:112

2. **Your last typing always counts, and Ctrl+Z works while typing**
   Now: if the caret is still in a Line, Ctrl+E (export), Ctrl+Shift+T (Tidy up), Ctrl+Shift+A (the After Effects panel), Ctrl+O (open) and closing the window all use the old text. Ctrl+Z after a split or merge does nothing.
   Change: save the Line first (a small "flush" step) in openPanel, startTidy, openFile and the close button. When the Line's text is unchanged, Ctrl+Z and Ctrl+Y run the app's own undo. Clicking the Undo button saves the Line first.
   Where: ui/app.js:299-310, 384-385, 390-397, 572-578

3. **If the speaker step fails, keep the words**
   Now: Whisper listens for 20 minutes, then the speaker step fails (low memory, missing Speaker Python) and every Line is lost.
   Change: if the speaker step fails, save the transcript with everyone as Speaker 1 and show a note. Also check that Speaker Python and pyannote exist before Whisper starts, not after.
   Where: autocaption/transcribe.py:71, 121-129

4. **"Transcribe again" can be undone**
   Now: it wipes your edits and clears undo. Its single .bak.json backup is overwritten on the next run.
   Change: keep the old transcript as one undo step, so Ctrl+Z brings it back. Give each backup a date and time in its name. Update the tooltip to match.
   Where: autocaption/gui.py:291, autocaption/transcribe.py:141-142, autocaption/transcript.py:28-30, ui/app.js:562

5. **Each video starts with clean options, and your usual choices are remembered**
   Now: the last video's clip range, speaker count and hint carry over, hidden inside the folded Advanced section. Meanwhile the model you always pick resets to large-v3, and "Tidy up when done" resets on every restart.
   Change: reset hint, clip range and speakers when a file opens. Save the last-used model when you transcribe. Pick the -sr model when the language is Serbian, Croatian or Bosnian. Remember the Tidy-up checkbox (add a `tidy_after` setting).
   Where: ui/app.js:73-88, 556-565, autocaption/gui.py:283-296, autocaption/config.py:23

6. **Remove "Save for After Effects" (removes)**
   Now: it is the main button, but every edit and style change already updates the captions file. The top-bar button says "After Effects" and the panel it opens says "Caption style".
   Change: delete the button. Save any change still waiting when the panel closes. Do not make "Add in After Effects" the main button, so Ctrl+S can never start After Effects. Use one name, "Captions", for both the top-bar button and the panel title. Change the note to "Updates as you edit."
   Where: ui/index.html:46, 204-205, 275-278, ui/app.js:398-403, 774-778

7. **The After Effects panel button says what it does**
   Now: "Transcribe" only opens the file. It shows no sign while the app starts, so a second click opens a second window. In an unsaved project it silently skips remembering where to put the captions.
   Change: rename it "Open in AutoCaption". Show "Opening in AutoCaption…" after the click. Ask to save the project if it has no file (but still open the file if you cancel). Change the app's message that says "click Transcribe". The panel must be reinstalled once for this to take effect.
   Where: ae/AutoCaption.jsx:28-42, 318-323, autocaption/panels.py:92-93

8. **"Add in After Effects" shows only when it can work (removes)**
   Now: it always shows. For videos not sent from the panel, it fails with a long message that disappears after 6 seconds. After "Close After Effects and go on", nothing says how to get back.
   Change: hide the button when the app doesn't know the video's project. When After Effects was closed for a job, and the project is known, show a note at the end: "After Effects was closed. Captions → Add in After Effects reopens the project."
   Where: ui/app.js:738 (openStyle), autocaption/gui.py:287-304

9. **One key for each unsure Line or suggestion**
   Now: F8 jumps without playing, Ctrl+Enter confirms and loses the caret, and F8 skips Line 1. Tidy-up suggestions can't be stepped through at all.
   Change: F8 plays the Line and also stops at suggestions (focusing their ✓ button). Confirming a marked Line moves on to the next one. When nothing has focus, F8 starts at Line 1. Tooltips say "marked or suggested".
   Where: ui/app.js:104, 118, 261-275, 309, 356-360

10. **Ctrl+←/→ moves the caret again**
    Now: Ctrl+← and Ctrl+Shift+← jump the video 3 seconds, so you can't select a word from the keyboard.
    Change: move the 3-second jump to Alt+←/→ and update the two key hints.
    Where: ui/app.js:378-379, ui/index.html:82-83

11. **Error messages stay up and use plain words**
    Now: errors vanish after 6 seconds and can't be copied. They name a command-line tool ("autocaption models"), a setting the window doesn't have (FFmpeg), script names (whisper_worker.py), or a setting key (llama_server).
    Change: error toasts stay until clicked and their text can be selected. Messages use the window's labels ("Whisper Python not found… Settings → Runtimes", "FFmpeg isn't installed. Install it and start AutoCaption again"). Long worker logs shrink to the last line plus the log path.
    Where: ui/app.js:30, 510, ui/app.css:360, autocaption/config.py:128, media.py:34, transcribe.py:37 and 59, tidy.py:59

### Then

12. **Settings shows what is really there**
    Now: every Runtime box says "Found in the models folder", even when nothing was found. The Tidy-up list shows a model that isn't set. Settings lists 13 models that nobody acts on. It shows the AI (MCP) address even when that link isn't working.
    Change: show the real path and a "Not found" mark for each runtime (reuse the check in mcpserver.py:76-77). Show a missing Tidy-up model as "(not found)". Replace the model list with one line ("2 speech models, 11 text models found") (removes). Rename "Add a model from elsewhere…" to "Add a text model (.gguf)…". Show "Not running: port in use" instead of a dead address.
    Where: autocaption/gui.py:217-230, 544-549, ui/app.js:808-813, ui/index.html:299

13. **A shorter Transcribe panel (removes)**
    Now: Hint and Hotwords do the same job. Advanced has 11 rows, including Beam size and a Speakers range that repeats Speakers. "Skip silence" sits on top although its help says to leave it on.
    Change: remove the Hotwords, Speakers range and Beam size rows (the command line and the MCP tools keep them). Move "Skip silence" into Advanced. Keep the rows that fix known problems.
    Where: ui/index.html:147-149, 157-194, ui/app.js:552

14. **The progress bar and Cancel tell the truth**
    Now: the bar sits at 0% while loading, at 100% while telling speakers apart, and starts Tidy-up at 100%. It shows raw .gguf names, and it hides that Whisper fell back to the slow processor. Cancel can show "Stopping…" for minutes.
    Change: restart the bar and the clock for Tidy-up. Hold transcription at 90% until speakers are done. Show "Loading the text model" and "Transcribing on the processor (slow)". Cancel stops only this job's helper programs (not an AI's job running in the same window). Tooltip "Stop", and the toast says what was kept.
    Where: ui/app.js:580, 586-598, 836, autocaption/gui.py:208-214, 328-329, tidy.py:67, 81

15. **Export works during Tidy-up and always confirms**
    Now: Export is locked for the whole Tidy-up. "Exporting…" can cover up "Saved 2 files". The .srt quietly gets colour tags when Speaker colours is on.
    Change: unlock Export and Captions during Tidy-up, and run the export on its own thread without ending the job. Show "Exporting…" before the export starts. Mark the .srt as "with speaker colours" when that is on, and add the missing speaker check.
    Where: ui/app.js:45-49, 795-802, autocaption/gui.py:386-391, export.py:71-77

16. **The keyboard reaches panels and menus**
    Now: opening a panel leaves focus behind, so Tab walks every Line first. Menus can't be reached by Tab. Icon buttons have no names, and key hints only show on hover. Off switches, small labels and the ring on the Line you are editing are too faint.
    Change: focus the panel's first control, block the editor behind it, and give focus back on close. Focus the first menu item when a menu opens. Add aria-labels, a status role on the toast, and tooltips on keyboard focus. Make three colours stronger.
    Where: ui/app.js:390-403, 419-424, 427-437, ui/app.css:107, 217, 247, ui/index.html:323

17. **The caption preview stays in view and matches the real result**
    Now: the preview scrolls away while you adjust lower controls. It is always 16:9, so vertical video is cropped. It ignores the cutting sliders.
    Change: keep the preview pinned at the top, at the video's real shape, with a height limit. Show the line breaks a real cut caption would have (a small `sample_rows` call).
    Where: ui/app.css:301, ui/app.js:697-704, 744-746

18. **The caption style panel stops misleading (removes)**
    Now: switched-off Shadow and Box still show sliders that do nothing. "Save as…" suggests nothing saves until you press it, but every tweak already changes the selected style. Enter in the new-name box does nothing. Any tweak resets shadow opacity to 60.
    Change: hide the sub-controls of switches that are off (one CSS rule, plus Highlight). Rename "Save as…" to "New style…" with an honest tooltip. Enter saves and Esc closes the name box. Add a line under Cutting: "For every video, and for .srt too." Keep the loaded shadow opacity.
    Where: ui/index.html:208-272, ui/app.js:629-637, 767-773

19. **The side column: speakers and suggestions**
    Now: F2 for Rename does nothing, and Merge can open an empty menu. Giving many Lines to a speaker needs hidden Ctrl+clicks and fails after a merge. "New speaker" needs a second trip to rename. Suggestions are listed twice and don't jump to their Line.
    Change: remove the F2 hint and let a click on the name rename it (keep the pen). Hide Merge when there is one speaker. Shift+click selects a range, the speaker menu applies to the whole selection, Esc clears it, and Lines that no longer exist are dropped from it. Open the rename box after "New speaker". Hide an empty Suggestions section, list only what isn't shown inline, and let a click jump to the Line.
    Where: ui/app.js:122-147, 283-291, 320-348, autocaption/transcript.py:219-223

20. **Moving around the editor**
    Now: "Play from here" only moves the playhead. Clicking the picture does nothing. The seek bar is a 4 px strip you can't drag. You can't move between Lines with the keys. A Line with a suggestion silently ignores typing. Undo and Redo never look disabled.
    Change: a click on a Line's time plays it. A click on the video pauses or plays. The seek bar gets a bigger hit area and dragging. ↓ or Enter at the end of a Line moves to the next one, ↑ at the start moves back. A short message says to accept or reject the suggestion first. Undo and Redo grey out when there is nothing to undo.
    Where: ui/app.js:202-204, 248, 284, 311-319, ui/app.css:192-193, autocaption/gui.py:145

21. **Remove "Convert files that can't play" (removes)**
    Now: turning it off only breaks playback. The play error tells you to turn on a setting that is already on. While a copy is being made, Play just says "still loading".
    Change: always make the playable copy. Say "This file can't play here" when it fails, and "Still making a copy the player can play…" while it is being made. Add `-pix_fmt yuv420p` to the copy, then send 10-bit and 4:2:2 H.264 through it.
    Where: ui/index.html:308, ui/app.js:160, 169, 812, 822, autocaption/media.py:38-55, 82-83, 92, config.py:27

### Later

22. **Installing the After Effects panel**
    Now: each reinstall asks for admin rights even when nothing changed. "Add in After Effects" runs the old installed copy. The "Allow Scripts to Write Files" step is only behind a (?).
    Change: skip the copy when it is already the same. Run the current script for "Add in After Effects". Put the preference step in the success toast. Test setting the preference automatically only as a separate experiment in After Effects.
    Where: autocaption/panels.py:20-44, 94-101, ui/app.js:828

23. **Small signals when you are away or something odd happens**
    Now: a failed start shows nothing. A finished job behind After Effects gives no sign. A file sent while a job runs is forgotten. A name clash with a same-named file only shows after Transcribe.
    Change: show a message box when the app can't start. Flash the taskbar button when a job ends. Open a waiting file when the job finishes. Report the name clash when the file opens.
    Where: autocaption/cli.py:387-399, gui.py:203-205, 256-259, ui/app.js:76, 602

24. **Graphics card memory: let the app decide**
    Now: when memory is short, you choose "Go ahead anyway" from a menu under the wrong button. The reason fades in a toast. Picking the lighter setting by hand is still refused.
    Change: switch to the lighter setting (int8) automatically when about half the memory is free. Open the menu under the button that started the job. Reword the "another llama-server" message.
    Where: autocaption/transcribe.py:78, config.py:144-152, ui/app.js:24-29

25. **A tidier top bar**
    Now: Transcribe stays the main button after a transcript exists. Recent files can't be reached once a file is open. The theme button takes a slot and can never go back to "follow Windows".
    Change: Transcribe is the main button only before a transcript exists. The Open button in the editor shows Recent files plus "Browse…". Theme moves to Settings as Auto / Light / Dark (also remove the icon update in themeIcon).
    Where: ui/index.html:43, 48, ui/app.js:45-49, 89-90, 497-506

## Left out

All 88 findings are in the 25 proposals above (about 40 were duplicates or close cousins). None were dropped whole, and all were marked verified. Where two findings disagreed, the safer version was taken:
- "Add in After Effects" does not become the main button.
- The pen button stays.
- Language is not saved as a setting.
- The selection drop-down (#give) stays.
- Recovery options in Advanced stay.
- The .srt keeps its colours.

These ideas were set aside:
- An FFmpeg check at every start.
- A 10-second lock against double launches.
- Auto-starting transcription from After Effects.
- Moving cutting into each style.
- A panel loader script.
- Removing "Not now" (it would leave a one-item menu).

Two checks found the reported case weaker than it sounded: the 10-bit camera file was never seen failing (it plays), and the "connects to something else" MCP claim was overstated.

The panel changes (7, 22) only reach After Effects after the panel is reinstalled.

## Still to be checked in the real window and in After Effects

Dragging and the window buttons, Alt+F4 during a job, copying the MCP address, playing a file that needs a copy, a real transcription and Tidy-up, the panel's installation, and whether the caption preview matches After Effects (above all the width of the outline).
