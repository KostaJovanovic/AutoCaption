"""The command line: everything the app does, without the window. The window is a skin over the same functions."""
import argparse
import sys
import traceback
from pathlib import Path

from . import (__version__, captions as C, config, export as E, media as M, options, panels, tidy, transcribe,
               transcript as T)
from .config import Problem


def _clock(secs):
    return E.clock(secs)


def _line(t, line, s, words=False):
    mark = "!" if T.marked(line, s) else " "
    parts = []
    for w in line["words"]:
        lv = T.level(w, s)
        parts.append(f"({w['w']}{'?' * lv})" if lv else w["w"])
    out = f"{mark}{line['id']:>5} [{_clock(T.start(line))}] {T.speaker_name(t, line['speaker'])}: {' '.join(parts)}"
    if words:
        out += "\n" + "\n".join(f"        {w['s']:8.2f}-{w['e']:8.2f}  {w['p'] if w['p'] is not None else '-':>5}  {w['w']}"
                                for w in line["words"])
    return out


def _progress(kind, data):
    if kind == "progress":
        print(f"\r  {data * 100:5.1f}%", end="", flush=True)
    elif kind == "words":
        print(f"\r  [{_clock(data[0][1])}] {' '.join(w[0] for w in data)}")
    elif kind == "info":
        print(f"  language: {data['language']} ({data['probability']:.0%} sure), {_clock(data['duration'])} long")
    elif kind == "speakers":
        print(f"\n  {data} speaker(s)")
    elif kind in ("stage", "note", "warning"):
        print(f"\n{'' if kind == 'stage' else 'Note: '}{data}")


def _edit(media, fn):
    """Load the Transcript, change it with fn, save it, with nobody else saving in between. Returns it, and what fn
    returned."""
    with config.edit_lock():
        t = T.load(media)
        result = fn(t)
        C.commit(media, t, config.load())
    return t, result


def _values(pairs):
    for pair in pairs:
        key, eq, value = pair.partition("=")
        if not eq:
            raise Problem(f"Write it as {key}=value.")
        yield key, value


def _need(args, how_many):
    """The words after a command's action; how_many: how many each action needs at least."""
    if len(args.args) < how_many.get(args.action, 0):
        raise Problem(f"Something is missing after '{args.action}'. See: autocaption {args.cmd} --help")
    return args.args


# --- commands ---------------------------------------------------------------------------------------------------

def cmd_models(args, s):
    from . import models
    if args.get:
        token = None
        if models.find(args.get)["kind"] == "speaker":
            import getpass
            import os
            print(f"Agree to the model's terms ({models.HUGGING_FACE}/{models.SPEAKER_REPO}), then make a token of the kind Read "
                  f"({models.HUGGING_FACE}/settings/tokens). It is used once and not saved.")
            token = os.environ.get("HF_TOKEN") or getpass.getpass("Paste the token (nothing shows while you do) and press Enter: ").strip()
        models.get(args.get, token, _progress)
        print(f"\n{args.get} is there.")
        return
    print("Whisper models:")
    for m in config.whisper_models(s):
        print(f"  {m.name}{'   (default)' if m.name == s['whisper_model'] else ''}   {m}")
    print("Tidy-up models (GGUF):")
    for i, m in enumerate(config.llm_models(s)):
        usual = m.name == s["llm_model"] if s["llm_model"] else i == 0
        print(f"  {m.name}{'   (default)' if usual else ''}")
    print("Runtimes:")
    for r in config.status(s):
        print(f"  {r['label']:15} {'ok     ' if r['found'] else 'MISSING'} {r['path']}")
    print("To download, with autocaption models --get NAME:")
    offers = models.offers(s)
    for m in offers["models"]:
        if not m["there"]:
            print(f"  {m['key']:42} {models.size(m['size']):>7}  {m['title']}. {m['about']}"
                  + ("" if m["fits"] or offers["problem"] else f" Too big for this card: it needs {m['needs']} GB."))
    if offers["problem"]:
        print(f"  {offers['problem']}")


def cmd_settings(args, s):
    if args.set:
        with config.edit_lock():
            s = config.load()
            for key, value in _values(args.set):
                if key == "extra_models":
                    s[key] = s[key] + [value]
                elif isinstance(s.get(key), dict):
                    raise Problem(f"'{key}' is a group; set one of its parts, e.g. {key}.{next(iter(s[key]), '…')}=…")
                else:
                    C.set_value(s, key, value)      # also takes group parts: captions.max_chars=37
            config.save(s)
    for k, v in s.items():
        if k not in ("recent", "mcp_key"):
            print(f"{k} = {v}")


