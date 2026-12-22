"""Self-checks for the command line: edits, earlier transcripts, settings, readable errors, the check-up, and starting the
window (which never opens here). Run: py -3.14 -m unittest tests.test_cli (from the app folder)."""
import ctypes
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

_data = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ.setdefault("AUTOCAPTION_DATA", _data.name)       # before autocaption is imported: never the user's settings

from autocaption import captions as C, cli, config, doctor, mcpserver, media as M, options, transcript as T


def run(*args):
    """(exit code, what it printed, its errors)"""
    out, err = (io.TextIOWrapper(io.BytesIO(), "utf-8", newline="") for _ in range(2))
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main([str(a) for a in args])
    for f in (out, err):
        f.flush()
    return code, out.buffer.getvalue().decode(), err.buffer.getvalue().decode()


class Cli(unittest.TestCase):
    def setUp(self):
        self.addCleanup(config.save, config.load())
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.media = Path(d.name) / "v.mp4"
        self.media.write_bytes(b"")
        lines, ids = T.build_lines([["Hello", 0.0, 0.4, 0.95], ["wrld.", 0.5, 0.9, 0.2], ["Bye.", 2.0, 2.4, 0.9]], [0, 0, 1])
        T.save(self.media, T.new(self.media, lines, ids, {"duration": 3, "language": "en", "model": "m", "options": {}}))

    def texts(self):
        return [T.text(x) for x in T.load(self.media)["lines"]]

    def test_edits(self):
        self.assertEqual(run("edit", self.media, "L1", "Hello world.")[0], 0)
        self.assertEqual(run("split", self.media, "L1", "1")[0], 0)
        self.assertEqual(self.texts(), ["Hello", "world.", "Bye."])
        self.assertEqual(run("merge", self.media, "L3")[0], 0)
        self.assertEqual(run("speaker", self.media, "rename", "S1", "Ana", "B")[0], 0)
        self.assertEqual(run("speaker", self.media, "assign", "new", "L2")[0], 0)
        t = T.load(self.media)
        self.assertEqual((self.texts(), t["speakers"]["S1"]["name"], t["lines"][1]["speaker"]),
                         (["Hello world.", "Bye."], "Ana B", "S3"))
        self.assertIn("world.", C.path_for(self.media).read_text("utf-8"))
        g = T.add_suggestion(t, kind="text", line="L2", base="Bye.", text="Bye!")
        T.save(self.media, t)
        self.assertIn("No Suggestions waiting", run("suggestions", self.media, "--accept", g["id"])[1])
        self.assertEqual(self.texts()[1], "Bye!")

    def test_restore(self):
        self.assertIn("No earlier transcripts", run("restore", self.media)[1])
        T.backup(self.media)
        run("edit", self.media, "L2", "Later.")
        name = T.backups(self.media)[0]["name"]
        self.assertIn(name, run("restore", self.media)[1])
        self.assertEqual(run("restore", self.media, name)[0], 0)
        self.assertEqual(self.texts()[1], "Bye.")
        self.assertNotIn("Later.", C.path_for(self.media).read_text("utf-8"))
        self.assertEqual(run("restore", self.media, "nope")[0], 1)

    def test_settings(self):
        code, out, _ = run("settings", "captions.max_chars=37", "mcp_key=secret")
        self.assertEqual((code, config.load()["captions"]["max_chars"]), (0, 37))
        self.assertNotIn("secret", out)
        for bad in ("models", "captions=1", "after_effects=1", "unsure=often"):
            self.assertEqual(run("settings", bad)[0], 1, bad)
        self.assertEqual(config.load()["models"], config.DEFAULTS["models"])

    def test_the_cache_is_not_cleared_during_a_job(self):
        config.CACHE.mkdir(parents=True, exist_ok=True)
        wav = M.cache_name(self.media, ".wav")
        wav.touch()
        with config.job_lock("A job"):
            self.assertEqual(run("cache", "--clear")[0], 1)
        self.assertTrue(wav.exists())
        self.assertEqual(run("cache", "--clear")[0], 0)
        self.assertFalse(wav.exists())

    def test_errors_are_readable(self):
        with mock.patch("builtins.input", side_effect=EOFError):
            code, _, err = run("transcribe", self.media)
        self.assertEqual(code, 1)
        self.assertIn("-y", err)
        with mock.patch.object(T, "load", side_effect=PermissionError(13, "Permission denied", "v.json")):
            code, _, err = run("show", self.media)
        self.assertEqual((code, err.strip()), (1, "Permission denied: v.json"))
        self.assertIn("PermissionError", (config.DATA / "autocaption.log").read_text("utf-8"))
        with mock.patch.object(T, "load", side_effect=config.Problem("Busy.", force=True)):
            self.assertIn("--force", run("show", self.media)[2])
        for args in (("speaker", self.media, "rename", "S1"), ("style", "delete"), ("style", "use", self.media)):
            code, _, err = run(*args)
            self.assertEqual(code, 1)
            self.assertIn("--help", err)

    def test_every_option_and_version(self):
        for o in options.WHISPER:
            flag = o["key"].replace("_", "-")
            if isinstance(o["default"], bool):
                args, want = ["--no-" + flag if o["default"] else "--" + flag], not o["default"]
            else:
                args, want = ["--" + flag, "2"], 2 if o["key"] not in (
                    "model", "language", "speakers", "hint", "task", "clip", "compute_type", "hotwords") else "2"
            self.assertEqual(getattr(cli.parser().parse_args(["transcribe", "v.mp4", *args]), o["key"]), want)
        out = io.StringIO()
        with redirect_stdout(out), self.assertRaises(SystemExit):
            cli.parser().parse_args(["--version"])
        self.assertEqual(out.getvalue().strip(), "AutoCaption 1.0.0")

    def test_open(self):
        req = self.media.with_name("open.txt")
        req.write_text(f"{self.media}\nC:/p.aep\n7", "utf-8-sig")
        with mock.patch.object(cli, "_start_window") as start:
            with mock.patch.object(mcpserver, "hand_over", return_value=True) as hand:
                self.assertEqual(run("open", f"@{req}")[0], 0)
            media = str(self.media.resolve())
            hand.assert_called_once_with(media)
            start.assert_not_called()
            self.assertEqual(config.load()["after_effects"][media], ["C:/p.aep", 7, str(self.media)])
            with mock.patch.object(mcpserver, "hand_over", return_value=True):
                req.write_text(f"{self.media}\nC:/p.aep\n7\nC:/AE", "utf-8-sig")
                run("open", f"@{req}")
                self.assertEqual(config.load()["after_effects"][media], ["C:/p.aep", 7, str(self.media), "C:/AE"])
                run("open", self.media)         # not from the panel: the place stays
                self.assertIn(media, config.load()["after_effects"])
                req.write_text(str(self.media), "utf-8-sig")        # from a project that isn't saved
                run("open", f"@{req}")
                self.assertNotIn(media, config.load()["after_effects"])
            with mock.patch.object(mcpserver, "hand_over", return_value=False):
                run("open", self.media)
            start.assert_called_once_with(media)
            with mock.patch.object(ctypes.windll.user32, "MessageBoxW") as box:     # nobody sees the panel's console
                req.write_text("", "utf-8")
                self.assertEqual(run("open", f"@{req}")[0], 1)
                self.assertIn("sent no file", box.call_args.args[1])

    def test_a_window_that_cannot_start_says_so(self):
        gui = mock.Mock(main=mock.Mock(side_effect=RuntimeError("no WebView2")))
        with (mock.patch.dict(sys.modules, {"autocaption.gui": gui}), mock.patch("autocaption.gui", gui, create=True),
              mock.patch.object(ctypes.windll.user32, "MessageBoxW") as box,
              mock.patch.object(sys, "stdout", None), mock.patch.object(sys, "stderr", None)):      # as in pythonw
            self.assertEqual(cli.main(["gui"]), 1)
        self.assertIn("no WebView2", box.call_args.args[1])
        self.assertIn("RuntimeError: no WebView2", (config.DATA / "autocaption.log").read_text("utf-8"))

    def test_doctor(self):
        with (mock.patch.object(doctor, "_first_line", return_value=None),
              mock.patch.object(config, "gpu", return_value=(9000, None))):
            code, out, _ = run("doctor", "--json")
        got = json.loads(out)
        self.assertEqual((code, got["ok"]), (1, False))
        by = {c["name"]: c for c in got["checks"]}
        self.assertTrue(by["Python"]["ok"] and by["Graphics card"]["ok"] and by["Settings folder"]["ok"])
        for name in ("FFmpeg", "Models folder", "Whisper Python"):
            self.assertFalse(by[name]["ok"])
        self.assertTrue(all(c["text"] for c in got["checks"]))
        with mock.patch.object(doctor, "checks", return_value=[dict(name="x", ok=False, needed=False, text="y")]):
            self.assertEqual(run("doctor")[0], 0)


if __name__ == "__main__":
    unittest.main()
