"""Editor panels. After Effects: the ScriptUI panel copied (once, with admin rights) into each installed After
Effects' ScriptUI Panels folder, so it shows in Window > AutoCaption.jsx. Premiere Pro and DaVinci Resolve come later;
they will read the same video.captions.json (docs/adr/0002)."""
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from . import config
from .config import APP, CACHE, NO_WINDOW, Problem

ADOBE = Path(os.environ.get("ProgramW6432") or os.environ.get("ProgramFiles") or r"C:\Program Files") / "Adobe"


def ae_folders():
    return sorted(ADOBE.glob("Adobe After Effects */Support Files/Scripts/ScriptUI Panels"))


def _panel():
    """The panel's script with this app's folder filled in."""
    return (APP / "ae" / "AutoCaption.jsx").read_text("utf-8").replace("__APP__", json.dumps(str(APP))[1:-1])


def _build():
    """Write the panel's script to the cache; returns its path."""
    CACHE.mkdir(parents=True, exist_ok=True)
    built = CACHE / "AutoCaption.jsx"
    built.write_text(_panel(), "utf-8")
    return built


def _current(copy):
    return copy.exists() and copy.read_text("utf-8", "replace") == _panel()


def ae_state():
    """"missing", "old" or "current": whether every After Effects has this version of the panel."""
    copies = [d / "AutoCaption.jsx" for d in ae_folders()]
    if not any(p.exists() for p in copies):
        return "missing"
    return "current" if all(_current(p) for p in copies) else "old"


def install_ae():
    """Copy the panel (with this app's folder filled in) into every After Effects found that doesn't have this version
    yet. Returns all the folders."""
    targets = ae_folders()
    if not targets:
        raise Problem(f"No After Effects found in {ADOBE}.")
    built = _build()
    needs_admin = []
    for d in targets:
        if _current(d / built.name):
            continue
        try:
            shutil.copyfile(built, d / built.name)
        except PermissionError:
            needs_admin.append(d)
    if needs_admin:
        # Program Files is admin-only: one elevated copy (Windows asks for permission once). The command goes through
        # the environment, so an apostrophe in a folder's name can't end PowerShell's quotes
        copies = " & ".join(f'copy /y "{built}" "{d / built.name}"' for d in needs_admin)
        ps = "Start-Process cmd -Verb RunAs -Wait -WindowStyle Hidden -ArgumentList $env:AUTOCAPTION_COPY"
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], env={**os.environ, "AUTOCAPTION_COPY": f"/c {copies}"})
        missing = [d for d in needs_admin if not _current(d / built.name)]
        if missing:
            raise Problem("The panel wasn't copied (the admin prompt was declined?): " + ", ".join(map(str, missing)))
    return targets


# After Effects and the text model don't both fit on the graphics card. The panel's Open in AutoCaption remembers where each
# video sits (project and composition), so After Effects can be closed while the model works, and the captions
# added there again with one click from the app.

def remember_place(media, *place):
    """place: project, composition id, the video's path as the panel sent it, After Effects' folder (older panels don't
    send it). Without a place (the project isn't saved), an earlier one no longer counts."""
    with config.edit_lock():
        s = config.load()
        places = s["after_effects"]
        places.pop(str(media), None)
        if place:
            places[str(media)] = list(place)
        s["after_effects"] = dict(list(places.items())[-50:])
        config.save(s)


def ae_pids():
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq AfterFX.exe", "/FO", "CSV", "/NH"],
                         capture_output=True, text=True, errors="replace",      # "none found" is in Windows' language
                         creationflags=NO_WINDOW).stdout
    return [int(line.split('","')[1]) for line in out.splitlines() if line.startswith('"')]


def close_ae(tick):
    """Ask After Effects to close as if its X were clicked (it asks to save first), and wait until it has.
    tick() runs every second meanwhile; raising from it stops the wait."""
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    pids = set(ae_pids())

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        pid = wintypes.DWORD()
        u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in pids and u.IsWindowVisible(hwnd) and not u.GetWindow(hwnd, 4):     # 4: GW_OWNER; main window only
            u.PostMessageW(hwnd, 0x0010, 0, 0)                                             # WM_CLOSE
        return True
    u.EnumWindows(each, 0)
    while ae_pids():
        tick()
        time.sleep(1)
    time.sleep(2)           # the card's memory is handed back a moment after the process ends


def add_in_ae(media):
    """Open the video's project in After Effects (starting it if needed) and build the captions on its layer."""
    place = config.load()["after_effects"].get(str(media))
    if not place:
        raise Problem("After Effects doesn't know this video yet: in After Effects, select its layer and click "
                      "Open in AutoCaption in the AutoCaption panel once (with the project saved).")
    project, comp_id, sent, ae = place + [str(media), ""][len(place) - 2:]      # older panels sent only the first two
    exe = ae and Path(ae) / "AfterFX.exe"
    if not exe or not exe.exists():
        found = [d for d in ae_folders() if (d / "AutoCaption.jsx").exists()]
        if not found:
            raise Problem("Add the panel to After Effects first (Settings).")
        # the newest by year: "CC 2019" would sort after "2025"
        exe = max(found, key=lambda d: re.findall(r"20\d\d.*", d.parents[2].name)).parents[1] / "AfterFX.exe"
    panel = _build()        # the app's own version, not the installed copy, which may be older
    script = CACHE / "add_captions.jsx"
    script.write_text((APP / "ae" / "add_captions.jsx").read_text("utf-8")
                      .replace("__PANEL__", json.dumps(str(panel)))
                      .replace("__MEDIA__", json.dumps(sent))        # not media: resolved, a mapped drive is \\server\share
                      .replace("__PROJECT__", json.dumps(project))
                      .replace("__COMP__", str(int(comp_id))), "utf-8")
    running = bool(ae_pids())
    subprocess.Popen([str(exe), "-r", str(script)], creationflags=subprocess.DETACHED_PROCESS)
    return running