def cmd_transcribe(args, s):
    media = Path(args.media)
    if T.path_for(media).exists() and not args.yes:
        if input(f"{media.name} already has a Transcript. Transcribe again (the old one is kept as a .bak)? [y/N] ").lower() != "y":
            return
    opts = {o["key"]: getattr(args, o["key"]) for o in options.WHISPER}
    t = transcribe.run(media, opts, _progress, args.force)
    print(f"\nSaved {T.path_for(media)} ({len(t['lines'])} Lines, {len(t['speakers'])} Speakers)")
    if args.tidy:
        cmd_tidy(args, s)


def cmd_open(args, s):
    """What the After Effects panel's Open in AutoCaption button runs: hand the file to the open window, or start one."""
    from . import mcpserver
    # "@file": the path is in that file (the panel writes it there, so any letters survive), then the After Effects
    # project and composition id it sits in, when the project is saved, and After Effects' own folder
    lines = Path(args.media[1:]).read_text("utf-8-sig").strip().splitlines() if args.media.startswith("@") else [args.media]
    if not lines:
        raise Problem("After Effects sent no file. Click Open in AutoCaption in the panel again.")
    media = str(Path(lines[0]).resolve())
    if len(lines) >= 3:
        panels.remember_place(media, lines[1], int(lines[2]), lines[0], *lines[3:4])
    elif args.media.startswith("@"):
        panels.remember_place(media)
    if not mcpserver.hand_over(media):
        _start_window(media)


def _start_window(media=None):
    import os
    import subprocess
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe") if exe.with_name("pythonw.exe").exists() else exe
    subprocess.Popen([str(pyw), "-m", "autocaption", "gui", *([media] if media else [])], cwd=config.APP,
                     env={**os.environ, "PYTHONPATH": str(config.APP)}, creationflags=subprocess.DETACHED_PROCESS)


def cmd_gui(args, s):
    from . import gui
    gui.main(args.media)        # hands over to a window that is already open; says itself why it can't start


def cmd_show(args, s):
    t = T.load(args.media)
    print(f"{t['media']}: {t['model']}, language {t['language']}, {len(t['lines'])} Lines")
    print("Speakers: " + ", ".join(f"{k} = {v['name']}" + (f" ({v['gender']})" if v.get("gender") else "")
                                   for k, v in t["speakers"].items()))
    for line in t["lines"]:
        if not args.marked or T.marked(line, s):
            print(_line(t, line, s, args.words))
    if t["suggestions"]:
        print(f"\n{len(t['suggestions'])} Suggestion(s) waiting: 'autocaption suggestions {args.media}'")


def cmd_edit(args, s):
    t, line = _edit(args.media, lambda t: T.set_text(t, args.line, args.text))
    print(_line(t, line, s) if line else f"{args.line} deleted.")


def cmd_split(args, s):
    t, second = _edit(args.media, lambda t: T.split(t, args.line, args.at))
    print(_line(t, T.find(t, args.line)[1], s))
    print(_line(t, second, s))


def cmd_merge(args, s):
    t, line = _edit(args.media, lambda t: T.merge(t, args.line))
    print(_line(t, line, s))


def cmd_confirm(args, s):
    _edit(args.media, lambda t: [T.confirm(t, lid) for lid in args.lines])
    print(f"Confirmed {', '.join(args.lines)}.")


def cmd_script(args, s):
    _edit(args.media, lambda t: T.to_script(t, args.to))
    print(f"The transcript is now in {args.to.capitalize()} letters.")


def cmd_speaker(args, s):
    sid, *rest = _need(args, {"rename": 2, "merge": 2, "assign": 2, "gender": 2})

    def fn(t):
        if args.action == "rename":
            T.rename(t, sid, " ".join(rest))
        elif args.action == "merge":
            T.merge_speakers(t, sid, rest[0])
        elif args.action == "assign":
            T.assign(t, rest, T.add_speaker(t) if sid == "new" else sid)
        elif args.action == "gender":
            T.rename(t, sid, T.speaker_name(t, sid), rest[0] if rest[0] in ("female", "male") else None)
    t, _ = _edit(args.media, fn)
    print("Speakers: " + ", ".join(f"{k} = {v['name']}" for k, v in t["speakers"].items()))


