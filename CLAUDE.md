# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository. What holds only on
one PC (where the models are, what shares the graphics card) belongs in `CLAUDE.local.md`, which git ignores.

AutoCaption is a Windows desktop app that makes speaker-labelled transcripts and captions from a video, using local
models. It is public (GPL-3.0), and each user runs it on their own PC: `README.md` is for them. Words like Line, Marked
line, Suggestion, Caption and Tidy-up have fixed meanings: see `GLOSSARY.md` and use them as defined there. Decisions are
recorded in `docs/adr/`, and the usability plan is in `docs/handoff-ux.md`.

## Commands

Everything runs on the system Python (3.12 or newer, here `py -3.14`) from the app folder. The app itself needs only
`pywebview`; the models' packages live in environments of their own.

- **Set `AUTOCAPTION_DATA` to a temporary folder whenever you run app code yourself.** Without it you read, migrate and
  write the user's real settings. The tests do this on their own.
- Unit tests: `py -3.14 -m unittest tests.test_core tests.test_jobs tests.test_mcp tests.test_cli tests.test_window
  tests.test_panels tests.test_setup tests.test_models`, and `node tests/ae_build.js` for the After Effects panel. For a single test, use for
  example `py -3.14 -m unittest tests.test_core.Script`. Plain `discover` doesn't work: `tests/` isn't a package.
- Compile check: `py -3.14 -m py_compile autocaption/*.py autocaption/workers/*.py`.
- JS syntax check: `node -e "new Function(require('fs').readFileSync('ui/app.js','utf8'))"`. `node --check` rejects `.jsx`.
- Page tests: `node tests/ui_editor.mjs`, `node tests/ui_panels.mjs` and `node tests/ui_check.mjs` (the keyboard, names for
  screen readers, contrast, small windows; `--ratios` lists every colour pair). They drive the page in headless Edge against
  the real `gui.Api`, with a stand-in window, faked jobs and temporary folders (`tests/ui_harness.mjs`): no window opens.
  While working on `ui/`, run only the one that covers the change. At the end run all three at the same time, with the unit
  tests (each has its own browser, port and folder), and look at the screenshots in `cache/headless/new`.
  `node tests/ui_long.mjs` times the page with 3,000 Lines: run that one alone.
- Website test: `node tests/ui_web.mjs` (needs the internet: it loads Pyodide from its CDN), and `node tests/listen.mjs` for how it
  cuts the sound. Run them with the page tests.
- Setup exe: `py -3.14 installer/build.py` makes `dist/AutoCaption-Setup.exe` from the last commit, so commit first.
  `py -3.14 tests/setup_window.py` tests its window off screen, with a stand-in for `setup.cmd`.
- CLI: `py -3.14 -m autocaption <command>`, or `AutoCaption.cmd <command>` (see `--help`). `AutoCaption.cmd` with no
  arguments opens the window. `doctor` checks everything the app needs and changes nothing.
- Setup on a new PC: `setup.cmd`, which runs `autocaption/setup.py`. `setup.cmd --dry-run` shows every command and changes
  nothing. Without it, it installs and downloads: don't run that unless asked.
- After Effects panel: `py -3.14 -m autocaption panel install`. It builds `cache/AutoCaption.jsx` with the app path
  filled in and copies it into each After Effects' ScriptUI Panels folder that has another version (Windows shows a UAC
  prompt then). Reinstall after every change to `ae/AutoCaption.jsx`; After Effects must be restarted to load it.
- `tests/gui_check.py` drives the real window and `tests/ae_test.jsx` drives After Effects. **Run neither** (nor open
  the window, move the mouse or script After Effects) unless the user says "run it" in that message. Run it once per go-ahead.

## Architecture

