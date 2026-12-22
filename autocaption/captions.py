"""Captions are cut from Lines (docs/adr/0001), Caption styles are kept by name in styles.json, and
video.captions.json is the one file every Editor panel reads (docs/adr/0002)."""
import copy
import json
import math
import re
from pathlib import Path

from . import transcript as T
from .config import DATA, Problem, edit_lock, read_json, write_json

STYLES = DATA / "styles.json"
# speaker colours (the light theme's; they read on video too)
SPEAKER_COLORS = ["#2F6DB5", "#B5482F", "#2E8A5A", "#8A4FB0", "#A67C12", "#2A8285", "#B03F78", "#66707F"]
SPEAKER_COLORS_ON_VIDEO = ["#8DB6EA", "#E8977F", "#86CDA5", "#C7A3E3", "#E3C06E", "#84CBCB", "#E39CC3", "#A7B0BD"]
PUNCT = (".", ",", "?", "!", "…", ";", ":")
SHORTEST = 0.1      # seconds a Caption is on screen when there is no room for the shortest time asked for

MOTION_IN = ["none", "fade", "slide_up", "pop", "blur_in", "drop_in", "typewriter", "wipe", "tracking",
             "letter_wave", "unfold", "rise_words", "land", "focus_pull"]
MOTION_DURING = ["none", "karaoke", "word_reveal", "word_pop", "dim_unsaid", "word_lift"]
EASING = ["smooth", "snappy", "bouncy"]
WEIGHTS = {"Regular": 400, "Medium": 500, "SemiBold": 600, "Bold": 700, "Black": 900}

DEFAULT_STYLE = {
    # After Effects finds the font by family and style; "font" (PostScript name) is the fallback
    "font_family": "Golos Text", "font_style": "Medium", "font": "GolosText-Medium",
    "size": 64, "fill": "#FFFFFF", "all_caps": False, "line_spacing": 1.15, "align": "center",
    "outline": {"on": True, "color": "#000000", "width": 6},
    "shadow": {"on": False, "color": "#000000", "opacity": 60, "distance": 4, "softness": 12},
    "box": {"on": False, "color": "#000000", "opacity": 60, "padding": 16, "radius": 10},
    "place": {"edge": "bottom", "margin": 7, "max_width": 80},     # margin: % of frame height; max_width: % of width
    "motion": {"in": "fade", "out": "fade", "frames": 6, "during": "none", "easing": "smooth", "highlight": "#FFD84D"},
    "speaker_colors": False,
}


# --- cutting ----------------------------------------------------------------------------------------------------

def wrap(words, max_chars, max_rows):
    """The fewest rows (at most max_rows) the words fit in with no row over max_chars, rows as even as possible.
    None if they don't fit."""
    n = len(words)
    upto = [0]                          # upto[j]: the length of words[:j], each with a space after it
    for w in words:
        upto.append(upto[-1] + len(w) + 1)

    def width(i, j):                    # words i..j-1 on one row
        return upto[j] - upto[i] - 1

    for rows in range(1, max_rows + 1):
        # best[k][j]: the smallest possible longest row when words[:j] are on k rows
        inf = float("inf")
        best = [[inf] * (n + 1) for _ in range(rows + 1)]
        cut = [[0] * (n + 1) for _ in range(rows + 1)]
        best[0][0] = 0
        for k in range(1, rows + 1):
            for j in range(1, n + 1):
                for i in range(k - 1, j):
                    v = max(best[k - 1][i], width(i, j))
                    if v < best[k][j]:
                        best[k][j], cut[k][j] = v, i
        if best[rows][n] <= max_chars:
            out, j = [], n
            for k in range(rows, 0, -1):
                i = cut[k][j]
                out.insert(0, " ".join(words[i:j]))
                j = i
            return out
    return None


