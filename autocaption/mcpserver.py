"""MCP server: the same functions as the CLI, as tools for AI clients (Claude Code / Desktop, LM Studio, llama.cpp's
web UI, …). Standard library only, so nothing needs installing.

  autocaption mcp               stdio (what most clients start)
  autocaption mcp --http 8765   Streamable HTTP at http://127.0.0.1:8765/mcp?key=… (JSON responses, no streaming)

The open window serves the same address, and there also /app/open: "open this file", from `autocaption open`."""
import http.client
import json
import secrets
import socket
import sys
import threading
import traceback
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import __version__, captions as C, config, export as E, media as M, options, tidy, transcribe, transcript as T
from .config import Problem

PROTOCOLS = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]
MAX_BODY = 2 * 2**20

MEDIA = {"type": "string", "description": "Full path of the video or audio file."}


def _schema(props, required=("media",)):
    return {"type": "object", "properties": props, "required": list(required)}


def _whisper_props():
    kinds = {bool: "boolean", int: "integer"}
    special = {"hallucination_silence_threshold": "number", "min_speakers": "integer", "max_speakers": "integer",
               "speakers": "string", "track": "integer", "clip": "string", "model": "string"}
    out = {}
    for o in options.WHISPER:
        out[o["key"]] = {"type": special.get(o["key"]) or kinds.get(type(o["default"]), "string"),
                         "description": f"{o['help']} Example: {o['example']} Default: {o['default']}."}
    return out


# --- what the AI sees of a Transcript ---------------------------------------------------------------------------

def _line(t, line, s, words=False):
    out = {"id": line["id"], "speaker": line["speaker"], "name": T.speaker_name(t, line["speaker"]),
           "start": T.start(line), "end": T.end(line), "text": T.text(line), "marked": T.marked(line, s)}
    unsure = [[w["w"], w["p"]] for w in line["words"] if T.level(w, s)]
    if unsure:
        out["unsure_words"] = unsure
    if "as_heard" in line:
        out["as_heard"] = line["as_heard"]
    if words:
        out["words"] = [[w["w"], w["s"], w["e"], w["p"]] for w in line["words"]]
    return out


def _summary(media, t, s):
    return {"transcript": str(T.path_for(media)), "captions_file": str(C.path_for(media)),
            "language": t.get("language"), "model": t.get("model"), "duration": t.get("duration"),
            "lines": len(t["lines"]), "marked_lines": sum(T.marked(x, s) for x in t["lines"]),
            "speakers": {k: v for k, v in t["speakers"].items()}, "suggestions_waiting": len(t["suggestions"]),
            "style": t.get("style")}


def _edit(media, fn):
    """Load, change, save (which also refreshes video.captions.json)."""
    with config.edit_lock():
        s = config.load()
        t = T.load(media)
        result = fn(t, s)
        C.commit(media, t, s)
    return result


# --- tools ------------------------------------------------------------------------------------------------------

def t_list_models(a, notify):
    s = config.load()
    tidy_models = [m.name for m in config.llm_models(s)]
    return {"whisper_models": [m.name for m in config.whisper_models(s)], "default_whisper": s["whisper_model"],
            "tidy_models": tidy_models, "default_tidy": s["llm_model"] or next(iter(tidy_models), None),
            "runtimes": {r["key"]: {"path": r["path"], "found": r["found"]} for r in config.status(s)}}


def _events(notify, doing):
    """(on_event for a job, the list its warnings go in: they belong in the answer, progress can be missed)."""
    warnings = []

    def on_event(kind, data):
        if kind == "progress":
            notify(data, doing)
        elif kind in ("stage", "note"):
            notify(None, str(data))
        elif kind == "warning":
            warnings.append(data)
    return on_event, warnings


def t_transcribe(a, notify):
    media = Path(a["media"])
    if T.path_for(media).exists() and not a.get("replace"):
        raise Problem("This file already has a Transcript. Call again with replace=true to transcribe it anew "
                      "(the old one is kept as a .bak.json).")

    on_event, warnings = _events(notify, "Listening")
    t = transcribe.run(media, {k: a.get(k) for k in options.DEFAULTS}, on_event, a.get("force", False))
    return {**_summary(media, t, config.load()), **({"warnings": warnings} if warnings else {})}


