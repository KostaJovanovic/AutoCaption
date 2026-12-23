"""The models the app offers to download (Models in the window, `autocaption models --get` on the command line), and the
programs that run them, which come with the first model that needs them. Everything goes into the models folder, from the
makers' own places. A download that was stopped goes on where it was."""
import hashlib
import http.client
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import winreg
import zipfile
from pathlib import Path

from . import config
from .config import NO_WINDOW, Problem

DRIVER = 580            # the oldest NVIDIA driver that runs CUDA 13; the last one for cards older than the GTX 16 series
CUDA13_CARD = 7.5       # compute capability from which NVIDIA's CUDA 13 works (GTX 16, RTX 20 and newer)
HUGGING_FACE = "https://huggingface.co"
LLAMA_RELEASES = "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=30"
# CTranslate2 (inside faster-whisper) is built for CUDA 12, and so is onnxruntime-gpu before 1.27; from 1.27 on it needs
# CUDA 13, whose cuDNN has the same file names, so the two can't share an environment
ONNX = "onnxruntime-gpu[cuda,cudnn]<1.27"
UNFINISHED = "unfinished.txt"       # in an environment while its packages are being installed
SPEAKER_REPO = "pyannote/speaker-diarization-community-1"
SPEAKER_FILES = ["config.yaml", "embedding/pytorch_model.bin", "plda/plda.npz", "plda/xvec_transform.npz",
                 "segmentation/pytorch_model.bin"]
DENOISE_FILES = ["Kim_Vocal_2.onnx", "download_checks.json", "mdx_model_data.json", "vr_model_data.json"]


def _whisper(key, title, size, about, repo, vocabulary="vocabulary.json", more=("preprocessor_config.json",)):
    # model.bin last: with it the folder counts as a model (config.whisper_models)
    return dict(key=key, kind="speech", title=title, size=size, about=about, repo=repo,
                files=["config.json", *more, "tokenizer.json", vocabulary, "model.bin"])


def _text(key, title, size, about, repo, card, vram):
    return dict(key=key, kind="text", title=title, size=size, about=about, repo=repo, files=[key], card=card, vram=vram)


# size: GB to download. card: the GB of card memory from which it fits next to Windows; the first text model that fits is
# the one to recommend. vram: what it takes there, measured. A speech model's key is its folder, a text model's its file.
MODELS = [
    _whisper("whisper-large-v3", "Whisper large-v3", 3.09, "The most accurate, about 100 languages.",
             "Systran/faster-whisper-large-v3"),
    _whisper("whisper-large-v3-turbo", "Whisper large-v3-turbo", 1.62, "Faster, a little less accurate. Can’t translate.",
             "dropbox-dash/faster-whisper-large-v3-turbo"),
    _whisper("whisper-large-v3-sr", "Whisper large-v3 for Serbian", 3.09, "Knows only Serbian, and hears it best.",
             "Sagicc/faster-whisper-large-v3-sr"),
    dict(key="pyannote-community-1", kind="speaker", title="pyannote community-1", size=0.033,
         about="Tells the speakers apart. Without it, every Line is Speaker 1.", repo=SPEAKER_REPO, files=SPEAKER_FILES),
    _text("Qwen3.8-27B-GSQ-RCO-IQ3_S.gguf", "Qwen3.8 27B", 11.77, "The best corrections. Takes 14 GB of the card’s memory.",
          "ISTA-DASLab/Qwen3.8-27B-GSQ-RCO-GGUF", 16, 14),
    _text("gemma-4-12B-it-qat-UD-Q4_K_XL.gguf", "Gemma 4 12B", 6.72, "Corrects fewer misheard words.", "unsloth/gemma-4-12B-it-qat-GGUF", 10, 8),
    _text("gemma-4-E4B-it-qat-UD-Q4_K_XL.gguf", "Gemma 4 E4B", 4.22, "Mostly punctuation and capital letters.", "unsloth/gemma-4-E4B-it-qat-GGUF", 7, 5.5),
    dict(key="uvr", kind="denoise", title="Kim_Vocal_2", size=0.067, about="Takes out noise and music (Denoise with AI)."),
]
# what runs each kind: its setting, and the packages that show the environment is whole
PROGRAMS = {"speech": ("whisper_python", ("faster_whisper", "onnxruntime")), "denoise": ("whisper_python", ("faster_whisper", "onnxruntime")),
            "speaker": ("diarize_python", ("torch", "pyannote")), "text": ("llama_server", ())}