def cmd_tidy(args, s):
    only = getattr(args, "only", None)
    made = tidy.run(args.media, getattr(args, "llm", None), text=only != "speakers", speakers=only != "text",
                    force=args.force, on_event=_progress)
    print(f"\n{len(made)} Suggestion(s). Review: 'autocaption suggestions {args.media}'")


def cmd_suggestions(args, s):
    def fn(t):
        ids = [g["id"] for g in t["suggestions"]]
        dropped = [gid for gid in (ids if args.accept == ["all"] else args.accept or []) if not T.accept(t, gid)]
        for gid in ids if args.reject == ["all"] else args.reject or []:
            T.reject(t, gid)
        return dropped
    if args.accept or args.reject:
        t, dropped = _edit(args.media, fn)
        for gid in dropped:
            print(f"{gid} dropped: its Line changed since it was made.")
    else:
        t = T.load(args.media)
    for g in t["suggestions"]:
        if g["kind"] == "text":
            print(f"{g['id']:>5} {g['line']}: {g['base']}\n      -> {g['text']}")
        else:
            print(f"{g['id']:>5} {g['speaker']} ({T.speaker_name(t, g['speaker'])}) -> {g['name']}"
                  f"{' (' + g['gender'] + ')' if g.get('gender') else ''}   \"{g['quote']}\"")
    if not t["suggestions"]:
        print("No Suggestions waiting.")


def cmd_export(args, s):
    t = T.load(args.media)
    kinds = E.KINDS if args.all else [k for k in E.KINDS if getattr(args, k)]
    if not kinds:
        kinds = [k for k in E.KINDS if s["export"].get(k)]      # the ticks remembered from last time
    else:
        with config.edit_lock():
            s = config.load()
            s["export"] = {k: k in kinds for k in E.KINDS}
            config.save(s)
    for p in E.run(args.media, t, s, kinds):
        print(f"Wrote {p}")


def cmd_captions(args, s):
    with config.edit_lock():
        t = T.load(args.media)
        path = C.write(args.media, t, s)
    print(f"Wrote {path} ({len(C.cut(t, s['captions']))} Captions)")


def cmd_restore(args, s):
    if args.name:
        with config.edit_lock():
            t = T.restore(args.media, args.name)
            C.write(args.media, t, config.load())
        print(f"Restored {args.name} ({len(t['lines'])} Lines). The Transcript it replaced is kept as an earlier one.")
        return
    earlier = T.backups(args.media)
    for b in earlier:
        print(f"{b['time'].replace('T', ' ')}  {b['lines']:5} Lines  {b['model'] or ''}  {b['name']}")
    print("Bring one back with: autocaption restore <file> <name>" if earlier
          else f"No earlier transcripts of {Path(args.media).name}.")


def cmd_style(args, s):
    a = _need(args, {"set": 2, "delete": 1, "default": 1, "use": 2})
    if args.action == "list":
        for name in C.styles():
            print(f"{name}{'   (default)' if name == s['style'] else ''}")
        print("\nMotion in/out: " + ", ".join(C.MOTION_IN) + "\nMotion during: " + ", ".join(C.MOTION_DURING))
    elif args.action == "show":
        import json
        print(json.dumps(C.style(a[0] if a else s["style"]), indent=1, ensure_ascii=False))
    elif args.action == "set":
        with config.edit_lock():
            st = C.styles().get(a[0]) or C.style(s["style"])    # a new name starts as a copy of the default style
            for key, value in _values(a[1:]):
                C.set_value(st, key, value)
            C.save_style(a[0], st)
        print(f"Saved Caption style '{a[0]}'.")
    elif args.action == "delete":
        C.delete_style(a[0])
    elif args.action == "default":
        C.style(a[0])
        with config.edit_lock():
            s = config.load()
            s["style"] = a[0]
            config.save(s)
    elif args.action == "use":
        C.style(a[1])
        _edit(a[0], lambda t: t.update(style=a[1]))
        print(f"{Path(a[0]).name} now uses '{a[1]}'.")


def cmd_preview(args, s):
    path, made = M.preview(s, args.media)
    print(("Made " if made else "Plays as ") + str(path))


def cmd_cache(args, s):
    if args.clear:
        with config.job_lock("Clearing the cache"):     # a running job needs what it has put there
            M.clear_cache()
    print(f"Cache: {M.cache_size() / 2**20:.1f} MB in {config.CACHE}")


