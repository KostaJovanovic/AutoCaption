"""Setup on a new PC, started by setup.cmd: installs or downloads what AutoCaption needs, one step at a time. It asks
before each step, skips what is already there (so it can be run again after a stop), and downloads only from the
makers' own places. Everything big goes into the models folder.

AutoCaption-Setup.exe (installer/Setup.cs) runs it hidden: with --check to show what is missing, then with --yes and
--only, where a question would wait forever. It reads the step titles, "Not done:" and "Still open:" from what it prints.

usage: setup.cmd [--dry-run] [--yes] [--only KEY,KEY] | --check"""
import argparse
import getpass
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import uuid
import winreg
import zipfile
from pathlib import Path

from . import config, doctor
from .config import APP, NO_WINDOW, Problem

DRIVER = 580            # the oldest NVIDIA driver that runs CUDA 13; the last one for cards older than the GTX 16 series
CUDA13_CARD = 7.5       # compute capability from which NVIDIA's CUDA 13 works (GTX 16, RTX 20 and newer)
WHISPER_REPO = "Systran/faster-whisper-large-v3"
WHISPER_FILES = ["config.json", "model.bin", "preprocessor_config.json", "tokenizer.json", "vocabulary.json"]
SPEAKER_REPO = "pyannote/speaker-diarization-community-1"
SPEAKER_FILES = ["config.yaml", "embedding/pytorch_model.bin", "plda/plda.npz", "plda/xvec_transform.npz",
                 "segmentation/pytorch_model.bin"]
DENOISE_FILES = ["Kim_Vocal_2.onnx", "download_checks.json", "mdx_model_data.json", "vr_model_data.json"]
# card memory in GB from which each text model fits next to Windows, the model (Unsloth's 4-bit files of Google's
# Gemma 4), its download in GB
TEXT_MODELS = [(20, "gemma-4-26B-A4B-it-qat", 14.2), (10, "gemma-4-12B-it-qat", 6.7), (7, "gemma-4-E4B-it-qat", 4.2),
               (0, "gemma-4-E2B-it-qat", 2.6)]
LLAMA_RELEASES = "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=30"
# CTranslate2 (inside faster-whisper) is built for CUDA 12, and so is onnxruntime-gpu before 1.27; from 1.27 on it needs
# CUDA 13, whose cuDNN has the same file names, so the two can't share an environment
ONNX = "onnxruntime-gpu[cuda,cudnn]<1.27"

# the step that brings what a check of doctor.py looks at
DOCTOR = {"pywebview": "pywebview", "WebView2": "webview2", "FFmpeg": "ffmpeg", "ffprobe": "ffmpeg", "Whisper Python": "speech-programs",
          "Speaker Python": "speaker-programs", "Speech models": "speech", "Speaker model": "speaker"}

WHISPER_CHECK = ("from importlib.metadata import version as v; "
                 "[v(p) for p in ('faster-whisper', 'audio-separator', 'nvidia-cublas-cu12', 'nvidia-cudnn-cu12')]; "
                 "import onnxruntime as o; assert 'CUDAExecutionProvider' in o.get_available_providers()")
SPEAKER_CHECK = ("import torch; from importlib.metadata import version as v; v('pyannote.audio'); v('av'); "
                 "assert torch.version.cuda")

# Shell.Application can only fill in a shortcut that is there, so it starts as an empty one (the header of a .lnk). The
# usual WScript.Shell makes them itself, but not in a folder with letters outside the PC's own code page
EMPTY_LINK = (b"L\0\0\0" + uuid.UUID("00021401-0000-0000-c000-000000000046").bytes_le + b"\x80" + bytes(39)
              + b"\x07" + bytes(15))
SHORTCUT = ("$s = (New-Object -ComObject Shell.Application).Namespace($env:AC_APP).ParseName('AutoCaption.lnk').GetLink; "
            "if ($s.Path -eq $env:AC_TARGET) { 'same' }; ")
SHORTCUT_SAVE = ("$s.Path = $env:AC_TARGET; $s.WorkingDirectory = $env:AC_APP; $s.SetIconLocation($env:AC_ICON, 0); "
                 "$s.Description = 'AutoCaption'; $s.ShowCommand = 7; $s.Save()")


