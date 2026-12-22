"""Everything FFmpeg does: read what a file holds, take out its sound for Whisper, make Preview copies, and make the
Subtitled copy."""
import hashlib
import json
import re
import subprocess
import time
import uuid
from pathlib import Path

from . import config
from .config import CACHE, Problem

# What the app's player (Chromium in WebView2) plays without help.
PLAY_CONTAINERS = {"mov,mp4,m4a,3gp,3g2,mj2", "webm", "matroska,webm", "mp3", "wav", "ogg", "flac", "aac"}
PLAY_VIDEO = {"h264", "vp8", "vp9", "av1"}
PLAY_AUDIO = {"aac", "mp3", "opus", "vorbis", "flac", "pcm_s16le", "pcm_f32le", "pcm_u8"}

# Whisper's two-letter codes to the three-letter ones MP4/MKV subtitle tracks take.
# shortcut: only common languages are mapped, the rest get "und"; add rows when another language turns up.
LANG3 = {"sr": "srp", "hr": "hrv", "bs": "bos", "sl": "slv", "mk": "mkd", "en": "eng", "de": "deu", "fr": "fra",
         "es": "spa", "it": "ita", "pt": "por", "ru": "rus", "uk": "ukr", "pl": "pol", "cs": "ces", "sk": "slk",
         "hu": "hun", "ro": "ron", "bg": "bul", "el": "ell", "tr": "tur", "nl": "nld", "sv": "swe", "no": "nor",
         "da": "dan", "fi": "fin", "ja": "jpn", "zh": "zho", "ko": "kor", "ar": "ara", "he": "heb", "hi": "hin"}


