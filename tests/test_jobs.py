"""Self-checks for the jobs, with the models and the graphics card replaced.
Run: py -3.14 -m unittest tests.test_jobs (from the app folder)."""
import array
import json
import os
import shutil
import socket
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

from autocaption import config, media as M, tidy, transcribe, transcript as T

RATE = 16000


def words(text, start=0.0, step=0.5, p=0.9):
    return [[w, round(start + i * step, 3), round(start + i * step + 0.4, 3), p] for i, w in enumerate(text.split())]


class Stop(Exception):
    """What the window raises from on_event after Cancel."""


class Job(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        self.events = []
        self.patch(config, "SETTINGS", self.dir / "s.json")

    def patch(self, target, name, value):
        p = mock.patch.object(target, name, value)
        p.start()
        self.addCleanup(p.stop)

    def on_event(self, kind, data):
        self.events.append((kind, data))

    def said(self, kind):
        return [data for k, data in self.events if k == kind]

    def cancelled(self, job, when):
        """Run job on a thread and press Cancel, as the window does, once when() is true. Returns what it raised."""
        stop, raised = [], []

        def on_event(kind, data):
            if stop:
                raise Stop()
            self.on_event(kind, data)

        def run():
            try:
                job(on_event)
            except BaseException as e:
                raised.append(e)
        t = threading.Thread(target=run)
        t.start()
        until = time.monotonic() + 30
        while not when() and t.is_alive() and time.monotonic() < until:
            time.sleep(0.02)
        time.sleep(0.3)         # into the wait that follows
        stop.append(True)
        config.stop_children(t.ident)
        t.join(20)
        self.assertFalse(t.is_alive())
        self.assertEqual([p for p in config.CHILDREN if p.poll() is None], [])
        return raised[0]


class Jobs(Job):
    """Transcribing with the workers and FFmpeg replaced too."""
    def setUp(self):
        super().setUp()
        self.media = self.dir / "v.mp4"
        self.media.write_bytes(b"")
        self.heard, self.speaker_error, self.started = "one two three", None, []

        def messages(p, what):
            if what == "Whisper":
                yield {"seg": words(self.heard)}
            elif self.speaker_error:
                raise config.Problem(self.speaker_error)
            else:
                yield {"turns": [[0, 0.9, 0], [0.9, 9, 1]]}

        def worker(python, script, job):
            self.started.append(script)
            return mock.Mock(**{"poll.return_value": 0})
        for target, name, value in (
                (config, "gpu", lambda *a: (16000, None)),
                (config, "runtime", lambda s, key: self.dir / ("missing" if key in self.missing else ".")),
                (config, "find_model", lambda models, name: Path(name)),
                (transcribe, "_worker", worker), (transcribe, "_messages", messages),
                (transcribe.M, "info", lambda s, m: {"duration": 9, "video": "h264", "tracks": [{"n": 1}]}),
                (transcribe.M, "extract_wav", lambda *a, **k: self.extracted.append(k) or self.dir / "x.wav")):
            self.patch(target, name, value)
        self.missing, self.extracted = (), []

    def run_job(self, **options):
        return transcribe.run(self.media, options, self.on_event)

    def test_failed_speaker_step_keeps_the_words(self):
        self.assertEqual(len(self.run_job()["speakers"]), 2)
        self.assertNotIn("warning", dict(self.events))
        self.assertTrue(self.extracted[0]["picture"])
        self.speaker_error = "out of memory"
        self.run_job()
        t = T.load(self.media)
        self.assertEqual((T.text(t["lines"][0]), list(t["speakers"])), ("one two three", ["S1"]))
        self.assertIn("out of memory", dict(self.events)["warning"])

    def test_without_the_speaker_model_there_is_one_speaker(self):
        for key in ("diarize_python", "pyannote"):
            self.missing = (key,)
            self.assertEqual(list(self.run_job()["speakers"]), ["S1"])
            self.assertIn("the speaker model isn't there", self.said("note")[-1])
        self.assertNotIn("diarize_worker.py", self.started)

    def test_what_cant_work_stops_before_listening(self):
        self.missing = ("whisper_python",)
        with self.assertRaisesRegex(config.Problem, "Whisper Python not found"):
            self.run_job()
        self.missing = ()
        with self.assertRaisesRegex(config.Problem, "denoise model isn't there"):
            self.run_job(denoise=True)
        with self.assertRaisesRegex(config.Problem, "no sound track 2"):
            self.run_job(track=2)
        with self.assertRaisesRegex(config.Problem, "fewest Speakers"):
            self.run_job(min_speakers=4, max_speakers=2)
        with mock.patch.object(Path, "touch", side_effect=PermissionError(13, "Access is denied")):
            with self.assertRaisesRegex(config.Problem, "nothing can be saved in"):
                self.run_job()
        with config.job_lock("Another one"), self.assertRaisesRegex(config.Problem, "Another AutoCaption job"):
            self.run_job()
        self.assertEqual(self.started, [])

    def test_backups_dont_overwrite_each_other(self):
        for second in range(3):
            with mock.patch.object(T, "datetime", mock.Mock(wraps=datetime, **{"now.return_value": datetime(2026, 1, 1, 0, 0, second)})):
                self.run_job()
        self.assertEqual(len(list(self.dir.glob("v.autocaption.*.bak.json"))), 2)


# What the real workers import, replaced. In the sound, the word "w3" is 0.4 s of the sample value 3000.
FAKE_WHISPER = '''
import array, atexit, os, time, wave
if os.environ.get("FAKE_STOP") == "late:0": atexit.register(os._exit, 5)     # a crash after everything is said
class Got:
    def __init__(self, **k): self.__dict__.update(k)
def decode_audio(path, sampling_rate):
    with wave.open(path) as w:
        assert (w.getframerate(), w.getnchannels()) == (sampling_rate, 1)
        return array.array("h", w.readframes(w.getnframes()))
class WhisperModel:
    def __init__(self, model, device, compute_type):
        if device == "cuda" and os.environ.get("FAKE_CUDA") == "none":
            raise ValueError("no CUDA here")
        self.device, self.compute_type = device, compute_type
    def transcribe(self, audio, language, **options):
        with open(os.environ["FAKE_LOG"], "a") as f:
            f.write(f"{self.device} {self.compute_type} {language}\\n")
        return self.segments(audio), Got(language=language or "sr", language_probability=0.9, duration=len(audio) / 16000)
    def segments(self, audio):
        i, words, said = 0, [], 0
        stop, _, after = os.environ.get("FAKE_STOP", "").partition(":")
        while i < len(audio):
            j = i + 1
            while j < len(audio) and audio[j] == audio[i]:
                j += 1
            if audio[i] and j - i > 160:
                words.append(Got(word=f" w{audio[i] // 1000}", start=i / 16000, end=j / 16000, probability=0.9))
            if len(words) == 2 or (j == len(audio) and words):
                yield Got(words=words)
                words, said = [], said + 1
                if stop and said == int(after):
                    if stop == "crash": os._exit(3)
                    if stop == "hang": time.sleep(60)
                    if stop == "cuda" and self.device == "cuda": raise RuntimeError("Library cublas64_12.dll is not found")
            i = j
'''
FAKE_SPEAKERS = '''
import json, os, sys, time
job, how = json.loads(sys.stdin.readline()), os.environ.get("FAKE_SPEAKERS")
if how == "hang": time.sleep(60)
if how == "none" and not job["allow_cpu"]:
    print(json.dumps({"error": "no card", "cpu": True}))
elif how == "fail":
    print(json.dumps({"error": "broken"}))
else:
    print(json.dumps({"ready": "cpu" if how == "none" else "cuda"}))
    print(json.dumps({"turns": [[0, 3, 0], [3, 99, 1]]}))
'''
# For the real speaker worker: the card's memory runs out only once it works.
FAKE_PYANNOTE = {
    "torch.py": '''
device = str
class cuda: is_available = staticmethod(lambda: True)
def from_numpy(wav): return {None: wav}
''',
    "av.py": '''
class Sound:
    def __init__(self, **k): pass
    def __enter__(self): return self
    def __exit__(self, *a): pass
    def decode(self, audio): return [self]
    def resample(self, frame): return [self] if frame else []
    def to_ndarray(self): return self
    def ravel(self): return [0] * 16000
def open(path): return Sound()
AudioResampler = Sound
''',
    "numpy.py": "def concatenate(parts): return sum(parts, [])",
    "pyannote/audio.py": '''
from types import SimpleNamespace as Turn
class Pipeline:
    def from_pretrained(path): return Pipeline()
    def to(self, where): self.where = where
    def __call__(self, sound, **k):
        if self.where == "cuda": raise RuntimeError("CUDA out of memory")
        return self
    def itertracks(self, yield_label): return [(Turn(start=0, end=3), None, "B"), (Turn(start=3, end=99), None, "A")]
''',
}
FAKE_DENOISE = {        # the voice is left as it was: soundfile's write does nothing
    "audio_separator/separator.py": '''
import os, shutil, time
class Separator:
    def __init__(self, output_dir, **k):
        self.dir = output_dir
        if not shutil.which("ffmpeg"): raise FileNotFoundError("ffmpeg")
    def load_model(self, **k): pass
    def separate(self, path):
        open(os.path.join(self.dir, "voice.wav"), "w").close()
        if os.environ.get("FAKE_DENOISE") == "hang": time.sleep(60)
        return ["voice.wav"]
''',
    "onnxruntime.py": '''
import os
class InferenceSession:
    def __init__(self, *a, **k): pass
    def get_providers(self): return ["CPUExecutionProvider"] if os.environ.get("FAKE_CUDA") == "none" else ["CUDAExecutionProvider"]
''',
    "numpy.py": "float32 = 1",
    "soundfile.py": '''
class Sound:
    ndim = 1
    def astype(self, kind): return self
def read(path, dtype): return Sound(), 44100
def write(*a, **k): pass
''',
    "soxr.py": "def resample(v, *a): return v",
}


@unittest.skipUnless(shutil.which("ffmpeg"), "needs FFmpeg")
class Listening(Job):
    """The real Whisper and denoise workers, with their libraries replaced, on a real file with two sound tracks: w1 to
    w12, and w13 to w24 at the same times (every half second)."""
    def setUp(self):
        super().setUp()
        libs = self.dir / "libs"
        self.libraries({"faster_whisper.py": FAKE_WHISPER, **FAKE_DENOISE})
        workers = self.dir / "workers"
        workers.mkdir()
        for name in ("whisper_worker.py", "voice_worker.py"):
            shutil.copy(transcribe.WORKERS / name, workers)
        (workers / "diarize_worker.py").write_text(FAKE_SPEAKERS, "utf-8")
        (self.dir / "uvr").mkdir()
        (self.dir / "uvr" / "Kim_Vocal_2.onnx").touch()
        config.save({**config.load(), "models": str(self.dir)})
        self.log = self.dir / "listened.txt"
        env = mock.patch.dict(os.environ, {"PYTHONPATH": str(libs), "FAKE_LOG": str(self.log)})
        env.start()
        self.addCleanup(env.stop)
        self.patch(transcribe, "WORKERS", workers)
        self.patch(config, "gpu", lambda need, force: (16000, None))
        self.patch(config, "runtime", lambda s, key: Path(sys.executable))
        self.patch(config, "find_model", lambda models, name: Path(name))

        wavs = []
        for first in (1, 13):
            sound = array.array("h")
            for n in range(first, first + 12):
                sound.extend([n * 1000] * 6400 + [0] * 1600)
            wavs += ["-i", str(self.dir / f"{first}.wav")]
            with wave.open(wavs[-1], "wb") as w:
                w.setparams((1, 2, RATE, 0, "NONE", ""))
                w.writeframes(sound.tobytes())
        self.media = self.dir / "Љубав.mkv"
        subprocess.run(["ffmpeg", "-v", "error", *wavs, "-map", "0", "-map", "1", "-c", "copy", str(self.media)], check=True,
                       stdin=subprocess.DEVNULL)

    def libraries(self, files):
        for name, code in files.items():
            file = self.dir / "libs" / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(code, "utf-8")

    def run_job(self, force=False, on_event=None, how=None, **options):
        self.events.clear()
        with mock.patch.dict(os.environ, how or {}):
            return transcribe.run(self.media, options, on_event or self.on_event, force)

    def heard(self):
        return M.cache_name(self.media, ".heard.jsonl")

    def listened(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def check(self, t, first=1, last=12, at=0.0):
        """Every word once, at its time, and nothing left in the cache."""
        got = [w for line in t["lines"] for w in line["words"]]
        self.assertEqual([w["w"] for w in got], [f"w{n}" for n in range(first, last + 1)])
        for i, w in enumerate(got):
            self.assertAlmostEqual(w["s"], at + i * 0.5, delta=0.01)
            self.assertAlmostEqual(w["e"], at + i * 0.5 + 0.4, delta=0.01)
        self.assertEqual(t, T.load(self.media))
        self.clean()
        self.assertFalse(self.heard().exists())

    def clean(self):
        self.assertEqual([p.name for p in config.CACHE.iterdir() if p.suffix == ".wav" or p.is_dir()], [])

    def test_a_whole_run(self):
        t = self.run_job()
        self.check(t)
        self.assertEqual(len(t["speakers"]), 2)
        self.assertEqual(self.said("stage"), ["Reading the sound", "Loading the speech model", "Listening",
                                              "Telling speakers apart", "Telling speakers apart"])
        p = self.said("progress")
        self.assertEqual((p, p[-2:]), (sorted(p), [0.9, 1.0]))

    def test_goes_on_after_a_crash(self):
        for options, right in (({}, {}), ({"clip": "2-5"}, dict(first=5, last=10, at=2.0)),
                               ({"clip": "2-5", "track": 2}, dict(first=17, last=22, at=2.0))):
            with self.subTest(options):
                self.log.unlink(missing_ok=True)
                with self.assertRaisesRegex(config.Problem, "stopped unexpectedly"):
                    self.run_job(how={"FAKE_STOP": "crash:2"}, **options)
                self.clean()
                with open(self.heard(), "a") as f:          # killed in the middle of writing
                    f.write('{"seg": [["w9')
                self.check(self.run_job(**options), **right)
                self.assertEqual(self.said("words")[0][0][0], f"w{right.get('first', 1)}")      # the page gets them all
                self.assertEqual(self.listened(), ["cuda float16 None", "cuda float16 sr"])     # the language found then

    def test_other_settings_start_over(self):
        with self.assertRaises(config.Problem):
            self.run_job(how={"FAKE_STOP": "crash:2"})
        self.check(self.run_job(hint="Marko"))
        self.assertEqual(self.listened(), ["cuda float16 None"] * 2)

    def test_cancel_while_listening(self):
        e = self.cancelled(lambda on: self.run_job(on_event=on, how={"FAKE_STOP": "hang:3"}), lambda: len(self.said("words")) == 3)
        self.assertIsInstance(e, (Stop, config.Problem))
        self.clean()
        self.assertFalse(T.path_for(self.media).exists())
        self.check(self.run_job())

    def test_cancel_in_the_speaker_step(self):
        e = self.cancelled(lambda on: self.run_job(on_event=on, how={"FAKE_SPEAKERS": "hang"}),
                           lambda: "Telling speakers apart" in self.said("stage"))
        self.assertIsInstance(e, Stop)
        self.assertFalse(T.path_for(self.media).exists())
        t = self.run_job(speakers="2")          # another number of Speakers doesn't change what was heard
        self.check(t)
        self.assertEqual((len(self.listened()), len(t["speakers"])), (1, 2))

    def test_failed_save_keeps_the_words(self):
        with mock.patch.object(transcribe.C, "commit", side_effect=PermissionError(13, "Access is denied")):
            with self.assertRaisesRegex(config.Problem, "The words are kept"):
                self.run_job()
        self.check(self.run_job())
        self.assertEqual(len(self.listened()), 1)

    def test_failed_speaker_step_is_all_that_is_done_again(self):
        self.assertEqual(len(self.run_job(how={"FAKE_SPEAKERS": "fail"})["speakers"]), 1)
        t = self.run_job()
        self.check(t)
        self.assertEqual((len(self.listened()), len(t["speakers"])), (1, 2))

    def test_card_full_in_the_speaker_step(self):
        self.libraries(FAKE_PYANNOTE)
        shutil.copy(Path(transcribe.__file__).parent / "workers" / "diarize_worker.py", transcribe.WORKERS)
        with self.assertRaisesRegex(config.Problem, "can't use the graphics card.*out of memory") as c:
            self.run_job()
        self.assertTrue(c.exception.force)
        t = self.run_job(True)
        self.check(t)
        self.assertEqual((len(self.listened()), len(t["speakers"])), (1, 2))
        self.assertIn("Telling speakers apart on the processor (slow)", self.said("stage"))

    def test_crash_after_everything_was_heard(self):
        self.check(self.run_job(how={"FAKE_STOP": "late:0"}))

    def test_damaged_old_transcript(self):
        T.path_for(self.media).write_text("{", "utf-8")
        self.check(self.run_job())
        self.assertIn("damaged", self.said("warning")[0])
        self.assertEqual(len(list(self.dir.glob("*.damaged_*.json"))), 1)

    def test_no_cuda(self):
        for how, options in (({"FAKE_CUDA": "none"}, {}), ({"FAKE_STOP": "cuda:1"}, {"clip": "2-5"}),
                             ({"FAKE_SPEAKERS": "none"}, {}), ({"FAKE_CUDA": "none"}, {"denoise": True})):
            with self.subTest(how, **options):
                self.log.unlink(missing_ok=True)
                with self.assertRaisesRegex(config.Problem, "can't use the graphics card") as c:
                    self.run_job(how=how, **options)
                self.assertTrue(c.exception.force)
                self.clean()
                self.assertFalse(any(x.startswith("cpu") for x in self.listened()))
                t = self.run_job(True, how=how, **options)
                self.check(t, **(dict(first=5, last=10, at=2.0) if options.get("clip") else {}))
                self.assertTrue(any("on the processor (slow)" in x for x in self.said("stage")))
                self.assertEqual("cpu int8" in self.listened()[-1], how != {"FAKE_SPEAKERS": "none"})
                T.path_for(self.media).unlink()

    def test_cuda_lost_while_listening(self):
        self.check(self.run_job(True, how={"FAKE_STOP": "cuda:2"}))     # the same run goes on on the processor
        self.assertEqual(self.listened(), ["cuda float16 None", "cpu int8 sr"])

    def test_denoise_leaves_nothing_behind(self):
        self.check(self.run_job(denoise=True))
        self.assertIn("Denoising", self.said("stage"))
        self.cancelled(lambda on: self.run_job(on_event=on, how={"FAKE_DENOISE": "hang"}, denoise=True),
                       lambda: "Denoising" in self.said("stage") and any((config.CACHE / "denoise").iterdir()))
        self.clean()

    def test_denoise_with_ffmpeg_only_in_the_settings(self):
        config.save({**config.load(), "ffmpeg": shutil.which("ffmpeg"), "ffprobe": shutil.which("ffprobe")})
        self.check(self.run_job(how={"PATH": os.path.join(os.environ["SystemRoot"], "System32")}, denoise=True))

    def test_lighter_setting(self):
        with mock.patch.object(config, "gpu", lambda need, force: (3000, None)):
            self.run_job()
        self.assertEqual(self.listened(), ["cuda int8_float16 None"])
        self.assertIn("int8_float16", self.said("note")[0])


# Answers each request as FAKE_LLM says, one word each: ok, refuse, garbage, die, hang.
FAKE_LLAMA = '''
import json, os, sys, time
from http.server import BaseHTTPRequestHandler, HTTPServer
if "--list-devices" in sys.argv: sys.exit(print("Available devices:\\n " + os.environ.get("FAKE_DEVICES", "CUDA0: a card (16375 MiB)")))
plan, asked = os.environ["FAKE_LLM"].split(), []
if plan == ["broken"]: sys.exit("no such model")
class H(BaseHTTPRequestHandler):
    loading = 1
    def answer(self, code, data):
        self.send_response(code); self.end_headers(); self.wfile.write(data.encode())
    def do_GET(self):
        self.answer(503 if H.loading else 200, "{}"); H.loading = 0
    def do_POST(self):
        user = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["messages"][1]["content"]
        what = plan[len(asked)]; asked.append(what); print("asked", what, flush=True)
        if what == "die": os._exit(1)
        if what == "hang": time.sleep(60)
        if what == "refuse": return self.answer(500, "no")
        made = {"fixes": [{"id": user.split()[0], "text": "Fixed."}]} if user.startswith("L") else \\
            {"speakers": [{"id": "S1", "name": "Ana", "gender": "female", "quote": "x"}]}
        text = '{"fixes": [{"id' if what == "garbage" else json.dumps(made)
        self.answer(200, json.dumps({"choices": [{"message": {"content": text}}]}))
    def log_message(self, *a): pass
HTTPServer(("127.0.0.1", int(sys.argv[sys.argv.index("--port") + 1])), H).serve_forever()
'''


class TidyUp(Job):
    """The Tidy-up of three Lines, one per request, then the Speakers: four requests to a small stand-in server."""
    def setUp(self):
        super().setUp()
        self.media, self.exe, server = self.dir / "v.mp4", self.dir / "llama-server.exe", self.dir / "server.py"
        server.write_text(FAKE_LLAMA, "utf-8")
        self.exe.touch()
        lines, ids = T.build_lines(words("one. two. three."), [0, 0, 0])
        T.save(self.media, T.new(self.media, lines, ids, {}))
        spawn = config.spawn
        self.spawned = []

        def fake(args, **kw):
            self.spawned.append(args)
            return spawn([sys.executable, str(server), *args[1:]], **kw)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        config.save({**config.load(), "llm_port": self.port})
        self.patch(config, "spawn", fake)
        self.patch(config, "gpu", lambda need, force: (16000, None))
        self.patch(config, "runtime", lambda s, key: self.exe)
        self.patch(config, "find_model", lambda models, name: self.exe)
        self.patch(tidy, "CHUNK", 1)

    def run_job(self, plan, on_event=None, force=False, **env):
        with mock.patch.dict(os.environ, {"FAKE_LLM": plan, **env}):
            return tidy.run(self.media, force=force, on_event=on_event or self.on_event)

    def asked(self):
        return (config.CACHE / "llama-server.log").read_text().count("asked")

    def suggestions(self):
        return [g.get("line") or g["name"] for g in T.load(self.media)["suggestions"]]

    def test_a_failed_request_costs_only_its_part(self):
        self.run_job("ok refuse garbage ok")
        self.assertEqual(self.suggestions(), ["L1", "Ana"])
        self.assertIn("2 of 4 parts of the Tidy-up failed", self.said("warning")[0])
        self.assertEqual(self.said("stage")[0], "Loading the text model")
        self.run_job("ok ok ok ok")
        self.assertEqual((self.suggestions(), len(self.said("warning"))), (["L1", "L2", "L3", "Ana"], 1))

    def test_all_failed_or_gone(self):
        self.run_job("ok ok ok ok")
        for plan, message, asked in (("garbage refuse garbage refuse", "no usable answer", 4),
                                     ("ok die ok ok", "stopped in the middle", 2), ("broken", "didn't start", 0)):
            with self.subTest(plan), self.assertRaisesRegex(config.Problem, message):
                self.run_job(plan)
            self.assertEqual(self.asked(), asked)
        self.assertEqual(len(self.suggestions()), 4)        # the earlier ones stay

    def test_port_taken(self):
        with socket.create_server(("127.0.0.1", self.port)):
            self.run_job("ok ok ok ok")
        self.assertEqual(len(self.suggestions()), 4)
        self.assertNotIn(str(self.port), self.spawned[-1])

    def test_no_card_it_can_use(self):
        for devices in ("(none)", " "):         # older builds leave the list empty
            with self.assertRaisesRegex(config.Problem, "can't use the graphics card") as c:
                self.run_job("ok ok ok ok", FAKE_DEVICES=devices)
            self.assertTrue(c.exception.force)
        self.assertTrue(all("--list-devices" in args for args in self.spawned))     # the model wasn't loaded
        self.run_job("ok ok ok ok", force=True, FAKE_DEVICES="(none)")
        self.assertEqual(len(self.suggestions()), 4)

    def test_never_through_a_proxy(self):
        def on_event(kind, data):
            self.on_event(kind, data)
            if self.said("stage").count("Loading the text model") > 15:
                raise Stop()
        self.patch(tidy.urllib.request, "_opener", None)        # it remembers the proxy of its first use
        self.run_job("ok ok ok ok", on_event, HTTP_PROXY="http://127.0.0.1:9", NO_PROXY="")
        self.assertEqual(len(self.suggestions()), 4)

    def test_a_real_name_is_not_replaced_by_woman_1(self):
        t = T.load(self.media)
        answer = {"speakers": [{"id": "S1", "name": "", "gender": "female", "quote": "bila sam"}]}
        self.assertEqual(tidy.speaker_suggestions(t, answer)[0]["name"], "Woman 1")
        T.rename(t, "S1", "Ana")
        self.assertEqual(tidy.speaker_suggestions(t, answer), [])

    def test_cancel_during_a_request(self):
        started = time.monotonic()
        e = self.cancelled(lambda on: self.run_job("ok hang ok ok", on), lambda: "Tidying wording (2/3)" in self.said("stage"))
        self.assertIsInstance(e, (Stop, config.Problem))
        self.assertLess(time.monotonic() - started, 15)
        self.assertEqual(self.suggestions(), [])


if __name__ == "__main__":
    unittest.main()
