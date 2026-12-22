"""Denoise: the voices pulled out of everything else (UVR MDX-Net Kim_Vocal_2 through audio-separator).
Runs in the Whisper environment (audio-separator, onnxruntime-gpu).

stdin: one JSON line {"wav": 44.1 kHz stereo WAV, "out": where to write the voice, "tmp": an empty folder for its own
files (transcribe.py removes it), "model_dir": folder of the model, "ffmpeg": full path, "allow_cpu"}
stdout: {"ready": "cuda" | "cpu"}, then {"done": out} or {"error": ...}, with "cpu": true when the graphics card can't be
used and allow_cpu isn't set. The voice is written 16 kHz mono 16-bit, the file Whisper and the speaker detection read."""
import json
import os
import sys
from pathlib import Path

OUT = sys.stdout
sys.stdout = sys.stderr     # onnxruntime and audio-separator print; only say() writes answers
MODEL = "Kim_Vocal_2.onnx"
KEEP = 16000


def say(**kw):
    OUT.write(json.dumps(kw, ensure_ascii=False) + "\n")
    OUT.flush()


def main():
    OUT.reconfigure(encoding="utf-8")       # the answers hold file names, in any alphabet
    job = json.loads(sys.stdin.readline())
    try:
        from whisper_worker import cuda_dlls
        cuda_dlls()     # cuDNN loads its sub-libraries (and NVRTC, which this card needs) by name, from PATH
        # audio-separator runs "ffmpeg", which may be only in the app's settings
        os.environ["PATH"] = str(Path(job["ffmpeg"]).parent) + os.pathsep + os.environ["PATH"]
        import numpy as np
        import onnxruntime as ort
        import soundfile as sf
        import soxr
        from audio_separator.separator import Separator
        model = Path(job["model_dir"]) / MODEL
        if not model.exists():
            raise FileNotFoundError(f"{model} (the denoise model) is missing")
        tmp = Path(job["tmp"])
        sep = Separator(model_file_dir=str(model.parent), output_dir=str(tmp), output_single_stem="Vocals",
                        output_format="WAV", log_level=40)
        # it picks the ONNX provider from torch, which is the CPU build in this environment; the model is ONNX,
        # so onnxruntime's CUDA is all it needs (real time on the CPU, many times faster on the card)
        # HEURISTIC: the default (EXHAUSTIVE) times every convolution method first, ~50 s before any work starts
        sep.onnx_execution_provider = [("CUDAExecutionProvider", {"cudnn_conv_algo_search": "HEURISTIC"}),
                                       "CPUExecutionProvider"]
        # where it really runs: CUDA "available" can still fall back to the CPU when a CUDA file is missing
        probe = ort.InferenceSession(str(model), providers=["CUDAExecutionProvider", "CPUExecutionProvider"])
        where = "cuda" if "CUDAExecutionProvider" in probe.get_providers() else "cpu"
        del probe
        if where == "cpu" and not job["allow_cpu"]:
            say(error="onnxruntime couldn't start on it.", cpu=True)
            return
        sep.load_model(model_filename=MODEL)
        say(ready=where)
        got = Path(sep.separate(job["wav"])[0])
        voice = got if got.is_absolute() else tmp / got
        v, rate = sf.read(voice, dtype="float32")
        v = v.mean(axis=1) if v.ndim > 1 else v
        sf.write(job["out"], soxr.resample(v, rate, KEEP).astype(np.float32), KEEP, subtype="PCM_16")
        say(done=job["out"])
    except Exception as e:
        say(error=f"{type(e).__name__}: {e}"[:400])


if __name__ == "__main__":
    main()
