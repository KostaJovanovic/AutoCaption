"""The Transcript: one JSON file next to the video (video.mp4 -> video.autocaption.json) with its Lines, Words,
Speakers and Suggestions, and every edit the editor (or the CLI) makes to it.

A Line: {"id", "speaker", "words": [{"w", "s", "e", "p", "ok"?}], "as_heard"?, "confirmed"?}
  w text, s/e start/end seconds in the original media, p Whisper's probability (None for typed words),
  ok: the user confirmed it. as_heard: the text before the first change. A Line's start/end/text come from its Words.
A Speaker: {"name", "gender"} keyed "S1", "S2", …
A Suggestion: {"id", "kind": "text", "line", "base", "text"} or {"id", "kind": "speaker", "speaker", "name",
  "gender", "quote"}; base is the Line's text when it was made (an edit since then makes it stale)."""
import difflib
import glob
import json
import re
import shutil
from bisect import bisect_left
from datetime import datetime, timedelta
from pathlib import Path

from .config import Problem, edit_lock, log, retry, write_json

VERSION = 1
SENTENCE_END = (".", "?", "!", "…")
PAUSE = 1.5         # seconds of silence that end a Line
LONGEST = 40        # words in a Line at most
MIN_WORD = 0.08     # seconds a typed word needs at least, so the playing word can be highlighted
KEEP_BACKUPS = 10


def path_for(media):
    media = Path(media)
    return media.with_name(media.stem + ".autocaption.json")


def _whole(line):
    """Whether a Line has all that is read without asking. (json.loads makes only plain types.)"""
    return (re.fullmatch(r"L\d+", line["id"]) and re.fullmatch(r"S\d+", line["speaker"])
            and isinstance(line["words"], list) and line["words"]
            and all(isinstance(w["w"], str) and type(w["s"]) in (int, float) and type(w["e"]) in (int, float)
                    and type(w.get("p")) in (int, float, type(None)) for w in line["words"]))


def _read(p):
    """The Transcript in a file, or None when it can't be read as one. Transcripts are passed on with their videos, and
    ids go into the page as they are: one that isn't an id could hold a script."""
    try:
        t = json.loads(retry(lambda: p.read_text("utf-8")))
        if t.get("version", VERSION) > VERSION:
            return t            # it may look different, and is never used: load() says why
        ok = (isinstance(t["lines"], list) and isinstance(t["speakers"], dict) and isinstance(t["suggestions"], list)
              and all(map(_whole, t["lines"]))
              and all(re.fullmatch(r"S\d+", k) and "name" in v.keys() for k, v in t["speakers"].items())
              and all(re.fullmatch(r"G\d+", g["id"]) and all(isinstance(g[k], str) for k in (
                  ("line", "base", "text") if g["kind"] == "text" else ("speaker", "name"))) for g in t["suggestions"]))
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    return t if ok else None


def _claim(media, t):
    """The name of the same-named file next to the video (talk.mov and talk.mp4) that Transcript t belongs to. None when
    it is the video's own, also after the two were renamed or copied; t gets the video's name then."""
    media = Path(media)
    other = media.parent / Path(str(t.get("media"))).name
    if other.is_file() and path_for(other) == path_for(media) and not (media.exists() and other.samefile(media)):
        return other.name
    t["media"] = media.name
    return None


def load(media):
    p = path_for(media)
    if not p.exists():
        raise Problem(f"No Transcript yet for {Path(media).name}. Run 'autocaption transcribe' first.")
    t = _read(p)
    if t is None:
        raise Problem(f"{p.name} is damaged and can't be read. "
                      + ("Restore an earlier transcript, or transcribe again." if backups(media) else "Transcribe again."))
    if t.get("version", VERSION) > VERSION:
        raise Problem(f"{p.name} was saved by a newer AutoCaption. Update AutoCaption to open it.")
    other = _claim(media, t)
    if other:
        raise Problem(f"{p.name} belongs to {other}, not {Path(media).name}: the two files would share it. "
                      f"Rename one of them first.")
    return t


def save(media, t):
    write_json(path_for(media), t)


