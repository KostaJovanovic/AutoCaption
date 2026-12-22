"""The website's Python side, run by Pyodide (python.js): the app's own transcript.py, captions.py, export.py and view.py,
behind an Api with the names and answers of gui.Api. The files are in the browser's memory; there is no disk."""
import ast
import copy
import json
import re
import sys
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path
from types import ModuleType

APP, FILES = Path("/app"), Path("/files")
GIVEN = FILES / "given"         # python.js puts the opened file here


# --- a stand-in for autocaption.config, which is made for Windows --------------------------------------------------

class Problem(Exception):
    """An error with a message meant for the user."""
    def __init__(self, message, force=False, ae=False):
        super().__init__(message)


def _defaults():
    """config.DEFAULTS as it is written there, without what only the app can work out (where the models are)."""
    tree = ast.parse((APP / "autocaption/config.py").read_text("utf-8"))
    node = next(n.value for n in tree.body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == "DEFAULTS")
    out = {}
    for k, v in zip(node.keys, node.values):
        try:
            out[k.value] = ast.literal_eval(v)
        except ValueError:
            pass
    return out


def _write_text(path, text):
    Path(path).write_text(text, "utf-8", newline="\r\n")        # as the app writes on Windows


settings = _defaults()
config = ModuleType("autocaption.config")
config.__dict__.update(
    Problem=Problem, DATA=FILES, CACHE=FILES, edit_lock=nullcontext, log=lambda text: None, retry=lambda fn: fn(),
    load=lambda: copy.deepcopy(settings), read_json=lambda path, what: {}, write_text=_write_text,
    write_json=lambda path, data, ascii=False: _write_text(path, json.dumps(data, ensure_ascii=ascii, indent=1)))
sys.modules["autocaption.config"] = config
sys.modules["autocaption.media"] = ModuleType("autocaption.media")
sys.path.insert(0, str(APP))

from autocaption import captions as C, export as E, transcript as T     # noqa: E402
from autocaption.view import UNDO_STEPS, Edits, view                    # noqa: E402

T._claim = lambda media, t: None        # no other video is here, and the Transcript keeps the name of its own


# --- what the page calls -------------------------------------------------------------------------------------------

class Api(Edits):
    def __init__(self):
        self._media = None          # where the video would be: names the files made here
        self._t = None
        self._json = None           # self._t as it was last kept
        self._undo, self._redo = [], []

    def _view(self):
        return {**view(self._t, settings), "undo": bool(self._undo), "redo": bool(self._redo)}

    def _edit(self, fn):
        if not self._t:
            raise Problem("Open a transcript first.")
        before = self._json
        try:
            fn(self._t)
        except Exception:
            self._t = json.loads(before)        # it may have done half of it
            raise
        self._json = json.dumps(self._t)
        if self._json != before:
            self._undo.append(before)
            del self._undo[:-UNDO_STEPS]
            self._redo.clear()
        return self._view()

    def init(self):
        return {"settings": {k: v for k, v in settings.items() if k not in ("recent", "mcp_key")}, "recent": [], "whisper": [],
                "llms": [], "runtimes": [], "styles": list(C.styles()), "warnings": []}

    def open(self, name):
        # "talk.autocaption (1).json": a browser that already had one by that name
        m = re.fullmatch(r"(.+)\.autocaption ?(\(\d+\))?\.json", name, re.IGNORECASE)
        stem = m[1] if m else Path(name).stem
        path = T.path_for(FILES / f"{stem}.video")
        GIVEN.replace(path)
        try:
            t = T.load(FILES / f"{stem}.video")
            view(t, settings)           # the rest of what the page reads
        except Problem as e:
            if not m:
                raise Problem(f"{name} isn't a transcript. That is the file that ends in .autocaption.json.") from None
            raise Problem(str(e).replace("Transcribe again.", "Ask for the file again.")) from None
        except Exception:
            raise Problem(f"{path.name} is damaged and can't be read. Ask for the file again.") from None
        finally:
            path.unlink(missing_ok=True)
        video = Path(t["media"]).name if isinstance(t.get("media"), str) else ""
        if not m and video:
            stem = Path(video).stem
        self._media = FILES / f"{stem}{Path(video).suffix}"
        self._t, self._json, self._undo, self._redo = t, json.dumps(t), [], []
        length = t.get("duration")
        return {"stem": stem, "ext": self._media.suffix.lower(), "media": video, "view": self._view(),
                "duration": length if type(length) in (int, float) else T.end(t["lines"][-1]) if t["lines"] else 0}

    def blank(self, name):
        """A video or audio file without a Transcript, to transcribe here."""
        self._media = FILES / Path(name).name
        self._t = self._json = None
        self._undo, self._redo = [], []
        return {"stem": self._media.stem, "ext": self._media.suffix.lower(), "media": name, "view": None, "duration": 0}

    def _put(self, t):
        """Another Transcript in the place of this one, which Ctrl+Z brings back; or the first one."""
        if self._t:
            return self._edit(lambda now: (now.clear(), now.update(t)))
        self._t, self._json = t, json.dumps(t)
        return self._view()

    def heard(self, words, language, duration):
        """The Transcript of what listen.js heard. It doesn't tell speakers apart."""
        lines, ids = T.build_lines(words, [0] * len(words))
        t = T.new(self._media, lines, ids, {
            "transcribed": datetime.now().isoformat(), "duration": duration, "language": language,
            "model": "whisper-large-v3-turbo (website)", "options": {}, "style": settings["style"]})
        if language == "sr":            # each piece can come in the other alphabet
            T.to_script(t, T.script_of(t))
        return self._put(t)

    def bring_back(self, kept):
        """The changes made to this file earlier, as one step after it. Returns the new view, or None when they can't be
        read. (They went into the browser's storage from here, but are checked like any file.)"""
        path = T.path_for(self._media)
        path.write_text(kept, "utf-8")
        try:
            t = T.load(self._media)
        except Problem:
            return None
        return self._put(t)

    def undo(self):
        return self._step(self._undo, self._redo)

    def redo(self):
        return self._step(self._redo, self._undo)

    def _step(self, src, dst):
        if src:
            dst.append(self._json)
            self._json = src.pop()
            self._t = json.loads(self._json)
        return self._view()

    def save(self):
        T.save(self._media, self._t)
        return self._file(T.path_for(self._media))

    def export(self, kinds):
        settings["export"] = {k: k in kinds for k in E.KINDS}
        return [self._file(p) for p in E.run(self._media, self._t, settings, [k for k in kinds if k in E.SUFFIX])]

    def _file(self, path):
        return {"name": path.name, "text": path.read_bytes().decode("utf-8")}

    def style(self, name):
        return C.style(name)

    def save_settings(self, values):
        for k, v in values.items():
            C.set_value(settings, k, v)
        return self.init()

    def backups(self):
        return []


api = Api()


def call(name, args):
    """One call of the page, both ways as JSON: {"ok": the answer} or {"err": what to tell the user}."""
    try:
        return json.dumps({"ok": getattr(api, name)(*json.loads(args))})
    except Exception as e:
        return json.dumps({"err": str(e) if isinstance(e, Problem) else f"{type(e).__name__}: {e}"})


def now():
    """The Transcript with its changes, as JSON; None when none is open."""
    return api._json
