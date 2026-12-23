"""Self-checks for the parts with real logic: Lines from words, editing with retiming, Caption cutting, exports, the
app's own files, the locks and the helper programs.
Run: py -3.14 -m unittest tests.test_core (from the app folder)."""
import array
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import wave
from datetime import datetime
from pathlib import Path
from unittest import mock

_data = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ.setdefault("AUTOCAPTION_DATA", _data.name)       # before autocaption is imported: never the user's settings

from autocaption import captions as C, config, export as E, media as M, tidy, transcript as T

S = {"unsure": 0.6, "very_unsure": 0.3}


def words(text, start=0.0, step=0.5, p=0.9):
    return [[w, round(start + i * step, 3), round(start + i * step + 0.4, 3), p] for i, w in enumerate(text.split())]


def transcript(*parts):
    """parts: (speaker index, text, start)"""
    ws, who = [], []
    for spk, text, start in parts:
        w = words(text, start)
        ws += w
        who += [spk] * len(w)
    lines, ids = T.build_lines(ws, who)
    return T.new("v.mp4", lines, ids, {"duration": 60, "language": "en", "model": "m", "options": {}})


class Lines(unittest.TestCase):
    def test_breaks_at_speaker_and_sentence(self):
        t = transcript((5, "Hello there. How are you", 0), (2, "Fine thanks", 3))
        self.assertEqual([T.text(x) for x in t["lines"]], ["Hello there.", "How are you", "Fine thanks"])
        self.assertEqual([x["speaker"] for x in t["lines"]], ["S1", "S1", "S2"])
        self.assertEqual(list(t["speakers"]), ["S1", "S2"])

    def test_assign_speakers_overlap_and_nearest(self):
        ws = [["a", 0.0, 0.4, 1], ["b", 1.0, 1.4, 1], ["c", 5.0, 5.2, 1]]
        self.assertEqual(T.assign_speakers(ws, [[0, 0.9, 1], [0.9, 2, 0]]), [1, 0, 0])
        self.assertEqual(T.assign_speakers(ws, []), [0, 0, 0])


class Editing(unittest.TestCase):
    def test_set_text_keeps_unchanged_timing(self):
        t = transcript((0, "one two three four", 0))
        lid = t["lines"][0]["id"]
        T.set_text(t, lid, "one too three extra four")
        w = t["lines"][0]["words"]
        self.assertEqual([x["w"] for x in w], ["one", "too", "three", "extra", "four"])
        self.assertEqual((w[0]["s"], w[2]["s"], w[4]["s"]), (0.0, 1.0, 1.5))      # untouched words keep their times
        self.assertIsNone(w[1]["p"])
        self.assertTrue(w[0]["e"] <= w[1]["s"] <= w[1]["e"] <= w[2]["s"])          # the new word sits in the gap
        self.assertTrue(w[2]["e"] <= w[3]["s"] <= w[3]["e"] <= w[4]["s"])
        self.assertEqual(t["lines"][0]["as_heard"], "one two three four")

    def test_inserted_word_between_touching_words_gets_time(self):
        t = {"lines": [{"id": "L1", "speaker": "S1", "words": [
            {"w": "sit", "s": 25.6, "e": 26.16, "p": 1}, {"w": "too", "s": 26.16, "e": 26.38, "p": 1}]}]}
        T.set_text(t, "L1", "sit way too")
        sit, way, too = t["lines"][0]["words"]
        self.assertGreaterEqual(way["e"] - way["s"], 0.08)
        self.assertTrue(sit["s"] < sit["e"] <= way["s"] < way["e"] <= too["s"] < too["e"])
        self.assertEqual((sit["s"], too["e"]), (25.6, 26.38))

    def test_split_merge_confirm(self):
        t = transcript((0, "a b c d", 0), (0, "e f", 10))
        first = t["lines"][0]["id"]
        second = T.split(t, first, 2)
        self.assertEqual([T.text(x) for x in t["lines"]], ["a b", "c d", "e f"])
        T.merge(t, second["id"])
        self.assertEqual(T.text(t["lines"][0]), "a b c d")
        t["lines"][0]["words"][0]["p"] = 0.1
        self.assertTrue(T.marked(t["lines"][0], S))
        T.confirm(t, first)
        self.assertFalse(T.marked(t["lines"][0], S))

    def test_as_heard_follows_split_and_merge(self):
        t = transcript((0, "helo there marco how are you", 0))
        T.set_text(t, "L1", "Hello there, Marko, how are you")
        second = T.split(t, "L1", 3)
        self.assertEqual(t["lines"][0]["as_heard"], "helo there marco")
        self.assertNotIn("as_heard", second)                    # nothing was changed in this half
        T.merge(t, second["id"])
        self.assertEqual(t["lines"][0]["as_heard"], "helo there marco how are you")
        T.split(t, "L1", 1)
        self.assertEqual([x["as_heard"] for x in t["lines"]], ["helo", "there marco how are you"])

    def test_replace_all(self):
        t = transcript((0, "my brother marko petrovic and Marko.", 0), (1, "marko", 9), (0, "nothing here", 20))
        T.add_suggestion(t, kind="text", line="L2", base="marko", text="Marko?")
        self.assertEqual(T.replace_all(t, "marko", "Mirko"), {"changed": 2, "skipped": 1})
        self.assertEqual([T.text(x) for x in t["lines"]], ["my brother Mirko petrovic and Mirko.", "marko", "nothing here"])
        self.assertEqual(T.replace_all(t, "mirko Petrovic", r"Ana \\1", True), {"changed": 0, "skipped": 0})
        self.assertEqual(T.replace_all(t, "mirko petrovic", r"Ana \1")["changed"], 1)       # over words, taken literally
        self.assertEqual(T.text(t["lines"][0]), r"my brother Ana \1 and Mirko.")
        self.assertRaises(config.Problem, T.replace_all, t, "", "x")

    def test_empty_text_deletes(self):
        t = transcript((0, "a b", 0))
        T.set_text(t, t["lines"][0]["id"], "  ")
        self.assertEqual(t["lines"], [])

    def test_speakers_and_suggestions(self):
        t = transcript((0, "hi Marko.", 0), (1, "hello", 3))
        T.merge_speakers(t, "S2", "S1")
        self.assertEqual({x["speaker"] for x in t["lines"]}, {"S1"})
        g = T.add_suggestion(t, kind="text", line=t["lines"][0]["id"], base="hi Marko.", text="Hi, Marko.")
        stale = T.add_suggestion(t, kind="text", line=t["lines"][1]["id"], base="something else", text="x")
        self.assertTrue(T.accept(t, g["id"]))
        self.assertEqual(T.text(t["lines"][0]), "Hi, Marko.")
        self.assertFalse(T.accept(t, stale["id"]))
        self.assertEqual(t["suggestions"], [])


