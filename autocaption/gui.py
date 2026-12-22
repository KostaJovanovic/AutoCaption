"""The window: pywebview showing ui/index.html, a skin over the same functions the CLI and MCP use.

While it is open it also serves MCP at http://127.0.0.1:<mcp_port>/mcp?key=… (for AIs on this PC), takes
"open this file" from the After Effects panel through the same address, and streams the video to its player from a
second, private local address."""
import copy
import ctypes
import difflib
import hashlib
import json
import logging
import mimetypes
import os
import re
import secrets
import threading
import time
import traceback
from ctypes import wintypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from multiprocessing.connection import Client, Listener
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

try:
    import webview
except ImportError:
    webview = None          # main() says so in a message box: started without a console, an error here would show nowhere

from . import captions as C, config, export as E, mcpserver, media as M, panels, tidy, transcribe, transcript as T
from .config import APP, Problem

UI = APP / "ui"
UNDO_STEPS = 50
VIDEO_TYPES = ("Video and audio (*.mp4;*.mov;*.mkv;*.avi;*.webm;*.m4v;*.mxf;*.mts;*.wmv;*.mp3;*.wav;*.m4a;*.aac;*.flac;"
               "*.ogg;*.opus;*.wma;*.aiff;*.aif;*.ac3;*.amr;*.ape)", "All files (*.*)")


class Stop(Exception):
    """Cancel pressed: raised from the progress callback, which stops the workers."""


# --- the player's media, from a private address -----------------------------------------------------------------

def _range(header, size):
    """(first, last) byte a Range header asks for, or None when the file has none of them."""
    m = re.fullmatch(r"bytes=(\d*)-(\d*)", header.split(",")[0].strip(), re.ASCII)
    if not m or not any(m.groups()):
        return None
    a, b = m.groups()
    start = int(a) if a else max(0, size - int(b))
    end = min(int(b), size - 1) if a and b else size - 1
    return (start, end) if start <= end else None


