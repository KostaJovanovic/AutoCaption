"""Runs inside the pyannote venv, started by transcribe.py: who speaks when. Not imported by the app.

usage: python diarize_worker.py   (one JSON line on stdin: {"wav", "model", "num", "min", "max", "offset",
"allow_cpu"})
stdout, one JSON line each: {"ready": "cuda"|"cpu"}, {"turns": [[start, end, speaker index], ...]} (one voice at a
time; speakers numbered in order of first speaking), or {"error"}, with "cpu": true when the graphics card can't be used
and allow_cpu isn't set. Times are seconds in the original media."""
import json
import os
import sys

os.environ["HF_HUB_OFFLINE"] = "1"              # the model is on disk: no call to Hugging Face
os.environ["PYANNOTE_METRICS_ENABLED"] = "0"
RATE = 16000


OUT = sys.stdout
sys.stdout = sys.stderr         # libraries that print go to the log, not into the answers


def say(**kw):
    OUT.write(json.dumps(kw, ensure_ascii=False) + "\n")
    OUT.flush()


def main():
    sys.stdin.reconfigure(encoding="utf-8")
    OUT.reconfigure(encoding="utf-8")
    job = json.loads(sys.stdin.readline())
    import torch
    where, why = ("cuda", "") if torch.cuda.is_available() else ("cpu", "PyTorch finds no graphics card it can use.")
    if why and not job["allow_cpu"]:
        say(error=why, cpu=True)
        return
    import av
    import numpy as np
    from pyannote.audio import Pipeline
    pipe = Pipeline.from_pretrained(job["model"])
    with av.open(job["wav"]) as c:      # already 16 kHz mono (transcribe.py made it)
        rs = av.AudioResampler(format="flt", layout="mono", rate=RATE)
        parts = [f.to_ndarray().ravel() for fr in c.decode(audio=0) for f in rs.resample(fr)]
        parts += [f.to_ndarray().ravel() for f in rs.resample(None)]
    wav = np.concatenate(parts) if parts else np.zeros(0, np.float32)
    if len(wav) < RATE:                 # under a second: nobody to tell apart
        say(turns=[])
        return
    kw = {k: job[j] for k, j in (("num_speakers", "num"), ("min_speakers", "min"), ("max_speakers", "max")) if job.get(j)}
    while True:
        try:
            pipe.to(torch.device(where))
            say(ready=where)
            out = pipe({"waveform": torch.from_numpy(wav)[None], "sample_rate": RATE}, **kw)
            break
        except RuntimeError as e:       # full card memory is one too, and it may show only once it works
            if where == "cpu" or not job["allow_cpu"]:
                say(error=f"{type(e).__name__}: {e}"[:500], cpu=where == "cuda")
                return
            where = "cpu"
    # pyannote 4: the "exclusive" version has one voice at a time, the one meant for lining up with a transcript
    ann = getattr(out, "exclusive_speaker_diarization", None) or getattr(out, "speaker_diarization", out)
    names, turns, off = {}, [], job.get("offset", 0.0)
    for turn, _, who in ann.itertracks(yield_label=True):
        turns.append([round(turn.start + off, 3), round(turn.end + off, 3), names.setdefault(who, len(names))])
    say(turns=turns)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        say(error=f"{type(e).__name__}: {e}"[:500])