def t_get_transcript(a, notify):
    s = config.load()
    t = T.load(a["media"])
    lines = [x for x in t["lines"] if not a.get("marked_only") or T.marked(x, s)]
    off, lim = a.get("offset", 0), a.get("limit", 200)
    return {**_summary(Path(a["media"]), t, s), "offset": off, "total": len(lines),
            "items": [_line(t, x, s, a.get("words")) for x in lines[off:off + lim]]}


def t_edit_line(a, notify):
    def fn(t, s):
        line = T.set_text(t, a["line"], a["text"])
        return _line(t, line, s) if line else {"deleted": a["line"]}
    return _edit(a["media"], fn)


def t_split_line(a, notify):
    def fn(t, s):
        second = T.split(t, a["line"], a["at"])
        return [_line(t, T.find(t, a["line"])[1], s), _line(t, second, s)]
    return _edit(a["media"], fn)


def t_merge_line(a, notify):
    return _edit(a["media"], lambda t, s: _line(t, T.merge(t, a["line"]), s))


def t_confirm_lines(a, notify):
    return _edit(a["media"], lambda t, s: [_line(t, T.confirm(t, x), s) for x in a["lines"]])


def t_convert_script(a, notify):
    return _edit(a["media"], lambda t, s: (T.to_script(t, a["to"]), {"script": a["to"]})[1])


def t_rename_speaker(a, notify):
    def fn(t, s):
        T.rename(t, a["speaker"], a["name"], a["gender"] if a.get("gender") in ("female", "male") else
                 (None if a.get("gender") == "none" else ...))
        return t["speakers"]
    return _edit(a["media"], fn)


def t_merge_speakers(a, notify):
    def fn(t, s):
        T.merge_speakers(t, a["from"], a["into"])
        return t["speakers"]
    return _edit(a["media"], fn)


def t_assign_speaker(a, notify):
    def fn(t, s):
        sid = T.add_speaker(t, a.get("new_name")) if a["speaker"] == "new" else a["speaker"]
        T.assign(t, a["lines"], sid)
        return {"speaker": sid, "speakers": t["speakers"]}
    return _edit(a["media"], fn)


def t_tidy_up(a, notify):
    on_event, warnings = _events(notify, "Tidying")
    only = a.get("only")
    made = tidy.run(a["media"], a.get("model"), text=only != "speakers", speakers=only != "text",
                    force=a.get("force", False), on_event=on_event)
    return {"suggestions": made, **({"warnings": warnings} if warnings else {})}


def t_list_suggestions(a, notify):
    return T.load(a["media"])["suggestions"]


def t_review_suggestions(a, notify):
    def fn(t, s):
        ids = [g["id"] for g in t["suggestions"]]
        accept = ids if a.get("accept") == ["all"] else a.get("accept") or []
        reject = ids if a.get("reject") == ["all"] else a.get("reject") or []
        stale = [gid for gid in accept if not T.accept(t, gid)]
        for gid in reject:
            T.reject(t, gid)
        return {"accepted": [g for g in accept if g not in stale], "dropped_stale": stale, "rejected": reject,
                "waiting": t["suggestions"]}
    return _edit(a["media"], fn)


def t_export(a, notify):
    s = config.load()
    kinds = a.get("kinds") or [k for k in E.KINDS if s["export"].get(k)]
    bad = set(kinds) - set(E.KINDS)
    if bad:
        raise Problem(f"Unknown output(s) {sorted(bad)}; choose from {E.KINDS}.")
    return {"written": [str(p) for p in E.run(a["media"], T.load(a["media"]), s, kinds)]}


def t_write_captions(a, notify):
    with config.edit_lock():
        s = config.load()
        t = T.load(a["media"])
        return {"captions_file": str(C.write(a["media"], t, s)), "captions": len(C.cut(t, s["captions"]))}


