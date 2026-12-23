# AutoCaption

AutoCaption turns the speech in a video into a transcript you can correct, with a name for each speaker, and makes
captions from it: text files, `.srt`, a copy of the video with subtitles, or animated text layers in After Effects.

It runs on your own PC. Your videos and transcripts aren't sent anywhere.

- Whisper writes down what is said, in the many languages it knows, and marks the words it wasn't sure about.
- pyannote tells the speakers apart.
- You read, play, correct, split and merge the Lines. The captions are cut from them and follow every change.
- If you like, a text model on your PC suggests corrections and speaker names (Tidy-up). Nothing changes until you accept.
- AI programs such as Claude Code can use the app too.

## What it needs

- Windows 10 or 11, 64-bit.
- An NVIDIA graphics card with driver 580 or newer ([drivers](https://www.nvidia.com/drivers)). Whisper uses about 5 GB of
  the card's memory, or 2.7 GB with its lighter setting, which the app picks by itself when memory is short.
- For Tidy-up, a card with 8 GB or more. The app recommends a text model by the size of your card.
- 5 to 30 GB of disk space for the models, on any drive. While they download, also a few GB on the Windows drive, where the
  installers keep their files.
- An internet connection for setup and for downloading the models.

## Setup

1. Download `AutoCaption-Setup.exe` from the [Releases page](../../releases) and run it. It isn't signed, so Windows warns
   about it: click **More info**, then **Run anyway**.
2. Pick a folder and press **Continue**. Setup looks at what your PC already has and lists what is missing, with sizes.
3. Press **Download and install**: at most about 450 MB. Python's own installer may ask for admin rights.
4. Open AutoCaption and pick the [models](#models) there.

Stopped it, left something out, or did something fail? Run it again with the same folder: it lists only what is still
missing. A newer `AutoCaption-Setup.exe` updates the app the same way.

### Without the exe

This way you see each step and say yes or no to it.

1. Download this repository (Code → Download ZIP). Right-click the ZIP, choose Properties, tick **Unblock** and press OK, so
   Windows doesn't ask about each file later. Then unpack it into a folder you can write to, not Program Files.
2. Double-click `setup.cmd`.

It looks for Python (and offers to install it), lists what is missing, then goes through what the app needs: pywebview,
WebView2, FFmpeg and a shortcut. `.\setup.cmd --dry-run` in a terminal shows every command and changes nothing.

To build the exe yourself: `py -3.14 installer/build.py` in a copy made with git. It uses the compiler that comes with
Windows.

### Afterwards

To check the result later: `.\AutoCaption.cmd doctor`.

Type the commands on this page in a terminal opened in the AutoCaption folder. Where the app itself says to run
`autocaption …`, that is `.\AutoCaption.cmd …` there.

## Models

The app downloads them: Settings → **Download models…**, or **Get a speech model…** in the Transcribe panel while there is none.
Each brings the programs that run it (1 to 3 GB, once). You can stop a download; the next time it goes on from there.
In a terminal: `.\AutoCaption.cmd models` lists them, and `.\AutoCaption.cmd models --get whisper-large-v3` downloads one.

| Model | For | Download | Card memory it takes |
|---|---|---|---|
| Whisper large-v3 | transcribing, about 100 languages; can also translate to English | 3.1 GB | 4.7 GB |
| Whisper large-v3-turbo | the same, four times faster and a little less accurate; can't translate | 1.6 GB | 2.4 GB |
| Whisper large-v3 for Serbian | transcribing Serbian only | 3.1 GB | 5.7 GB |
| pyannote community-1 | telling the speakers apart | 33 MB | less than transcribing |
| Qwen3.8 27B | Tidy-up, on a card with 16 GB or more | 11.8 GB | 14 GB |
| Gemma 4 12B | Tidy-up, fewer corrections, on a card with 10 GB or more | 6.7 GB | 8 GB |
| Gemma 4 E4B | Tidy-up, mostly punctuation and capital letters, on a card with 7 GB or more | 4.2 GB | 5.5 GB |
| Kim_Vocal_2 | taking out noise and music (Denoise with AI) | 67 MB | less than transcribing |

On one 13-minute Serbian recording, large-v3 got 20% of the words wrong, turbo 22% and the Serbian one 16% (the corrected text
they were compared with started as the Serbian one's, which favours it). In the Tidy-up of that text, Qwen3.8 27B made 19 Lines
better and 4 worse, Gemma 12B 10 and 4, and Gemma E4B 1 and 3.

Telling the speakers apart needs a free Hugging Face account. Agree to the terms on
[the model's page](https://huggingface.co/pyannote/speaker-diarization-community-1), then make a
[token](https://huggingface.co/settings/tokens) of the kind Read, and paste it in the app. It is used for that one download and
not saved. Without the speaker model, every Line is Speaker 1.

Others work too. For transcribing, any Whisper model in faster-whisper (CTranslate2) format: put its folder into the models
folder. For Tidy-up, any text model that llama.cpp runs, as one `.gguf` file: Settings → **Add a text model (.gguf)…**.

## Use

Open the app with the AutoCaption shortcut or `.\AutoCaption.cmd`.

1. Drop a video or audio file on the window, or click **Open**.
2. For a new file the Transcribe panel opens. Pick the language if you know it, type names it should spell right into Hint,
   and click **Transcribe**.
3. Go through the marked Lines: **F8** plays the next one, **Ctrl+Enter** confirms it. Click any text to correct it.
4. Name the speakers in the side column.
5. **Tidy up** if you want suggestions. Accept or reject each one.
6. **Export** writes text files, `.srt` or a copy of the video with subtitles, next to the video.
7. **Captions** sets how the captions look, and how long and wide they may get.

Every change is saved at once, and **Ctrl+Z** takes it back. **Ctrl+F** finds and replaces. In a Line, **Enter** splits it at the
cursor and **Backspace** at the start merges it with the one above. **Ctrl+Space** plays and pauses. The other keys show when
the mouse rests on a button. If you transcribe a file again, the Transcribe panel can bring the earlier transcript back.

### Let someone else correct a transcript

They don't need the app. Send them `video.autocaption.json`, the video (or audio) and this link:
<https://autocaption.valjdakosta.com>. They drop both files on the page, correct the text and send back the file
that **Download transcript** gives them. Nothing is uploaded: the files stay in their browser. Put that file over the old one next
to the video and open the video in AutoCaption; the captions for After Effects follow.

### Transcribe without the app

The same page also makes simple transcripts: drop a video or audio file alone and press **Transcribe**. The speech model
runs on that PC, so nothing is uploaded here either. The browser downloads it the first time and keeps it:

- **Small, only English** (Whisper base.en, about 80 MB) is the usual one. It runs on the processor.
- **Large, all languages** (Whisper large-v3-turbo, about 600 MB) is more accurate. It needs a graphics card and a browser with WebGPU,
  such as Chrome or Edge.

It doesn't tell the speakers apart, doesn't mark the words it is unsure of, and has no Tidy-up. A file can't be over 2 GB: save its
sound as an `.mp3` first.

On a phone or tablet there is only a small model (Whisper base, about 80 MB), which is bad at languages other than English.

## After Effects

1. In AutoCaption: Settings → **Add panel to After Effects** (**Update panel** when an older one is there), or `.\AutoCaption.cmd panel install`. Windows asks for admin
   rights. Then restart After Effects.
2. In After Effects, turn on Edit → Preferences → Scripting & Expressions → **Allow Scripts to Write Files and Access
   Network**.
3. Open the panel from Window → **AutoCaption.jsx**.

Select the video's layer. **Open in AutoCaption** sends its file to the app. **Add captions** makes a text layer for each
caption, on every piece of that video in the composition, and replaces the ones it made before. If you move the AutoCaption
folder, add the panel again.

## AI access

While the window is open, AI programs on the same PC can work with it over MCP: transcribe, read and correct, export. The
address is in Settings → AI access. It contains a key; without it nobody gets in, so treat the address like a password.
For example, in Claude Code:

```
claude mcp add --transport http autocaption "http://127.0.0.1:8765/mcp?key=…"
```

Without the window: `.\AutoCaption.cmd mcp --http`, or `AutoCaption.cmd mcp`, with its whole path, for programs that start it
themselves (stdio). `.\AutoCaption.cmd settings mcp_key=` throws the key away; the next start makes a new one.

## Command line

Nearly everything the window does also works without it (not find and replace, nor Add in After Effects).
`.\AutoCaption.cmd --help` lists the commands, and `.\AutoCaption.cmd transcribe --help` every setting with an example.

```
.\AutoCaption.cmd transcribe talk.mp4 --language en --speakers 2
.\AutoCaption.cmd show talk.mp4 --marked
.\AutoCaption.cmd edit talk.mp4 L12 "The corrected text."
.\AutoCaption.cmd export talk.mp4 --srt --timed
```

## Where things are kept

| What | Where |
|---|---|
| The transcript | `video.autocaption.json`, next to the video |
| Earlier transcripts, the newest 10 | `video.autocaption.<date_time>.bak.json`, next to the video |
| Captions for After Effects | `video.captions.json`, next to the video |
| Settings, caption styles, the log | `%APPDATA%\AutoCaption` |
| Temporary files, copies for playback | `cache` in the app folder, or `%LOCALAPPDATA%\AutoCaption\cache` when that can't be written |
| Models and the programs that run them | `models` in the app folder, or the folder set in Settings → Models |

To remove the app, delete its folder, `%APPDATA%\AutoCaption`, the models folder, the shortcuts on the desktop and in the
Start menu, and `AutoCaption.jsx` from After Effects' `Support Files\Scripts\ScriptUI Panels`. FFmpeg, Python and pywebview
can be uninstalled separately.

## Known limits

- NVIDIA cards only. Without one the processor can do the work if you say so, but it is very slow, and the app doesn't download models.
- One transcription or Tidy-up at a time.
- Captions can't be edited one by one; correct, split or merge the Line instead.
- A panel exists only for After Effects. Other editing programs can import the `.srt`.
- After Effects layers that are time-stretched or time-remapped get no captions.
- Tidy-up looks for speaker names only in about the first hour of talk.
- The app and Setup install the newest version of nearly everything, so a new release of one of these programs can break something.

## Licences

AutoCaption is free software under the [GNU General Public License 3.0](LICENSE).

It comes without the programs and models below. The app and Setup download them from their makers, and their own terms apply. (The website
loads [Pyodide](https://github.com/pyodide/pyodide), MPL 2.0, and for transcribing
[Transformers.js](https://github.com/huggingface/transformers.js), Apache 2.0, ONNX Runtime, MIT, and
[Whisper large-v3-turbo](https://huggingface.co/onnx-community/whisper-large-v3-turbo_timestamped), MIT, or
Whisper [base](https://huggingface.co/onnx-community/whisper-base_timestamped) and
[base.en](https://huggingface.co/onnx-community/whisper-base.en_timestamped), Apache 2.0.)

| What | Licence or terms |
|---|---|
| [Python](https://docs.python.org/3/license.html) | PSF License |
| [pywebview](https://github.com/r0x0r/pywebview) | BSD 3-Clause |
| [FFmpeg](https://ffmpeg.org/legal.html), [Gyan's build](https://www.gyan.dev/ffmpeg/builds/) | GPL 3.0 |
| [faster-whisper](https://github.com/SYSTRAN/faster-whisper), [CTranslate2](https://github.com/OpenNMT/CTranslate2) | MIT |
| Whisper [large-v3](https://huggingface.co/Systran/faster-whisper-large-v3), converted by Systran, [large-v3-turbo](https://huggingface.co/dropbox-dash/faster-whisper-large-v3-turbo), converted by Mobius Labs, and [large-v3 for Serbian](https://huggingface.co/Sagicc/faster-whisper-large-v3-sr) by Sagicc | MIT |
| [pyannote.audio](https://github.com/pyannote/pyannote-audio) | MIT |
| [pyannote community-1 model](https://huggingface.co/pyannote/speaker-diarization-community-1) | CC BY 4.0. You agree to its terms on Hugging Face and share your contact details; pyannote may email you now and then |
| [PyTorch](https://github.com/pytorch/pytorch/blob/main/LICENSE) | BSD 3-Clause; parts have other open licences |
| [audio-separator](https://github.com/nomadkaraoke/python-audio-separator), [ONNX Runtime](https://github.com/microsoft/onnxruntime) | MIT |
| Kim_Vocal_2, the denoise model, from [Ultimate Vocal Remover](https://github.com/Anjok07/ultimatevocalremovergui) | No licence is stated for the model. The project asks for credit to UVR and its developers |
| [llama.cpp](https://github.com/ggml-org/llama.cpp) | MIT |
| Qwen3.8 27B by Alibaba, converted by [ISTA-DASLab](https://huggingface.co/ISTA-DASLab/Qwen3.8-27B-GSQ-RCO-GGUF) | Apache 2.0 |
| Gemma 4 by Google, converted by [Unsloth](https://huggingface.co/unsloth) | [Apache 2.0](https://ai.google.dev/gemma/docs/gemma_4_license) |
| NVIDIA's CUDA libraries, cuBLAS and cuDNN among them (they come with the programs above) | [NVIDIA's terms](https://docs.nvidia.com/cuda/eula/), not open source |