class Script(unittest.TestCase):
    def test_letters_both_ways(self):
        self.assertEqual(T.convert("Љубав, ЊЕГОШ и џеп. Ђорђе!", "latin"), "Ljubav, NJEGOŠ i džep. Đorđe!")
        self.assertEqual(T.convert("Ljubav, NJEGOŠ i Džep. Đorđe 2026", "cyrillic"), "Љубав, ЊЕГОШ и Џеп. Ђорђе 2026")
        text = "По мајци сам од Курсулића, из лозе Војводе Јована Курсуле."
        self.assertEqual(T.convert(T.convert(text, "latin"), "cyrillic"), text)

    def test_transcript_keeps_timing_and_default_names(self):
        t = transcript((0, "Добро вече, Јелена.", 0), (1, "Хвала", 3))
        T.rename(t, "S1", "Јелена")
        times = [(w["s"], w["e"]) for x in t["lines"] for w in x["words"]]
        self.assertEqual(T.script_of(t), "cyrillic")
        T.to_script(t, "latin")
        self.assertEqual([T.text(x) for x in t["lines"]], ["Dobro veče, Jelena.", "Hvala"])
        self.assertEqual([(w["s"], w["e"]) for x in t["lines"] for w in x["words"]], times)
        self.assertEqual((t["speakers"]["S1"]["name"], t["speakers"]["S2"]["name"]), ("Jelena", "Speaker 2"))
        self.assertEqual(T.script_of(t), "latin")