def t_list_styles(a, notify):
    return {"styles": list(C.styles()), "default": config.load()["style"], "motion_in_out": C.MOTION_IN,
            "motion_during": C.MOTION_DURING, "easing": C.EASING}


def t_get_style(a, notify):
    return C.style(a.get("name") or config.load()["style"])


def t_save_style(a, notify):
    with config.edit_lock():
        st = C.styles().get(a["name"]) or C.style(a.get("base") or config.load()["style"])
        for k, v in (a.get("values") or {}).items():
            C.set_value(st, k, v)
        C.save_style(a["name"], st)
        return C.style(a["name"])


def t_use_style(a, notify):
    C.style(a["name"])

    def fn(t, s):
        t["style"] = a["name"]
        return {"style": a["name"]}
    return _edit(a["media"], fn)


def shown(s):
    """The settings as they are listed: without the recent files, and without the key to this server."""
    return {k: v for k, v in s.items() if k not in ("recent", "mcp_key")}


def t_get_settings(a, notify):
    return shown(config.load())


# The only settings an AI may change. The others pick which programs get started, which files are read and who may
# connect: a prompt-injected AI must not point them at something else.
GROUPS = ("captions", "export")
ALLOWED = ("unsure", "very_unsure", "style", "theme", "whisper_model", "llm_model", "tidy_after")


def t_set_settings(a, notify):
    with config.edit_lock():
        s = config.load()
        for k, v in (a.get("values") or {}).items():
            if k in GROUPS:
                raise Problem(f"'{k}' is a group; set its parts, e.g. '{k}.{next(iter(s[k]))}'.")
            if k not in ALLOWED and k.split(".")[0] not in GROUPS:
                raise Problem(f"'{k}' can't be changed through MCP, only in the app's Settings. Allowed here: "
                              f"{', '.join([*ALLOWED, *(g + '.*' for g in GROUPS)])}.")
            C.set_value(s, k, v)
            choices = {"style": lambda: list(C.styles()), "theme": lambda: ["auto", "light", "dark"],
                       "whisper_model": lambda: [m.name for m in config.whisper_models(s)],
                       "llm_model": lambda: ["", *(m.name for m in config.llm_models(s))]}
            if k in choices and v not in choices[k]():      # also keeps a path from getting in as a model's name
                raise Problem(f"{k} must be one of: {', '.join(choices[k]())}")
        config.save(s)
    return shown(s)


def t_make_preview(a, notify):
    path, made = M.preview(config.load(), a["media"])
    return {"plays_as": str(path), "made_now": made}


ID = {"type": "string", "description": "A Line id, e.g. L12 (from get_transcript)."}
SPK = {"type": "string", "description": "A Speaker id, e.g. S1."}
FORCE = {"type": "boolean", "description": "Go ahead even if the graphics card is short of memory or in use, or there "
                                           "is none (the processor does it then, very slowly). Ask the user first."}