def set_aside(media):
    """Rename the video's Transcript file if it can't be read, so a new one can take its place. Returns the new path,
    or None when there is nothing to set aside."""
    p = path_for(media)
    with edit_lock():
        if not p.exists() or _read(p) is not None:
            return None
        aside = p.with_name(f"{Path(media).stem}.autocaption.damaged_{datetime.now():%Y-%m-%d_%H-%M-%S}.json")
        retry(lambda: p.replace(aside))
        log(f"{p} is damaged; kept as {aside.name}")
        return aside


# --- earlier Transcripts ----------------------------------------------------------------------------------------

def backup(media):
    """Keep a copy of the current Transcript before it is replaced, under a new name each time, and let go of this
    video's oldest ones. Returns its path."""
    media, when = Path(media), datetime.now()
    with edit_lock():
        earlier = backups(media)
        if earlier:             # it must sort as the newest, also when the clock was set back
            when = max(when, datetime.fromisoformat(earlier[0]["time"]) + timedelta(seconds=1))
        while (p := media.with_name(f"{media.stem}.autocaption.{when:%Y-%m-%d_%H-%M-%S}.bak.json")).exists():
            when += timedelta(seconds=1)
        shutil.copyfile(path_for(media), p)
        for old in earlier[KEEP_BACKUPS - 1:]:
            try:
                p.with_name(old["name"]).unlink()
            except OSError:
                pass            # open somewhere; the next backup tries again
    return p


def _backup_files(media):
    """The video's readable backups, newest first: [(time, path, Transcript)]."""
    media, out = Path(media), []
    for p in media.parent.glob(glob.escape(media.stem) + ".autocaption.*bak.json"):
        t = _read(p)
        if t is None or t.get("version", VERSION) > VERSION or _claim(media, t):
            continue
        m = re.search(r"(\d{4}-\d\d-\d\d)_(\d\d)-(\d\d)-(\d\d)\.bak\.json$", p.name)
        when = "{}T{}:{}:{}".format(*m.groups()) if m else f"{datetime.fromtimestamp(p.stat().st_mtime):%Y-%m-%dT%H:%M:%S}"
        out.append((when, p, t))
    return sorted(out, key=lambda b: b[0], reverse=True)


def backups(media):
    """Earlier Transcripts of this video, newest first; "time" is when each was replaced."""
    return [{"name": p.name, "time": when, "lines": len(t["lines"]), "model": t.get("model")}
            for when, p, t in _backup_files(media)]


def restore(media, name):
    """Bring a backup back (the current Transcript is backed up first). Returns it, saved as the video's Transcript;
    the captions file is the caller's to refresh (captions.write)."""
    with edit_lock():
        t = next((t for _, p, t in _backup_files(media) if p.name == name), None)
        if t is None:
            raise Problem(f"There is no earlier transcript {name} for {Path(media).name}.")
        if not set_aside(media) and path_for(media).exists():
            load(media)         # refuses when the current one is another video's
            backup(media)
        save(media, t)
    return t


# --- reading a Line ---------------------------------------------------------------------------------------------

def text(line):
    # shortcut: Words are joined with spaces, so Chinese/Japanese text gets spaces between words; fix when needed.
    return " ".join(w["w"] for w in line["words"])


def start(line):
    return line["words"][0]["s"]


def end(line):
    return line["words"][-1]["e"]


def level(w, s):
    """0 sure, 1 unsure, 2 very unsure."""
    if w.get("ok") or w.get("p") is None:
        return 0
    return 2 if w["p"] < s["very_unsure"] else 1 if w["p"] < s["unsure"] else 0


def marked(line, s):
    return any(level(w, s) == 2 for w in line["words"])


def find(t, line_id):
    for i, line in enumerate(t["lines"]):
        if line["id"] == line_id:
            return i, line
    raise Problem(f"No Line {line_id}.")


def speaker_name(t, sid):
    return t["speakers"].get(sid, {}).get("name") or sid


# --- building a Transcript from Whisper's words and the speaker turns ---------------------------------------------

