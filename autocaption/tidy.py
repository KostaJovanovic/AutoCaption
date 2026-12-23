"""Tidy-up: a second, text-only model (llama-server) reads the Transcript and makes Suggestions: fixed wording
for Lines, and a name (or, failing that, a gender) for each Speaker. It never changes the text itself."""
import http.client
import json
import re
import socket
import subprocess
import time
import urllib.request
from pathlib import Path

from . import captions as C, config, models, transcript as T
from .config import Problem

CHUNK = 40              # Lines per request for the wording pass
SPEAKER_CHARS = 60000   # transcript text sent to the speaker pass
DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))      # never through a proxy set in Windows

DEFAULT_ARGS = ["-c", "32768", "-ngl", "99", "-fa", "on", "--jinja", "--load-mode", "none", "-rea", "off",
                "-np", "1", "-b", "2048", "-ub", "1024"]

FIX_PROMPT = """You correct speech-recognition transcripts. You get numbered lines, each with its speaker.
Fix only: punctuation, capital letters, and words that were clearly misheard (a word that sounds alike but makes no
sense there). Keep the speaker's own wording, word order, language, script and dialect. Do not remove filler words,
do not rephrase, do not translate, do not merge or split lines.
{hint}Return only the lines you changed, with their id and the full corrected text."""

SPEAKER_PROMPT = """Below is a transcript; each line starts with a speaker id (S1, S2, …). For each speaker, find their
name from the text itself only: someone greets or thanks them by name ("thanks, Marko" names the speaker the remark
is addressed to), or they introduce themselves. If there is no name but their gender is clear from the text (in
Serbian, Croatian, Bosnian and similar languages, past-tense verb endings and adjectives show it: "bila sam" = a woman
speaking, "bio sam" = a man), give the gender. Never guess from stereotypes or topics.
For every speaker you name or gender, give "quote": the exact words from the transcript that show it.
Use "" for an unknown name and "unknown" for an unknown gender. Leave out speakers you can tell nothing about."""

FIX_SCHEMA = {"type": "object", "properties": {"fixes": {"type": "array", "items": {
    "type": "object", "properties": {"id": {"type": "string"}, "text": {"type": "string"}},
    "required": ["id", "text"]}}}, "required": ["fixes"]}
SPEAKER_SCHEMA = {"type": "object", "properties": {"speakers": {"type": "array", "items": {
    "type": "object", "properties": {
        "id": {"type": "string"}, "name": {"type": "string"},
        "gender": {"type": "string", "enum": ["female", "male", "unknown"]}, "quote": {"type": "string"}},
    "required": ["id", "name", "gender", "quote"]}}}, "required": ["speakers"]}


def profile(s, model):
    """Tested launch settings for this model from the profiles.json in the settings, if there is one."""
    p = Path(s["profiles"])
    if s["profiles"] and p.exists():
        for prof in json.loads(p.read_text("utf-8")).values():
            if Path(prof.get("model", "")).name == model.name and not prof.get("mmproj"):
                return prof
    return {}


def _port(wanted):
    """The port from the settings, or a free one when another program has it."""
    for port in (wanted, 0):
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", port))
                return sock.getsockname()[1]
            except (OSError, OverflowError, TypeError):     # taken, or the setting isn't a port number at all
                if not port:
                    raise