class _Media(BaseHTTPRequestHandler):
    files = {}          # url key -> path; only files the window opened are served
    token = secrets.token_urlsafe(16)

    def do_GET(self):
        parts = urlparse(self.path).path.strip("/").split("/")      # /<token>/<key>
        path = self.files.get(unquote(parts[1])) if len(parts) == 2 and parts[0] == self.token else None
        if not path or not path.exists():
            self.send_error(404)
            return
        size = path.stat().st_size
        rng = self.headers.get("Range")
        part = _range(rng, size) if rng else (0, size - 1)
        if not part:
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{size}")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        start, end = part
        self.send_response(206 if rng else 200)
        self.send_header("Content-Type", mimetypes.guess_type(path.name)[0] or "application/octet-stream")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if rng:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        try:
            with open(path, "rb") as f:
                f.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = f.read(min(1 << 20, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (ConnectionError, OSError):
            pass            # the player jumped elsewhere and dropped this request

    def log_message(self, *a):
        pass


# --- what the page sees of a Transcript -------------------------------------------------------------------------

def _diff(old, new):
    a, b = old.split(), new.split()
    out = []
    for op, a1, a2, b1, b2 in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
        if op == "equal":
            out.append(["eq", " ".join(a[a1:a2])])
        else:
            if a2 > a1:
                out.append(["del", " ".join(a[a1:a2])])
            if b2 > b1:
                out.append(["ins", " ".join(b[b1:b2])])
    return out


def _track(t):
    """The sound track a Transcript was made from, or None when it is the first one."""
    n = t.get("options", {}).get("track")
    return n if isinstance(n, int) and n > 1 else None


def view(t, s):
    order = list(t["speakers"])
    sugg_for = {g["line"]: g for g in t["suggestions"] if g["kind"] == "text"}
    lines = []
    for line in t["lines"]:
        g = sugg_for.get(line["id"])
        stale = g and g["base"] != T.text(line)
        lines.append({"id": line["id"], "spk": line["speaker"], "s": T.start(line), "e": T.end(line),
                      "words": [[w["w"], w["s"], w["e"], T.level(w, s)] for w in line["words"]],
                      "marked": T.marked(line, s), "heard": line.get("as_heard"),
                      "sug": None if not g or stale else {"id": g["id"], "diff": _diff(g["base"], g["text"])}})
    starts = {line["id"]: T.start(line) for line in t["lines"]}
    suggs = []
    for g in t["suggestions"]:
        if g["kind"] == "text":
            if g["line"] in starts:
                suggs.append({"id": g["id"], "kind": "text", "line": g["line"], "at": starts[g["line"]],
                              "diff": _diff(g["base"], g["text"])})
        elif g["speaker"] in t["speakers"]:
            suggs.append({"id": g["id"], "kind": "speaker", "speaker": g["speaker"], "name": g["name"],
                          "gender": g.get("gender"), "quote": g.get("quote", ""),
                          "from": T.speaker_name(t, g["speaker"])})
    count = {}
    for line in t["lines"]:
        count[line["speaker"]] = count.get(line["speaker"], 0) + 1
    return {"lines": lines, "suggestions": suggs, "style": t.get("style") or s["style"],
            "language": t.get("language"), "script": T.script_of(t), "hint": t.get("options", {}).get("hint", ""),
            "track": _track(t),
            "speakers": [{"id": k, "name": v["name"], "gender": v.get("gender"), "n": count.get(k, 0),
                          "c": order.index(k) % 8 + 1} for k, v in t["speakers"].items()]}


# --- the bridge the page calls (window.pywebview.api.*) ----------------------------------------------------------

class Api:
    def __init__(self):
        self._window = None
        self._hwnd = 0
        self._maximized = False
        self._normal = None         # its place while it isn't maximized or minimized (a RECT; see _sizing_frame)
        self._media = None          # the open file
        self._t = None              # its Transcript
        self._undo, self._redo = [], []
        # Guards the Transcript, its history and the job's state. config.edit_lock() is only ever taken after it, and
        # the page is never called while holding either: its answer may need them (_emit, _send).
        self._lock = threading.RLock()
        self._worker = self._exporter = None        # the job's thread, and the export's
        self._busy = None           # "transcribe" | "tidy" | None
        self._stop = False          # Cancel was pressed
        self._heard = False         # this job wrote down some words
        self._exporting = False
        self._waiting = None        # a file sent here during a job: opened when it ends
        self._mtime = None          # the Transcript file's time after our own last save
        self._mcp, self._mcp_problem = None, None
        self._page = False          # the page has loaded, so it can save what is typed before the window closes
        self._asked = None          # when the page was told that the window is closing; None once it answered
        self._ending = False        # Windows is shutting down or signing out
        self._quit = False

    # page <- python
    def _emit(self, kind, data=None):
        if not self._window or self._quit:
            return
        try:
            self._window.evaluate_js(f"AC.event({json.dumps(kind)}, {json.dumps(data, ensure_ascii=False)})")
        except Exception:           # the page's trouble: a job must not fail over it
            config.log(f"The page didn't take '{kind}': {traceback.format_exc()}")

    def _send(self, kind, data=None):
        """_emit for a caller that holds a lock or can't wait for the page."""
        threading.Thread(target=self._emit, args=(kind, data), daemon=True).start()

    def _s(self):
        return config.load()

    def _view(self):
        with self._lock:
            return {**view(self._t, self._s()), "undo": bool(self._undo), "redo": bool(self._redo)} if self._t else None

    def _file_time(self, media=None):
        p = T.path_for(media or self._media)
        return p.stat().st_mtime_ns if p.exists() else None

    def _change(self, fn, keep, always=False):
        """fn(the Transcript), then save it; returns the new view. When the Transcript ended up different, keep gets it
        as it was (JSON). When saving fails it goes back to what is on disk, so the page and the file agree.
        always: also without a Transcript, and save even if fn changed nothing in it."""
        with self._lock, config.edit_lock():
            self._sync()
            if self._busy == "transcribe":
                raise Problem("Wait until transcribing has finished.")
            if not self._t and not always:
                raise Problem("Transcribe the file first.")
            before = self._t and json.dumps(self._t)
            try:
                fn(self._t)
            except Exception:
                self._t = before and json.loads(before)     # it may have done half of it
                raise
            changed = json.dumps(self._t) != before
            if not changed and not always:
                return self._view()
            try:
                C.commit(self._media, self._t, self._s())
                self._mtime = self._file_time()
            except Exception as e:
                try:                    # with the change, when only the captions file couldn't be written
                    self._t, self._mtime = T.load(self._media), self._file_time()
                except (Problem, OSError):
                    self._t = before and json.loads(before)
                if before and json.dumps(self._t) != before:
                    keep(before)
                self._send("view", {"view": self._view(), "note": "Not everything was saved. This is what is in the file."})
                if isinstance(e, OSError):
                    raise Problem(f"The transcript couldn't be saved next to the video: {e.strerror or e}. Check that the "
                                  f"folder can be written and the disk isn't full, then try again.") from e
                raise
            if before and changed:
                keep(before)
            return self._view()

    def _keep(self, before):
        self._undo.append(before)
        del self._undo[:-UNDO_STEPS]
        self._redo.clear()

    def _edit(self, fn):
        return self._change(fn, self._keep)

    def _sync(self):
        """Pick up changes made by someone else (an AI through MCP, the CLI) since our last save, or a Transcript they
        made."""
        m = self._media and self._file_time()
        if not m or m == self._mtime:
            return False
        self._t = T.load(self._media)
        self._mtime = m
        self._undo.clear()
        self._redo.clear()
        return True

    def _watch(self):
        while True:
            time.sleep(1.5)
            try:
                with self._lock:
                    changed = self._busy is None and self._sync()
                if changed:
                    self._emit("view", {"view": self._view(), "note": "The transcript was changed outside the window."})
            except Exception:
                pass

    def _job(self, kind, fn):
        def run():
            try:
                fn()
            except Exception as e:
                if self._stop:          # whatever went wrong then: Cancel stops the helper programs in mid-work
                    self._emit("stopped", {"view": self._view(), "note": self._kept()})
                else:
                    if not isinstance(e, Problem):
                        config.log(traceback.format_exc())
                    self._emit("error", {"message": str(e) if isinstance(e, Problem) else f"{type(e).__name__}: {e}",
                                         "force": getattr(e, "force", False), "ae": getattr(e, "ae", False),
                                         "job": self._busy})
            finally:
                with self._lock:
                    kind, self._busy = self._busy, None
                    waiting, self._waiting = self._waiting, None
                self._emit("idle", {"job": kind})
                self._flash()
                if waiting:
                    self._emit("open", waiting)
        with self._lock:
            if self._busy:
                raise Problem("Something is already running.")
            self._busy, self._stop, self._heard = kind, False, False
            self._worker = threading.Thread(target=run, daemon=True)
            self._worker.start()

    def _kept(self):
        """What a stopped job leaves."""
        if self._busy == "tidy":
            return "The transcript is kept. The Tidy-up made no Suggestions."
        if self._heard:
            return "What was heard so far is kept. Transcribe again with the same settings to go on from there."
        return "The transcript stays as it was." if self._t else "Nothing was heard yet."

    def _progress(self, label):
        def on(kind, data):
            if self._stop:
                raise Stop()
            self._heard |= kind == "words"
            if kind in ("words", "progress", "stage", "note", "warning", "info"):
                self._emit(kind, data if kind != "stage" else {"label": label, "stage": data})
        return on

    # start-up and files
    def init(self):
        self._page = True
        s = self._s()
        recent = []
        for r in s["recent"]:
            p = Path(r)
            if p.exists():
                recent.append({"path": r, "name": p.name, "dir": str(p.parent),
                               "has": T.path_for(p).exists(), "audio": p.suffix.lower() in (
                                   ".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".wma", ".aiff", ".amr")})
        return {"settings": mcpserver.shown(s), "recent": recent,
                "whisper": [m.name for m in config.whisper_models(s)],
                "llms": [{"name": m.name, "gb": round(m.stat().st_size / 2**30, 1)} for m in config.llm_models(s)],
                "ae_panel": panels.ae_state(), "styles": list(C.styles()), "motion_in": C.MOTION_IN, "motion_during": C.MOTION_DURING,
                "runtimes": config.status(s), "mcp": self._mcp, "mcp_problem": self._mcp_problem,
                "warnings": config.take_warnings()}

    def pick_file(self):
        r = self._window.create_file_dialog(webview.FileDialog.OPEN, file_types=VIDEO_TYPES)
        return r[0] if r else None

    def pick_folder(self):
        r = self._window.create_file_dialog(webview.FileDialog.FOLDER)
        return r[0] if r else None

    def pick_model(self):
        r = self._window.create_file_dialog(webview.FileDialog.OPEN, file_types=("GGUF model (*.gguf)", "All files (*.*)"))
        return r[0] if r else None

    def open(self, path):
        if self._busy:
            raise Problem("Wait until the current job has finished.")
        media = Path(path).resolve()
        if not media.exists():
            raise Problem(f"Not found: {media}")
        s = self._s()
        info = M.info(s, media)
        if not info["audio"]:
            raise Problem("This file has no sound to transcribe.")
        t = problem = None
        with self._lock:
            if self._busy:
                raise Problem("Wait until the current job has finished.")
            mtime = self._file_time(media)
            if mtime:
                try:
                    t = T.load(media)
                except Problem as e:        # damaged, from a newer AutoCaption, or it belongs to a same-named file
                    problem = str(e)
            v = t and {**view(t, s), "undo": False, "redo": False}
            # only now that nothing can fail: the page stays on the old file then, and its edits must go there
            self._media, self._t, self._undo, self._redo, self._mtime = media, t, [], [], mtime
        config.remember(media)
        return {"path": str(media), "name": media.name, "stem": media.stem, "ext": media.suffix.lower(),
                "duration": info["duration"], "video": bool(info["video"]), "tracks": info["tracks"],
                "playable": M.playable(info), "view": v, "problem": problem}

    def play_url(self, failed=False):
        """The address the player loads: the file itself, or its Preview copy (made now if needed, or if the player
        failed on the file itself), with the sound track the Transcript was made from."""
        t = self._t
        path, _ = M.preview(self._s(), self._media, failed, t and _track(t))
        key = f"{len(_Media.files)}{path.suffix}"
        _Media.files[key] = path
        return f"http://127.0.0.1:{self._media_port}/{_Media.token}/{quote(key)}"

    def open_external(self, path):
        """A second start of the app, or the After Effects panel's Open in AutoCaption: bring the window up, with this
        file if there is one. Doesn't wait for the page: the caller would take that for no answer."""
        if self._hwnd:
            u = ctypes.windll.user32
            if u.IsIconic(self._hwnd):
                u.ShowWindow(self._hwnd, 9)         # SW_RESTORE; to maximized if it was
            u.SetForegroundWindow(self._hwnd)
        if path:
            self._take(str(path))

    def _take(self, path):
        """Open a file that wasn't picked in the page: now, or when the running job has finished."""
        with self._lock:
            busy = self._busy
            if busy:
                self._waiting = path
        if busy:
            self._send("note", f"{Path(path).name} opens when the current job has finished.")
        else:
            self._send("open", path)

    # transcribing and tidying
    def transcribe(self, opts, tidy_after, force=False, close_ae=False):
        media = self._media
        if not media:
            raise Problem("Open a file first.")
        if opts.get("model"):       # the usual choice next time
            with config.edit_lock():
                s = self._s()
                s["whisper_model"] = opts["model"]
                config.save(s)

        def work():
            with self._lock:
                try:
                    self._sync()
                except Problem:
                    pass            # damaged: transcribe.run sets it aside
            t = transcribe.run(media, opts, self._progress("Transcribing"), force)
            with self._lock:
                if self._t:
                    self._keep(json.dumps(self._t))     # Ctrl+Z brings the old transcript back
                self._t, self._mtime = t, self._file_time()
                if tidy_after:
                    self._busy = "tidy"                 # from here on the transcript can be edited
            self._emit("transcribed", self._view())
            if tidy_after:
                self._tidy_work(force)
        self._job("transcribe", lambda: self._without_ae(close_ae, work))

    def tidy(self, force=False, close_ae=False):
        if not self._t:
            raise Problem("Transcribe the file first.")

        self._job("tidy", lambda: self._without_ae(close_ae, lambda: self._tidy_work(force)))

    def _without_ae(self, close_ae, work):
        """Run a job, closing After Effects first if asked; then say how to get back to it."""
        if not close_ae:
            return work()
        on = self._progress("Closing After Effects")
        panels.close_ae(lambda: on("stage", "Waiting for After Effects to close (save the project if it asks)"))
        try:
            work()
        finally:
            if str(self._media) in self._s()["after_effects"]:
                self._emit("warning", "After Effects was closed. Captions → Add in After Effects reopens the project.")

    def add_in_ae(self):
        if self._busy:
            raise Problem("Wait until the current job has finished.")
        if panels.add_in_ae(self._media):
            return "Adding the captions in After Effects"
        return "Starting After Effects; the captions go in once the project has opened"

    def _tidy_work(self, force=False):
        with self._lock:
            t = copy.deepcopy(self._t)
        made = tidy.suggest(t, force=force, on_event=self._progress("Tidying up"))

        def merge(now):
            if now.get("transcribed") != t.get("transcribed"):      # e.g. "Transcribe again" was undone meanwhile
                raise Problem("The transcript was replaced during the Tidy-up, so its Suggestions were dropped. "
                              "Press Tidy up to run it again.")
            tidy.merge_into(now, made, tidy.kinds_of(True, True))
        self._emit("tidied", {"view": self._edit(merge), "count": len(made)})

    def cancel(self):
        """Stop the job. Its helper programs are stopped too: in the middle of a step it wouldn't notice for minutes."""
        with self._lock:
            if not self._busy:
                return
            self._stop = True
        config.stop_children(self._worker.ident)

    # editing
    def set_text(self, line, text):
        return self._edit(lambda t: T.set_text(t, line, text))

    def split(self, line, at):
        return self._edit(lambda t: T.split(t, line, at))

    def merge(self, line):
        return self._edit(lambda t: T.merge(t, line))

    def confirm(self, line):
        return self._edit(lambda t: T.confirm(t, line))

    def assign(self, lines, sid):
        def fn(t):
            ids = {line["id"] for line in t["lines"]}.intersection(lines)       # some may be gone since they were picked
            if ids:
                T.assign(t, ids, T.add_speaker(t) if sid == "new" else sid)
        return self._edit(fn)

    def rename(self, sid, name):
        return self._edit(lambda t: T.rename(t, sid, name))

    def merge_speakers(self, src, dst):
        return self._edit(lambda t: T.merge_speakers(t, src, dst))

    def to_script(self, to):
        return self._edit(lambda t: T.to_script(t, to))

    def accept(self, gid):
        return self._edit(lambda t: T.accept(t, gid))

    def reject(self, gid):
        return self._edit(lambda t: T.reject(t, gid))

    def accept_all(self):
        return self._edit(lambda t: [T.accept(t, g["id"]) for g in list(t["suggestions"])])

    def reject_all(self):
        return self._edit(lambda t: t.update(suggestions=[]))

    def replace(self, find, repl, match_case=False):
        counts = {}
        v = self._edit(lambda t: counts.update(T.replace_all(t, find, repl, match_case)))
        return {"view": v, **counts}

    def undo(self):
        return self._step(self._undo, self._redo)

    def redo(self):
        return self._step(self._redo, self._undo)

    def _step(self, src, dst):
        with self._lock, config.edit_lock():
            self._sync()            # an outside change empties the undo history, so it can't be undone over
            if not src or self._busy == "transcribe":
                return self._view()

            def keep(before):
                src.pop()
                dst.append(before)

            def back(now):
                then = json.loads(src[-1])
                if then.get("transcribed") == now.get("transcribed"):       # else that Transcript had a style of its own
                    then["style"] = now.get("style")        # picking one is no step, so a step must not take it back
                self._t = then
            left = len(src)
            v = self._change(back, keep)
            if len(src) < left:
                return v
            src.pop()               # it changed nothing (only the style differed): on to the next, or it would stay stuck
            return self._step(src, dst)

    def backups(self):
        return T.backups(self._media) if self._media else []

    def restore(self, name):
        with self._lock, config.edit_lock():
            try:
                self._sync()
            except Problem:
                self._mtime = self._file_time()         # damaged: T.restore sets it aside
            return self._change(lambda t: setattr(self, "_t", T.restore(self._media, name)), self._keep, always=True)

    # export, styles, settings
    def export(self, kinds):
        """Write the outputs on a thread of its own, also while a Tidy-up runs."""
        with self._lock:
            if self._exporting:
                raise Problem("An export is already running.")
            if self._busy == "transcribe":
                raise Problem("Wait until transcribing has finished.")
            self._sync()
            if not self._t:
                raise Problem("Transcribe the file first.")
            with config.edit_lock():
                s = self._s()
                s["export"] = {k: k in kinds for k in E.KINDS}
                config.save(s)
            media, t = self._media, copy.deepcopy(self._t)
            self._exporting = True

        def run():
            try:
                done = "exported", [str(p) for p in E.run(media, t, s, kinds)]
            except Exception as e:
                if not isinstance(e, Problem):
                    config.log(traceback.format_exc())
                done = "export_failed", str(e) if isinstance(e, Problem) else f"{type(e).__name__}: {e}"
            finally:
                self._exporting = False
            self._emit(*done)
            self._flash()
        self._exporter = threading.Thread(target=run, daemon=True)
        self._exporter.start()

    def style(self, name):
        return C.style(name)

    def save_style(self, name, st, cutting):
        with self._lock, config.edit_lock():
            C.save_style(name, st)
            s = self._s()
            s["captions"] = {**s["captions"], **cutting}
            config.save(s)
            self._sync()
            if self._t and self._busy != "transcribe":
                # saved even if it had this style: video.captions.json gets the style's changes and the cutting
                self._change(lambda t: t.update(style=name), lambda before: None, always=True)

    def sample_rows(self, cutting):
        """The rows of one of this file's Captions, for the style preview."""
        with self._lock:
            return C.sample_rows(self._t, {**self._s()["captions"], **cutting}) if self._t else []

    def save_settings(self, values):
        with config.edit_lock():
            s = self._s()
            for k, v in values.items():
                if k == "extra_models":
                    s[k] = s[k] + [v]
                else:
                    C.set_value(s, k, v)
            config.save(s)
        return self.init()

    def cache(self, clear=False):
        if clear:
            if self._busy or self._exporting:
                raise Problem("Wait until the current job has finished.")
            with config.job_lock("Clearing the cache"):     # a job of an AI or the CLI needs its files too
                M.clear_cache()
        return round(M.cache_size() / 2**30, 2)

    def install_ae(self):
        return [str(d) for d in panels.install_ae()]

    def set_dark(self, dark):
        """The window frame follows the app's theme; its top strip matches the top bar (--surface)."""
        _dwm(self._hwnd, 20, 1 if dark else 0)
        _dwm(self._hwnd, 35, 0x25211F if dark else 0xFFFFFF)     # DWMWA_CAPTION_COLOR, 0xBBGGRR

    # The page draws the title bar; these drive the frameless window behind it.
    def win_min(self):
        self._window.minimize()

    def win_max(self):
        # Windows' own restore: WinForms' would lose the sizing frame it doesn't know about and shrink the window
        ctypes.windll.user32.ShowWindow(self._hwnd, 9 if self._maximized else 3)    # SW_RESTORE / SW_MAXIMIZE

    def close_seen(self):
        """The page got 'close' and deals with it, also when the user then keeps working."""
        self._asked = None

    def win_close(self, force=False):
        """The page has saved what was typed: close the window, unless a job runs ({"busy": which}; "job" is one an AI
        started here)."""
        self._asked = None
        busy = self._busy or ("job" if config.JOB else "export" if self._exporting else None)
        if busy and not force:
            return {"busy": busy}
        self._quit = True
        self._window.destroy()

    def _closing(self):
        """Windows' own ways to close (Alt+F4, the taskbar) go through the page too: it saves what is typed, asks about
        a running job and calls win_close. False keeps the window open. Runs on the window's thread."""
        if self._page and not self._quit:
            if self._ending:            # Windows won't wait for an answer
                self._send("close")
            elif self._asked is None or time.monotonic() - self._asked < 5:     # after that the page is taken for dead
                if self._asked is None:
                    self._asked = time.monotonic()
                    self._send("close")
                return False
        r = self._normal
        if r and r.right > r.left:
            try:
                with config.edit_lock():
                    s = self._s()
                    s["window"] = {"x": r.left, "y": r.top, "w": r.right - r.left, "h": r.bottom - r.top,
                                   "max": self._maximized}
                    config.save(s)
            except Exception:
                config.log(f"The window's place wasn't saved: {traceback.format_exc()}")
        return True

    def _flash(self):
        """Flash the taskbar button when something has finished behind another window."""
        if self._hwnd and not self._quit and ctypes.windll.user32.GetForegroundWindow() != self._hwnd:
            f = _Flash(ctypes.sizeof(_Flash), self._hwnd, 2, 3, 0)      # FLASHW_TRAY, three times; it stays lit
            ctypes.windll.user32.FlashWindowEx(ctypes.byref(f))


class _Flash(ctypes.Structure):             # FLASHWINFO
    _fields_ = [("cbSize", wintypes.UINT), ("hwnd", wintypes.HWND), ("dwFlags", wintypes.DWORD),
                ("uCount", wintypes.UINT), ("dwTimeout", wintypes.DWORD)]


def _dwm(hwnd, attr, value):
    if hwnd:
        v = ctypes.c_int(value)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), ctypes.sizeof(v))


def _sizing_frame(hwnd, ending):
    """Give the frameless window Windows' sizing frame (native resize, snapping) but only a 4 px strip of its top
    border, in the top bar's colour (set_dark). The page can't host the top edge itself: WebView2 keeps the mouse.
    ending(True) is called when Windows is about to shut down or sign out, ending(False) if it didn't after all.
    Returns the callback to keep alive, and the RECT that follows the window's normal place."""
    u = ctypes.windll.user32
    proc_t = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    u.CallWindowProcW.restype = ctypes.c_ssize_t
    u.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    u.SetWindowLongPtrW.restype = ctypes.c_void_p
    u.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
    u.GetWindowLongPtrW.restype = ctypes.c_void_p
    u.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    old = None
    normal, state, restoring = wintypes.RECT(), [0], [False]

    class WINDOWPOS(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("after", wintypes.HWND), ("x", ctypes.c_int), ("y", ctypes.c_int),
                    ("cx", ctypes.c_int), ("cy", ctypes.c_int), ("flags", wintypes.UINT)]

    def proc(h, msg, wp, lp):
        if msg == 0x0083 and wp:                    # WM_NCCALCSIZE
            if u.IsZoomed(h):
                return 0                            # maximized: all of it is page
            rect = ctypes.cast(lp, ctypes.POINTER(wintypes.RECT))[0]
            top = rect.top
            r = u.CallWindowProcW(old, h, msg, wp, lp)
            rect.top = top + u.GetDpiForWindow(h) * 4 // 96
            return r
        if msg == 0x0011 or msg == 0x0016:          # WM_QUERYENDSESSION, WM_ENDSESSION (wp: it really ends)
            ending(msg == 0x0011 or bool(wp))
        if msg == 0x0005:                           # WM_SIZE
            state[0] = wp
        elif msg == 0x0047 and not u.IsZoomed(h) and not u.IsIconic(h):     # WM_WINDOWPOSCHANGED
            if state[0] in (1, 2):
                # back from minimized/maximized: WinForms re-sizes the window to its old client size here,
                # not knowing about the frame; hold the size while it does
                restoring[0] = True
                try:
                    return u.CallWindowProcW(old, h, msg, wp, lp)
                finally:
                    restoring[0] = False
            u.GetWindowRect(h, ctypes.byref(normal))
        elif msg == 0x0046 and restoring[0] and normal.right > normal.left:  # WM_WINDOWPOSCHANGING
            p = ctypes.cast(lp, ctypes.POINTER(WINDOWPOS))[0]
            p.cx, p.cy = normal.right - normal.left, normal.bottom - normal.top
        return u.CallWindowProcW(old, h, msg, wp, lp)
    cb = proc_t(proc)
    old = u.SetWindowLongPtrW(hwnd, -4, ctypes.cast(cb, ctypes.c_void_p))          # GWLP_WNDPROC
    u.SetWindowLongPtrW(hwnd, -16, u.GetWindowLongPtrW(hwnd, -16) | 0x00070000)    # THICKFRAME, MIN/MAXIMIZEBOX
    u.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0027)                                    # FRAMECHANGED, no move/size
    return cb, normal


def _fit_maximized(form):
    """A frameless window maximizes over the taskbar unless told the work area of its screen."""
    from System import Func, Type
    from System.Drawing import Rectangle
    from System.Windows.Forms import Screen

    def fit():
        sc = Screen.FromHandle(form.Handle)
        wa, b = sc.WorkingArea, sc.Bounds
        form.MaximizedBounds = Rectangle(wa.X - b.X, wa.Y - b.Y, wa.Width, wa.Height)
    form.Invoke(Func[Type](fit))


def _native_drag_regions():
    """Let CSS `app-region: drag` act as a real title bar (move, snap, double-click, system menu).
    shortcut: wraps pywebview's private EdgeChrome.on_webview_ready; re-check after a pywebview upgrade."""
    from webview.platforms import edgechromium
    ready = edgechromium.EdgeChrome.on_webview_ready

    def on_ready(self, sender, args):
        if args.IsSuccess:
            sender.CoreWebView2.Settings.IsNonClientRegionSupportEnabled = True
        else:
            _failed_start(args.InitializationException.Message)     # the window would stay empty
        ready(self, sender, args)
    edgechromium.EdgeChrome.on_webview_ready = on_ready


def _on_drop(api, e):
    files = (e.get("dataTransfer") or {}).get("files") or []
    if files and files[0].get("pywebviewFullPath"):
        api._take(files[0]["pywebviewFullPath"])


# --- starting ---------------------------------------------------------------------------------------------------

def _failed_start(why):
    config.log(f"The window didn't start: {why}")
    ctypes.windll.user32.MessageBoxW(None, f"AutoCaption couldn't start.\n\n{why}\n\nDetails: {config.DATA / 'autocaption.log'}",
                                     "AutoCaption", 0x10010)        # MB_ICONERROR, MB_SETFOREGROUND


def _only_window(path):
    """One window per user: returns the pipe on which it takes files from later starts, or None when another window
    has it. That one got this file, or just came to the front. (Not through the MCP port: it may be taken or off.)"""
    name = rf"\\.\pipe\AutoCaption-{hashlib.sha1(str(config.DATA).lower().encode()).hexdigest()[:16]}"
    for _ in range(40):
        try:
            return Listener(name, "AF_PIPE")
        except PermissionError:
            pass
        ctypes.windll.user32.AllowSetForegroundWindow(-1)   # only the program the user started may come to the front
        try:
            with Client(name, "AF_PIPE") as c:
                c.send_bytes(json.dumps(path or "").encode())
                if c.poll(5) and c.recv_bytes() == b"ok":
                    return None
        except (OSError, EOFError):
            pass                    # that window is just closing: this one takes over
        time.sleep(0.25)
    raise Problem("AutoCaption is already open but doesn't answer. Close it (or end it in Task Manager) and start it again.")


def _take_starts(api, pipe):
    while not api._quit:
        try:
            with pipe.accept() as c:
                path = json.loads(c.recv_bytes(1 << 16))
                if api._quit:
                    return
                c.send_bytes(b"ok")
                try:
                    c.poll(2)       # until the other side has read it: closing now would throw it away
                except OSError:
                    pass            # it has read it and is gone already
            api.open_external(path)
        except Exception as e:
            config.log(f"A second start couldn't be answered: {type(e).__name__}: {e}")
            time.sleep(1)


def _mcp_server(api):
    """MCP for AIs, and "open this file" for the After Effects panel, at the mcp_port setting. Returns the server, not
    serving yet, or None with api._mcp_problem saying why there is none."""
    port = config.load()["mcp_port"]
    if not isinstance(port, int) or not 0 < port < 65536:
        api._mcp_problem = f"Not running: mcp_port in the settings is {port!r}, not a number from 1 to 65535"
        return None
    key = mcpserver.make_key()
    try:
        server = mcpserver.Server(port)
    except OSError:
        api._mcp_problem = f"Not running: port {port} is in use"
        return None
    server.open_handler = api.open_external
    api._mcp = mcpserver.address(port, key)
    return server


def _place(saved, areas, scale):
    """(x, y, w, h) the window opens at, in pixels: where it was last closed when that still fits a screen, else its
    usual size (the screen's when that is smaller) in the middle of the first one. areas: the screens without their
    taskbars, as (x, y, w, h). scale: Windows' display scaling."""
    edge = round(8 * scale)         # the sizing frame can't be seen, and hangs over the edge of a snapped window
    try:
        x, y, w, h = (int(saved[k]) for k in "xywh")
    except (TypeError, KeyError, ValueError):
        w = h = 0
    for ax, ay, aw, ah in areas:
        if 0 < w <= aw + 2 * edge and 0 < h <= ah + edge and ax < x + w // 2 < ax + aw and ay - edge <= y < ay + ah:
            return min(max(x, ax - edge), ax + aw + edge - w), min(max(y, ay), ay + ah + edge - h), w, h
    ax, ay, aw, ah = areas[0]
    w, h = min(round(1360 * scale), aw), min(round(880 * scale), ah)
    return ax + (aw - w) // 2, ay + (ah - h) // 2, w, h


class _ToLog(logging.Handler):
    """pywebview catches the errors of our own functions and only prints them; without a console that is nowhere."""
    def emit(self, record):
        text = self.format(record)
        if "config.Problem: " not in text:      # a Problem is a message for the user, and the page shows it
            config.log(text)


def main(path=None):
    config.log_crashes()
    try:
        path = path and str(Path(path).resolve())
        pipe = _only_window(path)
        if pipe:
            _open_window(path, pipe)
    except Exception as e:
        config.log(traceback.format_exc())
        _failed_start(str(e) if isinstance(e, Problem) else f"{type(e).__name__}: {e}")
        raise SystemExit(1)


def _open_window(path, pipe):
    if webview is None:
        raise Problem("The Python package pywebview is missing. Install it with: py -3.14 -m pip install pywebview")
    logging.getLogger("pywebview").addHandler(_ToLog(logging.ERROR))
    _native_drag_regions()
    # its own taskbar button and icon, not grouped under Python's
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("AutoCaption")
    # as pywebview does itself later: sizes and places are real pixels from here on, and it multiplies what it is given
    # by the scaling
    ctypes.windll.user32.SetProcessDPIAware()
    scale = ctypes.windll.user32.GetDpiForSystem() / 96
    saved = config.load()["window"]
    screens = sorted(webview.screens, key=lambda sc: (sc.x, sc.y) != (0, 0))       # the main one first
    if webview.renderer != "edgechromium":
        raise Problem("Microsoft Edge WebView2 Runtime is missing. Install it from "
                      "https://developer.microsoft.com/microsoft-edge/webview2/ and start AutoCaption again.")
    x, y, w, h = _place(saved, [(sc.frame.X, sc.frame.Y, sc.frame.Width, sc.frame.Height) for sc in screens], scale)
    api = Api()
    media_srv = ThreadingHTTPServer(("127.0.0.1", 0), _Media)
    api._media_port = media_srv.server_address[1]
    mcp = _mcp_server(api)
    win = webview.create_window("AutoCaption", url=str(UI / "index.html"), js_api=api, x=x / scale, y=y / scale,
                                width=w / scale, height=h / scale, min_size=(min(1000, w / scale), min(640, h / scale)),
                                background_color="#17181B", frameless=True, easy_drag=False)
    api._window = win       # only now can it be given files
    for work in (media_srv.serve_forever, api._watch, M.prune, lambda: _take_starts(api, pipe), mcp and mcp.serve_forever):
        if work:
            threading.Thread(target=work, daemon=True).start()

    def shown():
        hwnd = api._hwnd = win.native.Handle.ToInt64()
        _dwm(hwnd, 33, 2)              # rounded corners
        api._frame, api._normal = _sizing_frame(hwnd, lambda on: setattr(api, "_ending", on))
        _fit_maximized(win.native)
        # again: WinForms took the size of a normal title bar and borders off when it made the window frameless
        ctypes.windll.user32.SetWindowPos(hwnd, 0, x, y, w, h, 0x0014)      # NOZORDER, NOACTIVATE
        if isinstance(saved, dict) and saved.get("max"):
            ctypes.windll.user32.ShowWindow(hwnd, 3)

    def maximized(on):
        api._maximized = on
        api._send("maximized", on)
    win.events.closing += api._closing
    win.events.shown += shown
    win.events.moved += lambda *a: _fit_maximized(win.native)
    win.events.maximized += lambda: maximized(True)
    win.events.restored += lambda: maximized(False)

    def started():
        from webview.dom import DOMEventHandler
        win.dom.document.events.drop += DOMEventHandler(lambda e: _on_drop(api, e), True, True)
        if path:
            api._take(path)
    win.events.loaded += started
    # The window draws and decodes video on the processor: the graphics card is left to Whisper, the text model and
    # After Effects. pywebview's own flags are repeated, as WebView2 may let this variable replace them.
    os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = \
        "--disable-gpu --disable-features=ElasticOverscroll --allow-file-access-from-files"
    webview.start(icon=str(UI / "icon.ico"))
    # Closed. Later starts open their own window, and a stopped job gets a moment to remove its temporary files.
    api._quit = api._stop = True
    pipe.close()
    if mcp:
        mcp.shutdown()
        mcp.server_close()
    media_srv.shutdown()
    media_srv.server_close()
    config.stop_children()
    for work in (api._worker, api._exporter):
        if work:
            work.join(5)