def assign_speakers(words, turns):
    """Speaker index per word: the turn it overlaps most, else the nearest turn; 0 if there are no turns. Between
    equals, the first turn in the list."""
    out = [0] * len(words)
    if not turns:
        return out
    by_start = sorted(range(len(turns)), key=lambda k: turns[k][0])
    starts, ends = {}, {}           # time -> the first turn that starts / ends then
    for k, (a, b, _) in enumerate(turns):
        starts.setdefault(a, k)
        ends.setdefault(b, k)
    start_times, end_times = sorted(starts), sorted(ends)

    def nearest(times, first, at):
        i = bisect_left(times, at)
        return [(abs(at - x), first[x]) for x in times[max(0, i - 1):i + 1]]

    begun, now = 0, []              # turns that may overlap this word or a later one
    for i in sorted(range(len(words)), key=lambda i: words[i][1]):
        s, e = words[i][1], words[i][2]
        while begun < len(by_start) and turns[by_start[begun]][0] < e:
            now.append(by_start[begun])
            begun += 1
        now = [k for k in now if turns[k][1] > s]
        overlap, k = max(((min(turns[k][1], e) - max(turns[k][0], s), -k) for k in now), default=(0, 0))
        if overlap > 0:
            out[i] = turns[-k][2]
        else:
            out[i] = turns[min(nearest(end_times, ends, s) + nearest(start_times, starts, e))[1]][2]
    return out


def build_lines(words, speakers):
    """Lines from [[word, start, end, p]] and one speaker index per word: a new Line at a change of speaker, after
    a sentence end, after a long pause, or when a Line gets too long. Speakers become S1, S2… by first appearance."""
    order, lines = {}, []
    for i, (w, who) in enumerate(zip(words, speakers)):
        sid = order.setdefault(who, f"S{len(order) + 1}")
        prev = words[i - 1] if i else None
        new = (not lines or sid != lines[-1]["speaker"] or prev[0].endswith(SENTENCE_END)
               or w[1] - prev[2] > PAUSE or len(lines[-1]["words"]) >= LONGEST)
        if new:
            lines.append({"id": f"L{len(lines) + 1}", "speaker": sid, "words": []})
        lines[-1]["words"].append({"w": w[0], "s": w[1], "e": w[2], "p": w[3]})
    return lines, list(order.values())


def new(media, lines, speaker_ids, meta):
    return {"version": VERSION, "media": Path(media).name, **meta,
            "speakers": {sid: {"name": f"Speaker {sid[1:]}", "gender": None} for sid in speaker_ids},
            "lines": lines, "next_line": len(lines) + 1, "suggestions": [], "next_suggestion": 1}


# --- edits ------------------------------------------------------------------------------------------------------

def _new_id(t):
    t["next_line"] += 1
    return f"L{t['next_line'] - 1}"


def set_text(t, line_id, new_text):
    """Replace a Line's text. Words left as they were keep their timing; changed and new words share the time
    between their unchanged neighbours evenly. Empty text deletes the Line."""
    i, line = find(t, line_id)
    old = line["words"]
    tokens = new_text.split()
    if not tokens:
        del t["lines"][i]
        return None
    if tokens == [w["w"] for w in old]:
        return line
    line.setdefault("as_heard", text(line))
    lo_all, hi_all = old[0]["s"], old[-1]["e"]
    out, next_start = [], None
    for op, a1, a2, b1, b2 in difflib.SequenceMatcher(a=[w["w"] for w in old], b=tokens, autojunk=False).get_opcodes():
        if op == "equal":
            kept = [dict(w) for w in old[a1:a2]]
            if next_start is not None:      # this word gave up its first half to the new words before it
                kept[0]["s"], next_start = next_start, None
            out += kept
            continue
        if op == "delete":
            continue
        # the gap this run fills: from the previous kept word's end to the next kept word's start; replaced
        # words' own time belongs to the gap too
        lo = out[-1]["e"] if out else lo_all
        hi = old[a2]["s"] if a2 < len(old) else hi_all
        if op == "replace":
            lo, hi = min(lo, old[a1]["s"]), max(hi, old[a2 - 1]["e"])
        hi = max(hi, lo)
        n = b2 - b1
        if hi - lo < MIN_WORD * n:
            # no room between the neighbours: take the second half of the word before and the first half of the
            # word after (those two get shorter)
            if out:
                lo = out[-1]["e"] = round(min(lo, (out[-1]["s"] + out[-1]["e"]) / 2), 3)
            if a2 < len(old):
                hi = next_start = round(max(hi, (old[a2]["s"] + old[a2]["e"]) / 2), 3)
        step = (hi - lo) / n
        out += [{"w": tokens[b1 + k], "s": round(lo + k * step, 3), "e": round(lo + (k + 1) * step, 3), "p": None}
                for k in range(n)]
    line["words"] = out
    return line


