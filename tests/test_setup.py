"""Self-checks for setup.cmd's Python part. Nothing is installed or downloaded: every program it would start is recorded.
Run: py -3.14 -m unittest tests.test_setup (from the app folder)."""
import builtins
import contextlib
import getpass
import hashlib
import io
import os
import re
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

_data = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ.setdefault("AUTOCAPTION_DATA", _data.name)       # before autocaption is imported: never the user's settings

from autocaption import config, setup


class Fresh(unittest.TestCase):
    """A PC with nothing installed but Python and an RTX card."""
    card = "NVIDIA GeForce RTX 4070, 8.9, 591.44, 12282"

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        self.models = self.dir / "my models"
        self.ran, self.envs, self.fails = [], [], ()
        self.patch(config, "SETTINGS", self.dir / "data" / "settings.json")
        self.patch(config, "CACHE", self.dir / "cache")
        self.patch(config, "DEFAULTS", {**config.DEFAULTS, "models": str(self.models)})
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
        if cmd[0] == "nvidia-smi":
            return mock.Mock(stdout=self.card + "\n", returncode=0)
        if not kw.get("capture_output"):        # the ones that only look don't count
            self.ran.append(" ".join(cmd))
            self.envs.append(kw["env"])
        return mock.Mock(stdout="", returncode=int(any(f in " ".join(cmd) for f in self.fails)))

    def main(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            self.code = setup.main(args)
        return out.getvalue()

    def test_dry_run_shows_everything_and_changes_nothing(self):
        out = self.main("--dry-run")
        for part in ("pip install --user pywebview", "Microsoft.EdgeWebView2Runtime", "Gyan.FFmpeg", "py -3.12 -m venv", "audio-separator", "whl/cu130",
                     "install pyannote.audio av", "Systran/faster-whisper-large-v3 config.json model.bin",
                     "speaker-diarization-community-1", "gemma-4-12B-it-qat-UD-Q4_K_XL.gguf", "Kim_Vocal_2.onnx",
                     "win-cuda-13", "AutoCaption.lnk", "autocaption doctor"):
            self.assertIn(part, out)
        self.assertEqual((self.code, self.ran, list(self.dir.iterdir())), (0, [], []))

    def test_older_and_smaller_cards(self):
        self.card = "NVIDIA GeForce GTX 1060 6GB, 6.1, 581.10, 6144"
        out = self.main("--dry-run")
        self.assertIn("whl/cu126", out)
        self.assertIn("win-cuda-12", out)
        self.assertIn("gemma-4-E2B", out)
        self.card = self.card.replace("581.10", "566.03")
        self.assertIn("driver is too old", self.main("--dry-run"))
        self.card = ""
        self.assertIn("No NVIDIA graphics card", self.main("--dry-run"))
        self.assertEqual(self.code, 1)

    def test_a_no_skips_the_step(self):
        self.patch(builtins, "input", lambda q: "" if "Folder" in q else "n")
        out = self.main()
        self.assertEqual([c for c in self.ran if "doctor" not in c], [])
        self.assertIn("Still open: pywebview", out)

    def test_folder_is_asked_and_saved(self):
        answers = iter(["models", str(self.dir / "else where")])        # the first isn't a whole path
        self.patch(builtins, "input", lambda q: next(answers))
        with contextlib.redirect_stdout(io.StringIO()):
            setup.Setup().models_folder()
        self.assertEqual(config.load()["models"], str(self.dir / "else where"))
        self.assertTrue((self.dir / "else where").is_dir())

    def test_without_winget_the_download_page_is_named(self):
        self.patch(setup.Setup, "speaker_model", lambda *a: None)
        self.patch(setup.Setup, "llama", lambda *a: None)
        self.assertIn("https://www.gyan.dev", self.main("--yes"))
        self.assertNotIn("winget", " ".join(self.ran))
        self.patch(shutil, "which", lambda name: name if name == "winget" else None)
        self.main("--yes")
        self.assertIn("winget install -e --id Gyan.FFmpeg", " ".join(self.ran))

    def test_token_goes_only_to_its_download(self):
        scripts = config.runtime(config.load(), "whisper_python").parent
        scripts.mkdir(parents=True)
        (scripts / "hf.exe").touch()
        self.patch(getpass, "getpass", lambda prompt: " hf_secret ")
        self.patch(setup.Setup, "llama", lambda *a: None)
        self.fails = ("community-1",)
        out = self.main("--yes")
        self.assertNotIn("hf_secret", out + "".join(self.ran))
        self.assertIn("agreed to the terms", out)
        given = [c for c, e in zip(self.ran, self.envs) if e.get("HF_TOKEN") == "hf_secret"]
        self.assertEqual(len(given), 1)
        self.assertIn("community-1", given[0])
        self.assertNotIn("hf_secret", "".join(p.read_text("utf-8", "replace") for p in self.dir.rglob("*") if p.is_file()))

    def test_nothing_waits_for_an_answer(self):
        """The way AutoCaption-Setup.exe runs it: hidden, where a question would wait forever."""
        def asked(*a):
            self.fail("it asks")
        self.patch(builtins, "input", asked)
        self.patch(getpass, "getpass", asked)
        self.patch(setup.Setup, "llama", lambda *a: None)
        scripts = config.runtime(config.load(), "whisper_python").parent
        scripts.mkdir(parents=True)
        (scripts / "hf.exe").touch()
        for token, note in (("", "no token was given"), (" hf_secret ", "> ")):
            self.ran, self.envs = [], []
            with mock.patch.dict(os.environ, {"AUTOCAPTION_SETUP_TOKEN": token}):
                out = self.main("--yes")
                self.assertNotIn("AUTOCAPTION_SETUP_TOKEN", os.environ)
            self.assertIn(note, out.split("\nSpeaker model (")[1].split("\n\n")[0])
            self.assertNotIn("hf_secret", out)
            self.assertFalse([e for e in self.envs if "AUTOCAPTION_SETUP_TOKEN" in e])
            self.assertEqual([setup.SPEAKER_REPO in c for c, e in zip(self.ran, self.envs) if e.get("HF_TOKEN") == "hf_secret"],
                             [True] if token else [])

    def test_check_names_only_what_isnt_open_already(self):
        """Nothing is there in this folder, so what doctor says about the speaker model is known."""
        checks = [dict(name="Speaker model", ok=False, needed=True, text="Not found"),
                  dict(name="Graphics card", ok=False, needed=False, text="busy")]
        found = lambda cmd, **kw: mock.Mock(stdout=setup.json.dumps({"checks": checks}), returncode=1)
        self.patch(subprocess, "run", found)
        for want in ([], ["Check"]):
            s, out = setup.Setup(yes=True), io.StringIO()
            with contextlib.redirect_stdout(out):
                s.check()
            self.assertEqual(s.open, want)
            checks.append(dict(name="Settings folder", ok=False, needed=True, text="Can't be written to."))
        self.assertIn("  Not done: Settings folder: Can't be written to.\n", out.getvalue())

    def test_exe_knows_the_steps(self):
        """installer/Setup.cs finds the step by its title: those of the items(), then its own LastSteps."""
        source = (Path(setup.__file__).parents[1] / "installer" / "Setup.cs").read_text("utf-8")
        self.assertIn(setup.doctor.WEBVIEW2, source)
        last = re.findall('"(.+?)"', re.search(r"LastSteps = \{(.+)\}", source)[1])
        printed = re.findall(r"^\n(\S.+)$", self.main("--dry-run", "--only=" + ",".join(i["key"] for i in setup.items())), re.M)
        self.assertEqual([*(i["title"] for i in setup.items()[1:]), *last],
                         [t for t in printed if t != "Models folder" and not t.startswith("This was a dry run")])

    def test_check_lists_everything_and_changes_nothing(self):
        (self.models / "whisper-large-v3").mkdir(parents=True)
        for f in setup.WHISPER_FILES:
            (self.models / "whisper-large-v3" / f).touch()
        before = sorted(self.dir.rglob("*"))
        head, *found = map(setup.json.loads, self.main("--check").splitlines())
        self.assertEqual((self.code, self.ran, sorted(self.dir.rglob("*"))), (0, [], before))
        self.assertEqual(head, {"models": str(self.models)})
        self.assertEqual([i["key"] for i in found if i["there"]], ["python", "speech"])
        keys = [i["key"] for i in found]
        self.assertFalse({n for i in found for n in i["needs"]} - set(keys))
        # without a card, each size is the most it can be
        self.assertTrue(all(most["size"] >= i["size"] for most, i in zip(setup.items(), found)))
        self.card = ""
        self.assertIn("No NVIDIA graphics card", self.main("--check"))
        self.assertEqual(self.code, 1)

    def test_only_what_is_chosen(self):
        self.patch(shutil, "which", lambda name: name if name == "winget" else None)
        out = self.main("--yes", "--only=python,ffmpeg")
        self.assertEqual([c.split()[0] for c in self.ran if "doctor" not in c], ["winget", "powershell"])
        self.assertNotIn("Missing on this PC", out)
        with self.assertRaises(SystemExit):
            self.main("--only=nothing")

    def test_terminal_says_first_what_is_missing(self):
        self.patch(builtins, "input", lambda q: "" if "Folder" in q else "n")
        first = self.main().split("\n\npywebview\n")[0]
        self.assertIn("  FFmpeg, 115 MB: reads and writes video\n", first)
        self.assertIn("Together 15.3 GB to download.\nAlready there: Python", first)

    def test_second_run_skips_what_is_there(self):
        for f in [*(f"whisper-large-v3/{n}" for n in setup.WHISPER_FILES), "some-model.gguf",
                  *(f"pyannote-community-1/{n}" for n in setup.SPEAKER_FILES), *(f"uvr/{n}" for n in setup.DENOISE_FILES),
                  "runtimes/llama/llama-server.exe", "runtimes/whisper-venv/Scripts/python.exe",
                  "runtimes/diarize-venv/Scripts/python.exe"]:
            (self.models / f).parent.mkdir(parents=True, exist_ok=True)
            (self.models / f).touch()
        self.patch(shutil, "which", lambda name: name)
        self.patch(setup.importlib.util, "find_spec", lambda name: name)
        self.patch(setup.doctor, "webview2", lambda: "150.0")
        self.main("--yes")
        self.assertEqual([c.split()[0] for c in self.ran if "doctor" not in c], ["powershell"])
        (self.models / "whisper-large-v3" / "vocabulary.json").unlink()     # a download that was stopped
        self.assertIn("download Systran", self.main("--dry-run"))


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
            (Path(d) / "winget.cmd").write_text("@echo %* token=%AUTOCAPTION_SETUP_TOKEN%.\n@exit /b 1\n")
            p = subprocess.run([str(config.APP / "setup.cmd"), "--yes"], capture_output=True, text=True,
                               stdin=subprocess.DEVNULL, creationflags=config.NO_WINDOW,
                               env={**os.environ, "PATH": rf"{os.environ['SystemRoot']}\System32;{d}", "LOCALAPPDATA": d,
                                    "AUTOCAPTION_SETUP_TOKEN": "hf_secret"})
            self.assertIn("--accept-source-agreements --accept-package-agreements token=.", p.stdout)
            self.assertEqual(p.returncode, 1)
            p = subprocess.run([p.args[0], "--check"], capture_output=True, text=True, creationflags=config.NO_WINDOW,
                               env={**os.environ, "PATH": rf"{os.environ['SystemRoot']}\System32;{d}", "LOCALAPPDATA": d})
            self.assertEqual((p.returncode, p.stdout), (3, ""))     # Setup.cs knows it as NoPython


class Llama(unittest.TestCase):
    def test_unpacks_both_zips_of_the_newest_complete_release(self):
        with tempfile.TemporaryDirectory() as d:
            files = {}

            def asset(name, inside):
                b = io.BytesIO()
                with zipfile.ZipFile(b, "w") as z:
                    z.writestr(inside, "x")
                files["http://x/" + name] = b.getvalue()
                return {"name": name, "browser_download_url": "http://x/" + name,
                        "digest": "sha256:" + hashlib.sha256(b.getvalue()).hexdigest()}
            releases = [{"assets": []}, {"assets": [asset("llama-b9-bin-win-cuda-13.5-x64.zip", "llama-server.exe")]},
                        {"assets": [asset("llama-b8-bin-win-cuda-13.5-arm64.zip", "no"),
                                    asset("llama-b8-bin-win-cuda-13.5-x64.zip", "llama-server.exe"),
                                    asset("cudart-llama-bin-win-cuda-13.5-x64.zip", "cublas64_13.dll")]}]
            files[setup.LLAMA_RELEASES] = setup.json.dumps(releases).encode()

            class Answer(io.BytesIO):
                headers = {}
            exe = Path(d) / "runtimes" / "llama" / "llama-server.exe"
            with mock.patch.object(setup.urllib.request, "urlopen", lambda url, timeout: Answer(files[url])), \
                    contextlib.redirect_stdout(io.StringIO()):
                setup.Setup().llama(exe, 13)
                self.assertEqual(sorted(p.name for p in exe.parent.iterdir()), ["cublas64_13.dll", "llama-server.exe"])
                self.assertEqual([p.name for p in exe.parents[1].iterdir()], ["llama"])
                self.assertRaises(config.Problem, setup.llama_zips, releases, 12)
                files["http://x/llama-b8-bin-win-cuda-13.5-x64.zip"] += b"damaged"
                other = Path(d) / "other" / "llama" / "llama-server.exe"
                self.assertRaises(config.Problem, setup.Setup().llama, other, 13)
                self.assertFalse(other.parent.exists())


if __name__ == "__main__":
    unittest.main()
