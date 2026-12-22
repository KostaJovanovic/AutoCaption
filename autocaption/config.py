"""App settings, where the models and runtimes are, the log, the locks and helper programs every job shares, and the
GPU check. Settings, Caption styles and the log are kept per Windows user in DATA; temporary files in CACHE."""
import atexit
import ctypes
import json
import msvcrt
import os
import shutil
import subprocess
import sys
import threading
import time
import traceback
import uuid
from contextlib import contextmanager
from ctypes import wintypes
from datetime import datetime
from pathlib import Path

# Windows looks for a program given by name in the current folder first, which may hold a download with its own ffmpeg.exe
os.environ["NoDefaultCurrentDirectoryInExePath"] = "1"

APP = Path(__file__).resolve().parent.parent
_OWN_DATA = os.environ.get("AUTOCAPTION_DATA")      # another folder instead of the user's (the tests)
DATA = Path(_OWN_DATA or Path(os.environ.get("APPDATA") or Path.home()) / "AutoCaption")
SETTINGS = DATA / "settings.json"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.CreateFileW.restype = _k32.CreateJobObjectW.restype = wintypes.HANDLE
_k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                             wintypes.DWORD, wintypes.HANDLE]
_k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
_k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
_k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
_k32.CloseHandle.argtypes = [wintypes.HANDLE]


def _can_add_to(folder):
    """Whether files and folders can be made in it, asked without making any (os.access doesn't know on Windows)."""
    h = _k32.CreateFileW(str(folder), 2 | 4, 7, None, 3, 0x02000000, None)  # FILE_ADD_FILE | FILE_ADD_SUBDIRECTORY
    if h == wintypes.HANDLE(-1).value:
        return False
    _k32.CloseHandle(h)
    return True


def _cache():
    if _OWN_DATA:
        return DATA / "cache"
    here = APP / "cache"            # first choice: the app is often on a roomier drive than C:
    if _can_add_to(here if here.exists() else APP):
        return here
    return Path(os.environ.get("LOCALAPPDATA") or DATA) / "AutoCaption" / "cache"


CACHE = _cache()

DEFAULTS = {
    "models": str(APP / "models"),
    "extra_models": [],             # single model folders or .gguf files picked with Browse…, anywhere on disk
    "whisper_python": "",           # empty: <models>\runtimes\whisper-venv\Scripts\python.exe
    "diarize_python": "",           # empty: <models>\runtimes\diarize-venv\Scripts\python.exe
    "llama_server": "",             # empty: <models>\runtimes\llama\llama-server.exe (or the profile's build)
    "pyannote": "",                 # empty: <models>\pyannote-community-1
    "profiles": "",                 # a JSON file with tested llama-server settings per model, if there is one
    "ffmpeg": "ffmpeg",
    "ffprobe": "ffprobe",
    "whisper_model": "whisper-large-v3",    # the window saves the one last used here
    "tidy_after": False,            # the window's "Tidy up when done" tick
    "llm_model": "",                # empty: the first text model found
    "llm_port": 8092,
    "mcp_port": 8765,               # the address AIs connect to while the app runs: http://127.0.0.1:8765/mcp
    "mcp_key": "",                  # what they must send with it; made when the address is first served
    "unsure": 0.6,                  # word probability below this: unsure
    "very_unsure": 0.3,             # below this: very unsure (the Line becomes a Marked line)
    "captions": {"max_chars": 42, "max_rows": 2, "max_secs": 6.0, "min_secs": 1.0},
    "export": {"plain": True, "speakers": True, "timed": True, "srt": True, "subtitled": False},
    "style": "Default",
    "theme": "auto",                # auto (follows Windows), light, dark
    "window": None,                 # {"x", "y", "w", "h", "max"} as it was last closed
    "recent": [],
    # video path -> [project, composition id, the path as the panel sent it, the After Effects folder], set by the
    # panel's Open in AutoCaption; older entries have only the first two
    "after_effects": {},
}


class Problem(Exception):
    """An error with a plain message meant for the user (CLI prints it, the GUI shows it). force: the job may be tried
    again with force. ae: After Effects is open and uses the graphics card."""
    def __init__(self, message, force=False, ae=False):
        super().__init__(message)
        self.force, self.ae = force, ae