def replace_all(t, find, repl, match_case=False):
    """Replace every `find` in the Lines' texts with `repl`; a match may span words. A Line whose text has a
    Suggestion waiting is left alone, as in the editor. Returns {"changed": places replaced, "skipped": Lines left
    alone}."""
    if not find:
        raise Problem("Type the text to find first.")
    pattern = re.compile(re.escape(find), 0 if match_case else re.IGNORECASE)
    waiting = {(g["line"], g["base"]) for g in t["suggestions"] if g["kind"] == "text"}
    changed = skipped = 0
    for line in list(t["lines"]):
        old = text(line)
        new, n = pattern.subn(lambda m: repl, old)
        if new.split() == old.split():
            continue
        if (line["id"], old) in waiting:
            skipped += 1
        else:
            set_text(t, line["id"], new)
            changed += n
    return {"changed": changed, "skipped": skipped}


def _heard_at(line, at):
    """Where in the words of as_heard the cut before the Line's word `at` falls."""
    heard = line["as_heard"].split()
    ops = difflib.SequenceMatcher(a=heard, b=[w["w"] for w in line["words"]], autojunk=False).get_opcodes()
    a1, a2, b1, b2 = next(op[1:] for op in ops if op[4] >= at)
    return heard, a1 + round((at - b1) * (a2 - a1) / (b2 - b1))


def split(t, line_id, at):
    """Split a Line before its word number `at` (0-based). Returns the new second Line."""
    i, line = find(t, line_id)
    if not 0 < at < len(line["words"]):
        raise Problem(f"A Line can only be split between its words (1 to {len(line['words']) - 1}).")
    second = {"id": _new_id(t), "speaker": line["speaker"], "words": line["words"][at:]}
    if line.get("confirmed"):
        second["confirmed"] = True
    heard = None
    if "as_heard" in line:
        heard, cut = _heard_at(line, at)
    line["words"] = line["words"][:at]
    if heard is not None:           # each half keeps its own part, unless that part was never changed
        for half, part in ((line, heard[:cut]), (second, heard[cut:])):
            half["as_heard"] = " ".join(part)
            if half["as_heard"] == text(half):
                del half["as_heard"]
    t["lines"].insert(i + 1, second)
    return second


def merge(t, line_id):
    """Merge a Line into the Line above it (which keeps its Speaker). Returns the merged Line."""
    i, line = find(t, line_id)
    if i == 0:
        raise Problem("The first Line has no Line above it to merge into.")
    above = t["lines"][i - 1]
    if "as_heard" in line or "as_heard" in above:
        above["as_heard"] = f"{above.get('as_heard', text(above))} {line.get('as_heard', text(line))}".strip()
    above["words"] += line["words"]
    above["confirmed"] = bool(above.get("confirmed") and line.get("confirmed"))
    del t["lines"][i]
    return above


def confirm(t, line_id):
    """The user checked the Line: its unsure marks clear."""
    _, line = find(t, line_id)
    line["confirmed"] = True
    for w in line["words"]:
        w["ok"] = True
    return line


def add_speaker(t, name=None):
    n = 1 + max((int(k[1:]) for k in t["speakers"]), default=0)
    sid = f"S{n}"
    t["speakers"][sid] = {"name": name or f"Speaker {n}", "gender": None}
    return sid


def assign(t, line_ids, sid):
    if sid not in t["speakers"]:
        raise Problem(f"No Speaker {sid}.")
    for lid in line_ids:
        find(t, lid)[1]["speaker"] = sid


def rename(t, sid, name, gender=...):
    if sid not in t["speakers"]:
        raise Problem(f"No Speaker {sid}.")
    t["speakers"][sid]["name"] = name
    if gender is not ...:
        t["speakers"][sid]["gender"] = gender


def merge_speakers(t, src, dst):
    """Everything src said becomes dst's; src is removed."""
    if src == dst or src not in t["speakers"] or dst not in t["speakers"]:
        raise Problem("Pick two different existing Speakers to merge.")
    for line in t["lines"]:
        if line["speaker"] == src:
            line["speaker"] = dst
    del t["speakers"][src]
    t["suggestions"] = [g for g in t["suggestions"] if g.get("speaker") != src]


# --- Suggestions ------------------------------------------------------------------------------------------------

