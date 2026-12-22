"""Runs inside the Whisper venv (faster-whisper), started by transcribe.py. Not imported by the app.

usage: python whisper_worker.py   (one JSON line on stdin: {"wav", "model", "language", "options", "offset", "start",
"allow_cpu"}; start: seconds into the WAV to listen from, when the part before it was heard in an earlier run)
stdout, one JSON line each: {"ready": "cuda"|"cpu"}, {"info": {"language", "probability", "duration"}},
{"seg": [[word, start, end, probability], ...]} per Whisper segment as it is heard, {"done": true}, or {"error"}, with
"cpu": true when the graphics card can't be used and allow_cpu isn't set. With allow_cpu it goes on on the processor.
Times are seconds in the original media (the clip offset is added here)."""
import json
import os
import sys
import sysconfig
from pathlib import Path


OUT = sys.stdout
sys.stdout = sys.stderr         # libraries that print go to the log, not into the answers
RATE = 16000


def say(**kw):
    OUT.write(json.dumps(kw, ensure_ascii=False) + "\n")
    OUT.flush()


def cuda_dlls():
    """The cuBLAS and cuDNN DLLs pip put in site-packages/nvidia/*/bin (ctranslate2 doesn't look there on Windows)."""
    for b in (Path(sysconfig.get_paths()["purelib"]) / "nvidia").glob("*/bin"):
        os.add_dll_directory(str(b))
        os.environ["PATH"] = str(b) + os.pathsep + os.environ["PATH"]


def main():
    sys.stdin.reconfigure(encoding="utf-8")
    OUT.reconfigure(encoding="utf-8")
    job = json.loads(sys.stdin.readline())
    o, start, lang = job["options"], job["start"], job["language"]
    from faster_whisper import WhisperModel, decode_audio
    cuda_dlls()
    audio = decode_audio(job["wav"], sampling_rate=RATE)
    vad = {"min_silence_duration_ms": o["vad_min_silence_ms"], "speech_pad_ms": o["vad_speech_pad_ms"]}
    for where in ("cuda", "cpu"):
        model = None
        try:
            model = WhisperModel(job["model"], device=where, compute_type=o["compute_type"] if where == "cuda" else "int8")
            say(ready=where)
            rest, off = audio[int(start * RATE):], job["offset"] + start
            if start and len(rest) < RATE / 10:     # it was stopped after the last word
                break
            segs, info = model.transcribe(
                rest, language=lang, task=o["task"], multilingual=o["multilingual"],
                beam_size=o["beam_size"], initial_prompt=o["hint"] or None, hotwords=o["hotwords"] or None,
                vad_filter=o["vad"], vad_parameters=vad if o["vad"] else None, word_timestamps=True,
                condition_on_previous_text=o["condition_on_previous_text"],
                hallucination_silence_threshold=o["hallucination_silence_threshold"])
            lang = info.language
            say(info={"language": info.language, "probability": round(info.language_probability, 3),
                      "duration": round(info.duration + off, 3)})
            for s in segs:
                words = [[w.word.strip(), round(w.start + off, 3), round(w.end + off, 3), round(w.probability, 3)]
                         for w in (s.words or []) if w.word.strip()]
                if words:
                    say(seg=words)
                    start = words[-1][2] - job["offset"]
            break
        except Exception as e:
            # a missing CUDA library or full card memory often shows only once it listens, as a RuntimeError
            if where == "cpu" or (model and not isinstance(e, RuntimeError)):
                raise
            why = f"{type(e).__name__}: {e}"[:500]
            print(f"cuda: {why}", file=sys.stderr, flush=True)
            if not job["allow_cpu"]:
                say(error=why, cpu=True)
                return
    say(done=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        say(error=f"{type(e).__name__}: {e}"[:500])