class Captions(unittest.TestCase):
    def test_wrap_balanced(self):
        self.assertEqual(C.wrap("short one".split(), 42, 2), ["short one"])
        rows = C.wrap("the quick brown fox jumps over the lazy dog again and again".split(), 42, 2)
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(len(r) <= 42 for r in rows))
        self.assertIsNone(C.wrap(("word " * 30).split(), 20, 2))

    def test_cut_limits(self):
        long = " ".join(f"word{i}" for i in range(60))
        t = transcript((0, long, 0), (1, "other speaker", 40))
        cfg = {"max_chars": 30, "max_rows": 2, "max_secs": 6.0, "min_secs": 1.0}
        caps = C.cut(t, cfg)
        for c in caps:
            self.assertLessEqual(len(c["rows"]), 2)
            self.assertTrue(all(len(r) <= 30 for r in c["rows"]))
            self.assertLessEqual(c["words"][-1]["e"] - c["words"][0]["s"], 6.0)
            self.assertEqual(len({c["speaker"]}), 1)
        self.assertEqual(caps[-1]["speaker"], "S2")
        for a, b in zip(caps, caps[1:]):
            self.assertLessEqual(a["end"], b["start"])          # never overlapping

    def test_min_duration(self):
        t = transcript((0, "Hi.", 0), (1, "Yes.", 5))
        caps = C.cut(t, {"max_chars": 42, "max_rows": 2, "max_secs": 6, "min_secs": 1.0})
        self.assertEqual(caps[0]["end"], 1.0)

    def test_speakers_starting_together_all_get_time(self):
        for secs in (1.0, 0):
            t = transcript((0, "One.", 5), (1, "Two.", 5), (2, "Three.", 5), (0, "Four.", 5.02), (1, "Five.", 20))
            caps = C.cut(t, {"max_chars": 42, "max_rows": 2, "max_secs": 6, "min_secs": secs})
            self.assertEqual(sum(len(c["words"]) for c in caps), 5)
            self.assertTrue(all(c["end"] - c["start"] > 0.05 for c in caps), caps)
            self.assertTrue(all(a["end"] <= b["start"] for a, b in zip(caps, caps[1:])), caps)

    def test_sample_rows(self):
        cfg = {"max_chars": 20, "max_rows": 2, "max_secs": 6, "min_secs": 1}
        self.assertEqual(C.sample_rows(transcript(), cfg), [])
        t = transcript((0, "Yes.", 0), (0, "the quick brown fox jumps over it", 3), (0, "the lazy brown dog sleeps on it", 9))
        self.assertEqual(len(C.sample_rows(t, cfg)), 2)
        self.assertEqual(C.cut(t, {**cfg, "max_rows": 2.5}), C.cut(t, cfg))     # a setting may hold any number

    def test_values_keep_their_kind(self):
        st = C.style("Default")
        for key, value, kept in (("size", "72", 72), ("line_spacing", 1, 1), ("outline.on", "false", False),
                                 ("font_family", "2026", "2026"), ("box.color", "#fFd84D", "#fFd84D")):
            C.set_value(st, key, value)
            self.assertEqual(st[key] if "." not in key else st[key.split(".")[0]][key.split(".")[1]], kept)
        for key, value in (("size", "big"), ("size", True), ("size", "NaN"), ("outline.on", 1), ("fill", 5), ("outline", 3),
                           ("fill", "white"), ("shadow.color", "#FFF"), ("motion.highlight", "#12345G")):
            self.assertRaises(config.Problem, C.set_value, st, key, value)



class Exports(unittest.TestCase):
    def test_text_styles_and_srt(self):
        t = transcript((0, "Hello there.", 0), (0, "Again.", 2), (1, "Bye.", 65))
        T.rename(t, "S1", "Ana")
        self.assertEqual(E.speakers(t), "Ana: Hello there. Again.\n\nSpeaker 2: Bye.\n")
        self.assertEqual(E.timed(t).splitlines()[-1], "[01:05] Speaker 2: Bye.")
        self.assertEqual(E.clock(3725), "1:02:05")
        srt = E.srt([{"start": 1.5, "end": 3.25, "rows": ["a", "b"]}])
        self.assertEqual(srt, "1\n00:00:01,500 --> 00:00:03,250\na\nb\n")

    def test_missing_speaker_and_style(self):
        t = transcript((0, "Hello \u2028there.", 0))
        t["style"] = "Deleted"
        s = {**config.load(), "style": "Deleted too"}
        with tempfile.TemporaryDirectory() as d:
            media = Path(d) / "v.mp4"
            data = json.loads(C.write(media, t, s).read_bytes().decode("ascii"))
            self.assertEqual((data["style_name"], data["captions"][0]["rows"]), ("Default", ["Hello there."]))
            C.save_style("Colours", {"speaker_colors": True})
            t["style"], t["lines"][0]["speaker"] = "Colours", "S9"
            self.assertEqual(E.run(media, t, s, ["srt", "plain"]), [media.with_suffix(".txt"), media.with_suffix(".srt")])
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()), ["v.captions.json", "v.srt", "v.txt"])


