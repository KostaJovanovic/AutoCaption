"""Self-checks for the models to download. Nothing comes from the internet: a small server on this PC stands in for Hugging
Face, and every program that would install something is recorded. Run: py -3.14 -m unittest tests.test_models."""
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

_data = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ.setdefault("AUTOCAPTION_DATA", _data.name)       # before autocaption is imported: never the user's settings

from autocaption import config, models

CARD = ("NVIDIA GeForce RTX 4070", 8.9, 591, 12.0)
BIG = bytes(range(256)) * 20000         # 5 MB: several reads


class Hub(BaseHTTPRequestHandler):
    """Hugging Face: a repo's list, and its files, which it sends on to another address as the real one does."""
    files, asked, cut, gated, wrong = {}, [], 0, False, False

    def do_GET(self):
        token, start = self.headers.get("Authorization"), self.headers.get("Range")
        Hub.asked.append((self.path, token, start))
        if self.path.startswith("/api/models/"):
            return self.answer(json.dumps({"sha": "abc", "siblings": [
                {"rfilename": n, "size": len(b), "lfs": {"sha256": hashlib.sha256(b"x" if Hub.wrong else b).hexdigest()}}
                for n, b in Hub.files.items()]}).encode())
        name = self.path.split("/abc/")[-1]
        if "/resolve/" in self.path:
            if Hub.gated and token != "Bearer hf_right":
                return self.send_error(401)
            self.send_response(302)
            self.send_header("Location", f"/cdn/abc/{name}")
            self.send_header("Content-Length", "0")
            return self.end_headers()
        body = Hub.files[name]
        at = int(start.removeprefix("bytes=").removesuffix("-")) if start else 0
        self.answer(body[at:], 206 if start else 200)

    def answer(self, body, code=200):
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if Hub.cut and len(body) > Hub.cut:         # the connection breaks
            body, Hub.cut = body[:Hub.cut], 0
            self.close_connection = True
        try:
            self.wfile.write(body)
        except ConnectionError:
            pass

    def log_message(self, *a):
        pass


class Stop(Exception):
    pass


