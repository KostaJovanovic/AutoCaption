"""Transcribe a video: take out its sound, let Whisper write the words (streamed, so Lines can show while it works),
let pyannote tell the speakers apart, and save the Transcript next to the video. What was heard is also kept in the
cache until that save, so a run that was stopped or failed goes on from there."""
import json
import shutil
import subprocess
import uuid
from datetime import datetime
from pathlib import Path

from . import captions as C, config, export as E, media as M, transcript as T
from .config import Problem
from .options import DEFAULTS

WORKERS = Path(__file__).resolve().parent / "workers"
NEED_MIB = 5000     # large-v3 in float16, with room to spare; the speaker step runs after it and needs less
LIGHT_MIB = 2700    # large-v3 in int8_float16
SPEAKER_OPTIONS = ("speakers", "min_speakers", "max_speakers")      # they don't change what Whisper hears


def parse_clip(clip):
    """'1:30-4:00' or '90-240' -> (90.0, 240.0)."""
    if not clip:
        return None

    def secs(x):
        out = 0.0
        for part in x.strip().split(":"):
            out = out * 60 + float(part)
        return out
    try:
        a, b = (secs(x) for x in clip.split("-"))
    except ValueError:
        raise Problem(f"Clip range '{clip}' should look like 1:30-4:00 or 90-240.")
    if b <= a:
        raise Problem("The clip range ends before it starts.")
    return a, b


def _python(s, key, name):
    p = config.runtime(s, key)
    if not p.exists():
        raise Problem(f"{name} not found: {p}. It comes with a model downloaded in Settings → Models, or set it in "
                      "Settings → Runtimes.")
    return p


