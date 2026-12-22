"""Setup on a new PC, started by setup.cmd: installs what the window needs to open, and FFmpeg, one step at a time. It asks
before each step, and skips what is already there (so it can be run again after a stop). The models aren't part of it: the
app itself offers them (models.py).

AutoCaption-Setup.exe (installer/Setup.cs) runs it hidden: with --check to show what is missing, then with --yes and
--only, where a question would wait forever. It reads the step titles, "Not done:" and "Still open:" from what it prints.

usage: setup.cmd [--dry-run] [--yes] [--only KEY,KEY] | --check"""
import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import uuid

from . import config, doctor
from .config import APP, NO_WINDOW, Problem
from .models import fresh_path, size

# the step that brings what a check of doctor.py looks at
DOCTOR = {"pywebview": "pywebview", "WebView2": "webview2", "FFmpeg": "ffmpeg", "ffprobe": "ffmpeg"}
LATER = ("Speech models", "Whisper Python")     # what doctor.py misses until a model is downloaded in the app

# Shell.Application can only fill in a shortcut that is there, so it starts as an empty one (the header of a .lnk). The
# usual WScript.Shell makes them itself, but not in a folder with letters outside the PC's own code page
EMPTY_LINK = (b"L\0\0\0" + uuid.UUID("00021401-0000-0000-c000-000000000046").bytes_le + b"\x80" + bytes(39)
              + b"\x07" + bytes(15))
SHORTCUT = ("$s = (New-Object -ComObject Shell.Application).Namespace($env:AC_APP).ParseName('AutoCaption.lnk').GetLink; "
            "if ($s.Path -eq $env:AC_TARGET) { 'same' }; ")
SHORTCUT_SAVE = ("$s.Path = $env:AC_TARGET; $s.WorkingDirectory = $env:AC_APP; $s.SetIconLocation($env:AC_ICON, 0); "
                 "$s.Description = 'AutoCaption'; $s.ShowCommand = 7; $s.Save()")

# Everything setup can install, in its order. size: GB to download. must: the app doesn't open without it.
# installer/build.py puts this list into the exe, for a PC without Python.
ITEMS = [
    {"key": "python", "title": "Python", "size": 0.033, "why": "runs the app", "must": True},
    {"key": "pywebview", "title": "pywebview", "size": 0.001, "why": "opens the window", "must": True},
    {"key": "webview2", "title": "WebView2 (Microsoft Edge)", "size": 0.295, "why": "shows what is in the window", "must": True},
    {"key": "ffmpeg", "title": "FFmpeg", "size": 0.115, "why": "reads and writes video", "must": False},
]


