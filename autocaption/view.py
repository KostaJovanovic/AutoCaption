"""What the page (ui/) sees of a Transcript, and the edits it asks for. Used by the window (gui.py) and by the website
(web/bridge.py), so it imports nothing that a browser's Python doesn't have."""
import difflib

from . import transcript as T

UNDO_STEPS = 50


def _diff(old, new):
    a, b = old.split(), new.split()
    out = []
    for op, a1, a2, b1, b2 in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
        if op == "equal":
            out.append(["eq", " ".join(a[a1:a2])])
        else:
            if a2 > a1:
                out.append(["del", " ".join(a[a1:a2])])
            if b2 > b1:
                out.append(["ins", " ".join(b[b1:b2])])
    return out


def _track(t):
    """The sound track a Transcript was made from, or None when it is the first one."""
    n = t.get("options", {}).get("track")
    return n if isinstance(n, int) and n > 1 else None


def view(t, s):
    order = list(t["speakers"])
    sugg_for = {g["line"]: g for g in t["suggestions"] if g["kind"] == "text"}
    lines = []
    for line in t["lines"]:
        g = sugg_for.get(line["id"])
        stale = g and g["base"] != T.text(line)
        lines.append({"id": line["id"], "spk": line["speaker"], "s": T.start(line), "e": T.end(line),
                      "words": [[w["w"], w["s"], w["e"], T.level(w, s)] for w in line["words"]],
                      "marked": T.marked(line, s), "heard": line.get("as_heard"),
                      "sug": None if not g or stale else {"id": g["id"], "diff": _diff(g["base"], g["text"])}})
    starts = {line["id"]: T.start(line) for line in t["lines"]}
    suggs = []
    for g in t["suggestions"]:
        if g["kind"] == "text":
            if g["line"] in starts:
                suggs.append({"id": g["id"], "kind": "text", "line": g["line"], "at": starts[g["line"]],
                              "diff": _diff(g["base"], g["text"])})
        elif g["speaker"] in t["speakers"]:
            suggs.append({"id": g["id"], "kind": "speaker", "speaker": g["speaker"], "name": g["name"],
                          "gender": g.get("gender"), "quote": g.get("quote", ""),
                          "from": T.speaker_name(t, g["speaker"])})
    count = {}
    for line in t["lines"]:
        count[line["speaker"]] = count.get(line["speaker"], 0) + 1
    return {"lines": lines, "suggestions": suggs, "style": t.get("style") or s["style"],
            "language": t.get("language"), "script": T.script_of(t), "hint": t.get("options", {}).get("hint", ""),
            "track": _track(t),
            "speakers": [{"id": k, "name": v["name"], "gender": v.get("gender"), "n": count.get(k, 0),
                          "c": order.index(k) % 8 + 1} for k, v in t["speakers"].items()]}


class Edits:
    """The page's edits, for an Api whose _edit(fn) calls fn(the Transcript), keeps the change and returns the new view."""

    def set_text(self, line, text):
        return self._edit(lambda t: T.set_text(t, line, text))

    def split(self, line, at):
        return self._edit(lambda t: T.split(t, line, at))

    def merge(self, line):
        return self._edit(lambda t: T.merge(t, line))

    def confirm(self, line):
        return self._edit(lambda t: T.confirm(t, line))

    def assign(self, lines, sid):
        def fn(t):
            ids = {line["id"] for line in t["lines"]}.intersection(lines)       # some may be gone since they were picked
            if ids:
                T.assign(t, ids, T.add_speaker(t) if sid == "new" else sid)
        return self._edit(fn)

    def rename(self, sid, name):
        return self._edit(lambda t: T.rename(t, sid, name))

    def merge_speakers(self, src, dst):
        return self._edit(lambda t: T.merge_speakers(t, src, dst))

    def to_script(self, to):
        return self._edit(lambda t: T.to_script(t, to))

    def accept(self, gid):
        return self._edit(lambda t: T.accept(t, gid))

    def reject(self, gid):
        return self._edit(lambda t: T.reject(t, gid))

    def accept_all(self):
        return self._edit(lambda t: [T.accept(t, g["id"]) for g in list(t["suggestions"])])

    def reject_all(self):
        return self._edit(lambda t: t.update(suggestions=[]))

    def replace(self, find, repl, match_case=False):
        counts = {}
        v = self._edit(lambda t: counts.update(T.replace_all(t, find, repl, match_case)))
        return {"view": v, **counts}