**One core, three front ends.** The window (`gui.py` with `ui/`), the CLI (`cli.py`) and the MCP server
(`mcpserver.py`, stdio or HTTP on `mcp_port`) all call the same modules:
- `transcript.py`: the Transcript data model, its edits and its backups;
- `transcribe.py` and `tidy.py`: the jobs; `options.py`: the transcription settings with their help;
- `view.py`: what the page sees of a Transcript, and its edits (`Edits`), shared by the window and the website;
- `captions.py`: cutting Captions and the Caption styles;
- `export.py`: writing the export files;
- `media.py`: FFmpeg and the cache;
- `panels.py`: installing and driving the After Effects panel;
- `config.py`: folders, settings, log, locks, helper programs, the GPU check, and the `Problem` exception;
- `models.py`: the models to download in the app, with the programs that run them;
- `doctor.py` and `setup.py`: what the app needs, checked and installed.

A `Problem` carries a message meant for the user: the CLI prints it, the window shows it and MCP returns it as a tool
error. `Problem.force` means the job may be tried again with `force`; each front end says that in its own words.

**Where files are:**
- `<video>.autocaption.json` is the Transcript. Each time one is replaced, the old one becomes
  `<video>.autocaption.<date_time>.bak.json`; the newest 10 are kept.
- `<video>.captions.json` is rewritten on every save by `captions.commit()` (ADR 0002), as plain ASCII. It is the only
  file editor panels read: the After Effects panel never talks to the app to get captions.
- Captions are always cut from Lines, never edited directly (ADR 0001).
- `config.DATA` (`%APPDATA%\AutoCaption`, or `AUTOCAPTION_DATA`) holds `settings.json` (merged over `config.DEFAULTS`),
  `styles.json` and `autocaption.log`. Older versions kept the first two in the app folder; `config.load()` copies them once.
- `config.CACHE` holds temporary WAVs, playback copies, words heard by an unfinished job, worker logs, the locks and the
  built panel. It is `cache/` in the app folder (ignored by git), or `%LOCALAPPDATA%\AutoCaption\cache` when that can't
  be written.
- The models are in `settings["models"]`, by default `models/` in the app folder. `config.runtime()` knows the layout,
  and `models.py` builds it.

**Writing files.** The window, the CLI and MCP can run at the same time:
- Every read-change-write of a Transcript, the settings or the Caption styles goes inside `config.edit_lock()`, which
  works across threads and processes. Never hold it while a model works. In `gui.Api`, take `_lock` first and
  `edit_lock()` second, and never call the page while holding either (its answer may need them): use `_send`.
- `config.job_lock()` is held for a whole transcription or Tidy-up, and while the cache is cleared: one at a time on the PC.
- Write files with `config.write_json()` or `write_text()`: through a temporary file, with retries. A damaged file of the
  user's is moved aside and reported (`config.warnings`), never overwritten.

**Model work runs in subprocess workers** (`autocaption/workers/*.py`) in separate environments under
`<models>/runtimes`: Whisper and denoise in `whisper-venv`, pyannote in `diarize-venv`. Each worker reads one JSON line on
stdin, writes JSON lines on stdout, and sends stderr to `<worker>.log` in the cache. Only one model is on the graphics card
at a time, and each process exits when its step ends. Tidy-up starts `llama-server` and stops it afterwards; the
`profiles` setting may name a JSON file with tested launch settings per model.

Start every helper program with `config.spawn()`. It puts it in a Windows Job Object, so it ends even when the app is
killed, and in `config.CHILDREN`, so Cancel (`config.stop_children()`) finds it. `config.gpu()` refuses a job when the
card is short of memory, unless `force` is set. The processor does the work only with `force`.

`onnxruntime-gpu` stays below 1.27 in `models.py`: newer ones need CUDA 13, and CTranslate2 in the same environment needs
CUDA 12. `av` stays below 19 there: with 19, faster-whisper 1.2.1 can't read any file. Nothing else has a version limit, so before a
release try a real download and a transcription with it.

**The window:**
- `gui.Api` is the pywebview JS bridge; Python pushes events to the page through `AC.event(kind, data)` in `app.js`.
- Jobs run on threads through `_job()`, one at a time (`_busy`); an export has a thread of its own, and so has downloading
  models (`_gets`, one after the other).