TOOLS = {
    "list_models": (t_list_models, "List the Whisper models, Tidy-up (GGUF) models and runtimes found.", _schema({}, ())),
    "transcribe": (t_transcribe, "Transcribe a video/audio file with Whisper, tell the speakers apart, and save the "
                   "Transcript next to the file (video.autocaption.json) plus video.captions.json. Takes minutes; "
                   "uses the graphics card.",
                   _schema({"media": MEDIA, **_whisper_props(),
                            "replace": {"type": "boolean", "description": "Required to replace an existing Transcript."},
                            "force": FORCE})),
    "get_transcript": (t_get_transcript, "Read a Transcript: its Lines (id, speaker, times, text, unsure words with "
                       "Whisper's probability; 'marked' = has a very unsure word), Speakers and a summary.",
                       _schema({"media": MEDIA, "marked_only": {"type": "boolean"},
                                "words": {"type": "boolean", "description": "Include every word's time and probability."},
                                "offset": {"type": "integer"}, "limit": {"type": "integer", "description": "Default 200."}})),
    "edit_line": (t_edit_line, "Replace a Line's text. Unchanged words keep their timing. Empty text deletes the Line.",
                  _schema({"media": MEDIA, "line": ID, "text": {"type": "string"}}, ("media", "line", "text"))),
    "split_line": (t_split_line, "Split a Line before word number `at` (0-based).",
                   _schema({"media": MEDIA, "line": ID, "at": {"type": "integer"}}, ("media", "line", "at"))),
    "merge_line": (t_merge_line, "Merge a Line into the Line above it.",
                   _schema({"media": MEDIA, "line": ID}, ("media", "line"))),
    "confirm_lines": (t_confirm_lines, "Mark Lines as checked: their unsure marks clear.",
                      _schema({"media": MEDIA, "lines": {"type": "array", "items": ID}}, ("media", "lines"))),
    "convert_script": (t_convert_script, "Convert the whole Transcript (Serbian) to Latin or Cyrillic letters. "
                       "Word timing stays; Speaker names convert too, except default ones like 'Speaker 1'.",
                       _schema({"media": MEDIA, "to": {"type": "string", "enum": ["latin", "cyrillic"]}},
                               ("media", "to"))),
    "rename_speaker": (t_rename_speaker, "Name a Speaker (and optionally set gender: female, male or none).",
                       _schema({"media": MEDIA, "speaker": SPK, "name": {"type": "string"},
                                "gender": {"type": "string", "enum": ["female", "male", "none"]}},
                               ("media", "speaker", "name"))),
    "merge_speakers": (t_merge_speakers, "Everything Speaker `from` said becomes Speaker `into`'s; `from` is removed.",
                       _schema({"media": MEDIA, "from": SPK, "into": SPK}, ("media", "from", "into"))),
    "assign_speaker": (t_assign_speaker, "Give Lines to a Speaker; speaker 'new' creates one (optionally named).",
                       _schema({"media": MEDIA, "lines": {"type": "array", "items": ID}, "speaker": SPK,
                                "new_name": {"type": "string"}}, ("media", "lines", "speaker"))),
    "tidy_up": (t_tidy_up, "Run the Tidy-up model (llama-server) over the Transcript: Suggestions for punctuation and "
                "misheard words, and names/genders for Speakers. Nothing changes until suggestions are accepted. "
                "Uses the graphics card.",
                _schema({"media": MEDIA, "model": {"type": "string", "description": "GGUF file name (list_models)."},
                         "only": {"type": "string", "enum": ["text", "speakers"]},
                         "force": FORCE})),
    "list_suggestions": (t_list_suggestions, "List the Suggestions waiting for review.", _schema({"media": MEDIA})),
    "review_suggestions": (t_review_suggestions, "Accept and/or reject Suggestions by id, or ['all'].",
                           _schema({"media": MEDIA, "accept": {"type": "array", "items": {"type": "string"}},
                                    "reject": {"type": "array", "items": {"type": "string"}}})),
    "export": (t_export, "Write outputs next to the file: plain (.txt), speakers (.speakers.txt), timed "
               "(.timed.txt), srt (.srt), subtitled (a copy of the video with a subtitle track).",
               _schema({"media": MEDIA, "kinds": {"type": "array", "items": {"type": "string", "enum": E.KINDS},
                                                  "description": "Default: the ones chosen last time."}})),
    "write_captions": (t_write_captions, "Refresh video.captions.json, the file the After Effects panel reads "
                       "(also done after every change).", _schema({"media": MEDIA})),
    "list_styles": (t_list_styles, "List Caption styles and the motion choices.", _schema({}, ())),
    "get_style": (t_get_style, "Show a Caption style's settings (default style if no name).",
                  _schema({"name": {"type": "string"}}, ())),
    "save_style": (t_save_style, "Create or change a Caption style. values: setting -> value, with dots for parts, "
                   "e.g. {\"size\": 72, \"outline.width\": 4, \"motion.in\": \"pop\", \"box.on\": true}.",
                   _schema({"name": {"type": "string"}, "values": {"type": "object"},
                            "base": {"type": "string", "description": "Style a new one starts from."}}, ("name",))),
    "use_style": (t_use_style, "Use a Caption style for this file's captions.",
                  _schema({"media": MEDIA, "name": {"type": "string"}}, ("media", "name"))),
    "get_settings": (t_get_settings, "Show the app settings.", _schema({}, ())),
    "set_settings": (t_set_settings, "Change settings: setting -> value, dots for parts, for example "
                     "{\"captions.max_chars\": 37, \"whisper_model\": \"whisper-large-v3\"}. Can be changed: "
                     + ", ".join(ALLOWED) + ", and the parts of " + " and ".join(GROUPS) + ".",
                     _schema({"values": {"type": "object"}}, ("values",))),
    "make_preview": (t_make_preview, "Make a Preview copy if the editor's player can't play the file.",
                     _schema({"media": MEDIA})),
}