def add_suggestion(t, **g):
    g["id"] = f"G{t['next_suggestion']}"
    t["next_suggestion"] += 1
    t["suggestions"].append(g)
    return g


def _suggestion(t, gid):
    for g in t["suggestions"]:
        if g["id"] == gid:
            return g
    raise Problem(f"No Suggestion {gid}.")


def accept(t, gid):
    """Apply a Suggestion. A text Suggestion whose Line was edited since (or deleted) is dropped instead; returns
    False then."""
    g = _suggestion(t, gid)
    t["suggestions"].remove(g)
    if g["kind"] == "text":
        try:
            _, line = find(t, g["line"])
        except Problem:
            return False
        if text(line) != g["base"]:
            return False
        set_text(t, g["line"], g["text"])
    elif g["speaker"] in t["speakers"]:
        rename(t, g["speaker"], g["name"], g.get("gender"))
    return True


def reject(t, gid):
    t["suggestions"].remove(_suggestion(t, gid))


# --- Serbian Cyrillic / Latin -----------------------------------------------------------------------------------

_CYR = "абвгдђежзијклљмнњопрстћуфхцчџш"
_LAT = ["a", "b", "v", "g", "d", "đ", "e", "ž", "z", "i", "j", "k", "l", "lj", "m", "n", "nj", "o", "p", "r", "s", "t",
        "ć", "u", "f", "h", "c", "č", "dž", "š"]
_TO_LAT = dict(zip(_CYR, _LAT))
_TO_CYR = {v: k for k, v in _TO_LAT.items()}
DEFAULT_NAMES = ("Speaker ", "Woman ", "Man ")     # the app's own labels stay English


def convert(s, to):
    """Serbian text to "latin" or "cyrillic". Љ -> Lj, but ЉУБАВ -> LJUBAV; lj, nj, dž become one Cyrillic letter.
    shortcut: the few words where those pairs are two letters (konjugacija, nadživeti) come out wrong in Cyrillic,
    and foreign words are converted too; fix such a word by hand."""
    out, i = [], 0
    while i < len(s):
        c = s[i]
        if to == "latin":
            low = c.lower()
            if low not in _TO_LAT:
                out.append(c)
            elif c == low:
                out.append(_TO_LAT[low])
            else:       # capital: all capitals when the next letter is one too
                nxt = s[i + 1] if i + 1 < len(s) else ""
                out.append(_TO_LAT[low].upper() if nxt.isupper() else _TO_LAT[low].capitalize())
            i += 1
        else:
            pair = s[i:i + 2]
            if len(pair) == 2 and pair.lower() in _TO_CYR:
                cyr = _TO_CYR[pair.lower()]
                out.append(cyr.upper() if pair[0].isupper() else cyr)
                i += 2
            else:
                low = c.lower()
                cyr = _TO_CYR.get(low)
                out.append(c if cyr is None else (cyr.upper() if c != low else cyr))
                i += 1
    return "".join(out)


def script_of(t):
    """'cyrillic' or 'latin': whichever alphabet most of the Transcript's letters are in."""
    cyr = lat = 0
    for line in t["lines"]:
        for w in line["words"]:
            for c in w["w"]:
                if "\u0400" <= c <= "\u04ff":
                    cyr += 1
                elif c.isalpha():
                    lat += 1
    return "cyrillic" if cyr > lat else "latin"


def to_script(t, to):
    """The whole Transcript in one alphabet: Words (their timing stays), what was heard, text Suggestions and the
    Speakers' names (not the app's default ones)."""
    if to not in ("latin", "cyrillic"):
        raise Problem("Convert to 'latin' or 'cyrillic'.")
    for line in t["lines"]:
        for w in line["words"]:
            w["w"] = convert(w["w"], to)
        if "as_heard" in line:
            line["as_heard"] = convert(line["as_heard"], to)
    for g in t["suggestions"]:
        if g["kind"] == "text":
            g["base"], g["text"] = convert(g["base"], to), convert(g["text"], to)
        elif g.get("name"):
            g["name"] = convert(g["name"], to)
        if g.get("quote"):
            g["quote"] = convert(g["quote"], to)
    for sp in t["speakers"].values():
        if sp.get("name") and not sp["name"].startswith(DEFAULT_NAMES):
            sp["name"] = convert(sp["name"], to)