def graphics_card():
    """(name, compute capability, driver's main number, memory in GB) of the first NVIDIA card."""
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,compute_cap,driver_version,memory.total",
                              "--format=csv,noheader,nounits"], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                             creationflags=NO_WINDOW).stdout
        name, cap, driver, mib = [x.strip() for x in out.splitlines()[0].split(",")]
        card = name, float(cap), int(driver.split(".")[0]), int(mib) / 1024
    except (OSError, ValueError, IndexError):
        raise Problem("No NVIDIA graphics card with a working driver was found, and the models need one. The driver is at "
                      "https://www.nvidia.com/drivers.") from None
    if card[2] < DRIVER:
        raise Problem(f"The NVIDIA driver is too old: the models need version {DRIVER} or newer, from "
                      "https://www.nvidia.com/drivers.")
    return card


def cuda_of(card):
    return 13 if card[1] >= CUDA13_CARD else 12


def _programs_there(s, kind):
    setting, packages = PROGRAMS[kind]
    exe = config.runtime(s, setting)
    if not exe.exists() or not packages or s[setting]:
        return exe.exists()
    env = exe.parents[1]
    return not (env / UNFINISHED).exists() and all((env / "Lib" / "site-packages" / p).is_dir() for p in packages)


def _programs_size(kind, cuda):
    return {"speech": 2.2, "denoise": 2.2, "speaker": 2.1 if cuda == 13 else 2.7, "text": 0.7 if cuda == 13 else 0.8}[kind]


def _model_there(s, m):
    if m["kind"] in ("speech", "text"):
        found = config.whisper_models(s) if m["kind"] == "speech" else config.llm_models(s)
        return any(f.name.lower() == m["key"].lower() for f in found)
    folder = config.runtime(s, "pyannote") if m["kind"] == "speaker" else Path(s["models"]) / "uvr"
    return all((folder / f).exists() for f in (SPEAKER_FILES if m["kind"] == "speaker" else DENOISE_FILES))


def offers(s):
    """What there is to download: {"card", "problem": why nothing can be, "models": [...]}. Of each model: whether it is
    there, the GB still to download, the GB of programs that come along in it, whether it fits the card, and whether it is
    the one to recommend."""
    card = problem = None
    try:
        card = graphics_card()
    except Problem as e:
        problem = str(e)
    memory, cuda = (round(card[3]), cuda_of(card)) if card else (0, 13)
    out, best = [], set()
    for m in MODELS:
        model, programs = _model_there(s, m), _programs_there(s, m["kind"])
        more = 0 if programs else _programs_size(m["kind"], cuda)
        fits = memory >= m.get("card", 0)
        out.append({**{k: m[k] for k in ("key", "kind", "title", "about")}, "there": model and programs, "programs": more,
                    "size": (0 if model else m["size"]) + more, "needs": m.get("card", 0), "fits": fits,
                    "best": fits and m["kind"] in ("speech", "text") and m["kind"] not in best})
        if fits:
            best.add(m["kind"])
    return {"card": card and f"{card[0]}, {memory} GB", "problem": problem, "models": out}


def size(gb):
    return f"{gb:.1f} GB" if gb >= 1 else f"{gb * 1000:.0f} MB"


# --- downloading ------------------------------------------------------------------------------------------------

def _open(url, token=None, start=0):
    r = urllib.request.Request(url, headers={"User-Agent": "AutoCaption", **({"Range": f"bytes={start}-"} if start else {})})
    if token:
        r.add_unredirected_header("Authorization", f"Bearer {token}")      # not for the server it sends us on to
    return urllib.request.urlopen(r, timeout=60)


def _no_answer(url, e):
    where = url.split("/")[2]
    if isinstance(e, urllib.error.HTTPError):
        return Problem(f"{where} answered with an error ({e.code}). Try again later.")
    return Problem(f"The connection to {where} failed. Check the internet connection and press Download again: it goes on from there.")