class Models(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        self.models = self.dir / "my models"
        self.ran, self.events, self.card = [], [], CARD
        server = ThreadingHTTPServer(("127.0.0.1", 0), Hub)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        Hub.asked, Hub.cut, Hub.gated, Hub.wrong = [], 0, False, False
        Hub.files = {n: BIG if n in ("model.bin", "segmentation/pytorch_model.bin") or n.endswith(".gguf") else n.encode() for n in (
            "config.json", "model.bin", "preprocessor_config.json", "tokenizer.json", "vocabulary.json", *models.SPEAKER_FILES,
            *(m["key"] for m in models.MODELS if m["kind"] == "text"))}
        self.patch(config, "SETTINGS", self.dir / "data" / "settings.json")
        self.patch(config, "CACHE", self.dir / "cache")
        self.patch(config, "DEFAULTS", {**config.DEFAULTS, "models": str(self.models)})
        self.patch(models, "HUGGING_FACE", f"http://127.0.0.1:{server.server_address[1]}")
        self.patch(models, "graphics_card", lambda: self.card)
        self.patch(models, "_run", self.program)
        self.patch(models.time, "sleep", lambda s: None)
        self.patch(shutil, "which", lambda name: name if name == "uv" else None)

    def patch(self, obj, name, value):
        p = mock.patch.object(obj, name, value)
        self.addCleanup(p.stop)
        p.start()

    def program(self, tell, *cmd):
        self.ran.append(" ".join(map(str, cmd)))
        tell(0)
        tell(5e8)
        if cmd[:2] == ("uv", "venv"):
            self.touch(cmd[-1] / "Scripts" / "python.exe", *(cmd[-1] / "Lib" / "site-packages" / p / "x" for p in ("faster_whisper", "onnxruntime", "torch", "pyannote")))
        if "audio-separator.exe" in str(cmd[0]):
            self.touch(*(self.models / "uvr" / f for f in models.DENOISE_FILES))

    def touch(self, *files):
        for f in files:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.touch()

    def on(self, kind, data):
        self.events.append((kind, data))

    def offer(self, key):
        return next(m for m in models.offers(config.load())["models"] if m["key"] == models.find(key)["key"])

    def test_a_speech_model_brings_its_programs(self):
        first = self.offer("whisper-large-v3-turbo")
        self.assertEqual((first["there"], first["programs"], round(first["size"], 2)), (False, 2.2, 3.82))
        models.get("whisper-large-v3-turbo", on_event=self.on)
        self.assertEqual([m.name for m in config.whisper_models(config.load())], ["whisper-large-v3-turbo"])
        self.assertEqual((self.models / "whisper-large-v3-turbo" / "model.bin").read_bytes(), BIG)
        self.assertEqual(config.load()["whisper_model"], "whisper-large-v3-turbo")      # the usual one wasn't there
        self.assertEqual([d for k, d in self.events if k == "stage"], ["Getting the programs that run it", "Downloading Whisper large-v3-turbo"])
        p = [d for k, d in self.events if k == "progress"]
        self.assertEqual((p, p[-1]), (sorted(p), 1))
        self.assertTrue(any(models.ONNX in c for c in self.ran))
        self.assertFalse(list(self.models.rglob("*.part")) + list(self.models.rglob(models.UNFINISHED)))
        self.assertTrue(self.offer("whisper-large-v3-turbo")["there"])
        self.ran.clear()
        models.get("whisper-large-v3", on_event=self.on)
        self.assertEqual((self.ran, config.load()["whisper_model"]), ([], "whisper-large-v3-turbo"))     # the choice stays

    def test_goes_on_where_it_stopped(self):
        def stop(kind, data):
            if kind == "progress" and (self.models / "whisper-large-v3" / "model.bin.part").exists() and data > 0.4:
                raise Stop
        with self.assertRaises(Stop):
            models.get("whisper-large-v3", on_event=lambda k, d: stop(k, d if k == "stage" else 1))
        self.assertEqual(config.whisper_models(config.load()), [])          # half a model doesn't count as one
        at = (self.models / "whisper-large-v3" / "model.bin.part").stat().st_size
        self.assertGreater(at, 0)
        Hub.asked, Hub.cut = [], 1 << 21                                    # and this time the connection breaks once
        models.get("whisper-large-v3", on_event=self.on)
        ranges = [r for path, _, r in Hub.asked if path.startswith("/cdn/") and "model.bin" in path]
        self.assertEqual((len(ranges), ranges[0]), (2, f"bytes={at}-"))
        self.assertEqual((self.models / "whisper-large-v3" / "model.bin").read_bytes(), BIG)
        self.assertFalse([p for p, *_ in Hub.asked if "tokenizer.json" in p])       # what was there isn't fetched again

    def test_a_damaged_file_isnt_kept(self):
        Hub.wrong = True
        with self.assertRaisesRegex(config.Problem, "arrived damaged"):
            models.get("whisper-large-v3", on_event=self.on)
        self.assertEqual([p for p in (self.models / "whisper-large-v3").iterdir()], [])

    def test_no_connection(self):
        self.patch(models, "HUGGING_FACE", "http://127.0.0.1:9")
        with self.assertRaisesRegex(config.Problem, "The connection to 127.0.0.1:9 failed"):
            models.get("whisper-large-v3", on_event=self.on)

    def test_the_token_goes_only_to_hugging_face(self):
        Hub.gated = True
        with self.assertRaisesRegex(config.Problem, "needs a Hugging Face token"):
            models.get("pyannote-community-1", on_event=self.on)
        self.assertEqual(self.ran, [])                  # said before the programs are fetched
        with self.assertRaisesRegex(config.Problem, "agreed to the terms"):
            models.get("pyannote-community-1", "hf_wrong", self.on)
        Hub.asked = []
        models.get("pyannote-community-1", "hf_right", self.on)
        self.assertTrue(self.offer("pyannote-community-1")["there"])
        self.assertEqual({(p.startswith("/cdn/"), t) for p, t, _ in Hub.asked}, {(False, "Bearer hf_right"), (True, None)})
        self.assertFalse([p for p in self.dir.rglob("*") if p.is_file() and b"hf_right" in p.read_bytes()])
        self.assertIn("whl/cu130", " ".join(self.ran))

    def test_older_and_smaller_cards(self):
        def fits():
            return [(m["title"], m["best"]) for m in models.offers(config.load())["models"] if m["kind"] == "text" and m["fits"]]
        self.assertEqual(fits()[0], ("Gemma 4 12B", True))
        self.card = ("NVIDIA GeForce GTX 1070", 6.1, 581, 8.0)
        self.assertEqual(sum(best for _, best in fits()), 1)
        models.get("pyannote-community-1", "hf", self.on)
        self.assertIn("whl/cu126", " ".join(self.ran))

    def test_a_text_model(self):
        self.patch(models, "_llama", lambda s, cuda, tell: self.touch(config.runtime(s, "llama_server")))
        models.get("GEMMA-4-12b-it-qat-UD-Q4_K_XL", on_event=self.on)           # a name without the ending
        self.assertEqual(config.load()["llm_model"], "gemma-4-12B-it-qat-UD-Q4_K_XL.gguf")
        self.assertTrue(self.offer("gemma-4-12B-it-qat-UD-Q4_K_XL")["there"])

    def test_the_denoise_model(self):
        models.get("uvr", on_event=self.on)
        self.assertTrue(self.offer("uvr")["there"])

    def test_what_cant_work_says_so_first(self):
        with self.assertRaisesRegex(config.Problem, "There is no model 'x'"):
            models.get("x")
        with mock.patch.object(shutil, "disk_usage", lambda d: mock.Mock(free=5e9)), self.assertRaisesRegex(config.Problem, "Not enough space"):
            models.get("whisper-large-v3", on_event=self.on)
        config.save({**config.load(), "whisper_python": str(self.dir / "mine.exe")})
        with self.assertRaisesRegex(config.Problem, "a Python of your own"):
            models.get("whisper-large-v3", on_event=self.on)
        self.assertEqual(self.ran, [])
        with config._file_lock("models.lock", 0, ""), self.assertRaisesRegex(config.Problem, "Another AutoCaption"):
            models.get("whisper-large-v3", on_event=self.on)

    def test_an_unfinished_environment_is_made_again(self):
        models.get("whisper-large-v3", on_event=self.on)
        env = config.runtime(config.load(), "whisper_python").parents[1]
        (env / models.UNFINISHED).touch()
        self.assertEqual(self.offer("whisper-large-v3")["size"], 2.2)
        self.ran.clear()
        models.get("whisper-large-v3", on_event=self.on)
        self.assertIn("uv venv", self.ran[0])
        self.assertTrue(self.offer("whisper-large-v3")["there"])


class Installers(unittest.TestCase):
    def test_counts_pips_bytes_and_says_why_it_failed(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(config, "CACHE", Path(d)):
            told = []
            say = "print('Progress 5 of 10\\nProgress 10 of 10\\nother\\nProgress 0 of 7\\nProgress 7 of 7')"
            models._run(told.append, sys.executable, "-c", say)
            self.assertEqual((told[-1], told), (17, sorted(told)))
            with self.assertRaisesRegex(config.Problem, "no such package"):
                models._run(told.append, sys.executable, "-c", "print('no such package'); raise SystemExit(1)")

            def stop(n):
                raise Stop
            with self.assertRaises(Stop):
                models._run(stop, sys.executable, "-u", "-c", "import time; print('x'); time.sleep(60)")
            self.assertIsNotNone(config.CHILDREN[-1].poll())

    def test_the_card(self):
        for said, want in (("NVIDIA GeForce RTX 4070, 8.9, 591.44, 12282", None), ("GTX, 6.1, 566.03, 6144", "driver is too old"), ("", "No NVIDIA")):
            with mock.patch.object(models.subprocess, "run", lambda *a, **k: mock.Mock(stdout=said)):
                if want:
                    self.assertRaisesRegex(config.Problem, want, models.graphics_card)
                    self.assertIn(want, models.offers(config.load())["problem"])
                else:
                    self.assertEqual(models.graphics_card()[:3], CARD[:3])


class Llama(unittest.TestCase):
    def test_unpacks_both_zips_of_the_newest_complete_release(self):
        with tempfile.TemporaryDirectory() as d:
            files = {}

            def asset(name, inside):
                b = io.BytesIO()
                with zipfile.ZipFile(b, "w") as z:
                    z.writestr(inside, "x")
                files["http://x/" + name] = b.getvalue()
                return {"name": name, "browser_download_url": "http://x/" + name, "size": len(b.getvalue()),
                        "digest": "sha256:" + hashlib.sha256(b.getvalue()).hexdigest()}
            releases = [{"assets": []}, {"assets": [asset("llama-b9-bin-win-cuda-13.5-x64.zip", "llama-server.exe")]},
                        {"assets": [asset("llama-b8-bin-win-cuda-13.5-arm64.zip", "no"),
                                    asset("llama-b8-bin-win-cuda-13.5-x64.zip", "llama-server.exe"),
                                    asset("cudart-llama-bin-win-cuda-13.5-x64.zip", "cublas64_13.dll")]}]
            files[models.LLAMA_RELEASES] = json.dumps(releases).encode()

            class Answer(io.BytesIO):
                headers, status = {}, 200
            s = {**config.DEFAULTS, "models": d}
            exe, told = config.runtime(s, "llama_server"), []
            with mock.patch.object(models, "_open", lambda url, token=None, start=0: Answer(files[url])):
                models._llama(s, 13, told.append)
                self.assertEqual(sorted(p.name for p in exe.parent.iterdir()), ["cublas64_13.dll", "llama-server.exe"])
                self.assertEqual([p.name for p in exe.parents[1].iterdir()], ["llama"])
                self.assertEqual(told, sorted(told))
                self.assertRaises(config.Problem, models._llama_zips, releases, 12)
                files["http://x/llama-b8-bin-win-cuda-13.5-x64.zip"] = b"damaged".ljust(len(files["http://x/llama-b8-bin-win-cuda-13.5-x64.zip"]))
                other = {**s, "models": str(Path(d) / "other")}
                self.assertRaises(config.Problem, models._llama, other, 13, told.append)
                self.assertFalse(config.runtime(other, "llama_server").parent.exists())


if __name__ == "__main__":
    unittest.main()