def _check_folder(media):
    """The Transcript goes next to the video: find out now whether that works, not after the listening."""
    probe = media.with_name(f"{media.stem}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        probe.touch()
        config.retry(probe.unlink)
    except OSError as e:
        raise Problem(f"The Transcript is saved next to the video, but nothing can be saved in {media.parent} "
                      f"({e.strerror}). Copy the video to another folder and open it there.")


def _remove(file):
    try:
        file.unlink(missing_ok=True)
    except OSError:
        pass            # open somewhere; media.prune() gets it later


def _worker(python, script, job):
    config.CACHE.mkdir(parents=True, exist_ok=True)
    # stderr to a file: a pipe nobody reads fills up with library warnings and stalls the worker
    log = config.CACHE / (Path(script).stem + ".log")
    with open(log, "w", encoding="utf-8") as err:
        p = config.spawn([str(python), "-u", str(WORKERS / script)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=err, encoding="utf-8")
    p.log = log
    try:
        p.stdin.write(json.dumps(job) + "\n")
        p.stdin.close()
    except OSError:
        pass            # it ended at once; _messages() says why
    return p


def _messages(p, what):
    finished = False
    with p.stdout:
        for line in p.stdout:
            if line.startswith("{"):        # anything else is a library printing; the worker's log has it
                m = json.loads(line)
                if m.get("cpu"):
                    raise Problem(f"{what} can't use the graphics card, and the processor would be very slow. "
                                  f"{m['error']} (full log: {p.log})", force=True)
                if "error" in m:
                    raise Problem(f"{what} failed: {m['error']}")
                finished = finished or "done" in m or "turns" in m
                yield m
    if p.wait() and not finished:       # a crash while it unloads the model costs nothing
        last = (p.log.read_text("utf-8", "replace").strip().splitlines() or ["no message"])[-1][:300]
        raise Problem(f"{what} stopped unexpectedly: {last} (full log: {p.log})")


def _where(m):
    return " on the processor (slow)" if m["ready"] == "cpu" else ""


def _heard_before(file, key):
    """The Whisper worker's messages from an earlier run with the same key that didn't get to save its Transcript."""
    kept = []
    try:
        first, *rows = file.read_text("utf-8").splitlines()
        if json.loads(first) == key:
            for row in rows:
                kept.append(json.loads(row))
    except (OSError, ValueError):       # no such file, or it was stopped in the middle of writing the last row
        pass
    return kept


@config.job_lock("Transcribing")
def run(media, options=None, on_event=print, force=False):
    """Transcribe `media` and save its Transcript. on_event(kind, data) gets: ("note", str), ("warning", str) for a
    note that must not be missed, ("stage", str), ("info", {...}), ("progress", 0..1), ("words", [[w, s, e, p], ...]) per heard segment, ("speakers", n).
    Raising from on_event cancels: the workers are stopped. force: go ahead with a busy graphics card, or without one.
    Returns the Transcript."""
    media = Path(media).resolve()
    if not media.exists():
        raise Problem(f"Not found: {media}")
    _check_folder(media)
    aside = T.set_aside(media)
    if aside:
        on_event("warning", f"The old transcript was damaged and couldn't be read. It is kept as {aside.name}.")
    if T.path_for(media).exists():
        T.load(media)       # refuses when the Transcript belongs to a same-named file (talk.mp4 / talk.mov)
    s = config.load()
    o = {**DEFAULTS, **{k: v for k, v in (options or {}).items() if v is not None}}
    model = config.find_model(config.whisper_models(s), o["model"] or s["whisper_model"])
    lang = None if o["language"] in (None, "", "auto") else o["language"]
    if lang is None and model.name.lower().endswith("-sr"):
        # shortcut: a model fine-tuned on one language can't tell languages; the "-sr" name is how it's
        # recognised. Generalise if other language-tuned models get added.
        lang = "sr"
        on_event("note", f"{model.name} only knows Serbian, so the language is set to sr.")
    # all checked now, so a missing part doesn't show up only after the listening
    whisper_python = _python(s, "whisper_python", "Whisper Python")
    diarize_python, pyannote = config.runtime(s, "diarize_python"), config.runtime(s, "pyannote")
    if o["denoise"] and not (Path(s["models"]) / "uvr" / "Kim_Vocal_2.onnx").exists():
        raise Problem("The denoise model isn't there. Download it in Settings → Models, or turn Denoise with AI off.")
    n = None if o["speakers"] in (None, "", "auto") else int(o["speakers"])
    if not n and o["min_speakers"] and o["max_speakers"] and o["min_speakers"] > o["max_speakers"]:
        raise Problem(f"The fewest Speakers ({o['min_speakers']}) can't be more than the most ({o['max_speakers']}).")
    clip = parse_clip(o["clip"])
    file = M.info(s, media)
    duration, tracks = file["duration"], len(file["tracks"])
    if not tracks:
        raise Problem("This file has no sound to transcribe.")
    o["track"] = track = None if o["track"] in (None, "") else int(o["track"])
    if track is not None and not 1 <= track <= tracks:
        raise Problem(f"There is no sound track {track} in {media.name}; it has {tracks}.")

    offset = clip[0] if clip else 0.0
    span = (min(clip[1], duration or clip[1]) - clip[0]) if clip else duration
    words, info = [], {}

    def hear(m):
        if "info" in m and not info:
            info.update(m["info"])
            on_event("info", info)
        elif "seg" in m:
            words.extend(m["seg"])
            on_event("words", m["seg"])

    def listened():
        on_event("progress", 0.9 * min(1.0, (words[-1][2] - offset) / span) if span > 0 else 0)

    heard = M.cache_name(media, ".heard.jsonl")
    key = {"model": str(model), "language": lang, "options": {k: o[k] for k in DEFAULTS if k not in SPEAKER_OPTIONS}}
    kept = _heard_before(heard, key)
    all_heard = {"done": True} in kept

    free, warn = config.gpu(LIGHT_MIB, force)
    if warn:
        on_event("note", warn)
    if 0 < free < NEED_MIB and not all_heard and not o["compute_type"].startswith("int8"):
        o["compute_type"] = "int8_float16"
        on_event("note", f"The graphics card has {free / 1024:.1f} GB free, so Whisper uses its lighter setting (int8_float16).")

    for m in kept:
        hear(m)
    if words:
        on_event("note", "Everything was heard last time; only the speakers are left." if all_heard else
                 f"Going on from {E.clock(words[-1][2])}, where it stopped last time.")
        listened()

    on_event("stage", "Reading the sound")
    picture = bool(file["video"])
    wav = M.extract_wav(s, media, clip, track=track, picture=picture)
    voice = config.CACHE / "denoise"        # the denoise model's own files
    procs = []
    try:
        if o["denoise"]:
            full = M.extract_wav(s, media, clip, full=True, track=track, picture=picture)
            try:
                on_event("stage", "Loading the denoise model")
                shutil.rmtree(voice, ignore_errors=True)        # left by an app that was killed
                voice.mkdir(parents=True, exist_ok=True)
                p = _worker(whisper_python, "voice_worker.py",
                            {"wav": str(full), "out": str(wav), "tmp": str(voice), "allow_cpu": force,
                             "model_dir": str(Path(s["models"]) / "uvr"), "ffmpeg": shutil.which(s["ffmpeg"])})
                procs.append(p)
                for m in _messages(p, "Denoise"):
                    if "ready" in m:
                        on_event("stage", f"Denoising{_where(m)}")
            finally:
                for p in procs:
                    config.kill(p)
                _remove(full)
                shutil.rmtree(voice, ignore_errors=True)
        if not all_heard:
            on_event("stage", "Loading the speech model")
            config.write_text(heard, "".join(json.dumps(m) + "\n" for m in [key, *kept]))
            p = _worker(whisper_python, "whisper_worker.py",
                        {"wav": str(wav), "model": str(model), "language": lang or info.get("language"), "options": o,
                         "offset": offset, "start": words[-1][2] - offset if words else 0.0, "allow_cpu": force})
            procs.append(p)
            with open(heard, "a", encoding="utf-8") as keep:
                for m in _messages(p, "Whisper"):
                    if "ready" in m:
                        on_event("stage", f"Listening{_where(m)}")
                        continue
                    keep.write(json.dumps(m) + "\n")
                    keep.flush()
                    hear(m)
                    if "seg" in m:
                        listened()
        if not words:
            _remove(heard)          # nothing worth going on from
            raise Problem("Whisper heard no speech in this file.")
        on_event("progress", 0.9)

        turns, told_apart = [], diarize_python.exists() and pyannote.exists()
        if told_apart:
            on_event("stage", "Telling speakers apart")
            try:
                p = _worker(diarize_python, "diarize_worker.py",
                            {"wav": str(wav), "model": str(pyannote), "num": n, "allow_cpu": force,
                             "min": o["min_speakers"], "max": o["max_speakers"], "offset": offset})
                procs.append(p)
                for m in _messages(p, "Speaker detection"):
                    if "ready" in m:
                        on_event("stage", f"Telling speakers apart{_where(m)}")
                    turns = m.get("turns", turns)
            except (Problem, OSError) as e:     # the words took the time; they are kept
                if getattr(e, "force", False):
                    raise                       # the user may choose the processor; nothing is heard twice
                told_apart = False
                # after Cancel (which stops the worker) this raises, so a cancelled run isn't saved as one Speaker
                on_event("warning", f"The speakers couldn't be told apart, so every Line is Speaker 1. {e}")
        else:
            on_event("note", "Every Line is Speaker 1: the speaker model isn't there. Once it is downloaded (Settings → Models), "
                             "Transcribe again only has to tell the speakers apart.")
    finally:
        for p in procs:
            config.kill(p)
        _remove(wav)

    lines, ids = T.build_lines(words, T.assign_speakers(words, turns))
    on_event("speakers", len(ids))
    on_event("progress", 1.0)
    t = T.new(media, lines, ids, {
        "transcribed": datetime.now().isoformat(), "duration": duration, "language": info.get("language") or lang, "model": model.name,
        "options": {k: o[k] for k in DEFAULTS}, "style": s["style"]})
    try:
        with config.edit_lock():
            if T.path_for(media).exists():
                T.backup(media)
            C.commit(media, t, config.load())       # fresh: settings may have changed while it listened
    except OSError as e:
        raise Problem(f"The Transcript couldn't be saved next to the video: {e}. The words are kept: transcribe again "
                      f"with the same settings, and nothing has to be heard again.")
    if told_apart:          # else transcribing again needs only the speaker step
        _remove(heard)
    config.remember(media)
    return t