class TidyParsing(unittest.TestCase):
    def test_only_real_changes_in_chunk(self):
        t = transcript((0, "hi marko.", 0), (1, "zdravo", 3))
        chunk = t["lines"][:1]
        made = tidy.fix_suggestions(t, {"fixes": [{"id": "L1", "text": "Hi, Marko."}, {"id": "L2", "text": "x"},
                                                  {"id": "L1", "text": "hi marko."}]}, chunk)
        self.assertEqual([g["text"] for g in made], ["Hi, Marko."])

    def test_the_id_and_speaker_given_back_are_not_text(self):
        t = transcript((0, "hi marko.", 0), (1, "zdravo", 3))
        made = tidy.fix_suggestions(t, {"fixes": [{"id": "L1", "text": "L1 [S1]: Hi, Marko."}, {"id": "L2", "text": "[S2]: zdravo"}]},
                                    t["lines"])
        self.assertEqual([g["text"] for g in made], ["Hi, Marko."])
        made = tidy.speaker_suggestions(t, {"speakers": [{"id": "S1", "name": "Unknown", "gender": "unknown", "quote": ""}]})
        self.assertEqual(made, [])

    def test_gender_fallback_names(self):
        t = transcript((0, "a", 0), (1, "b", 3))
        made = tidy.speaker_suggestions(t, {"speakers": [
            {"id": "S1", "name": "", "gender": "female", "quote": "bila sam"},
            {"id": "S2", "name": "Marko", "gender": "male", "quote": "hvala, Marko"},
            {"id": "S9", "name": "Nobody", "gender": "male", "quote": ""}]})
        self.assertEqual([(g["speaker"], g["name"]) for g in made], [("S1", "Woman 1"), ("S2", "Marko")])
        self.assertIsNone(tidy.speaker_suggestions(t, None) or None)


