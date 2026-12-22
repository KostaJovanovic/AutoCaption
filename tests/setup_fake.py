"""Stands in for the real setup in tests/setup_window.cs: prints what setup.py would, and installs nothing. FAKE says how
it goes, FAKE_THERE which items are already there. items.txt, next to it, is setup.py's own list."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

how, there = os.environ["FAKE"], os.environ.get("FAKE_THERE", "").split(",")
sys.stderr.reconfigure(line_buffering=True)
items = [json.loads(line) for line in Path(__file__).with_name("items.txt").read_text("utf-8").splitlines()]

if how == "broken":
    print("\nAccess is denied: Ђ", file=sys.stderr)
    sys.exit(1)
if sys.argv[1] == "--check":
    if how == "no python":
        sys.exit(3)
    for i in items:
        print(json.dumps({**i, "there": i["key"] in there or there == ["all"]}))
    sys.exit()


def step(title, *lines):
    print(f"\n{title}")
    for line in lines or ["  Already there."]:
        print(line)


print(f"in {os.getcwd()}, {sys.argv[1:]}, input {sys.stdin.read()!r}")
if how == "slow":
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    print(f"processes {os.getpid()} {child.pid}")
    time.sleep(120)
only = sys.argv[2].removeprefix("--only=").split(",")
still = []
for i in items[1:]:
    if i["key"] not in only:
        continue
    step(i["title"], f"  Downloads something: {i['why']}.")
    if i["key"] == "ffmpeg" and how == "ready":
        for n in range(101):
            print(f"\r  ffmpeg.zip: {n}%", end="", flush=True)
            time.sleep(1 if n == 42 else 0.002)
        print()
        print("first file 1\nsecond file 1", end="\x1b[A", flush=True)
        print("\rfirst file 2\n\r\x1b[2Ksecond file 2", flush=True)
    if i["key"] == "ffmpeg" and how == "fail":
        print("  Not done: winget, which installs programs, isn't on this PC. Install this yourself from "
              "https://www.gyan.dev/ffmpeg/builds, or get App Installer from the Microsoft Store. Then run setup again.")
        still.append(i["title"])
step("Shortcut")
if how == "fail":
    step("Check", "  Not done: Settings folder: Can't be written to. Give your Windows user the right to change it.")
    still.append("Check")
else:
    step("Check", "  ok")
if still:
    print(f"\nStill open: {', '.join(still)}. Run setup again to go on from here.")
    sys.exit(1)
print("\nAll set. Open AutoCaption with the AutoCaption shortcut in this folder.")
