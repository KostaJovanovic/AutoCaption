"""The Output styles, written next to the video: video.txt (plain), video.speakers.txt (a paragraph per speaker turn),
video.timed.txt (the same with timestamps), video.srt, and the Subtitled copy."""
from pathlib import Path

from . import captions as C, config, media as M, transcript as T

KINDS = ["plain", "speakers", "timed", "srt", "subtitled"]
SUFFIX = {"plain": ".txt", "speakers": ".speakers.txt", "timed": ".timed.txt", "srt": ".srt"}


def turns(t):
    """Consecutive Lines of one Speaker joined: [(speaker id, start, text)]."""
    out = []
    for line in t["lines"]:
        if out and out[-1][0] == line["speaker"]:
            out[-1][2].append(T.text(line))
        else:
            out.append((line["speaker"], T.start(line), [T.text(line)]))
    return [(sid, s, " ".join(parts)) for sid, s, parts in out]


def clock(secs):
    secs = int(secs)
    h, m, s = secs // 3600, secs // 60 % 60, secs % 60
    return f"{h}:{m:02}:{s:02}" if h else f"{m:02}:{s:02}"


def srt_time(secs):
    ms = round(secs * 1000)
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def plain(t):
    return "\n\n".join(text for _, _, text in turns(t)) + "\n"


def speakers(t):
    return "\n\n".join(f"{T.speaker_name(t, sid)}: {text}" for sid, _, text in turns(t)) + "\n"


def timed(t):
    return "\n\n".join(f"[{clock(s)}] {T.speaker_name(t, sid)}: {text}" for sid, s, text in turns(t)) + "\n"


def srt(caps, colors=False):
    """SRT from Captions. colors: wrap each one in <font color> (many players show it; the Subtitled copy doesn't
    use it)."""
    out = []
    for i, c in enumerate(caps, 1):
        body = "\n".join(c["rows"])
        if colors and c.get("color"):
            body = f'<font color="{c["color"]}">{body}</font>'
        out.append(f"{i}\n{srt_time(c['start'])} --> {srt_time(c['end'])}\n{body}\n")
    return "\n".join(out)


def _write(p, text):
    try:
        config.write_text(p, text)
    except PermissionError:
        raise config.Problem(f"{p.name} can't be written: it is open in another program, or its folder is read-only. "
                             f"Close it there and export again.")


def run(media, t, s, kinds):
    """Write the chosen outputs; returns their paths. Existing files are replaced."""
    media = Path(media)
    stem = media.with_name(media.stem)
    written = []
    text_out = {"plain": plain, "speakers": speakers, "timed": timed}
    for k in kinds:
        if k in text_out:
            p = Path(str(stem) + SUFFIX[k])
            _write(p, text_out[k](t))
            written.append(p)
    if "srt" in kinds or "subtitled" in kinds:
        caps = C.cut(t, s["captions"])
        p = Path(str(stem) + SUFFIX["srt"])
        if "srt" in kinds:
            _, st = C.style_of(t, s)
            if st["speaker_colors"]:
                C.color(t, caps)
            _write(p, srt(caps, st["speaker_colors"]))
            written.append(p)
        if "subtitled" in kinds:
            M.CACHE.mkdir(parents=True, exist_ok=True)
            plain_srt = M.part(M.cache_name(media, ".plain.srt"))
            try:
                plain_srt.write_text(srt(caps), "utf-8")
                written.append(M.subtitled_copy(s, media, plain_srt, t.get("language")))
            finally:
                plain_srt.unlink(missing_ok=True)
    return written