def _run(s, args, what):
    try:
        p = config.spawn(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8", errors="replace")
    except OSError:
        raise Problem("FFmpeg isn't installed. Install it and start AutoCaption again.")
    try:
        out, err = p.communicate()
    except BaseException:
        config.kill(p)
        raise
    if p.returncode:
        raise Problem(f"FFmpeg could not {what}: {err.strip().splitlines()[-1] if err.strip() else p.returncode}")
    return out


def part(out):
    """A temporary name for a file being made (same ending: FFmpeg goes by it)."""
    return out.with_name(f"{out.stem}.{uuid.uuid4().hex[:8]}.part{out.suffix}")


def _make(s, args, out, what):
    """Let FFmpeg write `out` through a temporary file: a stopped or failed run leaves nothing half made."""
    tmp = part(out)
    try:
        _run(s, [s["ffmpeg"], "-y", "-v", "error", *args, str(tmp)], what)
        config.replace(tmp, out)
    except PermissionError:
        raise Problem(f"{out.name} can't be replaced: it is open in another program. Close it there and try again.")
    finally:
        tmp.unlink(missing_ok=True)
    return out


def probe(s, media):
    out = _run(s, [s["ffprobe"], "-v", "error", "-show_format", "-show_streams", "-of", "json", str(media)], "read the file")
    return json.loads(out)


def info(s, media):
    p = probe(s, media)
    v = next((x for x in p["streams"] if x["codec_type"] == "video" and not x.get("disposition", {}).get("attached_pic")), None)
    sound = [x for x in p["streams"] if x["codec_type"] == "audio"]
    a = sound[0] if sound else None
    return {"duration": float(p["format"].get("duration") or 0), "container": p["format"]["format_name"],
            "video": v and v["codec_name"], "audio": a and a["codec_name"],
            "fps": v and _fps(v.get("avg_frame_rate") or v.get("r_frame_rate")),
            "size": v and [v["width"], v["height"]], "pix_fmt": v and v.get("pix_fmt"),
            "tracks": [_track(n, x) for n, x in enumerate(sound, 1)]}


def _track(n, stream):
    tags = stream.get("tags", {})
    lang = tags.get("language")
    return {"n": n, "language": None if lang == "und" else lang, "title": tags.get("title"),
            "channels": stream.get("channels")}


def _fps(rate):
    n, _, d = (rate or "0/1").partition("/")
    return round(float(n) / float(d or 1), 3) if float(d or 1) else None


def _picture_plays(i):
    return i["video"] in PLAY_VIDEO and (i["video"] != "h264" or i["pix_fmt"] in ("yuv420p", "yuvj420p"))   # no 10-bit or 4:2:2 H.264


def playable(i):
    return (i["container"] in PLAY_CONTAINERS and (i["video"] is None or _picture_plays(i))
            and (i["audio"] is None or i["audio"] in PLAY_AUDIO))


def cache_name(media, ext):
    """A file in the cache made from this version of the media; prune() goes by the 16-digit key."""
    st = Path(media).stat()
    key = hashlib.sha1(f"{Path(media).resolve()}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:16]
    return CACHE / f"{Path(media).stem}.{key}{ext}"


def extract_wav(s, media, clip=None, full=False, track=None, picture=False):
    """16 kHz mono WAV of the sound (optionally only clip=(start, end) seconds) in the cache. Both Whisper and the
    speaker detection read this one file. full: 44.1 kHz stereo instead, what the denoise model takes. track: which
    sound track, from 1 (the first one unless given). Its time 0 is the video's (or the clip's start): sound that
    starts later than the picture, or has a gap, gets silence there. picture: the file has a video stream, so let FFmpeg
    read it too: in MPEG files (.mts, .mpg) time 0 is otherwise where the sound starts."""
    CACHE.mkdir(parents=True, exist_ok=True)
    out = cache_name(media, (f".{clip[0]:g}-{clip[1]:g}" if clip else "") + (f".t{track}" if track else "")
                     + (".full.wav" if full else ".wav"))
    cut = ["-ss", f"{clip[0]}", "-to", f"{clip[1]}"] if clip else []
    fmt = ["-ac", "2", "-ar", "44100"] if full else ["-ac", "1", "-ar", "16000"]
    look = ["-map", "0:V:0", "-c", "copy", "-f", "null", "-"] if picture else []
    return _make(s, [*cut, "-i", str(media), *look, "-map", f"0:a:{(track or 1) - 1}", "-af", "aresample=async=1:first_pts=0",
                     *fmt, "-c:a", "pcm_s16le"], out, "take the sound out of the file")


def preview(s, media, failed=False, track=None):
    """The file the editor plays: the original if the player can play it, else a Preview copy in the cache
    (made once, reused). failed: the player tried that and couldn't (a damaged file in a format it knows). track: the
    sound track to hear, from 1; with any but the first it is always a copy, as the player can't choose one.
    Returns (path, made_now)."""
    media = Path(media).resolve()
    if not media.exists():          # FFmpeg would also take a web address, and ask there for it
        raise Problem(f"Not found: {media}")
    i = info(s, media)
    tracks = len(i["tracks"])
    if not track or track > tracks:
        track = 1
    # the picture can stay as it is when only the sound is another one: quick, also for a long video. (MP4 takes no VP8.)
    keep = tracks > 1 and _picture_plays(i) and i["video"] != "vp8" and not failed
    out = cache_name(media, (f".t{track}" if tracks > 1 else "") + (".mp4" if i["video"] else ".m4a"))
    kept = out.with_suffix(".kept.mp4")         # a name of its own: when it doesn't play, the other one is made
    for f in (out, kept) if keep else (out,):
        if f.exists():
            f.touch()           # still used: prune() goes by age
            return f, False
    if playable(i) and not failed and track == 1:
        return media, False
    CACHE.mkdir(parents=True, exist_ok=True)
    sound = ["-map", f"0:a:{track - 1}", "-c:a", "aac", "-b:a", "160k"] if i["audio"] else ["-an"]
    if keep:
        args = ["-map", "0:V:0", "-c:v", "copy", *sound, "-movflags", "+faststart"]
    elif i["video"]:
        # on the processor, not the card's encoder: the card is kept free for the models (a 720p copy is quick anyway)
        args = ["-map", "0:V:0", "-vf", "scale=-2:'trunc(min(720,ih)/2)*2'", "-pix_fmt", "yuv420p", "-c:v", "libx264",
                "-crf", "26", "-preset", "veryfast", *sound, "-movflags", "+faststart"]
    else:
        args = sound
    return _make(s, ["-i", str(media), *args], kept if keep else out, "make a preview copy"), True


def subtitled_copy(s, media, srt, language):
    """A copy of the video with the SRT as a subtitle track, tagged with the language and on by default. Nothing is
    re-encoded. MKV keeps SRT text; MOV stays MOV (ProRes and PCM sound don't fit in MP4); everything else becomes MP4,
    both with the MP4/MOV subtitle format."""
    media = Path(media)
    ext = media.suffix.lower()
    mkv = ext == ".mkv"
    out = media.with_name(media.stem + ".subtitled" + (ext if ext in (".mkv", ".mov") else ".mp4"))
    # shortcut: only the video and sound streams of the original are kept (its own subtitle tracks and data streams,
    # e.g. MOV timecode, are dropped); keep them if a source with its own subtitles needs it.
    return _make(s, ["-i", str(media), "-i", str(srt), "-map", "0:v?", "-map", "0:a?",
                     "-map", "1:0", "-c", "copy", "-c:s", "srt" if mkv else "mov_text",
                     "-metadata:s:s:0", f"language={LANG3.get(language or '', 'und')}", "-disposition:s:0", "default"],
                 out, "make the subtitled copy")


def cache_size():
    return sum(f.stat().st_size for f in CACHE.glob("*") if f.is_file()) if CACHE.exists() else 0


def clear_cache(pattern=r"\.[0-9a-f]{16}\.(?!heard\.)", before=float("inf")):
    """Remove the Preview copies and sound in the cache, or the files last changed before a time and with names like
    pattern. Words heard by an unfinished job stay: the user was told they are kept."""
    for f in CACHE.glob("*"):
        try:
            if f.is_file() and re.search(pattern, f.name) and f.stat().st_mtime < before:
                f.unlink()
        except OSError:
            pass            # in use: playing, or a running worker's log


def prune():
    """Remove what the app made for a file (Preview copies, sound, words heard so far) and nobody used for 30 days."""
    clear_cache(r"\.[0-9a-f]{16}\.", time.time() - 30 * 86400)