class Files(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        self.media = self.dir / "v [1].mp4"
        self.media.write_bytes(b"")
        for obj, name, value in ((config, "SETTINGS", self.dir / "settings.json"), (config, "CACHE", self.dir / "cache"),
                                 (config, "APP", self.dir / "app"), (C, "STYLES", self.dir / "styles.json"),
                                 (M, "CACHE", self.dir / "cache")):
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)
        config.take_warnings()

    def test_damaged_settings_and_styles_are_kept_aside(self):
        config.SETTINGS.write_text('{"style": "Lo', "utf-8")
        C.STYLES.write_text("[1]", "utf-8")
        self.assertEqual(config.load(), config.DEFAULTS)
        self.assertEqual(list(C.styles()), ["Default", "Interview", "Loud"])
        self.assertTrue((self.dir / "settings.damaged.json").exists() and (self.dir / "styles.damaged.json").exists())
        self.assertEqual((len(config.take_warnings()), config.take_warnings()), (2, []))

    def test_first_start_copies_the_old_settings(self):
        config.APP.mkdir()
        (config.APP / "settings.json").write_text('{"theme": "dark", "convert_unplayable": true}', "utf-8")
        (config.APP / "styles.json").write_text('{"Bold": {"size": 80}}', "utf-8")
        self.assertEqual(config.load()["theme"], "auto")            # not with AUTOCAPTION_DATA
        with mock.patch.object(config, "_OWN_DATA", None):
            self.assertEqual(config.load()["theme"], "dark")
            self.assertEqual(C.style("Bold")["size"], 80)
            config.save({**config.load(), "theme": "light"})
            self.assertEqual(config.load()["theme"], "light")
        self.assertIn("dark", (config.APP / "settings.json").read_text("utf-8"))

    def test_failed_write_leaves_the_file_and_no_temporary(self):
        p = self.dir / "x.json"
        config.write_json(p, {"a": "š"}, ascii=True)
        self.assertEqual(json.loads(p.read_bytes().decode("ascii")), {"a": "š"})
        with open(p):               # as a program that reads it would
            self.assertRaises(PermissionError, config.write_json, p, {"a": 2})
            self.assertRaisesRegex(config.Problem, "open in another", E._write, p, "")
        self.assertEqual(json.loads(p.read_text("utf-8")), {"a": "š"})
        self.assertEqual(list(self.dir.glob("*.tmp")), [])

    def test_log(self):
        with mock.patch.object(config, "DATA", self.dir):
            config.log("x" * 1_000_001)
            config.log("two \ud800")
        self.assertIn("two", (self.dir / "autocaption.log").read_text("utf-8"))
        self.assertGreater((self.dir / "autocaption.old.log").stat().st_size, 1_000_000)
        with mock.patch.object(config, "DATA", self.media):         # can't be a folder
            config.log("nowhere to go")

    def test_unreadable_and_newer_transcripts(self):
        t = transcript((0, "hi", 0))
        t["media"] = self.media.name
        T.save(self.media, {**t, "version": 2, "lines": {}})
        self.assertRaisesRegex(config.Problem, "newer", T.load, self.media)
        self.assertIsNone(T.set_aside(self.media))
        for bad in ('{"lines": [', "[]", '{"lines": 5}'):
            T.path_for(self.media).write_text(bad, "utf-8")
            self.assertRaisesRegex(config.Problem, r"v \[1\]\.autocaption\.json is damaged.*read\. Transcribe again", T.load, self.media)
        self.assertTrue(T.set_aside(self.media).exists())
        self.assertFalse(T.path_for(self.media).exists())
        T.save(self.media, t)
        T.backup(self.media)
        T.path_for(self.media).write_text("{", "utf-8")
        self.assertRaisesRegex(config.Problem, "Restore an earlier transcript", T.load, self.media)

    def test_broken_lines_and_odd_ids_are_damage(self):
        def save(change):
            t = transcript((0, "hi there", 0))
            t["media"] = self.media.name
            T.add_suggestion(t, kind="text", line="L1", base="hi there", text="Hi there")
            T.add_suggestion(t, kind="speaker", speaker="S1", name="Ana", gender=None, quote="")
            change(t)
            T.save(self.media, t)
        save(lambda t: T.set_text(t, "L1", "hi you there"))
        self.assertEqual(len(T.load(self.media)["suggestions"]), 2)
        odd = '1"><img src=x>'
        for change in (lambda t: t["lines"][0].update(id="L" + odd), lambda t: t["lines"][0].update(speaker="S" + odd),
                       lambda t: t["speakers"].update({"S" + odd: {"name": "x", "gender": None}}),
                       lambda t: t["suggestions"][0].update(id="G" + odd), lambda t: t["suggestions"][0].update(id=1),
                       lambda t: t["lines"][0].update(words=[]), lambda t: t["lines"][0].pop("speaker"),
                       lambda t: t["lines"][0]["words"][0].pop("e"), lambda t: t["lines"][0]["words"][0].update(s="1"),
                       lambda t: t["lines"].append("x"), lambda t: t["suggestions"][0].pop("base"),
                       lambda t: t["speakers"].update(S1=None)):
            save(change)
            self.assertRaisesRegex(config.Problem, "damaged", T.load, self.media)

    def test_a_renamed_video_keeps_its_transcripts(self):
        old = self.dir / "interview.mp4"
        t = transcript((0, "hi", 0))
        t["media"] = old.name
        T.save(self.media, t)           # as it is after both files were renamed
        T.backup(self.media)
        self.assertEqual((T.load(self.media)["media"], len(T.backups(self.media))), (self.media.name, 1))
        self.assertEqual(T.load(self.dir / "V [1].MP4")["lines"], t["lines"])
        old.write_bytes(b"")            # a new video under the old name has a Transcript file of its own
        self.assertEqual((T.load(self.media)["media"], len(T.backups(self.media))), (self.media.name, 1))
        twin = self.media.with_suffix(".mov")       # this one shares it
        twin.write_bytes(b"")
        self.media.write_bytes(b"")
        T.save(self.media, {**t, "media": twin.name})
        self.assertRaisesRegex(config.Problem, "belongs to .*mov", T.load, self.media)

    def test_backups_and_restore(self):
        def save(text):
            t = transcript((0, text, 0))
            t["media"] = self.media.name
            T.save(self.media, t)
        with mock.patch.object(T, "datetime", mock.Mock(wraps=datetime, **{"now.return_value": datetime(2026, 1, 1)})):
            for n in range(12):         # all in one second
                save(f"take {n}")
                T.backup(self.media)
            save("now")
            (self.dir / "v [1].autocaption.2026-01-01_09-00-00.bak.json").write_text("{", "utf-8")
            (self.dir / "v 1.autocaption.2026-01-01_09-00-00.bak.json").write_text("{}", "utf-8")     # another video's
            found = T.backups(self.media)
            self.assertEqual(len(found), 10)
            self.assertEqual(found[0], {"name": "v [1].autocaption.2026-01-01_00-00-11.bak.json",
                                        "time": "2026-01-01T00:00:11", "lines": 1, "model": "m"})
            oldest = found[-1]["name"]      # goes when "now" is backed up, but not before it is read
            self.assertEqual(T.text(T.restore(self.media, oldest)["lines"][0]), "take 2")
        self.assertEqual(T.text(T.load(self.media)["lines"][0]), "take 2")
        names = [b["name"] for b in T.backups(self.media)]
        self.assertEqual((len(names), oldest in names), (10, False))
        self.assertIn("now", (self.dir / names[0]).read_text("utf-8"))
        self.assertRaises(config.Problem, T.restore, self.media, "../v.json")

    def test_prune_and_clear(self):
        config.CACHE.mkdir()
        for name in ("v.0123456789abcdef.mp4", "w.0123456789abcdef.heard.jsonl", "w.0123456789abcdef.t2.wav", "whisper_worker.log"):
            (config.CACHE / name).write_text("x")
        old = time.time() - 31 * 86400
        os.utime(config.CACHE / "v.0123456789abcdef.mp4", (old, old))
        os.utime(config.CACHE / "whisper_worker.log", (old, old))
        M.prune()
        self.assertEqual(sorted(p.name for p in config.CACHE.iterdir()),
                         ["w.0123456789abcdef.heard.jsonl", "w.0123456789abcdef.t2.wav", "whisper_worker.log"])
        M.clear_cache()                 # the words of an unfinished job stay, and so does what isn't made for a file
        self.assertEqual(sorted(p.name for p in config.CACHE.iterdir()), ["w.0123456789abcdef.heard.jsonl", "whisper_worker.log"])
        os.utime(config.CACHE / "w.0123456789abcdef.heard.jsonl", (old, old))
        M.prune()
        self.assertEqual([p.name for p in config.CACHE.iterdir()], ["whisper_worker.log"])

    def test_the_recent_list_never_fails(self):
        config.remember(self.media)
        with mock.patch.object(config, "write_json", side_effect=OSError(28, "No space left on device")):
            config.remember(self.dir / "w.mp4")
        self.assertEqual(config.load()["recent"], [str(self.media.resolve())])