def fetch(url, path, tell, bytes_=None, sha=None, token=None):
    """Download to path, through <name>.part next to it, which a later call goes on with. tell(bytes so far)."""
    part = path.with_name(path.name + ".part")
    path.parent.mkdir(parents=True, exist_ok=True)
    digest, done, failed = hashlib.sha256(), 0, 0
    if part.exists():
        with open(part, "rb") as f:
            while chunk := f.read(1 << 22):
                digest.update(chunk)
                done += len(chunk)
                tell(done)
    while bytes_ is None or done < bytes_:
        before = done
        try:
            with _open(url, token, done) as r:
                if done and r.status != 206:        # it sends the whole file again
                    digest, done = hashlib.sha256(), 0
                bytes_ = bytes_ or done + int(r.headers["Content-Length"])
                with open(part, "ab" if done else "wb") as f:
                    while chunk := r.read(1 << 20):
                        f.write(chunk)
                        digest.update(chunk)
                        done += len(chunk)
                        tell(done)
            if done < bytes_:
                raise ConnectionError("it ended early")
        except urllib.error.HTTPError as e:
            if e.code != 416:
                raise
            break           # what is there is longer than the file: the check says so
        except (urllib.error.URLError, http.client.HTTPException, ConnectionError, TimeoutError) as e:
            failed = 1 if done > before else failed + 1
            config.log(f"{url} stopped at {done} of {bytes_} bytes: {e}")
            if failed == 5:
                raise _no_answer(url, e) from None
            tell(done)      # where Stop is noticed
            time.sleep(failed)
    if done != bytes_ or sha and digest.hexdigest() != sha:
        part.unlink(missing_ok=True)
        raise Problem(f"{path.name} arrived damaged. Press Download again.")
    if not part.exists():
        part.touch()        # an empty file
    config.replace(part, path)


def hugging_face(repo, files, folder, tell, token=None):
    """The files of a Hugging Face repo, all from its newest version, each compared with the checksum it has there."""
    info = f"{HUGGING_FACE}/api/models/{repo}?blobs=true"
    done = 0
    try:
        with _open(info, token) as r:
            repo_now = json.load(r)
        there = {f["rfilename"]: f for f in repo_now["siblings"]}
        for name in files:
            f = there.get(name)
            if not f:
                raise Problem(f"{name} isn't at {HUGGING_FACE}/{repo} any more.")
            path = folder / name
            if not path.exists() or path.stat().st_size != f["size"]:
                fetch(f"{HUGGING_FACE}/{repo}/resolve/{repo_now['sha']}/{name}", path, lambda n: tell(done + n), f["size"],
                      (f.get("lfs") or {}).get("sha256"), token)
            done += f["size"]
            tell(done)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise Problem("Hugging Face didn't give the model. Check that you agreed to the terms on the model's page with the "
                          "same account, and that the token can read gated models.") from None
        raise _no_answer(info, e) from None
    except (urllib.error.URLError, http.client.HTTPException, ConnectionError, TimeoutError) as e:
        raise _no_answer(info, e) from None


# --- the programs -----------------------------------------------------------------------------------------------

def _run(tell, *cmd):
    """Run an installer; what it prints goes to models.log. pip's own count of bytes ("Progress 10 of 90", for each file
    anew) goes to tell."""
    cmd = [str(c) for c in cmd]
    log = config.CACHE / "models.log"
    config.CACHE.mkdir(parents=True, exist_ok=True)
    earlier = now = 0
    last = "no message"
    with open(log, "a", encoding="utf-8", buffering=1) as out:
        out.write(f"\n> {subprocess.list2cmdline(cmd)}\n")
        p = config.spawn(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace",
                         env={**os.environ, "PYTHONUTF8": "1", "PIP_DISABLE_PIP_VERSION_CHECK": "1", "PIP_NO_INPUT": "1"})
        try:
            with p.stdout:
                for line in p.stdout:
                    if m := re.match(r"Progress (\d+) of \d+", line):
                        n = int(m[1])
                        earlier, now = earlier + (now if n < now else 0), n
                    elif line.strip():
                        out.write(line)
                        last = line.strip()
                    tell(earlier + now)
        except BaseException:
            config.kill(p)
            raise
    if p.wait():
        raise Problem(f"{Path(cmd[0]).name} stopped with an error: {last[:300]} (all of it: {log})")