def cut(t, cfg):
    """Captions from the Transcript's Lines: never two Speakers in one, at most max_rows rows of max_chars, at
    most max_secs long, preferring to end at punctuation once reasonably full; then stretched to min_secs where
    the next Caption leaves room, and never overlapping."""
    max_chars, max_rows, max_secs = max(1, cfg["max_chars"]), max(1, int(cfg["max_rows"])), cfg["max_secs"]
    out = []

    def emit(ws, speaker):
        if ws:
            rows = wrap([w["w"] for w in ws], max_chars, max_rows) or [" ".join(w["w"] for w in ws)]
            out.append({"start": ws[0]["s"], "end": ws[-1]["e"], "speaker": speaker, "rows": rows,
                        "words": [{"w": w["w"], "s": w["s"], "e": w["e"]} for w in ws]})

    for line in t["lines"]:
        cur = []
        for w in line["words"]:
            n = len(w["w"])
            if cur:
                # filling row after row takes the fewest rows: more than max_rows, or a word longer than a row, and
                # wrap() would find no way either
                on_new = width + 1 + n > max_chars
                if rows + on_new > max_rows or max(n, longest) > max_chars or w["e"] - cur[0]["s"] > max_secs:
                    emit(cur, line["speaker"])
                    cur = []
            if cur:
                cur.append(w)
                rows, width = rows + on_new, n if on_new else width + 1 + n
                longest, total = max(longest, n), total + 1 + n
            else:
                cur, rows, width, longest, total = [w], 1, n, n, n
            if w["w"].endswith(PUNCT) and total / (max_chars * max_rows) >= 0.6:
                emit(cur, line["speaker"])
                cur = []
        emit(cur, line["speaker"])

    out.sort(key=lambda c: c["start"])
    least = max(cfg["min_secs"], SHORTEST)
    for i, c in enumerate(out):
        limit = float("inf")
        if i + 1 < len(out):
            nxt = out[i + 1]
            if round(nxt["start"], 3) <= c["start"]:
                # two Speakers starting together: this one gets its shortest time, or half of what there is before
                # the next one starts, and the other follows
                later = next((x["start"] for x in out[i + 2:] if x["start"] > c["start"]), float("inf"))
                nxt["start"] = round(c["start"] + max(SHORTEST, min(least, (later - c["start"]) / 2)), 3)
            limit = nxt["start"]
        c["end"] = round(min(max(c["end"], c["start"] + least), limit), 3)
    return out