# --- the log, and messages for the user that come from no one's request ---------------------------------------------

def log(text):
    """Add an entry to autocaption.log. Never raises: it is called where something has already gone wrong."""
    try:
        f = DATA / "autocaption.log"
        DATA.mkdir(parents=True, exist_ok=True)
        if f.exists() and f.stat().st_size > 1_000_000:
            os.replace(f, f.with_suffix(".old.log"))
        with open(f, "a", encoding="utf-8", errors="replace") as out:
            out.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {text}\n")
    except Exception:
        pass


def log_crashes():
    """Errors nobody catches go to the log too: started without a console, they would leave no trace."""
    def main(kind, e, tb):
        log("".join(traceback.format_exception(kind, e, tb)))
        sys.__excepthook__(kind, e, tb)

    def thread(args):
        if args.exc_type is not SystemExit:
            log("".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)))
        threading.__excepthook__(args)
    sys.excepthook, threading.excepthook = main, thread


warnings = []


def take_warnings():
    out, warnings[:] = warnings[:], []
    return out


# --- locks ------------------------------------------------------------------------------------------------------

@contextmanager
def _file_lock(name, wait, problem):
    """Hold CACHE/name against other processes (and other threads: each open file locks for itself). Windows lets go
    of it when a process ends, however it ends."""
    CACHE.mkdir(parents=True, exist_ok=True)
    with open(CACHE / name, "ab", buffering=0) as f:
        until = time.monotonic() + wait
        while True:
            f.seek(0)
            try:
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() >= until:
                    raise Problem(problem) from None
                time.sleep(0.01)
        try:
            yield
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


_editing = threading.RLock()
_depth = 0          # how often the thread that has _editing entered edit_lock()


@contextmanager
def edit_lock():
    """Around every read-change-write of a Transcript, the settings or the Caption styles, so no change is lost to
    another thread or process (the window, the CLI, an AI through MCP). Never held while a model works."""
    global _depth
    busy = "Another AutoCaption window or program is still saving. Try again in a moment."
    if not _editing.acquire(timeout=10):
        raise Problem(busy)
    try:
        if _depth:
            yield
            return
        with _file_lock("edit.lock", 10, busy):
            _depth = 1
            try:
                yield
            finally:
                _depth = 0
    finally:
        _editing.release()


JOB = None          # what this process holds job_lock() for: also a job an AI started through the window's address


@contextmanager
def job_lock(what):
    """Around a whole transcription or Tidy-up: one at a time on this PC. Doesn't wait, and can't be taken twice."""
    global JOB
    with _file_lock("job.lock", 0, "Another AutoCaption job is using the graphics card. Try again when it has finished."):
        log(f"{what} started")
        JOB = what
        try:
            yield
        finally:
            JOB = None


# --- helper programs --------------------------------------------------------------------------------------------

# Started for a job (FFmpeg, the Whisper, speaker and denoise workers, llama-server). Left running, they would keep the
# shared graphics card's memory, so they end with the app, even when the app is killed: Windows closes the Job Object
# then, and with it every program in it.
CHILDREN = []
_children = threading.Lock()
_job = None


class _JobLimits(ctypes.Structure):         # JOBOBJECT_EXTENDED_LIMIT_INFORMATION; only LimitFlags is used
    _fields_ = [("times", ctypes.c_int64 * 2), ("LimitFlags", wintypes.DWORD), ("sizes", ctypes.c_size_t * 2),
                ("processes", wintypes.DWORD), ("affinity", ctypes.c_size_t), ("classes", wintypes.DWORD * 2),
                ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4)]