def fresh_path():
    """Take over the PATH an installer has just changed; this process still has the old one."""
    for root, key in ((winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
                      (winreg.HKEY_CURRENT_USER, "Environment")):
        try:
            with winreg.OpenKey(root, key) as k:
                os.environ["PATH"] += os.pathsep + os.path.expandvars(winreg.QueryValueEx(k, "Path")[0])
        except OSError:
            pass


def _environment(s, setting, installs, tell):
    """A Python environment of its own, because the models' packages clash with each other's. installs: pip's arguments."""
    python = config.runtime(s, setting)
    if s[setting]:
        raise Problem(f"The settings name a Python of your own for this ({s[setting]}), and it isn't there or lacks packages. "
                      "Empty that box in Settings → Runtimes to let the app make one.")
    env = python.parents[1]
    earlier = now = 0

    def run(*cmd):          # each installer counts from 0
        nonlocal earlier

        def count(n):
            nonlocal now
            now = earlier + n
            tell(now)
        _run(count, *cmd)
        earlier = now
    env.mkdir(parents=True, exist_ok=True)
    (env / UNFINISHED).touch()
    if shutil.which("uv"):
        run("uv", "venv", "--python", "3.12", "--seed", "--allow-existing", env)
    else:
        if subprocess.run(["py", "-3.12", "-c", ""], stdin=subprocess.DEVNULL, capture_output=True, creationflags=NO_WINDOW).returncode:
            if not shutil.which("winget"):
                raise Problem("This needs Python 3.12 next to the one you have. Install it from https://www.python.org/downloads, "
                              "then press Download again.")
            run("winget", "install", "-e", "--id", "Python.Python.3.12", "--source", "winget",
                "--accept-source-agreements", "--accept-package-agreements")
            fresh_path()
        run("py", "-3.12", "-m", "venv", env)
    run(python, "-m", "pip", "install", "--upgrade", "pip")      # the one that comes with it may not count bytes
    for args in installs:
        run(python, "-m", "pip", *args, *(["--progress-bar", "raw"] if args[0] == "install" else []))
    (env / UNFINISHED).unlink()


def _llama_zips(releases, cuda):
    """The newest release's program and CUDA library zips. Not GitHub's "latest": that one has no Windows files."""
    for r in releases:
        found = [next((a for a in r["assets"] if re.fullmatch(p, a["name"])), None)
                 for p in (rf"llama-b\d+-bin-win-cuda-{cuda}[.\d]*-x64\.zip",
                           rf"cudart-llama-bin-win-cuda-{cuda}[.\d]*-x64\.zip")]
        if all(found):
            return found
    raise Problem("No Windows build of llama.cpp was found. Look at https://github.com/ggml-org/llama.cpp/releases.")


def _llama(s, cuda, tell):
    exe = config.runtime(s, "llama_server")
    folder = exe.parent
    if s["llama_server"]:
        raise Problem(f"The settings name a llama-server of your own ({exe}), and it isn't there. Empty that box in "
                      "Settings → Runtimes to let the app download one.")
    if folder.exists():
        raise Problem(f"{folder} is there without llama-server.exe. Rename or delete it, then press Download again.")
    for left in folder.parent.glob("llama-new-*"):      # from a download that was stopped here
        shutil.rmtree(left, ignore_errors=True)
    try:
        with _open(LLAMA_RELEASES) as r:
            zips = _llama_zips(json.load(r), cuda)
        folder.parent.mkdir(parents=True, exist_ok=True)
        # next to its final place, and renamed there only when complete
        with tempfile.TemporaryDirectory(dir=folder.parent, prefix="llama-new-", ignore_cleanup_errors=True) as tmp:
            new, done = Path(tmp) / "llama", 0
            for a in zips:
                file = Path(tmp) / a["name"]
                fetch(a["browser_download_url"], file, lambda n: tell(done + n), a["size"], a["digest"].removeprefix("sha256:"))
                done += a["size"]
                with zipfile.ZipFile(file) as z:
                    z.extractall(new)
            if not (new / exe.name).exists():
                raise Problem(f"{zips[0]['name']} has no {exe.name}.")
            config.retry(lambda: os.rename(new, folder))
    except (urllib.error.URLError, http.client.HTTPException, ConnectionError, TimeoutError) as e:
        raise _no_answer(LLAMA_RELEASES, e) from None


# --- one model, with what it needs ------------------------------------------------------------------------------

def find(key):
    for m in MODELS:
        if m["key"].lower().removesuffix(".gguf") == key.lower().removesuffix(".gguf"):
            return m
    raise Problem(f"There is no model '{key}' to download. There are: {', '.join(m['key'] for m in MODELS)}")


def get(key, token=None, on_event=print):
    """Download a model, and before it the programs it needs. on_event gets ("stage", str) and ("progress", 0..1); raising
    from it stops. token: Hugging Face's, for the speaker model only; it is neither saved nor logged."""
    m = find(key)
    with config._file_lock("models.lock", 0, "Another AutoCaption window or program is downloading a model. Try again when it has finished."):
        s = config.load()
        cuda = cuda_of(graphics_card())
        folder = Path(s["models"])
        steps = []
        if not _programs_there(s, m["kind"]):
            steps.append(("Getting the programs that run it", _programs_size(m["kind"], cuda), lambda tell: _programs(s, m["kind"], cuda, tell)))
        if not _model_there(s, m):
            if m["kind"] == "speaker" and not token:
                raise Problem("This model needs a Hugging Face token.")
            steps.append((f"Downloading {m['title']}", m["size"], lambda tell: _model(s, m, token, tell)))
        total = sum(gb for _, gb, _ in steps)
        drive = next(p for p in (folder, *folder.absolute().parents) if p.exists())
        free = shutil.disk_usage(drive).free / 1e9
        if free < total * 1.5 + 1:       # the programs take more on the disk than their download
            raise Problem(f"Not enough space for it on {drive.anchor or drive}: it takes about {total * 1.5 + 1:.0f} GB, and {free:.0f} GB are free. "
                          "Free up some, or choose another models folder in Settings → Models.")
        before = 0
        for title, gb, do in steps:
            on_event("stage", title)
            do(lambda n: on_event("progress", (before + min(n / 1e9, gb)) / total))
            before += gb
            on_event("progress", before / total)
        _make_usual(m)


def _programs(s, kind, cuda, tell):
    if kind == "text":
        _llama(s, cuda, tell)
    elif kind == "speaker":
        _environment(s, "diarize_python", [
            ["install", "torch", "torchaudio", "torchcodec", "--index-url",
             f"https://download.pytorch.org/whl/{'cu130' if cuda == 13 else 'cu126'}"], ["install", "pyannote.audio", "av"]], tell)
    else:
        _environment(s, "whisper_python", [
            # PyAV 19 took out an argument that faster-whisper 1.2.1 gives av.open(), and then nothing can be transcribed
            ["install", "faster-whisper", "av<19", "audio-separator", ONNX],
            # faster-whisper also brings the processor-only onnxruntime, which writes over the same files
            ["uninstall", "-y", "onnxruntime"], ["install", "--force-reinstall", "--no-deps", ONNX]], tell)


def _model(s, m, token, tell):
    folder = Path(s["models"])
    if m["kind"] == "denoise":
        _run(tell, config.runtime(s, "whisper_python").with_name("audio-separator.exe"), "--download_model_only",
             "--model_filename", DENOISE_FILES[0], "--model_file_dir", folder / "uvr")
    else:
        to = {"speech": folder / m["key"], "text": folder, "speaker": config.runtime(s, "pyannote")}[m["kind"]]
        hugging_face(m["repo"], m["files"], to, tell, token)


def _make_usual(m):
    """The first model of its kind becomes the usual one; so does one downloaded while the usual one isn't there."""
    setting, models = {"speech": ("whisper_model", config.whisper_models), "text": ("llm_model", config.llm_models)}.get(m["kind"], (None, None))
    if not setting:
        return
    with config.edit_lock():
        s = config.load()
        try:
            config.find_model(models(s), s[setting] or "none chosen")
        except Problem:
            s[setting] = m["key"]
            config.save(s)