def sample_rows(t, cfg):
    """The rows of one of this Transcript's own Captions, fuller than most so its row break shows; [] without any."""
    caps = sorted(cut(t, cfg), key=lambda c: sum(map(len, c["rows"])))
    return caps[len(caps) * 3 // 4]["rows"] if caps else []


# --- Caption styles ---------------------------------------------------------------------------------------------

def _builtin():
    def v(**changes):
        st = copy.deepcopy(DEFAULT_STYLE)
        for k, val in changes.items():
            set_value(st, k.replace("__", "."), val)
        return st
    return {
        "Default": v(),
        "Interview": v(font_style="Medium", size=56, line_spacing=1.25, **{
            "outline__on": False, "box__on": True, "box__color": "#101215", "box__opacity": 78, "box__padding": 14,
            "box__radius": 8, "place__margin": 7, "place__max_width": 70, "motion__in": "slide_up",
            "motion__during": "karaoke", "motion__highlight": "#8DB6EA", "speaker_colors": True}),
        "Loud": v(font_family="Bahnschrift", font_style="Bold", font="Bahnschrift-Bold", size=92, all_caps=True,
                  line_spacing=1.05, **{"outline__width": 8, "shadow__on": True, "shadow__distance": 6,
                                        "shadow__softness": 0, "place__margin": 16, "place__max_width": 70,
                                        "motion__in": "pop", "motion__out": "pop", "motion__during": "word_pop",
                                        "motion__frames": 7, "motion__easing": "bouncy"}),
    }


def _saved():
    return read_json(STYLES, "The saved Caption styles")


def styles():
    return {**_builtin(), **_saved()}


def style(name):
    all_ = styles()
    if name not in all_:
        raise Problem(f"No Caption style '{name}'. Styles: {', '.join(all_)}")
    return _complete(all_[name])


def _complete(st):
    """Fill in keys a style saved by an older version doesn't have."""
    out = copy.deepcopy(DEFAULT_STYLE)
    for k, v in st.items():
        out[k] = {**out[k], **v} if isinstance(out.get(k), dict) and isinstance(v, dict) else v
    return out


def save_style(name, st):
    with edit_lock():
        saved = _saved()
        saved[name] = _complete(st)
        STYLES.parent.mkdir(parents=True, exist_ok=True)
        write_json(STYLES, saved)


def delete_style(name):
    with edit_lock():
        saved = _saved()
        if name not in saved:
            raise Problem(f"No saved Caption style '{name}' (Default can't be deleted).")
        del saved[name]
        write_json(STYLES, saved)


def set_value(st, key, value):
    """Set 'size=72' or 'outline.width=4' on a style (or a setting on the settings). The value must be of the kind
    the old one is; numbers and true/false may come as text."""
    parts = key.split(".")
    node = st
    for p in parts[:-1]:
        if not isinstance(node.get(p), dict):
            raise Problem(f"Unknown style setting '{key}'.")
        node = node[p]
    if parts[-1] not in node:
        raise Problem(f"Unknown setting '{key}'.")
    old, v = node[parts[-1]], value
    if isinstance(value, str) and not isinstance(old, str):     # from the command line; MCP clients send typed values
        try:
            v = json.loads(value)
        except ValueError:
            pass
    for kind, fits, name in ((bool, isinstance(v, bool), "true or false"), (str, isinstance(v, str), "text"),
                             ((int, float), isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v), "a number"),
                             (list, isinstance(v, list), "a list"), (dict, isinstance(v, dict), "a group of settings")):
        if isinstance(old, kind):
            if not fits:
                raise Problem(f"{key} must be {name}.")
            break
    choices = {"motion.in": MOTION_IN, "motion.out": MOTION_IN, "motion.during": MOTION_DURING,
               "motion.easing": EASING, "align": ["left", "center", "right"], "place.edge": ["bottom", "top"],
               "font_style": list(WEIGHTS)}
    if key in choices and v not in choices[key]:
        raise Problem(f"{key} must be one of: {', '.join(choices[key])}")
    if key in ("fill", "motion.highlight") or key.endswith(".color"):       # After Effects takes no other form
        if not re.fullmatch("#[0-9a-fA-F]{6}", v):
            raise Problem(f"{key} must be a colour like #FFD84D.")
    node[parts[-1]] = v
    if key in ("font_family", "font_style"):    # the PostScript fallback follows (e.g. GolosText-SemiBold)
        st["font"] = f"{st['font_family'].replace(' ', '')}-{st['font_style']}"


# --- the file Editor panels read --------------------------------------------------------------------------------

def path_for(media):
    media = Path(media)
    return media.with_name(media.stem + ".captions.json")


def commit(media, t, s):
    """Save the Transcript and refresh video.captions.json, as every change does."""
    with edit_lock():
        T.save(media, t)
        return write(media, t, s)


def style_of(t, s):
    """(name, Caption style) of a Transcript: its own, else the usual one, else (deleted since) Default."""
    all_, name = styles(), t.get("style") or s["style"]
    if name not in all_:
        name = "Default"
    return name, _complete(all_[name])


def color(t, caps):
    """Give each Caption its Speaker's colour."""
    order = list(t["speakers"])
    for c in caps:
        c["color"] = SPEAKER_COLORS_ON_VIDEO[order.index(c["speaker"]) % 8] if c["speaker"] in order else None


def write(media, t, s):
    """Cut the Captions and write video.captions.json for the Editor panels."""
    name, st = style_of(t, s)
    caps = cut(t, s["captions"])
    for c in caps:
        c["name"] = T.speaker_name(t, c["speaker"])
    if st["speaker_colors"]:
        color(t, caps)
    # plain ASCII: the panel evaluates the file, and ExtendScript takes some characters for the end of a line
    write_json(path_for(media), {"version": 1, "media": str(Path(media).resolve()), "language": t.get("language"),
                                 "style_name": name, "style": st, "captions": caps}, ascii=True)
    return path_for(media)