# --- JSON-RPC ---------------------------------------------------------------------------------------------------

# Minutes of work: over stdio they get a thread of their own, so the other tools keep answering meanwhile. The rest are
# quick and are done in the order they came. (Two model jobs at once: the second is refused by config.job_lock.)
LONG = ("transcribe", "tidy_up", "export", "make_preview")


def _error(mid, code, message):
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}


def _is_long(raw):
    try:
        msg = json.loads(raw)
    except (ValueError, RecursionError):
        return False
    return any(isinstance(m, dict) and isinstance(m.get("params"), dict) and m["params"].get("name") in LONG
               for m in (msg if isinstance(msg, list) else [msg]))


def answer(raw, send_notification=None):
    """What a message, or a batch of them, as JSON text gets back: a response, a list of them, or None."""
    try:
        msg = json.loads(raw)
    except (ValueError, RecursionError):
        return _error(None, -32700, "Parse error")
    if isinstance(msg, list) and msg:
        return [r for m in msg if (r := handle(m, send_notification))] or None
    return handle(msg, send_notification)


def handle(msg, send_notification=None):
    """One JSON-RPC message in, the response dict out (None for notifications)."""
    mid = msg.get("id") if isinstance(msg, dict) else None
    if not isinstance(msg, dict) or not isinstance(msg.get("method"), str) or not isinstance(msg.get("params") or {}, dict):
        return _error(mid if isinstance(mid, (str, int)) else None, -32600, "Not a JSON-RPC 2.0 request")
    try:
        return _handle(mid, msg["method"], msg.get("params") or {}, send_notification)
    except Exception as e:
        config.log(traceback.format_exc())
        return _error(mid, -32603, f"{type(e).__name__}: {e}")