def spawn(args, **popen_kwargs):
    """Start a helper program that ends with the app. Its standard input is empty unless given (inherited, it would
    eat the messages of `autocaption mcp`)."""
    global _job
    popen_kwargs.setdefault("stdin", subprocess.DEVNULL)
    with _children:             # from the start: a Cancel that comes now must find it
        p = subprocess.Popen(args, creationflags=NO_WINDOW, **popen_kwargs)
        p.owner = threading.get_ident()
        if _job is None:
            _job = _k32.CreateJobObjectW(None, None)
            limits = _JobLimits(LimitFlags=0x2000)                                          # KILL_ON_JOB_CLOSE
            _k32.SetInformationJobObject(_job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
        if not _k32.AssignProcessToJobObject(_job, int(p._handle)) and p.poll() is None:
            log(f"{args[0]} isn't tied to the app: Windows error {ctypes.get_last_error()}")
        CHILDREN[:] = [c for c in CHILDREN if c.poll() is None] + [p]
    return p


def kill(p):
    """Stop a helper program and wait until it is gone, so its files and card memory are free again."""
    try:
        p.kill()
    except PermissionError:
        pass                    # already on its way out
    try:
        p.wait(10)
    except subprocess.TimeoutExpired:
        log(f"{p.args} is still running 10 s after it was stopped")


def stop_children(owner=None):
    """Stop the helper programs that thread started (all of them without an owner)."""
    with _children:
        mine = [p for p in CHILDREN if p.poll() is None and (owner is None or p.owner == owner)]
    for p in mine:
        kill(p)


atexit.register(stop_children)


# --- files ------------------------------------------------------------------------------------------------------

def retry(fn):
    """fn(), tried again for a moment while something else (a virus scanner, a sync program, our own reader) has the
    file open."""
    for left in range(4, -1, -1):
        try:
            return fn()
        except PermissionError:
            if not left:
                raise
            time.sleep(0.05)


def write_text(path, text):
    """Write through a temporary file, so a crash mid-write never leaves half a file."""
    path = Path(path)
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())        # on the disk before it gets the name: a power cut would leave an empty file
        replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def replace(tmp, path):
    retry(lambda: os.replace(tmp, path))


def write_json(path, data, ascii=False):
    write_text(path, json.dumps(data, ensure_ascii=ascii, indent=1))


def read_json(path, what):
    """The dict in one of the app's own files, {} when there is none. A damaged file is moved aside (settings.json ->
    settings.damaged.json) and the user told: `what` is what they lost."""
    def read():
        try:
            data = json.loads(retry(lambda: path.read_text("utf-8-sig")))
        except FileNotFoundError:
            return {}
        if not isinstance(data, dict):
            raise ValueError("not a JSON object")
        return data
    try:
        return read()
    except ValueError:
        pass
    with edit_lock():
        try:
            return read()       # another thread or process moved it aside meanwhile
        except ValueError as e:
            aside = path.with_name(path.stem + ".damaged.json")
            replace(path, aside)
            log(f"{path} is damaged ({e}); kept as {aside.name}")
            warnings.append(f"{what} couldn't be read, so the app starts with the usual ones. The damaged file is kept: {aside}")
            return {}


# --- settings ---------------------------------------------------------------------------------------------------

def _move_in():
    """Settings and Caption styles used to be in the app folder: copy them over the first time."""
    if not (APP / "settings.json").exists() and not (APP / "styles.json").exists():
        return
    with edit_lock():
        for new in (SETTINGS.with_name("styles.json"), SETTINGS):       # settings last: they say it has been done
            old = APP / new.name
            if old.exists() and not new.exists():
                new.parent.mkdir(parents=True, exist_ok=True)
                tmp = new.with_name(new.name + ".tmp")
                shutil.copyfile(old, tmp)
                replace(tmp, new)


def load():
    if not _OWN_DATA and not SETTINGS.exists() and not SETTINGS.with_name("settings.damaged.json").exists():
        _move_in()
    s = json.loads(json.dumps(DEFAULTS))
    for k, v in read_json(SETTINGS, "The settings").items():
        s[k] = {**s[k], **v} if isinstance(s.get(k), dict) and isinstance(v, dict) else v
    return s


def save(s):
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    write_json(SETTINGS, s)