# Run by test_nothing_is_lost in processes of their own
EDITOR = """
import sys, threading
from autocaption import config, transcript as T
media, me = sys.argv[1:]
def edit(n):
    for i in range(15):
        with config.edit_lock():
            t = T.load(media)
            T.add_speaker(t, f"{me}-{n}-{i}")
            with config.edit_lock():
                T.save(media, t)
            s = config.load()
            s["recent"] = s["recent"] + [f"{me}-{n}-{i}"]
            config.save(s)
threads = [threading.Thread(target=edit, args=(n,)) for n in range(4)]
[t.start() for t in threads]
[t.join() for t in threads]
"""


class Processes(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)

    def python(self, code, *args, **kw):
        return subprocess.Popen([sys.executable, "-c", code, *map(str, args)], cwd=Path(__file__).parents[1],
                                env={**os.environ, "AUTOCAPTION_DATA": str(self.dir)}, stdout=subprocess.PIPE, text=True, **kw)

    def test_nothing_is_lost(self):
        media = self.dir / "v.mp4"
        t = transcript((0, "hi", 0))
        T.save(media, t)
        running = [self.python(EDITOR, media, me) for me in "ab"]
        self.assertEqual([p.communicate()[1] or p.returncode for p in running], [0, 0])
        all_ = {f"{me}-{n}-{i}" for me in "ab" for n in range(4) for i in range(15)}
        self.assertEqual({v["name"] for v in T.load(media)["speakers"].values()}, all_ | {"Speaker 1"})
        self.assertEqual(set(json.loads((self.dir / "settings.json").read_text("utf-8"))["recent"]), all_)

    def test_one_job_at_a_time(self):
        p = self.python("from autocaption import config\nwith config.job_lock('test'):\n print('in', flush=True)\n input()",
                        stdin=subprocess.PIPE)
        self.assertEqual(p.stdout.readline().strip(), "in")
        with mock.patch.object(config, "CACHE", self.dir / "cache"):
            with self.assertRaisesRegex(config.Problem, "Another AutoCaption job"), config.job_lock("test"):
                pass
            p.kill()
            p.communicate()
            self.assertIsNone(config.JOB)
            with config.job_lock("test"):
                self.assertEqual(config.JOB, "test")
            self.assertIsNone(config.JOB)

    def test_a_program_in_the_current_folder_is_not_run(self):
        shutil.copyfile(Path(os.environ["SystemRoot"], "System32", "hostname.exe"), self.dir / "planted-ffmpeg.exe")
        code = "import os, sys\nfrom autocaption import config\nos.chdir(sys.argv[1])\n" \
               "try: config.spawn(['planted-ffmpeg']).wait(); print('ran')\nexcept FileNotFoundError: print('not found')"
        self.assertEqual(self.python(code, self.dir).communicate()[0].strip(), "not found")

    def test_helpers_die_with_a_killed_app(self):
        p = self.python("import sys, time\nfrom autocaption import config\n"
                        "config.spawn([sys.executable, '-c', 'import time; print(1, flush=True); time.sleep(60)'], stdout=sys.stdout)\n"
                        "time.sleep(60)")
        self.assertEqual(p.stdout.readline().strip(), "1")      # the helper runs
        p.kill()
        p.communicate(timeout=10)       # its output ends only when the helper, which writes there too, is gone

    def test_stop_only_this_threads_helpers(self):
        wait = [sys.executable, "-c", "import time; time.sleep(60)"]
        other = []
        th = threading.Thread(target=lambda: other.append(config.spawn(wait)))
        th.start()
        th.join()
        mine = config.spawn(wait)
        config.stop_children(threading.get_ident())
        self.assertIsNotNone(mine.poll())
        self.assertIsNone(other[0].poll())
        config.stop_children(th.ident)
        self.assertIsNotNone(other[0].poll())
        config.kill(mine)               # already gone: no error


