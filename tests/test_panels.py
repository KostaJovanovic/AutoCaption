"""Self-checks for the After Effects side of the app (what the panel itself does: tests/ae_build.js).
Run: py -3.14 -m unittest tests.test_panels (from the app folder)."""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

_data = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ.setdefault("AUTOCAPTION_DATA", _data.name)       # before autocaption is imported: never the user's settings

from autocaption import config, panels


class Temp(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)

    def patch(self, obj, name, value):
        p = mock.patch.object(obj, name, value)
        self.addCleanup(p.stop)
        return p.start()


class AePlaces(Temp):
    def test_newest_kept_and_moved_last(self):
        self.patch(config, "SETTINGS", self.dir / "s.json")
        for i in range(52):
            panels.remember_place(f"v{i}.mp4", "p.aep", i)
        panels.remember_place("v10.mp4", "q.aep", 7)
        places = config.load()["after_effects"]
        self.assertEqual(len(places), 50)
        self.assertNotIn("v1.mp4", places)
        self.assertEqual(list(places)[-1], "v10.mp4")
        self.assertEqual(places["v10.mp4"], ["q.aep", 7])
        panels.remember_place("v10.mp4")        # sent again from a project that isn't saved
        self.assertNotIn("v10.mp4", config.load()["after_effects"])


class AePids(unittest.TestCase):
    def test_windows_in_another_language(self):
        """German Windows says that After Effects isn't running with a byte that Python can't read as text."""
        real = subprocess.run
        say = r"import sys; sys.stdout.buffer.write(b'Es werden keine Aufgaben ausgef\x81hrt.\r\n')"
        with mock.patch.object(subprocess, "run", lambda args, **kw: real([sys.executable, "-c", say], **kw)):
            self.assertEqual(panels.ae_pids(), [])


class AePanel(Temp):
    def setUp(self):
        super().setUp()
        # ' and ’ both end a quoted text in PowerShell, & separates commands in cmd
        self.ae = self.dir / "After's & Effects" / "Support Files" / "Scripts" / "ScriptUI Panels"
        self.ae.mkdir(parents=True)
        self.patch(panels, "ae_folders", lambda: [self.ae])
        self.patch(panels, "CACHE", self.dir / "Ana's ’ app" / "cache")

    def test_state(self):
        self.assertEqual(panels.ae_state(), "missing")
        (self.ae / "AutoCaption.jsx").write_text("older", "utf-8")
        self.assertEqual(panels.ae_state(), "old")
        panels.install_ae()
        self.assertEqual(panels.ae_state(), "current")

    def test_the_same_panel_is_not_copied_again(self):
        panels.install_ae()
        self.patch(shutil, "copyfile", mock.Mock(side_effect=PermissionError))
        run = self.patch(subprocess, "run", mock.Mock())
        self.assertEqual(panels.install_ae(), [self.ae])
        run.assert_not_called()

    def test_elevated_copy(self):
        """The real PowerShell and cmd, only without the admin question."""
        real = subprocess.run
        self.patch(shutil, "copyfile", mock.Mock(side_effect=PermissionError))
        self.patch(subprocess, "run", lambda args, **kw: real([a.replace(" -Verb RunAs", "") for a in args], **kw))
        panels.install_ae()
        self.assertEqual(panels.ae_state(), "current")

    def test_declined_admin_question(self):
        self.patch(shutil, "copyfile", mock.Mock(side_effect=PermissionError))
        self.patch(subprocess, "run", mock.Mock())
        self.assertRaises(config.Problem, panels.install_ae)

    def test_add_in_ae_runs_the_apps_own_panel(self):
        self.patch(config, "SETTINGS", self.dir / "s.json")
        self.patch(panels, "ae_pids", lambda: [])
        started = self.patch(subprocess, "Popen", mock.Mock())
        self.assertRaises(config.Problem, panels.add_in_ae, "v.mp4")        # not sent from the panel yet
        panels.remember_place("v.mp4", "P:\\p.aep", 7)
        (self.ae / "AutoCaption.jsx").write_text("older", "utf-8")
        panels.add_in_ae("v.mp4")
        exe, _, script = started.call_args[0][0]
        self.assertEqual(Path(exe), self.ae.parents[1] / "AfterFX.exe")
        built = panels.CACHE / "AutoCaption.jsx"
        self.assertEqual(built.read_text("utf-8"), panels._panel())
        text = Path(script).read_text("utf-8")
        self.assertIn(panels.json.dumps(str(built)), text)
        for name in ("__PANEL__", "__MEDIA__", "__PROJECT__", "__COMP__"):
            self.assertNotIn(name, text)

    def test_add_in_ae_goes_by_what_the_panel_sent(self):
        """The After Effects it was sent from, or the newest; and the layer's own path, not the resolved one."""
        self.patch(config, "SETTINGS", self.dir / "s.json")
        self.patch(panels, "ae_pids", lambda: [])
        started = self.patch(subprocess, "Popen", mock.Mock())
        folders = []
        for name in ("2024", "2025", "CC 2019"):
            folders.append(self.dir / f"Adobe After Effects {name}" / "Support Files" / "Scripts" / "ScriptUI Panels")
            folders[-1].mkdir(parents=True)
            (folders[-1] / "AutoCaption.jsx").touch()
            (folders[-1].parents[1] / "AfterFX.exe").touch()
        self.patch(panels, "ae_folders", lambda: folders)
        media, sent = r"\\server\share\v.mp4", "K:\\v.mp4"
        for place, folder, path in ((["P:\\p.aep", 7], folders[1], media), (["P:\\p.aep", 7, sent], folders[1], sent),
                                    (["P:\\p.aep", 7, sent, str(folders[0].parents[1])], folders[0], sent)):
            panels.remember_place(media, *place)
            panels.add_in_ae(media)
            exe, _, script = started.call_args[0][0]
            self.assertEqual(Path(exe), folder.parents[1] / "AfterFX.exe")
            self.assertIn(f"media = {panels.json.dumps(path)}", Path(script).read_text("utf-8"))


class OpenVbs(Temp):
    def test_the_newer_open_txt_is_used(self):
        app = self.dir / "my app"
        (app / "ae").mkdir(parents=True)
        (app / "cache").mkdir()
        shutil.copy(config.APP / "ae" / "open.vbs", app / "ae")
        (app / "AutoCaption.cmd").write_text('@echo %~1 %~2> "%~dp0got.tmp"\n@move "%~dp0got.tmp" "%~dp0got.txt" > nul\n')
        old = app / "cache" / "open.txt"
        new = self.dir / "AutoCaption" / "open.txt"
        new.parent.mkdir()

        def opened():
            subprocess.run(["cscript", "//nologo", str(app / "ae" / "open.vbs")], check=True, creationflags=config.NO_WINDOW,
                           env={**os.environ, "APPDATA": str(self.dir)})
            got = app / "got.txt"
            for _ in range(100):        # open.vbs doesn't wait for the app
                if got.exists():
                    text = got.read_text().strip()
                    got.unlink()
                    return text
                time.sleep(0.05)

        old.write_text("x")
        self.assertEqual(opened(), f"open @{old}")
        new.write_text("x")
        os.utime(old, (1e9, 1e9))
        self.assertEqual(opened(), f"open @{new}")
        os.utime(new, (9e8, 9e8))
        self.assertEqual(opened(), f"open @{old}")
        old.unlink()
        self.assertEqual(opened(), f"open @{new}")


if __name__ == "__main__":
    unittest.main()
