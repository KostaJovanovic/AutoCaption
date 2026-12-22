"""Builds dist/AutoCaption-Setup.exe: installer/Setup.cs with the app's files inside, as they are in the last commit.
It uses the C# compiler that comes with Windows, so there is nothing to install.

usage: py -3.14 installer/build.py"""
import json
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
WORK = APP / "cache" / "installer"
sys.path.insert(0, str(APP))
os.environ.setdefault("AUTOCAPTION_DATA", str(WORK / "data"))       # before autocaption is imported: never the user's settings
from autocaption import setup
CSC = Path(os.environ["SystemRoot"]) / "Microsoft.NET" / "Framework64" / "v4.0.30319" / "csc.exe"
SHIPPED = ["AutoCaption.cmd", "setup.cmd", "LICENSE", "README.md", "ae", "autocaption", "ui"]


def app_zip():
    """The app's files as they are in the last commit."""
    WORK.mkdir(parents=True, exist_ok=True)
    path = WORK / "app.zip"
    subprocess.run(["git", "archive", "--format=zip", "-o", path, "HEAD", "--", *SHIPPED], cwd=APP, check=True)
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            # cmd.exe can miss a label in a file with Unix line ends
            if name.endswith(".cmd") and re.search(rb"(?<!\r)\n", z.read(name)):
                raise SystemExit(f"{name} has Unix line ends in the zip: check .gitattributes.")
    return path


def items_list():
    """What setup.cmd --check would print, for a PC without Python, where it can't run."""
    WORK.mkdir(parents=True, exist_ok=True)
    path = WORK / "items.txt"
    path.write_text("\n".join(json.dumps({**i, "there": False}) for i in setup.items()), "utf-8")
    return path


def compile_cs(out, *args):
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([CSC, "/nologo", "/target:winexe", "/platform:x64", "/optimize+", "/warnaserror+", "/codepage:65001",
                    "/r:System.IO.Compression.dll", "/r:System.Web.Extensions.dll", f"/resource:{items_list()},items.txt", f"/win32manifest:{APP / 'installer' / 'app.manifest'}", f"/out:{out}",
                    APP / "installer" / "Setup.cs", *args], check=True)


def main():
    changed = subprocess.run(["git", "status", "--short", "--", *SHIPPED], cwd=APP, capture_output=True, text=True).stdout
    if changed:
        print(f"Not in the exe, because it isn't committed:\n{changed}")
    version = re.search(r'"(.+)"', (APP / "autocaption" / "__init__.py").read_text("utf-8"))[1]
    app = app_zip()
    info = WORK / "version.cs"
    info.write_text("using System.Reflection;\n"
                    f'[assembly: AssemblyVersion("{version}")]\n[assembly: AssemblyTitle("AutoCaption Setup")]\n'
                    '[assembly: AssemblyProduct("AutoCaption")]\n[assembly: AssemblyCopyright("GPL-3.0")]\n', "utf-8")
    out = APP / "dist" / "AutoCaption-Setup.exe"
    compile_cs(out, info, f"/win32icon:{APP / 'ui' / 'icon.ico'}", f"/resource:{app},app.zip")
    print(f"{out}: AutoCaption {version}, {out.stat().st_size / 1000:.0f} kB")


if __name__ == "__main__":
    main()