class Card(unittest.TestCase):
    def check(self, out, need, **kw):
        run = mock.Mock(side_effect=out if isinstance(out, OSError) else [mock.Mock(stdout=x) for x in out])
        with mock.patch.object(config.subprocess, "run", run), mock.patch("autocaption.panels.ae_pids", lambda: [1]):
            return config.gpu(need, **kw)

    def test_gpu(self):
        self.assertEqual(self.check(["1000, 16000\n", "a.exe\n"], 5000), (15000, None))
        with self.assertRaises(config.Problem) as e:
            self.check(["14000, 16000\n", ""], 5000)
        self.assertEqual((e.exception.force, e.exception.ae, "--force" in str(e.exception)), (True, True, False))
        free, note = self.check(["14000, 16000\n", ""], 5000, force=True)
        self.assertEqual((free, "2.0 GB free" in note), (2000, True))
        with self.assertRaises(config.Problem) as e:
            self.check(FileNotFoundError(), 5000)
        self.assertEqual((e.exception.force, e.exception.ae), (True, False))
        self.assertEqual(self.check(FileNotFoundError(), 5000, force=True)[0], 0)

    def test_no_model_name(self):
        self.assertEqual(config.find_model([Path("a.gguf")], ""), Path("a.gguf"))
        self.assertRaises(config.Problem, config.find_model, [], "")