def cmd_mcp(args, s):
    from . import mcpserver
    if args.http is None:
        mcpserver.serve_stdio()
    else:
        mcpserver.serve_http(args.http or s["mcp_port"])


def cmd_panel(args, s):
    current = panels.ae_state() == "current"
    for d in panels.install_ae():
        print(f"{'Already up to date' if current else 'Installed'} in {d}")
    print(("Open it with" if current else "Restart After Effects, then open") + " Window > AutoCaption.jsx.\n"
          "In After Effects, Edit > Preferences > Scripting & Expressions > "
          "'Allow Scripts to Write Files and Access Network' must be on (the panel needs it to start AutoCaption).")


def cmd_doctor(args, s):
    from . import doctor
    found = doctor.checks(s)
    ok = all(c["ok"] or not c["needed"] for c in found)
    if args.json:
        import json
        print(json.dumps({"version": __version__, "ok": ok, "checks": found}, indent=1, ensure_ascii=False))
    else:
        print(f"AutoCaption {__version__}")
        for c in found:
            print(f"  {'ok     ' if c['ok'] else 'PROBLEM'}  {c['name']}: {c['text']}")
    return 0 if ok else 1


# --- argument parsing -------------------------------------------------------------------------------------------

def _option_flags(p):
    types = {"beam_size": int, "hallucination_silence_threshold": float, "vad_min_silence_ms": int,
             "vad_speech_pad_ms": int, "track": int, "min_speakers": int, "max_speakers": int}
    for o in options.WHISPER:
        flag = "--" + o["key"].replace("_", "-")
        text = f"{o['help']} Example: {o['example']}"
        if isinstance(o["default"], bool):
            if o["default"]:
                p.add_argument("--no-" + o["key"].replace("_", "-"), dest=o["key"], action="store_false",
                               default=None, help=text + " (on unless given)")
            else:
                p.add_argument(flag, dest=o["key"], action="store_true", default=None, help=text)
        else:
            p.add_argument(flag, dest=o["key"], type=types.get(o["key"], str), default=None,
                           help=f"{text} (default: {o['default']})")