def remember(media):
    """Put a file first in the recent list. Reads the settings fresh: a caller's copy may be minutes old (a long
    transcription), and saving it would undo changes made meanwhile. Never fails: the list isn't worth an opened file or
    a finished transcription."""
    media = str(Path(media).resolve())
    try:
        with edit_lock():
            s = load()
            s["recent"] = [media] + [r for r in s["recent"] if r != media][:19]
            save(s)
    except (OSError, Problem) as e:
        log(f"The recent list wasn't saved: {e}")


# --- models and runtimes ----------------------------------------------------------------------------------------

def runtime(s, key):
    """Path of a runtime: the setting if given, else its usual place in the models folder."""
    if s.get(key):
        return Path(s[key])
    m = Path(s["models"])
    return {
        "whisper_python": m / "runtimes" / "whisper-venv" / "Scripts" / "python.exe",
        "diarize_python": m / "runtimes" / "diarize-venv" / "Scripts" / "python.exe",
        "llama_server": m / "runtimes" / "llama" / "llama-server.exe",
        "pyannote": m / "pyannote-community-1",
    }[key]


def status(s):
    """The programs and the speaker model the jobs need, and whether each one is there."""
    out = []
    for key, label in (("whisper_python", "Whisper Python"), ("diarize_python", "Speaker Python"),
                       ("llama_server", "llama-server"), ("pyannote", "Speaker model")):
        p = runtime(s, key)
        out.append({"key": key, "label": label, "path": str(p), "found": p.exists()})
    ffmpeg = shutil.which(s["ffmpeg"])
    return out + [{"key": "ffmpeg", "label": "FFmpeg", "path": ffmpeg or s["ffmpeg"], "found": bool(ffmpeg)}]


def _candidates(s):
    m = Path(s["models"])
    found = list(m.iterdir()) if m.is_dir() else []
    return found + [Path(p) for p in s["extra_models"]]


def whisper_models(s):
    """faster-whisper model folders: a model.bin with its vocabulary."""
    return sorted({p.resolve() for p in _candidates(s) if p.is_dir() and (p / "model.bin").exists()
                   and any((p / v).exists() for v in ("vocabulary.json", "vocabulary.txt", "tokenizer.json"))},
                  key=lambda p: p.name.lower())


def llm_models(s):
    """Text models for llama-server (.gguf), without the vision projectors."""
    files = []
    for p in _candidates(s):
        files += [p] if p.suffix.lower() == ".gguf" else []
    return sorted({p.resolve() for p in files if not p.name.lower().startswith("mmproj")}, key=lambda p: p.name.lower())


def find_model(models, name):
    """A model by folder/file name or full path; without a name, the first one."""
    if not name:
        if models:
            return models[0]
        raise Problem("No model found. Download one in Settings → Models, or check the models folder there.")
    p = Path(name)
    if p.exists():
        return p.resolve()
    for m in models:
        if m.name.lower() == name.lower():
            return m
    raise Problem(f"Model not found: {name}. Download or pick one in Settings → Models, or check the models folder there.")


def gpu(need_mib, force=False):
    """Checks the graphics card, which other programs use too: no NVIDIA card, a text model already on it, or too little
    free memory stops the job unless forced. Returns (free MiB, what is wrong or None)."""
    problem, ae, free = None, False, 0
    try:
        used, total = map(int, subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"], stdin=subprocess.DEVNULL,
            capture_output=True, text=True, creationflags=NO_WINDOW).stdout.split("\n")[0].split(","))
        free = total - used
        apps = subprocess.run(["nvidia-smi", "--query-compute-apps=process_name", "--format=csv,noheader"],
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, creationflags=NO_WINDOW).stdout
    except (OSError, ValueError):
        problem = "No NVIDIA graphics card found; the processor would do this very slowly."
    else:
        if "llama-server" in apps:
            problem = "Another text model (llama-server) is already on the graphics card. Close it and try again."
        elif free < need_mib:
            problem = f"The graphics card has {free / 1024:.1f} GB free; this needs about {need_mib / 1024:.1f} GB."
            from .panels import ae_pids
            ae = bool(ae_pids())
            problem += " After Effects is open and uses it too." if ae else " Close other programs that use it and try again."
    if problem and not force:
        raise Problem(problem, force=True, ae=ae)
    return free, problem
