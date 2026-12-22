"""Self-checks for setup.cmd's Python part. Nothing is installed or downloaded: every program it would start is recorded.
Run: py -3.14 -m unittest tests.test_setup (from the app folder)."""
import builtins
import contextlib
import io
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_data = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ.setdefault("AUTOCAPTION_DATA", _data.name)       # before autocaption is imported: never the user's settings

from autocaption import config, setup


class Fresh(unittest.TestCase):
    """A PC with nothing installed but Python."""
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        self.ran, self.checks = [], []
        self.patch(config, "SETTINGS", self.dir / "data" / "settings.json")
        self.patch(config, "CACHE", self.dir / "cache")
        self.patch(setup, "APP", self.dir)
        self.patch(setup, "fresh_path", lambda: None)
        self.patch(shutil, "which", lambda name: None)
        self.patch(setup.doctor, "webview2", lambda: None)
        self.patch(setup.importlib.util, "find_spec", lambda name: None)
        self.patch(subprocess, "run", self.program)

    def patch(self, obj, name, value):
        p = mock.patch.object(obj, name, value)
        self.addCleanup(p.stop)
        p.start()

    def program(self, cmd, **kw):
        if "doctor" in cmd:
            return mock.Mock(stdout=setup.json.dumps({"checks": self.checks}), returncode=1)
        if not kw.get("capture_output"):        # the ones that only look don't count
            self.ran.append(" ".join(cmd))
        return mock.Mock(stdout="", returncode=0)

    def main(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            self.code = setup.main(args)
        return out.getvalue()

    def test_dry_run_shows_everything_and_changes_nothing(self):
        out = self.main("--dry-run")
        for part in ("pip install --user pywebview", "Microsoft.EdgeWebView2Runtime", "Gyan.FFmpeg", "AutoCaption.lnk", "autocaption doctor"):
            self.assertIn(part, out)
        self.assertEqual((self.code, self.ran, list(self.dir.iterdir())), (0, [], []))

    def test_a_no_skips_the_step(self):
        self.patch(builtins, "input", lambda q: "n")
        out = self.main()
        self.assertEqual(self.ran, [])
        self.assertIn("Still open: pywebview", out)

    def test_without_winget_the_download_page_is_named(self):
        self.assertIn("https://www.gyan.dev", self.main("--yes"))
        self.assertNotIn("winget", " ".join(self.ran))
        self.patch(shutil, "which", lambda name: name if name == "winget" else None)
        self.main("--yes")
        self.assertIn("winget install -e --id Gyan.FFmpeg", " ".join(self.ran))

    def test_nothing_waits_for_an_answer(self):
        """The way AutoCaption-Setup.exe runs it: hidden, where a question would wait forever."""
        self.patch(builtins, "input", lambda *a: self.fail("it asks"))
        self.assertIn("All set", self.main("--yes", "--only=pywebview"))

    def test_check_names_only_what_isnt_known(self):
        """What the app downloads itself is missing on every new PC, and FFmpeg was left out here."""
        self.checks = [dict(name=n, ok=False, needed=True, text="Not found") for n in (*setup.LATER, "FFmpeg")]
        for want in ([], ["Check"]):
            s, out = setup.Setup(yes=True), io.StringIO()
            with contextlib.redirect_stdout(out):
                s.check()
            self.assertEqual(s.open, want)
            self.checks.append(dict(name="Settings folder", ok=False, needed=True, text="Can't be written to."))
        self.assertIn("  Not done: Settings folder: Can't be written to.\n", out.getvalue())

    def test_later_are_the_checks_that_fail_on_a_new_pc(self):
        names = {c["name"] for c in setup.doctor.checks({**config.load(), "models": str(self.dir / "none")}) if c["needed"] and not c["ok"]}
        self.assertEqual(names - {"pywebview"}, {*setup.LATER, "WebView2", "FFmpeg", "ffprobe"})

    def test_exe_knows_the_steps(self):
        """installer/Setup.cs finds the step by its title: those of the ITEMS, then its own LastSteps."""
        source = (Path(setup.__file__).parents[1] / "installer" / "Setup.cs").read_text("utf-8")
        self.assertIn(setup.doctor.WEBVIEW2, source)
        last = re.findall('"(.+?)"', re.search(r"LastSteps = \{(.+)\}", source)[1])
        printed = re.findall(r"^\n(\S.+)$", self.main("--dry-run", "--only=" + ",".join(i["key"] for i in setup.ITEMS)), re.M)
        self.assertEqual([*(i["title"] for i in setup.ITEMS[1:]), *last], [t for t in printed if not t.startswith("This was a dry run")])

    def test_check_lists_everything_and_changes_nothing(self):
        found = [setup.json.loads(line) for line in self.main("--check").splitlines()]
        self.assertEqual((self.code, self.ran, list(self.dir.iterdir())), (0, [], []))
        self.assertEqual([(i["key"], i["there"]) for i in found], [("python", True), ("pywebview", False), ("webview2", False), ("ffmpeg", False)])

    def test_only_what_is_chosen(self):
        self.patch(shutil, "which", lambda name: name if name == "winget" else None)
        out = self.main("--yes", "--only=python,ffmpeg")
        self.assertEqual([c.split()[0] for c in self.ran], ["winget", "powershell"])
        self.assertNotIn("Missing on this PC", out)
        with self.assertRaises(SystemExit):
            self.main("--only=nothing")

    def test_terminal_says_first_what_is_missing(self):
        self.patch(builtins, "input", lambda q: "n")
        first = self.main().split("\n\npywebview\n")[0]
        self.assertIn("  FFmpeg, 115 MB: reads and writes video\n", first)
        self.assertIn("Together 411 MB to download.\nAlready there: Python", first)

    def test_second_run_skips_what_is_there(self):
        self.patch(shutil, "which", lambda name: name)
        self.patch(setup.importlib.util, "find_spec", lambda name: name)
        self.patch(setup.doctor, "webview2", lambda: "150.0")
        self.main("--yes")
        self.assertEqual([c.split()[0] for c in self.ran], ["powershell"])


class Shortcut(unittest.TestCase):
    def test_in_a_folder_with_any_letters(self):
        with tempfile.TemporaryDirectory() as d:
            app = Path(d) / "Јован Łukasz's 山田"         # no code page has them all
            app.mkdir()
            (app / "AutoCaption.cmd").touch()
            out = io.StringIO()
            with mock.patch.object(setup, "APP", app), contextlib.redirect_stdout(out):
                first, second = setup.Setup(yes=True), setup.Setup(yes=True)
                first.shortcut()
                self.assertEqual(first.open, [])
                self.assertNotIn("Already there", out.getvalue())
                second.shortcut()
            self.assertIn("Already there", out.getvalue())


class CmdFiles(unittest.TestCase):
    def test_no_program_from_the_current_folder(self):
        """Also: setup.cmd says where to get Python when there is none, and no winget."""
        with tempfile.TemporaryDirectory() as d:
            for name in ("py", "winget"):
                (Path(d) / f"{name}.bat").write_text("@echo planted\n")
            env = {**os.environ, "PATH": rf"{os.environ['SystemRoot']}\System32", "LOCALAPPDATA": d}
            env.pop("NODEFAULTCURRENTDIRECTORYINEXEPATH", None)     # config sets it in this process
            for name, args, path, want in (("setup.cmd", ["--yes"], env["PATH"], "https://www.python.org/downloads"),
                                           ("AutoCaption.cmd", ["--version"], os.environ["PATH"], "AutoCaption 1")):
                p = subprocess.run([str(config.APP / name), *args], cwd=d, env={**env, "PATH": path}, capture_output=True,
                                   text=True, stdin=subprocess.DEVNULL, creationflags=config.NO_WINDOW)
                self.assertIn(want, p.stdout)
                self.assertNotIn("planted", p.stdout)

    def test_python_is_installed_without_a_question(self):
        """With a stand-in for winget, which says what it was given."""
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "winget.cmd").write_text("@echo %*\n@exit /b 1\n")
            env = {**os.environ, "PATH": rf"{os.environ['SystemRoot']}\System32;{d}", "LOCALAPPDATA": d}
            p = subprocess.run([str(config.APP / "setup.cmd"), "--yes"], capture_output=True, text=True,
                               stdin=subprocess.DEVNULL, creationflags=config.NO_WINDOW, env=env)
            self.assertIn("--accept-source-agreements --accept-package-agreements", p.stdout)
            self.assertEqual(p.returncode, 1)
            p = subprocess.run([p.args[0], "--check"], capture_output=True, text=True, creationflags=config.NO_WINDOW, env=env)
            self.assertEqual((p.returncode, p.stdout), (3, ""))     # Setup.cs knows it as NoPython


if __name__ == "__main__":
    unittest.main()
