"""Self-checks for the window's Python side, without opening a window: a stand-in takes the events meant for the page.
Run: py -3.14 -m unittest tests.test_window (from the app folder)."""
import http.client
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

_data = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ.setdefault("AUTOCAPTION_DATA", _data.name)       # before autocaption is imported: never the user's settings

from autocaption import captions as C, config, gui, transcript as T
from autocaption.config import Problem

INFO = {"duration": 9, "container": "mov,mp4,m4a,3gp,3g2,mj2", "video": "h264", "audio": "aac", "pix_fmt": "yuv420p",
        "tracks": [{"n": 1, "language": None, "title": None, "channels": 2}]}


class Page:
    """In the window's place. The page may answer an event with any call, so none may come while a lock is held."""
    def __init__(self, api):
        self.api, self.got, self.closed = api, [], False

    def evaluate_js(self, js):
        assert not self.api._lock._is_owned() and not config._editing._is_owned(), f"called with a lock held: {js[:80]}"
        self.got.append(json.loads("[" + js.removeprefix("AC.event(").removesuffix(")") + "]"))

    def destroy(self):
        self.closed = self.api._closing()

    def wait(self, kind, count=1):
        until = time.monotonic() + 10
        while time.monotonic() < until:
            found = [data for k, data in list(self.got) if k == kind]
            if len(found) >= count:
                return found[-1]
            time.sleep(0.01)
        raise AssertionError(f"no '{kind}' in {self.got}")


