"""What AutoCaption needs on this PC, and whether it is there. It only looks: nothing is changed, no model is loaded."""
import importlib.metadata
import shutil
import subprocess
import sys
import urllib.request
import winreg
from pathlib import Path

from . import config, mcpserver, panels
from .config import CACHE, DATA, Problem
from .transcribe import LIGHT_MIB

WEBVIEW2 = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
CACHE_GB, DATA_GB = 2, 0.1      # room for an hour's sound and a Preview copy; settings and the log are small

# prints the environment's Python version, then the packages it lacks
PACKAGES = """import sys
from importlib.util import find_spec
def has(name):
    try:
        return find_spec(name)
    except ImportError:
        return None
print(sys.version.split()[0], *[m for m in sys.argv[1:] if not has(m)])"""


def _first_line(*args):
    """The first line a program prints, or None when it can't be started or fails."""
    try:
        p = subprocess.run([str(a) for a in args], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           errors="replace", timeout=60, creationflags=config.NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return p.stdout.splitlines()[0] if p.returncode == 0 and p.stdout.strip() else None


def webview2():
    """The installed version, or None."""
    for root, key in ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node" "\\" + WEBVIEW2),
                      (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\" + WEBVIEW2), (winreg.HKEY_CURRENT_USER, "Software\\" + WEBVIEW2)):
        try:
            with winreg.OpenKey(root, key) as k:
                version = winreg.QueryValueEx(k, "pv")[0]
        except OSError:
            continue
        if version and version != "0.0.0.0":
            return version
    return None


def _is_us(port):
    """Whether it is AutoCaption that answers there (its how-to-connect page needs no key)."""
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"http://127.0.0.1:{port}/", timeout=3) as r:
            return r.read(100).startswith(b"AutoCaption")
    except Exception:       # whatever a program that isn't ours answers with
        return False


def _existing(folder):
    """The folder, or while it isn't made yet, the one it will be made in."""
    return next((p for p in (folder, *folder.parents) if p.exists()), folder)


def checks(s):
    """[{"name", "ok", "needed", "text"}]. text says what was found or, when it isn't ok, what to do. needed: without it
    the window doesn't open or nothing can be transcribed."""
    out = []

    def add(name, ok, found, todo="", needed=True):
        out.append({"name": name, "ok": bool(ok), "needed": needed, "text": found if ok else todo})

    version = sys.version.split()[0]
    add("Python", sys.version_info >= (3, 12), f"{version} ({sys.executable})", f"{version} is too old. Install Python 3.14.")
    try:
        version = importlib.metadata.version("pywebview")
    except importlib.metadata.PackageNotFoundError:
        version = None
    add("pywebview", version, version, "Not installed for this Python. Start AutoCaption.cmd: it offers to install it.")
    version = webview2()
    add("WebView2", version, version, "Not installed. Run setup again to install it.")
    for key, label in (("ffmpeg", "FFmpeg"), ("ffprobe", "ffprobe")):
        line = _first_line(s[key], "-version")
        add(label, line, (line or "").split(" Copyright")[0],
            f"'{s[key]}' doesn't start. Run: winget install Gyan.FFmpeg, then start AutoCaption again.")
    free, problem = config.gpu(LIGHT_MIB, force=True)
    add("Graphics card", not problem, f"{free / 1024:.1f} GB free", problem, needed=False)

    folder = Path(s["models"])
    add("Models folder", folder.is_dir(), str(folder),
        f"Not found: {folder}. The first model downloaded makes it. Another folder: Settings → Models, or autocaption settings "
        "models=<folder>", needed=False)
    speech, text = config.whisper_models(s), config.llm_models(s)
    get = "Download one in the app, Settings → Models, or with: autocaption models --get NAME."
    for name, models, usual, todo, needed in (
            ("Speech models", speech, s["whisper_model"], f"None found. {get} (A model is a "
             "folder with a model.bin and its vocabulary, in faster-whisper format, in the models folder.)", True),
            ("Text models", text, s["llm_model"], f"None found, so there is no Tidy-up. {get} "
             "(A model is a .gguf file in the models folder.)", False)):
        try:
            usual = models and config.find_model(models, usual)
        except Problem:
            todo, usual = f"{len(models)} found, but not the usual one, {usual}. Choose another in the app.", None
        add(name, usual, usual and f"{len(models)} found, {usual.name} is the usual one", todo, needed)

    alone = " Without it, every Line is Speaker 1."
    for key, label, packages, why in (("whisper_python", "Whisper Python", ("faster_whisper", "ctranslate2"), ""),
                                      ("diarize_python", "Speaker Python", ("torch", "pyannote.audio", "av"), alone)):
        path = config.runtime(s, key)
        version, *missing = (_first_line(path, "-c", PACKAGES, *packages) or "").split() or [None]
        add(label, version and not missing, f"{version} ({path})",
            (f"{', '.join(missing)} missing in {path}. Delete that environment and download its model again in Settings → Models."
             if version else f"Doesn't start: {path}. It comes with a model downloaded in Settings → Models, or set it in "
                             "Settings → Runtimes.") + why, needed=not why)
    for r in config.status(s):
        if r["key"] in ("pyannote", "llama_server"):
            add(r["label"], r["found"], r["path"],
                f"Not found: {r['path']}. Download it in Settings → Models, or set it in Settings → Runtimes."
                + (" It comes with a Tidy-up model; nothing else needs it." if r["key"] == "llama_server" else alone), needed=False)

    if panels.ae_folders():
        state = panels.ae_state()
        add("After Effects panel", state == "current", "Installed, this version",
            ("Not installed" if state == "missing" else "Older than this app") + ". Run: autocaption panel install",
            needed=False)
    else:
        add("After Effects panel", True, "After Effects isn't installed here", needed=False)

    port = s["mcp_port"]
    free = mcpserver.port_free(port)
    add("Port for AIs", free or _is_us(port), f"{port} is free" if free else f"AutoCaption answers at {port}",
        f"{port} can't be used, or another program has it: AIs and the After Effects panel can't reach the window. "
        "Choose another one, for example: autocaption settings mcp_port=8766", needed=False)
    port = s["llm_port"]
    add("Port for the Tidy-up", True, f"{port} is free" if mcpserver.port_free(port) else
        f"{port} is in use, so the Tidy-up takes another one", needed=False)

    for name, folder in (("Settings folder", DATA), ("Cache folder", CACHE)):
        add(name, config._can_add_to(_existing(folder)), str(folder),
            f"Can't be written to: {folder}. Give your Windows user the right to change it.")
    drives = {}
    for folder, gb in ((DATA, DATA_GB), (CACHE, CACHE_GB)):
        drive = _existing(folder).resolve().anchor
        drives[drive] = max(gb, drives.get(drive, 0))
    for drive, gb in drives.items():
        free = shutil.disk_usage(drive).free / 2**30
        add(f"Free space on {drive}", free >= gb, f"{free:.1f} GB",
            f"Only {free:.1f} GB. Free up some, at least {gb:g} GB.", needed=False)
    return out