def parser():
    ap = argparse.ArgumentParser(prog="autocaption", description="Captions and transcripts from video, with Whisper.")
    ap.add_argument("--version", action="version", version=f"AutoCaption {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name, fn, help_, media=True):
        p = sub.add_parser(name, help=help_, description=help_)
        if media:
            p.add_argument("media", help="the video or audio file")
        p.set_defaults(fn=fn)
        return p
    force = ("go ahead even if the graphics card is short of memory or in use, or there is none (the processor does "
             "it then, very slowly)")

    p = add("models", cmd_models, "List the Whisper and Tidy-up models and runtimes found, and the models to download.", media=False)
    p.add_argument("--get", metavar="NAME", help="download this model, and the programs that run it")
    p = add("settings", cmd_settings, "Show settings, or change them.", media=False)
    p.add_argument("set", nargs="*", help="key=value, e.g. models=D:\\models, captions.max_chars=37, "
                                          "extra_models=D:\\other\\whisper-small (adds one)")

    p = add("transcribe", cmd_transcribe, "Transcribe a file and save its Transcript next to it.")
    _option_flags(p)
    p.add_argument("--tidy", action="store_true", help="run the Tidy-up when done")
    p.add_argument("--force", action="store_true", help=force)
    p.add_argument("-y", "--yes", action="store_true", help="replace an existing Transcript without asking")

    add("open", cmd_open, "Open a file in the window (what the After Effects panel's button runs).")
    p = add("gui", cmd_gui, "Open the window (with a file, if given).", media=False)
    p.add_argument("media", nargs="?")
    p = add("show", cmd_show, "Print the Transcript. (word?) is unsure, (word??) very unsure, ! a Marked line.")
    p.add_argument("--marked", action="store_true", help="only Marked lines")
    p.add_argument("--words", action="store_true", help="also every Word with its time and probability")

    p = add("edit", cmd_edit, "Replace a Line's text (empty text deletes the Line).")
    p.add_argument("line")
    p.add_argument("text")
    p = add("split", cmd_split, "Split a Line before word number AT (counting from 0).")
    p.add_argument("line")
    p.add_argument("at", type=int)
    p = add("merge", cmd_merge, "Merge a Line into the Line above it.")
    p.add_argument("line")
    p = add("confirm", cmd_confirm, "Confirm Lines: their unsure marks clear.")
    p.add_argument("lines", nargs="+")
    p = add("script", cmd_script, "Convert the whole transcript (Serbian) to Latin or Cyrillic letters; timing stays.")
    p.add_argument("to", choices=["latin", "cyrillic"])
    p = add("speaker", cmd_speaker, "rename S1 Ana | merge S2 S1 (S2 becomes S1) | assign S1 L4 L5 (S1 or 'new') | "
                                    "gender S1 female|male|none")
    p.add_argument("action", choices=["rename", "merge", "assign", "gender"])
    p.add_argument("args", nargs="+")

    p = add("tidy", cmd_tidy, "Run the Tidy-up: Suggestions for wording and speaker names.")
    p.add_argument("--llm", help="the GGUF model (default: the llm_model setting)")
    p.add_argument("--only", choices=["text", "speakers"])
    p.add_argument("--force", action="store_true", help=force)
    p = add("suggestions", cmd_suggestions, "List Suggestions, or accept / reject them (IDs or 'all').")
    p.add_argument("--accept", nargs="+")
    p.add_argument("--reject", nargs="+")

    p = add("export", cmd_export, "Write outputs next to the file (none given: the ones ticked last time).")
    for k in E.KINDS:
        p.add_argument("--" + k, action="store_true")
    p.add_argument("--all", action="store_true")
    add("captions", cmd_captions, "Write video.captions.json for the Editor panels (also done on every save).")
    p = add("restore", cmd_restore, "List the earlier transcripts of a file (kept each time one is replaced), or bring one back.")
    p.add_argument("name", nargs="?", help="the earlier transcript's name, from the list")
    p = add("style", cmd_style, "Caption styles: list | show [NAME] | set NAME key=value… | delete NAME | "
                                "default NAME | use MEDIA NAME", media=False)
    p.add_argument("action", choices=["list", "show", "set", "delete", "default", "use"])
    p.add_argument("args", nargs="*")
    add("preview", cmd_preview, "Make the Preview copy if the editor can't play the file.")
    p = add("cache", cmd_cache, "Show the cache size, or --clear it.", media=False)
    p.add_argument("--clear", action="store_true")
    p = add("panel", cmd_panel, "install: add the AutoCaption panel to After Effects, or bring it up to date (Windows asks "
                                "for admin rights only when something is copied).", media=False)
    p.add_argument("action", choices=["install"])
    p = add("doctor", cmd_doctor, "Check that everything the app needs is on this PC (changes nothing, loads no model).",
            media=False)
    p.add_argument("--json", action="store_true")
    p = add("mcp", cmd_mcp, "Run as an MCP server for AI clients: stdio, or --http to serve an address on this PC "
                            "(http://127.0.0.1:PORT/mcp?key=…, printed at the start; the open window serves it too).",
            media=False)
    p.add_argument("--http", type=int, nargs="?", const=0, metavar="PORT", help="default: the mcp_port setting, 8765")
    return ap


def main(argv=None):
    for out in (sys.stdout, sys.stderr):
        if out:             # pythonw has no console
            out.reconfigure(encoding="utf-8")
    config.log_crashes()
    args = parser().parse_args(argv)
    # nobody sees a console when the window starts, or when the After Effects panel sends a file (ae/open.vbs)
    unseen = sys.stderr is None or (args.cmd == "open" and args.media.startswith("@"))
    try:
        return args.fn(args, config.load()) or 0
    except KeyboardInterrupt:
        print("\nStopped.", file=sys.stderr)
        return 130
    except Problem as e:
        message = str(e) + (" Run again with --force to go ahead anyway." if e.force else "")
    except EOFError:        # input() with nobody to answer
        message = "This needs a yes and there is nobody to ask. Run again with -y to go ahead."
    except Exception as e:
        if not unseen and not isinstance(e, (OSError, ValueError)):
            raise           # a bug: its traceback says more
        config.log(traceback.format_exc())
        message = (f"{e.strerror}: {e.filename}" if isinstance(e, OSError) and e.filename and e.strerror
                   else str(e) or type(e).__name__)
    finally:
        for w in config.take_warnings():
            print(w, file=sys.stderr)
    if unseen:
        import ctypes
        config.log(message)
        ctypes.windll.user32.MessageBoxW(None, f"AutoCaption couldn't open.\n\n{message}\n\nMore in {config.DATA / 'autocaption.log'}",
                                         "AutoCaption", 0x10010)       # MB_ICONERROR | MB_SETFOREGROUND
    else:
        print(f"\n{message}", file=sys.stderr)
    return 1