class Window(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        self.media = self.dir / "v.mp4"
        self.media.write_bytes(b"")
        for p in (mock.patch.object(config, "SETTINGS", self.dir / "s.json"), mock.patch.object(gui.M, "info", lambda s, m: INFO)):
            p.start()
            self.addCleanup(p.stop)
        self.runs = 0

    def transcribed(self, text, media=None):
        """What transcribe.run leaves behind and returns."""
        self.runs += 1
        media = media or self.media
        ws = [[w, i / 2, i / 2 + 0.4, 0.9] for i, w in enumerate(text.split())]
        lines, ids = T.build_lines(ws, [0] * len(ws))
        t = T.new(media, lines, ids, {"transcribed": f"run {self.runs}", "duration": 9, "language": "en",
                                      "model": "m", "options": {}})
        C.commit(media, t, config.load())
        return t

    def opened(self, text=None):
        if text:
            self.transcribed(text)
        api = gui.Api()
        api._window = Page(api)
        self.file = api.open(str(self.media))
        return api

    def text(self, t):
        return " | ".join(map(T.text, t["lines"]))

    # --- the Transcript and its history

    def test_transcribe_again_can_be_undone(self):
        api = self.opened("one two three")
        api.set_text("L1", "one two edited")
        replaced = lambda *a: self.transcribed("something else")
        with mock.patch.object(api, "_job", lambda kind, work: work()), \
                mock.patch.object(gui.transcribe, "run", replaced):
            api.transcribe({"model": "whisper-x"}, False)
            self.assertEqual(self.text(api._t), "something else")
            old = api._t

            def suggest(t, **k):        # undone while the Tidy-up works on the new transcript
                api.undo()
                return [dict(kind="speaker", speaker="S1", name="Ana", gender=None, quote="")]
            with mock.patch.object(gui.tidy, "suggest", suggest), self.assertRaises(Problem):
                api.tidy()
        self.assertEqual(self.text(T.load(self.media)), "one two edited")
        self.assertEqual(api._t["suggestions"], [])
        api.redo()
        self.assertEqual(api._t, old)
        self.assertEqual(config.load()["whisper_model"], "whisper-x")

    def test_undo_flags_and_limit(self):
        api = self.opened("one two")
        self.assertEqual((self.file["view"]["undo"], self.file["view"]["redo"]), (False, False))
        for n in range(60):
            v = api.set_text("L1", f"one {n}")
        self.assertEqual((v["undo"], v["redo"], len(api._undo)), (True, False, gui.UNDO_STEPS))
        v = api.undo()
        self.assertEqual((v["undo"], v["redo"], self.text(api._t)), (True, True, "one 58"))
        self.assertTrue(api.set_text("L1", "one 58")["redo"])       # nothing changed, so there is still a step to redo
        for _ in range(60):
            v = api.undo()
        self.assertEqual((v["undo"], self.text(T.load(self.media))), (False, "one 9"))

    def test_undo_passes_a_step_that_differs_only_in_style(self):
        api = self.opened("one two")
        api.set_text("L1", "ONE two")
        api.save_style("Default", C.style("Default"), {})
        T.backup(self.media)
        api.save_style("Loud", C.style("Default"), {})
        api.restore(api.backups()[0]["name"])           # the same text, another style
        self.assertEqual(self.text(api._t), "ONE two")
        v = api.undo()
        self.assertEqual((self.text(api._t), v["undo"], v["redo"]), ("one two", False, True))

    def test_a_failed_save_leaves_what_is_on_disk(self):
        api = self.opened("one two")
        with mock.patch.object(gui.T, "save", side_effect=PermissionError(13, "Permission denied")):
            with self.assertRaisesRegex(Problem, "couldn't be saved.*Permission denied"):
                api.set_text("L1", "lost")
        self.assertEqual((self.text(api._t), api._undo), ("one two", []))
        self.assertEqual(api._window.wait("view")["view"]["lines"][0]["words"][1][0], "two")
        with mock.patch.object(gui.C, "write", side_effect=PermissionError(13, "Permission denied")):
            with self.assertRaises(Problem):
                api.set_text("L1", "kept anyway")           # the Transcript was saved, only the captions file wasn't
            self.assertEqual(self.text(api._t), "kept anyway")
        self.assertEqual(self.text(T.load(self.media)), "kept anyway")
        api.undo()
        self.assertEqual(self.text(T.load(self.media)), "one two")
        with self.assertRaises(Problem):                    # an edit that fails half way is taken back too
            api._edit(lambda t: (T.set_text(t, "L1", "half"), T.find(t, "L99")))
        self.assertEqual(self.text(api._t), "one two")

    def test_picks_up_what_others_do(self):
        api = self.opened()
        self.assertEqual((self.file["view"], self.file["problem"], api._sync()), (None, None, False))
        self.transcribed("made by an AI")                   # a Transcript appears next to the open file
        self.assertEqual((api._sync(), self.text(api._t)), (True, "made by an AI"))
        api.set_text("L1", "mine")
        t = T.load(self.media)
        T.rename(t, "S1", "Ana")
        time.sleep(0.02)                                    # another file time
        T.save(self.media, t)
        v = api.set_text("L1", "mine too")
        self.assertEqual((v["speakers"][0]["name"], len(api._undo)), ("Ana", 1))

    def test_a_transcript_put_there_by_hand_gets_new_captions(self):
        def put(text):              # over the old one, as after correcting it on the website
            t = T.load(self.media)
            T.set_text(t, "L1", text)
            time.sleep(0.02)
            T.save(self.media, t)
        rows = lambda: json.loads(C.path_for(self.media).read_text())["captions"][0]["rows"]
        self.transcribed("one two")
        put("one corrected")
        self.assertEqual(rows(), ["one two"])
        api = self.opened()
        self.assertEqual(rows(), ["one corrected"])
        put("one more")                                     # while it is open
        self.assertEqual((api._sync(), rows()), (True, ["one more"]))
        with mock.patch.object(gui.C, "write") as write:    # nothing is newer
            api.open(str(self.media))
        write.assert_not_called()
        C.path_for(self.media).unlink()
        with mock.patch.object(gui.C, "write", side_effect=PermissionError(13, "Permission denied")):
            self.assertIsNotNone(api.open(str(self.media))["view"])
        self.assertIn("Permission denied", (config.DATA / "autocaption.log").read_text("utf-8"))
        api.open(str(self.media))
        self.assertEqual(rows(), ["one more"])

    def test_open_says_what_is_wrong_with_the_transcript(self):
        (self.dir / "v.mov").write_bytes(b"")
        self.transcribed("talk", self.dir / "v.mov")
        api = self.opened()
        self.assertIn("belongs to v.mov", self.file["problem"])
        self.assertEqual((self.file["view"], self.file["tracks"]), (None, INFO["tracks"]))
        T.path_for(self.media).write_text("{", "utf-8")
        f = api.open(str(self.media))
        self.assertIn("damaged", f["problem"])
        self.assertFalse(api._sync())

    def test_a_failed_open_stays_on_the_old_file(self):
        api = self.opened("one two")
        other = self.dir / "w.mp4"
        other.write_bytes(b"")
        self.transcribed("other words", other)
        with mock.patch.object(gui, "view", side_effect=KeyError("x")), self.assertRaises(KeyError):
            api.open(str(other))
        api.set_text("L1", "one edited")
        self.assertEqual((self.text(T.load(self.media)), self.text(T.load(other))), ("one edited", "other words"))
        with mock.patch.object(config, "save", side_effect=OSError(28, "No space left on device")):
            self.assertEqual(api.open(str(other))["name"], "w.mp4")         # only the recent list isn't saved

    def test_the_player_gets_the_transcripts_track(self):
        api = self.opened("one")
        api._media_port = 1
        self.assertIsNone(self.file["view"]["track"])
        v = api._edit(lambda t: t["options"].update(track=2))
        self.assertEqual(v["track"], 2)
        with mock.patch.object(gui.M, "preview", return_value=(self.media, False)) as preview:
            api.play_url()
            api.undo()
            api.play_url(True)
        self.assertEqual([c.args[1:] for c in preview.call_args_list], [(self.media, False, 2), (self.media, True, None)])

    def test_restore(self):
        api = self.opened("first")
        T.backup(self.media)
        api.set_text("L1", "second")
        old = api.backups()[0]
        self.assertEqual(old["lines"], 1)
        v = api.restore(old["name"])
        self.assertEqual((v["lines"][0]["words"][0][0], v["undo"], len(api.backups())), ("first", True, 2))
        self.assertIn("first", C.path_for(self.media).read_text())
        self.assertEqual(api.undo()["lines"][0]["words"][0][0], "second")
        time.sleep(0.02)
        T.path_for(self.media).write_text("{", "utf-8")     # damaged while it is open
        with self.assertRaisesRegex(Problem, "damaged"):
            api.set_text("L1", "third")
        self.assertEqual(api.restore(old["name"])["lines"][0]["words"][0][0], "first")
        with self.assertRaises(Problem):
            api.restore("../other.json")

    def test_replace_and_assign(self):
        api = self.opened("one two one")
        r = api.replace("One", "1")
        self.assertEqual((r["changed"], r["skipped"], self.text(api._t), len(api._undo)), (2, 0, "1 two 1", 1))
        self.assertEqual((api.replace("nothing", "x")["changed"], len(api._undo)), (0, 1))
        self.assertEqual(len(api.assign(["L99"], "new")["speakers"]), 1)        # a Line that is gone: nothing to give
        v = api.assign(["L1", "L99"], "new")
        self.assertEqual((v["lines"][0]["spk"], len(api._undo)), ("S2", 2))

    def test_style_and_sample(self):
        api = self.opened("one two three")
        api.set_text("L1", "one two four")
        st = {**C.style("Default"), "size": 99}
        with mock.patch.object(C, "STYLES", self.dir / "styles.json"):
            for size in (99, 98):       # the same name again: the captions file must still get the new size
                api.save_style("Mine", {**st, "size": size}, {"max_chars": 7})
                caps = json.loads(C.path_for(self.media).read_text())
                self.assertEqual((caps["style_name"], caps["style"]["size"], caps["captions"][0]["rows"]), ("Mine", size, ["one two", "four"]))
            self.assertEqual(len(api._undo), 1)
            self.assertEqual(api.sample_rows({"max_chars": 42}), ["one two four"])
            self.assertEqual((api.undo()["style"], self.text(api._t)), ("Mine", "one two three"))    # the style was no step
            self.assertEqual((api.redo()["style"], self.text(api._t)), ("Mine", "one two four"))
            api._change(lambda t: t.update(style="Loud", transcribed="again"), api._keep)       # as transcribing again does
            self.assertEqual(api.undo()["style"], "Mine")       # another Transcript, so with its own style

    # --- jobs

    def test_cancel_stops_the_helper_and_says_what_is_kept(self):
        api = self.opened("old")
        other = config.spawn([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)      # an AI's job, say
        self.addCleanup(config.kill, other)

        def run(media, opts, on, force):
            on("words", [["Hi", 0, 1, 0.9]])
            p = config.spawn([sys.executable, "-c", "import time; print(1, flush=True); time.sleep(60)"], stdout=subprocess.PIPE)
            p.stdout.readline()
            on("stage", "Listening")
            p.stdout.read()
            p.stdout.close()
            raise PermissionError("the helper was stopped")
        with mock.patch.object(gui.transcribe, "run", run):
            api.transcribe({}, True)
            api._window.wait("stage")
            with self.assertRaises(Problem):
                api.tidy()
            with self.assertRaises(Problem):
                api.set_text("L1", "x")
            api.cancel()
            d = api._window.wait("stopped")
        self.assertIn("heard so far is kept", d["note"])
        self.assertEqual(d["view"]["lines"][0]["words"][0][0], "old")
        self.assertEqual(api._window.wait("idle"), {"job": "transcribe"})
        self.assertNotIn("error", [k for k, _ in api._window.got])
        self.assertIsNone(other.poll())
        api.cancel()                    # nothing runs: nothing happens
        self.assertIsNone(other.poll())

    def test_error_event_and_the_waiting_file(self):
        api = self.opened("old")
        go = threading.Event()

        def suggest(t, **k):
            go.wait(10)
            raise Problem("No room", force=True, ae=True)
        with mock.patch.object(gui.tidy, "suggest", suggest):
            api.tidy()
            api.open_external("C:/other.mp4")
            self.assertIn("other.mp4", api._window.wait("note"))
            go.set()
            self.assertEqual(api._window.wait("error"), {"message": "No room", "force": True, "ae": True, "job": "tidy"})
            self.assertEqual(api._window.wait("open"), "C:/other.mp4")
        self.assertEqual([k for k, _ in api._window.got], ["note", "error", "idle", "open"])

    def test_tidy_up_is_one_undo_step(self):
        api = self.opened("helo there")
        made = [dict(kind="text", line="L1", base="helo there", text="Hello there")]
        with mock.patch.object(gui.tidy, "suggest", lambda t, **k: made):
            api.tidy()
            d = api._window.wait("tidied")
        self.assertEqual((d["count"], len(d["view"]["suggestions"]), d["view"]["undo"]), (1, 1, True))
        api._window.wait("idle")
        self.assertEqual(api.undo()["suggestions"], [])

    def test_export_during_a_tidy_up(self):
        api = self.opened("one two")
        go = threading.Event()
        with mock.patch.object(gui.tidy, "suggest", lambda t, **k: go.wait(10) and []):
            api.tidy()
            api.export(["plain"])
            self.assertEqual(api._window.wait("exported"), [str(self.dir / "v.txt")])
            self.assertEqual((api._busy, config.load()["export"]["srt"]), ("tidy", False))
            with mock.patch.object(gui.E, "run", side_effect=Problem("v.txt is open")):
                api.export(["plain"])
                self.assertEqual(api._window.wait("export_failed"), "v.txt is open")
            self.assertNotIn("idle", [k for k, _ in api._window.got])
            go.set()
            api._window.wait("idle")

    def test_the_page_may_fail(self):
        api = self.opened("one")
        with mock.patch.object(api._window, "evaluate_js", side_effect=RuntimeError("no page")), \
                mock.patch.object(gui.tidy, "suggest", lambda t, **k: []):
            api.tidy()
            api._worker.join(10)
        self.assertIsNone(api._busy)

    # --- the window

    def test_closing(self):
        api = self.opened("one")
        api._normal = gui.wintypes.RECT(10, 20, 1210, 820)
        self.assertTrue(api._closing())             # the page isn't there yet: nothing to save or ask
        api._page = True
        self.assertFalse(api._closing())            # Alt+F4: the page is asked to save, and answers with win_close
        self.assertIsNone(api._window.wait("close"))
        api._busy = "tidy"
        self.assertEqual(api.win_close(), {"busy": "tidy"})
        self.assertFalse(api._closing())
        api._window.wait("close", 2)
        api._asked -= 6                             # the page never answered
        self.assertTrue(api._closing())
        api._asked = None
        self.assertFalse(api._closing())
        api._window.wait("close", 3)
        api.close_seen()                            # the page asks the user, who keeps working and doesn't answer it
        self.assertFalse(api._closing())
        api._window.wait("close", 4)                # so the next time it is asked again
        api._asked, api._ending = None, True        # Windows shuts down
        self.assertTrue(api._closing())
        api._ending, api._busy, api._gets = False, None, {"whisper-large-v3": None}
        self.assertEqual((api.win_close(), api._window.closed), ({"busy": "download"}, False))
        api._gets, api._exporting = {}, True
        self.assertEqual((api.win_close(), api._window.closed), ({"busy": "export"}, False))
        api._exporting = False
        with config.job_lock("Transcribing"):       # an AI's job, through the window's address
            self.assertEqual((api.win_close(), api._window.closed), ({"busy": "job"}, False))
            with self.assertRaisesRegex(Problem, "Another AutoCaption job"):
                api.cache(True)
        api.cache(True)
        api._exporting = True
        config.save(config.load() | {"window": None})
        self.assertIsNone(api.win_close(True))
        self.assertTrue(api._window.closed)
        self.assertEqual(config.load()["window"], {"x": 10, "y": 20, "w": 1200, "h": 800, "max": False})

    def test_models_download_one_after_the_other(self):
        api, big, small, started, go = gui.Api(), "whisper-large-v3", "whisper-large-v3-turbo", [], threading.Event()
        api._window = Page(api)

        def get(key, token, on):
            started.append((key, token))
            on("stage", "Downloading")
            while not go.wait(0.01):
                on("progress", 0.5)
            if key == small:
                raise Problem("no space")
        with mock.patch.object(gui.models, "get", get):
            api.get_model(big, "hf_x")
            api._window.wait("model")
            api.get_model(small)
            api.get_model(small)                    # twice is once
            self.assertEqual((api.models()["waiting"], started), ([big, small], [(big, "hf_x")]))
            api.stop_model(small)
            self.assertEqual(api.models()["waiting"], [big])
            api.stop_model(big)
            self.assertEqual(api._window.wait("models"), {"key": big, "error": None, "stopped": True})
            api._getter.join(5)
            go.set()
            api.get_model(big)
            api.get_model(small)
            self.assertEqual(api._window.wait("models", 3), {"key": small, "error": "no space", "stopped": False})
            api._getter.join(5)
        self.assertEqual(([k for k, _ in started], api.models()["waiting"], api._getter.is_alive()), ([big, big, small], [], False))
        self.assertRaises(Problem, api.get_model, "nothing")

    def test_place(self):
        one, two = (0, 0, 1920, 1032), (1920, 0, 1280, 984)
        at = lambda x, y, w, h: dict(x=x, y=y, w=w, h=h)
        for saved in (None, {"x": 1}, "x", at(0, 0, None, 5), at(5000, 0, 1200, 800), at(0, 0, 3000, 800), at(0, 0, 0, 0)):
            self.assertEqual(gui._place(saved, [one, two], 1), (280, 76, 1360, 880), saved)
        self.assertEqual(gui._place(None, [(0, 40, 1366, 728)], 1.25), (0, 40, 1366, 728))      # not over a small screen
        self.assertEqual(gui._place(at(-8, 0, 976, 1040), [one, two], 1), (-8, 0, 976, 1040))   # snapped to the left half
        self.assertEqual(gui._place(at(2000, 50, 1100, 800), [one, two], 1), (2000, 50, 1100, 800))
        self.assertEqual(gui._place(at(1200, 700, 1100, 800), [one], 1), (828, 240, 1100, 800))  # half out: brought in

    def test_mcp_address(self):
        api = gui.Api()
        for bad in ("abc", 0, 70000, None):
            config.save({**config.load(), "mcp_port": bad})
            self.assertIsNone(gui._mcp_server(api))
            self.assertIn("mcp_port", api._mcp_problem)
        with ThreadingHTTPServer(("127.0.0.1", 0), gui._Media) as other:
            port = other.server_address[1]
            config.save({**config.load(), "mcp_port": port})
            self.assertIsNone(gui._mcp_server(api))
            self.assertIn(f"port {port} is in use", api._mcp_problem)
        api = gui.Api()
        with gui._mcp_server(api):
            i = api.init()
        self.assertEqual((i["mcp"], i["mcp_problem"]), (f"http://127.0.0.1:{port}/mcp?key={config.load()['mcp_key']}", None))
        self.assertNotIn("mcp_key", i["settings"])
        self.assertEqual({r["key"] for r in i["runtimes"]}, {"whisper_python", "diarize_python", "llama_server", "pyannote", "ffmpeg"})
        self.assertEqual(i["warnings"], [])

    def test_one_window(self):
        """main() from start to close with a stand-in for pywebview, and two more starts meanwhile."""
        config.save({**config.load(), "mcp_port": 0, "window": {"x": 50, "y": 60, "w": 1100, "h": 700, "max": False}})
        got = {}

        class Events:
            def __iadd__(self, fn):
                return self

        def create_window(title, js_api, **k):
            got.update(k, api=js_api)
            page = Page(js_api)
            page.events = SimpleNamespace(**{e: Events() for e in ("closing", "shown", "moved", "maximized", "restored", "loaded")})
            return page

        def start(icon):
            page = got["api"]._window
            for n in range(1, 31):      # many: a start that was gone quickly used to lose its file now and then
                self.assertIsNone(gui._only_window(f"C:/{n}.mp4"))
                self.assertEqual(page.wait("open", n), f"C:/{n}.mp4")
            self.assertIsNone(gui._only_window(None))       # no file: it only comes to the front
            time.sleep(0.2)
            self.assertEqual(len(page.got), 30)
            got["api"].win_close()
            got["pipe left"] = page.closed
        screen = SimpleNamespace(x=0, y=0, frame=SimpleNamespace(X=0, Y=0, Width=1920, Height=1032))
        fake = SimpleNamespace(create_window=create_window, start=start, screens=[screen], renderer="edgechromium")
        with mock.patch.object(gui, "webview", fake), mock.patch.object(gui, "_native_drag_regions"), \
                mock.patch.object(config, "log_crashes"):
            for _ in range(2):          # the second time: the closed one lets the next start in
                gui.main()
                scale = gui.ctypes.windll.user32.GetDpiForSystem() / 96
                self.assertEqual([round(got[k] * scale) for k in ("x", "y", "width", "height")], [50, 60, 1100, 700])

    def test_failed_start_shows_a_message(self):
        for fake, words in ((None, "pywebview is missing"), (SimpleNamespace(screens=[], renderer="mshtml"), "WebView2 Runtime is missing")):
            with mock.patch.object(gui, "webview", fake), mock.patch.object(gui, "_native_drag_regions"), \
                    mock.patch.object(config, "log_crashes"), mock.patch.object(gui, "_failed_start") as box, \
                    self.assertRaises(SystemExit):
                gui.main()
            self.assertIn(words, box.call_args.args[0])

    def test_media_ranges(self):
        f = self.dir / "clip.mp4"
        f.write_bytes(bytes(range(100)))
        with ThreadingHTTPServer(("127.0.0.1", 0), gui._Media) as srv, mock.patch.dict(gui._Media.files, {"k.mp4": f}):
            threading.Thread(target=srv.serve_forever, daemon=True).start()

            def get(rng=None):
                c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=5)
                c.request("GET", f"/{gui._Media.token}/k.mp4", headers={"Range": rng} if rng else {})
                r = c.getresponse()
                body = r.read()
                c.close()
                return r.status, r.getheader("Content-Range"), len(body)
            self.assertEqual(get(), (200, None, 100))
            self.assertEqual(get("bytes=10-19"), (206, "bytes 10-19/100", 10))
            self.assertEqual(get("bytes=90-500"), (206, "bytes 90-99/100", 10))
            self.assertEqual(get("bytes=-5"), (206, "bytes 95-99/100", 5))
            self.assertEqual(get("bytes=0-"), (206, "bytes 0-99/100", 100))
            for bad in ("bytes=100-", "bytes=20-10", "bytes=-0", "bytes=-", "bytes=x-y", "bytes=--5", "lines=1-2"):
                self.assertEqual(get(bad), (416, "bytes */100", 0), bad)
            srv.shutdown()


if __name__ == "__main__":
    unittest.main()
