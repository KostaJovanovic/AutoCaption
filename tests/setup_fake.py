"""Stands in for the real setup in tests/setup_window.cs: prints what setup.py would, and installs nothing."""
import os
import subprocess
import sys
import time

how = os.environ["FAKE"]
sys.stderr.reconfigure(line_buffering=True)


def step(title, *lines):
    print(f"\n{title}")
    for line in lines or ["  Already there."]:
        print(line)


print("Graphics card: NVIDIA GeForce RTX 4070, 12 GB, driver 591")
if how == "driver":
    print("\nThe NVIDIA driver is too old: Ђ. Install it from https://www.nvidia.com/drivers and run setup again.", file=sys.stderr)
    sys.exit(1)
print(f"in {os.getcwd()}, token {os.environ.get('AUTOCAPTION_SETUP_TOKEN')!r}, input {sys.stdin.read()!r}")
step("pywebview (the window)", "  Installs it for this Python. About 1 MB.", "  > py -m pip install --user pywebview")
if how == "slow":
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    print(f"processes {os.getpid()} {child.pid}")
    time.sleep(120)
step("FFmpeg (reads and writes video)", *(["  Not done: winget, which installs programs, isn't on this PC. Install this "
                                           "yourself from https://www.gyan.dev/ffmpeg/builds, or get App Installer from the "
                                           "Microsoft Store. Then run setup again."] if how == "fail" else []))
step("Models folder")
step("Whisper environment", "  Python 3.12 with faster-whisper, audio-separator and NVIDIA's cuBLAS and cuDNN. Downloads about 2.2 GB.")
step("Speaker environment")
step("Whisper model (large-v3)", "  From https://huggingface.co/Systran/faster-whisper-large-v3 (MIT licence). Downloads 3.1 GB.")
if how == "ready":
    for i in range(101):
        print(f"\r  model.bin: {i}%", end="", flush=True)
        time.sleep(1 if i == 42 else 0.002)
    print()
    print("first file 1\nsecond file 1", end="\x1b[A", flush=True)
    print("\rfirst file 2\n\r\x1b[2Ksecond file 2", flush=True)
step("Speaker model (pyannote community-1)", *(["  Not done: no token was given."] if how == "speakers" else []))
for title in ("Text model for Tidy-up", "Denoise model (Kim_Vocal_2)", "llama.cpp (runs the text model)", "Shortcut"):
    step(title)
step("Check", *(["  Not done: WebView2: Not installed. Run: winget install Microsoft.EdgeWebView2Runtime"] if how == "fail" else ["  ok"]))
still = {"fail": "FFmpeg (reads and writes video), Check", "speakers": "Speaker model (pyannote community-1)"}.get(how)
if still:
    print(f"\nStill open: {still}. Run setup again to go on from here.")
    sys.exit(1)
print("\nAll set. Open AutoCaption with the AutoCaption shortcut in this folder.")