- `_watch` and `_sync()` pick up Transcript changes made outside the window (CLI, MCP) and clear undo.
- There is one window per user: a later start gives its file to the open one through a named pipe (`_only_window`).
- The window is frameless with a custom title bar (`_sizing_frame` subclasses its window procedure through ctypes) and
  runs WebView2 with `--disable-gpu`, so the card stays free for the models.

**The website (`web/`)** is the same page (`ui/`), for correcting a Transcript in a browser, or making a simple one. Cloudflare
takes it from the GitHub repo after each push (`wrangler.jsonc`), with no build step. Only the files that `.assetsignore` lets
through go online, so a new file the website loads must be added there. `web.js` stands in for pywebview's bridge, `python.js`
runs Pyodide in a worker and keeps the changes in IndexedDB, and `bridge.py` runs the real `transcript.py`, `captions.py`,
`export.py` and `view.py` with a stand-in for `config`: those four may import only what a browser's Python has.
`web/index.html` replaces exact strings of `ui/index.html` (its `app.css`, `bars.js` and `app.js` tags), and `app.js` knows
the website by `WEB`. A new Pyodide version needs new hashes in `python.js`. `listen.js` runs Whisper with Transformers.js: a small
one on the processor (English on a PC, any language on a phone), or on a PC a large one on WebGPU, in a worker that ends with the job: it cuts the sound in pauses and listens again where loud sound got no words. A new
Transformers.js needs new hashes there, with the onnxruntime version it asks for. The page tests replace it with a stand-in.

**Models (`models.py`):** Setup installs no models. The page's Models panel (`offers()`, `get()`) downloads them straight from Hugging
Face, checks each file's checksum, and makes the environments with uv or `py -3.12`. `unfinished.txt` in an environment means that its
packages weren't all installed. Without the speaker model a transcription still works, with every Line Speaker 1. To test real
downloads, use a models folder in `cache/`, and point `TEMP`, `PIP_CACHE_DIR` and `UV_CACHE_DIR` there too.

**The setup exe (`installer/Setup.cs`)** only unpacks the app and runs its `setup.cmd --yes` hidden. All setup logic is in
`setup.py`, and with `--yes` nothing in it may wait for an answer.

**MCP over HTTP:** the window serves it, or `autocaption mcp --http`. `/mcp` and `/app/open` (files from the After Effects
panel) need the key in `settings["mcp_key"]`, made on the first start. Never print the key in a listing or a log. An AI may
change only the settings in `mcpserver.ALLOWED` and `GROUPS`.

**After Effects:**
- The panel's Open in AutoCaption button writes the media path, project, comp id and After Effects' own folder to
  `%APPDATA%\AutoCaption\open.txt`, then starts `ae/open.vbs`, which runs `AutoCaption open @file`. (It still reads the older `cache/open.txt` too, for
  panels installed earlier.)
- It never uses `system.callSystem`: that blocks After Effects, which froze and crashed it.
- Add captions covers every layer of the composition with the same footage.
- "Add in After Effects" in the app runs `ae/add_captions.jsx` with `AfterFX.exe -r`, and with the app's own panel script,
  not the installed copy.
- ExtendScript has no JSON object, so the panel checks that `captions.json` is plain JSON and then `eval`s it.
- Caption layers are tagged with a comment per footage source (`autocaption <source id>`). Sizes scale by comp width
  ÷ 1920, which matches the app's preview.

## Conventions

- The repository is public: no names, paths or habits of one person or PC in tracked files.
- UI text and messages use the Glossary words. Errors should say what to do next.
- The UI follows the existing tokens in `ui/app.css` (one blue, grey surfaces, sans only). Don't add decorative
  gradients, edge stripes, extra buttons or explanatory text.
- Everything in the window works with the keyboard and has a name for screen readers: a button with only an icon gets an
  `aria-label`. Text has a contrast of at least 4.5:1, and the edges of controls and signs 3:1, in both themes.
- `ui/icon.svg` and `ui/icon-small.svg` (a pixel grid for 16–32 px) are the sources for `ui/icon.ico`.