class Setup:
    def __init__(self, dry=False, yes=False, only=None):
        """only: the keys of the ITEMS to install; None: all."""
        self.dry, self.yes, self.only, self.open = dry, yes, only, []

    # --- what is there ---

    def has(self, key):
        """Whether one of the ITEMS is on this PC. Changes nothing."""
        s = config.load()
        return bool({
            "python": lambda: True,         # it runs this
            "pywebview": lambda: importlib.util.find_spec("webview"),
            "webview2": doctor.webview2,
            "ffmpeg": lambda: shutil.which(s["ffmpeg"]) and shutil.which(s["ffprobe"]),
        }[key]())

    def report(self):
        """For AutoCaption-Setup.exe: one JSON line for every item, with whether it is there."""
        for i in ITEMS:
            print(json.dumps({**i, "there": self.has(i["key"])}))
        return 0

    def overview(self):
        there, missing = [], []
        for i in ITEMS:
            (there if self.has(i["key"]) else missing).append(i)
        print("\nMissing on this PC:" if missing else "\nNothing is missing.")
        for i in missing:
            print(f"  {i['title']}, {size(i['size'])}: {i['why']}")
        if missing:
            print(f"  Together {size(sum(i['size'] for i in missing))} to download.")
        print(f"Already there: {', '.join(i['title'] for i in there)}")

    # --- one step ---

    def ask(self, question):
        if self.dry or self.yes:
            return True
        return input(f"  {question} [Y/n] ").strip().lower() in ("", "y", "yes")

    def item(self, key, about, do):
        """The step for one of the ITEMS."""
        if self.only is None or key in self.only:
            i = next(i for i in ITEMS if i["key"] == key)
            self.step(i["title"], self.has(key), f"Downloads {size(i['size'])}. {about}", do)

    def step(self, title, there, about, do):
        print(f"\n{title}")
        if there:
            print("  Already there.")
            return
        print(f"  {about}")
        if not self.ask("Do this now?"):
            self.open.append(title)
            return
        try:
            do()
        except (Problem, OSError) as e:
            print(f"  Not done: {e}")
            self.open.append(title)

    def run(self, *cmd, env=None):
        """Show a command and run it. env: extra variables."""
        cmd = [str(c) for c in cmd]
        print("  > " + " ".join(f'"{c}"' if re.search(r"[\s<>&;]", c) else c for c in cmd))
        if not self.dry and subprocess.run(cmd, cwd=APP, env={**os.environ, **(env or {})}).returncode:
            raise Problem("the command above stopped with an error.")

    def winget(self, package, page):
        if not self.dry and not shutil.which("winget"):
            raise Problem(f"winget, which installs programs, isn't on this PC. Install this yourself from {page}, or get App "
                          "Installer from the Microsoft Store. Then run setup again.")
        self.run("winget", "install", "-e", "--id", package, "--source", "winget",
                 *(["--accept-source-agreements", "--accept-package-agreements"] if self.yes else []))
        if not self.dry:
            fresh_path()

    # --- the steps ---

    def shortcut(self):
        link = APP / "AutoCaption.lnk"
        env = {"AC_TARGET": str(APP / "AutoCaption.cmd"), "AC_APP": str(APP), "AC_ICON": str(APP / "ui" / "icon.ico")}
        ps = ["powershell", "-NoProfile", "-Command"]
        same = link.exists() and "same" in subprocess.run(
            [*ps, SHORTCUT], env={**os.environ, **env}, capture_output=True, text=True, creationflags=NO_WINDOW).stdout

        def make():
            if not self.dry and not link.exists():
                link.write_bytes(EMPTY_LINK)
            self.run(*ps, SHORTCUT + SHORTCUT_SAVE, env=env)
        self.step("Shortcut", same, f"Makes {link}, which opens the window and can be copied to the desktop.", make)

    def check(self):
        print("\nCheck")
        cmd = [sys.executable, "-m", "autocaption", "doctor"]
        if self.dry:
            return self.run(*cmd)
        try:
            found = json.loads(subprocess.run([*cmd, "--json"], cwd=APP, capture_output=True, encoding="utf-8",
                                              creationflags=NO_WINDOW).stdout)["checks"]
            # not what is known to be missing: left out, open already, or for later
            wrong = [f"{c['name']}: {c['text']}" for c in found if c["needed"] and not c["ok"] and c["name"] not in LATER
                     and (c["name"] not in DOCTOR or self.has(DOCTOR[c["name"]]))]
        except (OSError, ValueError, TypeError, KeyError) as e:
            wrong = [f"it stopped with an error. Run: autocaption doctor ({e})"]
        if wrong:
            print(f"  Not done: {' '.join(wrong)}")
            self.open.append("Check")
        else:
            print("  The app can open.")

    def all(self):
        if self.only is None:
            self.overview()
        self.item("pywebview", "Installs it for this Python.",
                  lambda: self.run(sys.executable, "-m", "pip", "install", "--user", "pywebview"))
        self.item("webview2", "Microsoft's runtime for showing web pages in programs; most PCs have it. Installs it with winget.",
                  lambda: self.winget("Microsoft.EdgeWebView2Runtime", "https://developer.microsoft.com/microsoft-edge/webview2"))
        self.item("ffmpeg", "Installs Gyan's Windows build with winget.", lambda: self.winget(
            "Gyan.FFmpeg.Essentials", "https://www.gyan.dev/ffmpeg/builds (and add its bin folder to PATH)"))
        self.shortcut()
        self.check()
        if self.dry:
            print("\nThis was a dry run: nothing was changed.")
        elif self.open:
            print(f"\nStill open: {', '.join(self.open)}. Run setup again to go on from here.")
        else:
            print("\nAll set. Open AutoCaption with the AutoCaption shortcut in this folder. The models that transcribe are "
                  "offered there.")
        return 1 if self.open else 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="setup.cmd", description="Installs what AutoCaption needs to open, and FFmpeg. Asks before "
                                 "each step, skips what is already there, and can be run again.")
    ap.add_argument("--dry-run", action="store_true", help="show every command, change nothing")
    ap.add_argument("--yes", action="store_true", help="don't ask (this also accepts winget's agreements)")
    keys = [i["key"] for i in ITEMS]
    ap.add_argument("--only", metavar="KEY,KEY", help=f"install only these, and always the shortcut: {', '.join(keys)}")
    ap.add_argument("--check", action="store_true", help="only say what is there and what is missing, as JSON lines")
    args = ap.parse_args(argv)
    only = None if args.only is None else [k for k in args.only.split(",") if k]
    if wrong := set(only or ()) - set(keys):
        ap.error(f"--only doesn't know {', '.join(sorted(wrong))}")
    fresh_path()        # programs a setup before this one installed, when both were started by the same program
    try:
        setup = Setup(args.dry_run, args.yes, only)
        return setup.report() if args.check else setup.all()
    except (Problem, OSError) as e:
        print(f"\n{e}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nStopped. Run setup again to go on from here.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)     # keeps the order with the programs it starts
    sys.exit(main())