def _handle(mid, method, params, send_notification):
    if mid is None:
        return None                         # notifications/initialized, cancelled, …: nothing to answer
    if method == "initialize":
        asked = params.get("protocolVersion")
        result = {"protocolVersion": asked if asked in PROTOCOLS else PROTOCOLS[0],
                  "capabilities": {"tools": {}},
                  "serverInfo": {"name": "autocaption", "version": __version__},
                  "instructions": "AutoCaption: transcribe videos with Whisper, separate and name speakers, edit "
                                  "the transcript, export .txt/.srt, and prepare captions for After Effects. Start "
                                  "with transcribe (or get_transcript if one exists); every edit saves immediately."}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": [{"name": n, "description": d, "inputSchema": sch} for n, (_, d, sch) in TOOLS.items()]}
    elif method == "tools/call":
        name, args = params.get("name"), params.get("arguments") or {}
        token = (params.get("_meta") or {}).get("progressToken")

        def notify(progress, message):
            if send_notification and token is not None:
                p = {"progressToken": token, "message": message}
                if progress is not None:
                    p.update(progress=round(progress * 100, 1), total=100)
                send_notification({"jsonrpc": "2.0", "method": "notifications/progress", "params": p})
        if name not in TOOLS:
            return _error(mid, -32602, f"Unknown tool {name}")
        try:
            data = TOOLS[name][0](args, notify)
            result = {"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, default=str)}]}
        except Problem as e:
            text = str(e) + (" Pass force=true to go ahead anyway." if e.force else "")
            result = {"content": [{"type": "text", "text": text}], "isError": True}
        except Exception as e:              # a bad argument (e.g. "at": "3") must answer, not end the server
            config.log(traceback.format_exc())
            result = {"content": [{"type": "text", "text": f"{type(e).__name__}: {e}"}], "isError": True}
    else:
        return _error(mid, -32601, f"Unknown method {method}")
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def serve_stdio():
    out = sys.stdout
    sys.stdout = sys.stderr                 # anything else that prints must not land in the protocol stream
    out.reconfigure(encoding="utf-8", newline="\n")
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    write_lock = threading.Lock()

    def send(obj):
        try:
            with write_lock:
                out.write(json.dumps(obj) + "\n")   # ASCII: half a surrogate pair in a text can't be written as UTF-8
                out.flush()
        except OSError:
            pass            # the client has left; its job goes on

    def reply(line):
        r = answer(line, send)
        if r:
            send(r)

    for line in sys.stdin:
        if not line.strip():
            continue
        if _is_long(line):
            threading.Thread(target=reply, args=(line,)).start()    # not a daemon: a client that leaves loses no job
        else:
            reply(line)


# --- HTTP -------------------------------------------------------------------------------------------------------

class Server(ThreadingHTTPServer):
    allow_reuse_address = False         # on Windows it would let a second server on the same port, instead of failing

    def __init__(self, port):
        super().__init__(("127.0.0.1", port), _Http)

    def handle_error(self, request, client_address):
        if not isinstance(sys.exception(), ConnectionError):        # a caller that hung up isn't our error
            config.log(traceback.format_exc())


def make_key():
    """The key every caller of the address must send (websites and other programs don't know it). Made the first time
    the address is served."""
    with config.edit_lock():
        s = config.load()
        if not s["mcp_key"]:
            s["mcp_key"] = secrets.token_urlsafe(16)
            config.save(s)
        return s["mcp_key"]


def address(port, key):
    return f"http://127.0.0.1:{port}/mcp?key={key}"


def port_free(port):
    with socket.socket() as k:
        try:
            k.bind(("127.0.0.1", port))
            return True
        except (OSError, OverflowError, TypeError):     # taken, or the setting isn't a port number at all
            return False


def hand_over(path):
    """Give a file to the window that is already open. False when no window answers."""
    import ctypes
    s = config.load()
    if port_free(s["mcp_port"]):        # asked first: Windows takes 2 seconds to say that nobody listens there
        return False
    # Windows lets only the program the user started come to the front; pass that on to the open window
    ctypes.windll.user32.AllowSetForegroundWindow(-1)
    req = urllib.request.Request(f"http://127.0.0.1:{s['mcp_port']}/app/open", json.dumps({"path": path}).encode(),
                                 {"Content-Type": "application/json", "Authorization": f"Bearer {s['mcp_key']}"})
    try:        # never through a proxy set in Windows
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=3) as r:
            return r.status == 204
    except (OSError, OverflowError, http.client.HTTPException):
        return False