class Server:
    def __init__(self, s, model, force, on_event):
        self.prof = profile(s, model)
        exe = config.runtime(s, "llama_server")
        if self.prof.get("llama") and not s.get("llama_server"):
            exe = Path(s["models"]) / "runtimes" / self.prof["llama"] / "llama-server.exe"
        if not exe.exists():
            raise Problem(f"llama-server not found: {exe}. It comes with a Tidy-up model downloaded in Settings → Models, or "
                          "set it in Settings → Runtimes.")
        measured = next((m["vram"] for m in models.MODELS if m["key"] == model.name), None)
        need = int((self.prof.get("vram_gb") or measured or model.stat().st_size / 2**30 + 1.5) * 1024)
        _, warn = config.gpu(need, force)
        if warn:
            on_event("note", warn)
        port = _port(s["llm_port"])
        self.url = f"http://127.0.0.1:{port}"
        config.CACHE.mkdir(parents=True, exist_ok=True)
        self.log = config.CACHE / "llama-server.log"
        on_event("stage", "Loading the text model")
        if not force:
            # without a card it can use, llama-server goes on on the processor, and at the usual log level doesn't say so
            p = config.spawn([str(exe), "--list-devices"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             encoding="utf-8", errors="replace")
            if re.search(r"Available devices:\s*(\(none\)\s*)?$", p.communicate()[0]):
                raise Problem("The text model can't use the graphics card, and the processor would be very slow. "
                              "Check llama-server in Settings → Runtimes.", force=True)
        with open(self.log, "w", encoding="utf-8") as log:
            self.p = config.spawn([str(exe), "-m", str(model), *self.prof.get("args", DEFAULT_ARGS),
                                   "--host", "127.0.0.1", "--port", str(port)],
                                  stdout=log, stderr=subprocess.STDOUT)
        try:
            while True:
                if self.p.poll() is not None:
                    raise Problem(f"The text model didn't start. Details: {self.log}")
                try:
                    with DIRECT.open(self.url + "/health", timeout=2) as r:
                        if r.status == 200:
                            return
                except (OSError, http.client.HTTPException):
                    on_event("stage", "Loading the text model")     # where Cancel is noticed (it raises)
                    time.sleep(0.5)
        except BaseException:
            self.stop()
            raise

    def ask(self, system, user, schema):
        body = {"messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "temperature": (self.prof.get("temps") or [0.2])[0], **self.prof.get("sampling", {}),
                "max_tokens": 8192, "response_format": {"type": "json_schema", "json_schema": {"schema": schema}}}
        req = urllib.request.Request(self.url + "/v1/chat/completions", json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
        with DIRECT.open(req, timeout=900) as r:
            answer = json.loads(json.load(r)["choices"][0]["message"]["content"])
        if not isinstance(answer, dict) or not all(k in answer for k in schema["required"]):
            raise ValueError("the answer isn't in the form that was asked for")
        return answer

    def check(self):
        """After a failed request: a problem when the model itself is gone. A closed connection comes a moment before
        the end of the process."""
        try:
            self.p.wait(1)
        except subprocess.TimeoutExpired:
            return
        raise Problem(f"The text model stopped in the middle of the Tidy-up. Details: {self.log}")

    def stop(self):
        config.kill(self.p)


def fix_suggestions(t, answer, chunk):
    """Text Suggestions from one answer, keeping only real changes to Lines that were in the chunk."""
    lines = {line["id"]: line for line in chunk}
    made = []
    for f in (answer or {}).get("fixes", []):
        line = lines.get(f.get("id"))
        new = " ".join(str(f.get("text", "")).split())
        new = re.sub(r"^(L\d+ ?)?\[S\d+\]: ?", "", new)     # some models give the id and speaker back with the text
        if line and new and new != T.text(line):
            made.append(dict(kind="text", line=line["id"], base=T.text(line), text=new))
    return made


def speaker_suggestions(t, answer):
    made, counts = [], {"female": 0, "male": 0}
    for sp in (answer or {}).get("speakers", []):
        sid, name, gender = sp.get("id"), (sp.get("name") or "").strip() or None, sp.get("gender")
        if name and name.lower() == "unknown":      # what the prompt says only for the gender
            name = None
        if sid not in t["speakers"] or (not name and gender not in counts):
            continue
        current = t["speakers"][sid]
        if not name:
            if current.get("name") and not current["name"].startswith(T.DEFAULT_NAMES):
                continue        # it has a real name: "Woman 1" would only replace that
            counts[gender] += 1
            name = f"{'Woman' if gender == 'female' else 'Man'} {counts[gender]}"
        if name == current.get("name") and (gender not in counts or gender == current.get("gender")):
            continue            # nothing new to suggest
        made.append(dict(kind="speaker", speaker=sid, name=name,
                         gender=gender if gender in counts else None, quote=sp.get("quote", "")))
    return made


def kinds_of(text, speakers):
    return {k for k, on in (("text", text), ("speaker", speakers)) if on}


def merge_into(t, made, kinds):
    """Replace t's pending Suggestions of these kinds with the new ones (which get their ids here)."""
    t["suggestions"] = [g for g in t["suggestions"] if g["kind"] not in kinds]
    return [T.add_suggestion(t, **g) for g in made]


def run(media, model=None, text=True, speakers=True, force=False, on_event=print):
    """Run the Tidy-up and save its Suggestions into the Transcript (replacing earlier pending ones of the same
    kind). on_event gets ("stage", str), ("note", str), ("warning", str), ("progress", 0..1). Returns the new Suggestions."""
    made = suggest(T.load(media), model, text, speakers, force, on_event)
    with config.edit_lock():
        t = T.load(media)       # read again: edits made while the model worked are kept
        made = merge_into(t, made, kinds_of(text, speakers))
        C.commit(media, t, config.load())
    return made


@config.job_lock("Tidy-up")
def suggest(t, model=None, text=True, speakers=True, force=False, on_event=print):
    """The Suggestions (without ids) the model makes for Transcript t; t is not changed. A failed or unreadable request
    costs only its own part, with a "warning" at the end. Raising from on_event stops the model."""
    s = config.load()
    model = config.find_model(config.llm_models(s), model or s["llm_model"])
    hint = t.get("options", {}).get("hint")
    hint = f"Names and terms that appear in this recording: {hint}\n" if hint else ""
    server = Server(s, model, force, on_event)
    made, failed = [], 0

    def part(system, body, schema, read):
        nonlocal made, failed
        try:
            made += read(server.ask(system, body, schema))
        except Exception as e:      # refused, timed out, cut short, or an answer that isn't what was asked for
            server.check()
            failed += 1
            config.log(f"Tidy-up: a part failed: {type(e).__name__}: {e}")
    try:
        chunks = [t["lines"][i:i + CHUNK] for i in range(0, len(t["lines"]), CHUNK)] if text else []
        steps = len(chunks) + (1 if speakers else 0)
        for n, chunk in enumerate(chunks):
            on_event("stage", f"Tidying wording ({n + 1}/{len(chunks)})")
            body = "\n".join(f"{line['id']} [{line['speaker']}]: {T.text(line)}" for line in chunk)
            part(FIX_PROMPT.format(hint=hint), body, FIX_SCHEMA, lambda answer: fix_suggestions(t, answer, chunk))
            on_event("progress", (n + 1) / steps)
        if speakers:
            on_event("stage", "Naming speakers")
            # shortcut: only the first SPEAKER_CHARS characters are read (about an hour of talk); read the rest in
            # parts if names only come up late in long recordings.
            body = "\n".join(f"{line['speaker']}: {T.text(line)}" for line in t["lines"])[:SPEAKER_CHARS]
            part(SPEAKER_PROMPT, body, SPEAKER_SCHEMA, lambda answer: speaker_suggestions(t, answer))
            on_event("progress", 1.0)
    finally:
        server.stop()
    log = config.DATA / "autocaption.log"
    if failed and failed == steps:
        raise Problem(f"The Tidy-up failed: the text model gave no usable answer. Details: {log}")
    if failed:
        on_event("warning", f"{failed} of {steps} parts of the Tidy-up failed, so their Suggestions are missing. Details: {log}")
    return made
