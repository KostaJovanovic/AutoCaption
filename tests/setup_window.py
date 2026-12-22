"""Checks AutoCaption-Setup.exe's window with a stand-in for setup.cmd: nothing is installed and nothing shows on the
screen. It also unpacks the app as it is in the last commit, so commit first. The pictures it takes are in cache/setup-window; look at them.
Run: py -3.14 tests/setup_window.py"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))
from installer import build

work = APP / "cache" / "setup-window"
shutil.rmtree(work, ignore_errors=True)
exe, results = work / "bin" / "setup_window.exe", work / "results.txt"
build.compile_cs(exe, APP / "tests" / "setup_window.cs", "/main:AutoCaption.SetupTest")
done = subprocess.run([exe, work, APP / "tests" / "setup_fake.py", build.app_zip(), results],
                      env={**os.environ, "AUTOCAPTION_DATA": str(work / "data")}, timeout=300)
print(results.read_text("utf-8"))
sys.exit(done.returncode)