class _Http(BaseHTTPRequestHandler):
    timeout = 30        # seconds a caller may stop in the middle of its request

    def _local(self, url):
        return urlparse(url if "//" in url else "//" + url).hostname in {"127.0.0.1", "localhost", "::1"}

    def _guard(self):
        """Only this PC's own pages may call (MCP's advice against DNS rebinding): Host must be local, and so must
        Origin when a browser sends one."""
        origin = self.headers.get("Origin")
        if not self._local(self.headers.get("Host", "")) or (origin and not self._local(origin)):
            self.send_error(403, "Only local clients")
            return False
        return True

    def _knows_key(self):
        auth = self.headers.get("Authorization", "")
        sent = auth[7:].strip() if auth.lower().startswith("bearer ") else \
            parse_qs(urlparse(self.path).query).get("key", [""])[0]
        key = config.load()["mcp_key"]
        if key and secrets.compare_digest(sent.encode(), key.encode()):
            return True
        self._answer(401, "The key is missing or wrong: use the whole address (…/mcp?key=…) from AutoCaption's "
                          "Settings, or the one 'autocaption mcp --http' prints.\n")
        return False

    def _answer(self, code, text="", kind="text/plain"):
        body = text.encode()
        self.send_response(code)
        if self.headers.get("Origin"):
            self.send_header("Access-Control-Allow-Origin", self.headers["Origin"])
            self.send_header("Access-Control-Allow-Headers",
                             "Content-Type, Accept, Authorization, Mcp-Session-Id, Mcp-Protocol-Version")
            self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
        if body:
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        if self._guard():
            self._answer(204)

    def do_GET(self):
        if not self._guard():
            return
        path = urlparse(self.path).path
        if path == "/mcp":
            if self._knows_key():
                self._answer(405)           # no server-to-client stream
        elif path.startswith("/.well-known/"):
            self._answer(404)               # clients look for a sign-in service here after a 401
        else:
            # any other address: how to connect, for an AI (or a person) told only "connect to 127.0.0.1:<port>"
            self._answer(200, connect_help(self.server.server_address[1]))

    def do_POST(self):
        size = self.headers.get("Content-Length", "0")
        if not (size.isascii() and size.isdigit()):
            if self._guard():
                self._answer(400, "Bad Content-Length\n")
            return
        # read the body even when refusing: Windows resets a connection closed with unread data, losing the answer
        raw, left = b"", int(size)
        while left and (part := self.rfile.read(min(left, 1 << 16))):
            left -= len(part)
            if int(size) <= MAX_BODY:
                raw += part
        if not self._guard():
            return
        path, opener = urlparse(self.path).path, getattr(self.server, "open_handler", None)
        if path != "/mcp" and not (path == "/app/open" and opener):
            self._answer(404)
        elif not self._knows_key():
            pass
        elif int(size) > MAX_BODY:
            self._answer(413, "More than 2 MB\n")
        elif path == "/app/open":
            # the open window takes a file from the After Effects panel (via `autocaption open`: hand_over)
            try:
                media = json.loads(raw)["path"]
            except (ValueError, KeyError, TypeError):
                self._answer(400, "Send {\"path\": \"…\"}\n")
                return
            self._answer(204)               # before opening, so a slow page doesn't look like no window at all
            opener(media)
        else:
            replies = answer(raw)
            if replies:
                self._answer(200, json.dumps(replies), "application/json")
            else:
                self._answer(202)

    def log_message(self, *a):
        pass


def connect_help(port):
    url = address(port, "KEY")
    tools = "\n".join(f"  {n}: {d.split('. ')[0].rstrip('.')}." for n, (_, d, _) in TOOLS.items())
    return f"""AutoCaption MCP server (running while AutoCaption is open)

Connect as an MCP client over Streamable HTTP: {url}
KEY is this PC's own: the whole address is in AutoCaption's Settings, and 'autocaption mcp --http' prints it.

  Claude Code:   claude mcp add --transport http autocaption {url}
  LM Studio, Claude Desktop, Cursor and other mcp.json clients:
                 {{"mcpServers": {{"autocaption": {{"url": "{url}"}}}}}}
  llama.cpp's web UI and other browser clients: add {url} as an MCP server

Tools:
{tools}
"""


def serve_http(port):
    try:
        srv = Server(port)
    except (OSError, OverflowError, TypeError) as e:
        raise Problem(f"Port {port} can't be used ({getattr(e, 'strerror', None) or e}). If AutoCaption's window is open, it "
                      f"already serves this address; else give another port, for example: mcp --http 8766.")
    print(f"Tell your AI: connect to the MCP server at {address(port, make_key())}\n"
          f"(instructions for it: http://127.0.0.1:{port}/). Ctrl+C stops it.", file=sys.stderr)
    srv.serve_forever()