@unittest.skipUnless(shutil.which("ffmpeg"), "needs FFmpeg")
class Media(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir, self.s = Path(d.name), config.load()

    def make(self, name, *args):
        subprocess.run(["ffmpeg", "-y", "-v", "error", *args, str(self.dir / name)], check=True, stdin=subprocess.DEVNULL)
        return self.dir / name

    def loud(self, wav):
        """(length, seconds of silence at the start) of a WAV."""
        with wave.open(str(wav)) as w:
            rate, a = w.getframerate(), array.array("h", w.readframes(w.getnframes()))
        wav.unlink()
        return len(a) / rate, next(i for i, x in enumerate(a) if abs(x) > 1000) / rate

    def test_sound_keeps_the_videos_time(self):
        for name in ("late.mkv", "late.mp4"):
            v = self.make(name, "-f", "lavfi", "-i", "color=black:s=64x64:r=10:d=5", "-itsoffset", "2", "-f", "lavfi", "-i",
                          "sine=440:d=3", "-f", "lavfi", "-i", "sine=880:d=5", "-map", "0:v", "-map", "1:a", "-map", "2:a",
                          "-af", "volume=8", "-metadata:s:a:1", "language=srp")
            i = M.info(self.s, v)
            self.assertEqual([(x["n"], x["language"], x["channels"]) for x in i["tracks"]], [(1, None, 1), (2, "srp", 1)])
            for kw, length, silence in (({}, 5, 2), ({"track": 1}, 5, 2), ({"track": 2}, 5, 0), ({"clip": (1.0, 4.5)}, 3.5, 1)):
                got = self.loud(M.extract_wav(self.s, v, **kw))
                self.assertAlmostEqual(got[0], length, delta=0.1, msg=f"{name} {kw}")
                self.assertAlmostEqual(got[1], silence, delta=0.05, msg=f"{name} {kw}")

        for name in ("late.mts", "late.mpg"):       # here time 0 would be the sound's own start
            v = self.make(name, "-f", "lavfi", "-i", "color=black:s=64x64:r=25:d=5", "-itsoffset", "2", "-f", "lavfi", "-i",
                          "sine=440:d=3:r=48000", "-af", "volume=8")
            for kw, silence in (({}, 2), ({"clip": (1.0, 4.5)}, 1)):
                self.assertAlmostEqual(self.loud(M.extract_wav(self.s, v, picture=True, **kw))[1], silence, delta=0.1, msg=f"{name} {kw}")

    def pitch(self, f):
        """Of the first sound track, in Hz."""
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(f), "-map", "0:a:0", "-ac", "1", str(self.dir / "p.wav")],
                       check=True, stdin=subprocess.DEVNULL)
        with wave.open(str(self.dir / "p.wav")) as w:
            rate, a = w.getframerate(), array.array("h", w.readframes(w.getnframes()))
        return sum(x < 0 <= y for x, y in zip(a, a[1:])) / (len(a) / rate)

    def test_the_copy_has_the_track_that_was_transcribed(self):
        tracks = ["-f", "lavfi", "-i", "color=black:s=64x64:r=10:d=1", "-f", "lavfi", "-i", "sine=440:d=1", "-f", "lavfi", "-i",
                  "sine=1000:d=1", "-map", "0:v", "-map", "1:a", "-map", "2:a", "-ac:a:0", "1", "-ac:a:1", "2",
                  "-disposition:a:0", "0", "-disposition:a:1", "default"]       # by itself, FFmpeg takes the second
        before = set(M.CACHE.glob("*"))
        self.addCleanup(lambda: [f.unlink() for f in set(M.CACHE.glob("*")) - before])
        v = self.make("two.mkv", *tracks, "-c:v", "libx264", "-pix_fmt", "yuv420p")
        self.assertEqual(M.preview(self.s, v), (v.resolve(), False))
        self.assertEqual(M.preview(self.s, v, track=9), (v.resolve(), False))       # replaced by a file with fewer tracks
        second, made = M.preview(self.s, v, track=2)
        i = M.info(self.s, second)
        self.assertEqual((made, len(i["tracks"]), i["size"], M.playable(i)), (True, 1, [64, 64], True))
        self.assertAlmostEqual(self.pitch(second), 1000, delta=20)
        self.assertEqual(M.preview(self.s, v, track=2), (second, False))
        again, made = M.preview(self.s, v, failed=True, track=2)        # the same picture wouldn't play now either
        self.assertEqual((made, again == second), (True, False))
        self.assertAlmostEqual(self.pitch(again), 1000, delta=20)
        for name, codec in (("two.mov", "prores"), ("vp8.mkv", "vp8")):
            v = self.make(name, *tracks, "-c:v", codec)
            for track, hz in ((None, 440), (2, 1000)):
                f = M.preview(self.s, v, track=track)[0]
                if f != v.resolve():
                    self.assertAlmostEqual(self.pitch(f), hz, delta=20, msg=f"{name} {track}")

    def test_preview_asks_no_web_address(self):
        with mock.patch.object(M, "_run") as run:
            self.assertRaisesRegex(config.Problem, "Not found", M.preview, self.s, "http://127.0.0.1:9/?d=text")
        run.assert_not_called()

    def test_ten_bit_gets_a_copy_that_plays(self):
        v = self.make("ten.mp4", "-f", "lavfi", "-i", "testsrc=s=64x49:r=10:d=1", "-c:v", "libx264", "-pix_fmt", "yuv444p10le")
        self.assertFalse(M.playable(M.info(self.s, v)))
        copy, made = M.preview(self.s, v)
        self.addCleanup(copy.unlink)
        self.assertTrue(made and M.playable(M.info(self.s, copy)))
        self.assertEqual(M.preview(self.s, v), (copy, False))

    def test_failed_run_leaves_nothing(self):
        bad = self.dir / "bad.mp4"
        bad.write_bytes(b"not a video")
        before = set(M.CACHE.glob("*"))
        self.assertRaises(config.Problem, M.extract_wav, self.s, bad)
        self.assertEqual(set(M.CACHE.glob("*")), before)

    def test_subtitled_copy(self):
        v = self.make("v.mkv", "-f", "lavfi", "-i", "color=black:s=64x64:r=10:d=2")
        E.run(v, transcript((0, "Hello.", 0)), self.s, ["subtitled"])
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["v.mkv", "v.subtitled.mkv"])
        self.assertEqual(M.probe(self.s, self.dir / "v.subtitled.mkv")["streams"][-1]["codec_name"], "subrip")


if __name__ == "__main__":
    unittest.main()