def items(card=None):
    """Everything setup can download, in its order. size: GB. needs: what it can't work without, or is of no use without.
    must: the app doesn't open without it. most: the size is the most it can be, because without a card (as from
    graphics_card()) it isn't known; installer/build.py puts that list into the exe, for a PC without Python."""
    cuda = card and cuda_of(card)
    out = []

    def add(key, title, size, why, *needs, must=False, varies=False):
        out.append({"key": key, "title": title, "size": size, "why": why, "needs": needs, "must": must,
                    "most": varies and not card})
    add("python", "Python", 0.033, "runs the app", must=True)
    add("pywebview", "pywebview", 0.001, "opens the window", must=True)
    add("webview2", "WebView2 (Microsoft Edge)", 0.295, "shows what is in the window", must=True)
    add("ffmpeg", "FFmpeg", 0.115, "reads and writes video")
    add("speech-programs", "Speech programs (faster-whisper)", 2.2, "run the speech model")
    add("speaker-programs", "Speaker programs (pyannote.audio)", 2.1 if cuda == 13 else 2.7, "run the speaker model",
        "speaker", varies=True)
    add("speech", "Speech model (Whisper large-v3)", 3.1, "writes down what is said", "ffmpeg", "speech-programs")
    # the speech programs bring the program that downloads the models
    add("speaker", "Speaker model (pyannote community-1)", 0.033, "tells the speakers apart",
        "ffmpeg", "speech-programs", "speaker-programs")
    add("text", "Text model for Tidy-up", text_model(card)[2], "suggests corrections and names", "speech-programs",
        "llama", varies=True)
    add("denoise", "Denoise model (Kim_Vocal_2)", 0.067, "takes out noise and music", "ffmpeg", "speech-programs")
    add("llama", "llama.cpp", 0.7 if cuda == 13 else 0.8, "runs the text model", "text", varies=True)
    return out


def text_model(card):
    return next(m for m in TEXT_MODELS if not card or card[3] >= m[0])


def cuda_of(card):
    return 13 if card[1] >= CUDA13_CARD else 12


def size(gb):
    return f"{gb:.1f} GB" if gb >= 1 else f"{gb * 1000:.0f} MB"


def graphics_card():
    """(name, compute capability, driver's main number, memory in GB) of the first NVIDIA card."""
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,compute_cap,driver_version,memory.total",
                              "--format=csv,noheader,nounits"], capture_output=True, text=True,
                             creationflags=NO_WINDOW).stdout
        name, cap, driver, mib = [x.strip() for x in out.splitlines()[0].split(",")]
        card = name, float(cap), int(driver.split(".")[0]), int(mib) / 1024
    except (OSError, ValueError, IndexError):
        raise Problem("No NVIDIA graphics card with a working driver was found, and AutoCaption's models need one. "
                      "Install the driver from https://www.nvidia.com/drivers and run setup again.") from None
    if card[2] < DRIVER:
        raise Problem(f"The NVIDIA driver is too old: version {DRIVER} or newer is needed. Install it from "
                      "https://www.nvidia.com/drivers and run setup again.")
    return card


def passes(python, check):
    return python.exists() and not subprocess.run([str(python), "-B", "-c", check], capture_output=True,
                                                  creationflags=NO_WINDOW).returncode


def fresh_path():
    """Take over the PATH an installer has just changed; this process still has the old one."""
    for root, key in ((winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
                      (winreg.HKEY_CURRENT_USER, "Environment")):
        try:
            with winreg.OpenKey(root, key) as k:
                os.environ["PATH"] += os.pathsep + os.path.expandvars(winreg.QueryValueEx(k, "Path")[0])
        except OSError:
            pass


def download(url, path, digest):
    """Download to path and compare with GitHub's checksum ("sha256:…")."""
    sha, done, shown = hashlib.sha256(), 0, -1
    with urllib.request.urlopen(url, timeout=60) as r, open(path, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        while part := r.read(1 << 20):
            f.write(part)
            sha.update(part)
            done += len(part)
            if total and done * 100 // total != shown:
                shown = done * 100 // total
                print(f"\r  {Path(path).name}: {shown}%", end="", flush=True)
    print()
    if digest != f"sha256:{sha.hexdigest()}":
        raise Problem(f"{Path(path).name} arrived damaged. Run setup again.")


def llama_zips(releases, cuda):
    """The newest release's program and CUDA library zips. Not GitHub's "latest": that one has no Windows files."""
    for r in releases:
        found = [next((a for a in r["assets"] if re.fullmatch(p, a["name"])), None)
                 for p in (rf"llama-b\d+-bin-win-cuda-{cuda}[.\d]*-x64\.zip",
                           rf"cudart-llama-bin-win-cuda-{cuda}[.\d]*-x64\.zip")]
        if all(found):
            return found
    raise Problem("No Windows build of llama.cpp was found. Look at https://github.com/ggml-org/llama.cpp/releases.")


class Setup:
    def __init__(self, dry=False, yes=False, token=None, only=None):
        """token: the Hugging Face token when it was given beforehand ("": there is none, don't ask).
        only: the keys of the items() to install; None: all."""
        self.dry, self.yes, self.token, self.only, self.open = dry, yes, token, only, []
        self.card = None        # main() looks it up

    # --- what is there ---

    def has(self, key):
        """Whether one of the items() is on this PC. Changes nothing."""
        s = config.load()
        models = Path(s["models"])

        def all_in(folder, files):
            return all((folder / f).exists() for f in files)
        return bool({
            "python": lambda: True,         # it runs this
            "pywebview": lambda: importlib.util.find_spec("webview"),
            "webview2": doctor.webview2,
            "ffmpeg": lambda: shutil.which(s["ffmpeg"]) and shutil.which(s["ffprobe"]),
            "speech-programs": lambda: passes(config.runtime(s, "whisper_python"), WHISPER_CHECK),
            "speaker-programs": lambda: passes(config.runtime(s, "diarize_python"), SPEAKER_CHECK),
            "speech": lambda: all_in(models / "whisper-large-v3", WHISPER_FILES),
            "speaker": lambda: all_in(config.runtime(s, "pyannote"), SPEAKER_FILES),
            "text": lambda: config.llm_models(s),
            "denoise": lambda: all_in(models / "uvr", DENOISE_FILES),
            "llama": lambda: config.runtime(s, "llama_server").exists(),
        }[key]())

    def report(self):
        """For AutoCaption-Setup.exe, one JSON line each: where the models go, then every item and whether it is there."""
        print(json.dumps({"models": config.load()["models"]}))
        for i in items(self.card):
            print(json.dumps({**i, "there": self.has(i["key"])}))
        return 0

    def overview(self):
        there, missing = [], []
        for i in items(self.card):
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

    def item(self, key, about, do, question="Do this now?"):
        """The step for one of the items()."""
        if self.only is None or key in self.only:
            i = next(i for i in items(self.card) if i["key"] == key)
            self.step(i["title"], self.has(key), f"Downloads {size(i['size'])}. {about}", do, question)

    def step(self, title, there, about, do, question="Do this now?"):
        print(f"\n{title}")
        if there:
            print("  Already there.")
            return
        print(f"  {about}")
        if not self.ask(question):
            self.open.append(title)
            return
        try:
            do()
        except (Problem, OSError) as e:
            print(f"  Not done: {e}")
            self.open.append(title)

    def run(self, *cmd, env=None):
        """Show a command and run it. env: extra variables, which are never shown."""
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

    def models_folder(self):
        """Where the models go; asked only until the folder exists."""
        s = config.load()
        folder = Path(s["models"])
        print("\nModels folder")
        if folder.is_dir():
            print(f"  Already there: {folder}")
            return
        print("  The models and the programs that run them take 15 to 30 GB. Free now: "
              + ", ".join(f"{d} {shutil.disk_usage(d).free // 2**30} GB" for d in os.listdrives() if os.path.isdir(d)))
        while not (self.dry or self.yes):
            typed = input(f"  Folder, or Enter for {folder}: ").strip().strip('"')
            folder = Path(typed or s["models"])
            if not folder.is_absolute():
                print("  Type the whole path, for example D:\\AutoCaption models")
                continue
            try:
                folder.mkdir(parents=True, exist_ok=True)
                break
            except OSError as e:
                print(f"  That folder can't be made: {e}")
        print(f"  Folder: {folder}")
        if self.dry:
            return
        folder.mkdir(parents=True, exist_ok=True)
        if str(folder) != s["models"]:      # the usual place isn't saved, so it follows the app when that is moved
            with config.edit_lock():
                s = config.load()
                s["models"] = str(folder)
                config.save(s)

    def environment(self, s, key, setting, about, installs):
        """A Python environment of its own, because the models' packages clash with each other's."""
        python = config.runtime(s, setting)
        own = s[setting]

        def make():
            if own:
                raise Problem(f"the settings name your own Python for this ({own}); setup doesn't change it.")
            if shutil.which("uv"):
                self.run("uv", "venv", "--python", "3.12", "--seed", "--allow-existing", python.parents[1])
            else:
                if subprocess.run(["py", "-3.12", "-c", ""], capture_output=True).returncode:
                    self.winget("Python.Python.3.12", "https://www.python.org/downloads (version 3.12)")
                self.run("py", "-3.12", "-m", "venv", python.parents[1])
            for args in installs:
                self.run(python, "-m", "pip", *args)
        self.item(key, about, make)

    def hf(self, s, repo, files, folder, token=None):
        """Download from Hugging Face with the program that comes with faster-whisper."""
        exe = self.tool(s, "hf.exe")
        self.run(exe, "download", repo, *files, "--local-dir", folder, env={"HF_TOKEN": token} if token else None)

    def tool(self, s, name):
        exe = config.runtime(s, "whisper_python").with_name(name)
        if not self.dry and not exe.exists():
            raise Problem("this needs the speech programs. Run setup again and let it install them too.")
        return exe

    def speaker_model(self, s, folder):
        if self.dry:
            print("  (asks for your Hugging Face token; it isn't shown or saved)")
            return self.hf(s, SPEAKER_REPO, [], folder)
        self.tool(s, "hf.exe")
        token = self.token
        if token is None:
            token = getpass.getpass("  Paste the token (nothing shows while you do) and press Enter: ")
        token = token.strip()
        if not token:
            raise Problem("no token was given.")
        try:
            self.hf(s, SPEAKER_REPO, [], folder, token)
        except Problem:
            raise Problem("Hugging Face didn't give the model. Check that you agreed to the terms on the model's page with "
                          "the same account, and that the token can read gated models.") from None

    def llama(self, exe, cuda):
        folder = exe.parent
        print(f"  Newest llama-b…-bin-win-cuda-{cuda}…-x64.zip and cudart-…-{cuda}…-x64.zip from "
              f"https://github.com/ggml-org/llama.cpp/releases, unpacked to {folder}")
        if self.dry:
            return
        if folder.exists():
            raise Problem(f"{folder} is there without llama-server.exe. Rename or delete it, then run setup again.")
        for left in folder.parent.glob("llama-new-*"):      # from a setup that was stopped here
            shutil.rmtree(left, ignore_errors=True)
        with urllib.request.urlopen(LLAMA_RELEASES, timeout=60) as r:
            zips = llama_zips(json.load(r), cuda)
        folder.parent.mkdir(parents=True, exist_ok=True)
        # next to its final place, and renamed there only when complete
        with tempfile.TemporaryDirectory(dir=folder.parent, prefix="llama-new-", ignore_cleanup_errors=True) as tmp:
            new = Path(tmp) / "llama"
            for a in zips:
                download(a["browser_download_url"], Path(tmp) / a["name"], a["digest"])
                with zipfile.ZipFile(Path(tmp) / a["name"]) as z:
                    z.extractall(new)
            if not (new / exe.name).exists():
                raise Problem(f"{zips[0]['name']} has no {exe.name}.")
            config.retry(lambda: os.rename(new, folder))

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
        try:
            self.run(*cmd)
        except Problem as e:
            try:
                found = json.loads(subprocess.run([*cmd, "--json"], cwd=APP, capture_output=True, encoding="utf-8",
                                                  creationflags=NO_WINDOW).stdout)["checks"]
                # not what is known to be missing: left out, or open already
                wrong = [f"{c['name']}: {c['text']}" for c in found if c["needed"] and not c["ok"]
                         and (c["name"] not in DOCTOR or self.has(DOCTOR[c["name"]]))]
            except (OSError, ValueError, TypeError):
                wrong = [str(e)]
            if wrong:
                print(f"  Not done: {' '.join(wrong)}")
                self.open.append("Check")

    def all(self):
        print(f"Graphics card: {self.card[0]}, {self.card[3]:.0f} GB, driver {self.card[2]}")
        cuda = cuda_of(self.card)
        if self.only is None:
            self.overview()

        self.item("pywebview", "Installs it for this Python.",
                  lambda: self.run(sys.executable, "-m", "pip", "install", "--user", "pywebview"))
        self.item("webview2", "Microsoft's runtime for showing web pages in programs; most PCs have it. Installs it with winget.",
                  lambda: self.winget("Microsoft.EdgeWebView2Runtime", "https://developer.microsoft.com/microsoft-edge/webview2"))
        self.item("ffmpeg", "Installs Gyan's Windows build with winget.", lambda: self.winget(
            "Gyan.FFmpeg.Essentials", "https://www.gyan.dev/ffmpeg/builds (and add its bin folder to PATH)"))
        self.models_folder()
        s = config.load()
        models = Path(s["models"])

        self.environment(
            s, "speech-programs", "whisper_python",
            "Python 3.12 with faster-whisper, audio-separator and NVIDIA's cuBLAS and cuDNN.",
            [["install", "faster-whisper", "audio-separator", ONNX],
             # faster-whisper also brings the processor-only onnxruntime, which writes over the same files
             ["uninstall", "-y", "onnxruntime"], ["install", "--force-reinstall", "--no-deps", ONNX]])
        self.environment(
            s, "speaker-programs", "diarize_python",
            "Python 3.12 with pyannote.audio and PyTorch for CUDA.",
            [["install", "torch", "torchaudio", "torchcodec", "--index-url",
              f"https://download.pytorch.org/whl/{'cu130' if cuda == 13 else 'cu126'}"], ["install", "pyannote.audio", "av"]])

        whisper = models / "whisper-large-v3"
        self.item("speech", f"From https://huggingface.co/{WHISPER_REPO} (MIT licence).",
                  lambda: self.hf(s, WHISPER_REPO, WHISPER_FILES, whisper))
        speakers = config.runtime(s, "pyannote")
        self.item("speaker",
                  "The model is free (CC BY 4.0), but Hugging Face gives it only to people who agreed to\n  its terms; pyannote may then email you now and then. Do this first, in your browser:\n"
                  "    1. Make an account or sign in: https://huggingface.co/join\n"
                  f"    2. Agree to the terms: https://huggingface.co/{SPEAKER_REPO}\n"
                  "    3. Make a token of the kind Read: https://huggingface.co/settings/tokens\n"
                  "  The token is used for this one download. It isn't saved, so you can delete it afterwards.",
                  lambda: self.speaker_model(s, speakers), "Ready with the token?")
        text = text_model(self.card)[1]
        self.item("text", f"{text}, the size that fits this card, from https://huggingface.co/unsloth/{text}-GGUF\n"
                  "  (Apache 2.0 licence). Without it everything but Tidy-up works.",
                  lambda: self.hf(s, f"unsloth/{text}-GGUF", [f"{text}-UD-Q4_K_XL.gguf"], models))
        self.item("denoise", "The Ultimate Vocal Remover project's voice model, for the Denoise setting.",
                  lambda: self.run(self.tool(s, "audio-separator.exe"), "--download_model_only", "--model_filename",
                                   DENOISE_FILES[0], "--model_file_dir", models / "uvr"))
        llama = config.runtime(s, "llama_server")
        self.item("llama", f"Its Windows build for CUDA {cuda}.", lambda: self.llama(llama, cuda))
        self.shortcut()

        self.check()
        if self.dry:
            print("\nThis was a dry run: nothing was changed.")
        elif self.open:
            print(f"\nStill open: {', '.join(self.open)}. Run setup again to go on from here.")
        else:
            print("\nAll set. Open AutoCaption with the AutoCaption shortcut in this folder.")
        return 1 if self.open else 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="setup.cmd", description="Installs and downloads what AutoCaption needs. Asks before "
                                 "each step, skips what is already there, and can be run again.")
    ap.add_argument("--dry-run", action="store_true", help="show every command, change nothing")
    ap.add_argument("--yes", action="store_true", help="don't ask (this also accepts winget's agreements); the Hugging "
                                                       "Face token is still asked for, unless the environment variable "
                                                       "AUTOCAPTION_SETUP_TOKEN holds it (empty: that step stays open)")
    keys = [i["key"] for i in items()]
    ap.add_argument("--only", metavar="KEY,KEY", help=f"install only these, and always the shortcut: {', '.join(keys)}")
    ap.add_argument("--check", action="store_true", help="only say what is there and what is missing, as JSON lines")
    args = ap.parse_args(argv)
    only = None if args.only is None else [k for k in args.only.split(",") if k]
    if wrong := set(only or ()) - set(keys):
        ap.error(f"--only doesn't know {', '.join(sorted(wrong))}")
    token = os.environ.pop("AUTOCAPTION_SETUP_TOKEN", None)     # not for the programs started from here
    fresh_path()        # programs a setup before this one installed, when both were started by the same program
    try:
        setup = Setup(args.dry_run, args.yes, token, only)
        setup.card = graphics_card()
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
