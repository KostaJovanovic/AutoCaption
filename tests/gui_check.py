"""Drives the real AutoCaption window through its main paths and saves screenshots of the actual window to
cache/gui/. Not a unit test: it opens a window, plays the sample, transcribes it (uses the GPU) and edits it.
Run: py -3.14 tests/gui_check.py [--no-transcribe] [--tidy]   (from the app folder; needs cache/sample/talk.mp4)"""
import ctypes
import json
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))
from autocaption import config, gui  # noqa: E402

OUT = APP / "cache" / "gui"
MEDIA = APP / "cache" / "sample" / "talk.mp4"
LOG = []


def screenshot(hwnd, name):
    """PrintWindow with PW_RENDERFULLCONTENT: the window's real pixels, WebView2 included."""
    u, g = ctypes.windll.user32, ctypes.windll.gdi32
    r = wintypes.RECT()
    u.GetWindowRect(hwnd, ctypes.byref(r))
    w, h = r.right - r.left, r.bottom - r.top
    hdc = u.GetWindowDC(hwnd)
    mdc = g.CreateCompatibleDC(hdc)
    bmp = g.CreateCompatibleBitmap(hdc, w, h)
    g.SelectObject(mdc, bmp)
    u.PrintWindow(hwnd, mdc, 2)

    class BIH(ctypes.Structure):
        _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32), ("biHeight", ctypes.c_int32),
                    ("biPlanes", ctypes.c_uint16), ("biBitCount", ctypes.c_uint16), ("biCompression", ctypes.c_uint32),
                    ("biSizeImage", ctypes.c_uint32), ("a", ctypes.c_int32), ("b", ctypes.c_int32),
                    ("c", ctypes.c_uint32), ("d", ctypes.c_uint32)]
    bih = BIH(ctypes.sizeof(BIH), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
    buf = ctypes.create_string_buffer(w * h * 4)
    g.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bih), 0)
    g.DeleteObject(bmp)
    g.DeleteDC(mdc)
    u.ReleaseDC(hwnd, hdc)
    raw = OUT / f"{name}.bgra"
    raw.write_bytes(buf.raw)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{w}x{h}", "-i", str(raw),
                    str(OUT / f"{name}.png")], check=True)
    raw.unlink()


def desktop(hwnd, name):
    """The screen around the window as it really looks (frame, corners, shadow), unlike PrintWindow."""
    u = ctypes.windll.user32
    u.SetForegroundWindow(hwnd)
    time.sleep(0.5)
    r = wintypes.RECT()
    u.GetWindowRect(hwnd, ctypes.byref(r))
    x, y = max(r.left - 24, 0), max(r.top - 24, 0)
    w, h = min(r.right + 24, u.GetSystemMetrics(0)) - x, min(r.bottom + 24, u.GetSystemMetrics(1)) - y
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "gdigrab", "-offset_x", str(x), "-offset_y", str(y),
                    "-video_size", f"{w}x{h}", "-i", "desktop", "-frames:v", "1", str(OUT / f"{name}.png")], check=True)
    LOG.append(name)


def window_controls(w, js, hwnd, shot):
    """The custom title bar, with the real mouse: drag the bar, double-click it, drag the right edge, the buttons."""
    u = ctypes.windll.user32

    def rect():
        r = wintypes.RECT()
        u.GetWindowRect(hwnd, ctypes.byref(r))
        return r.left, r.top, r.right, r.bottom

    def press(x, y, dx=0, dy=0, activate=True):
        if activate:
            u.SetForegroundWindow(hwnd)
        u.SetCursorPos(x, y)
        time.sleep(0.15)
        u.mouse_event(2, 0, 0, 0, 0)            # left down
        time.sleep(0.3)
        for i in range(1, 11):
            u.SetCursorPos(x + dx * i // 10, y + dy * i // 10)
            time.sleep(0.03)
        u.mouse_event(4, 0, 0, 0, 0)            # left up
        time.sleep(0.6)

    l, t, r, b = rect()
    bar = (l + 560, t + 26)                     # empty part of the top bar
    u.SetForegroundWindow(u.GetShellWindow())   # drag it while another window is in front, as users do
    time.sleep(0.5)
    LOG.append(f"window in front before drag: {u.GetForegroundWindow() == hwnd}")
    press(*bar, 60, 40, activate=False)
    l2, t2, r2, b2 = rect()
    LOG.append(f"drag bar moved by {l2 - l},{t2 - t} (want 60,40); size kept: {(r2 - l2, b2 - t2) == (r - l, b - t)}")
    l, t, r, b = rect()
    press(r - 2, t + 400, 80, 0)
    l2, t2, r2, b2 = rect()
    LOG.append(f"right edge widened by {r2 - r} (want 80)")
    press(l2 + 600, t2 + 1, 0, -40)
    l2, t2, r2, b2 = rect()
    LOG.append(f"top edge raised by {b2 - t2 - (b - t)} (want 40)")
    desktop(hwnd, "12-on-screen")
    bar = (l2 + 560, t2 + 26)
    for _ in range(2):
        u.SetCursorPos(*bar)
        u.mouse_event(2, 0, 0, 0, 0); u.mouse_event(4, 0, 0, 0, 0)
        time.sleep(0.05)
    time.sleep(0.8)
    wa = wintypes.RECT()
    u.SystemParametersInfoW(0x30, 0, ctypes.byref(wa), 0)   # SPI_GETWORKAREA
    work = (wa.left, wa.top, wa.right, wa.bottom)
    page = js("document.documentElement.classList.contains('maxed')")
    LOG.append(f"double-click maximised: {bool(u.IsZoomed(hwnd))}, fills work area not taskbar: "
               f"{rect() == work} {rect()} vs {work}, page knows: {page}")
    shot("10-maximized", 0.6)
    js("$('#w-max').click()")
    time.sleep(0.8)
    LOG.append(f"restore button: {not u.IsZoomed(hwnd)}, back to {rect()} (was {(l2, t2, r2, b2)})")
    js("$('#w-min').click()")
    time.sleep(0.8)
    LOG.append(f"minimise button: {bool(u.IsIconic(hwnd))}")
    u.ShowWindow(hwnd, 9)                       # as a taskbar click does
    time.sleep(0.8)
    LOG.append(f"back from minimised: {rect()}")
    shot("11-restored", 0.3)


def scenario(api, transcribe):
    w = api._window
    js = w.evaluate_js
    hwnd = w.native.Handle.ToInt64()

    def shot(name, wait=1.2):
        time.sleep(wait)
        screenshot(hwnd, name)
        LOG.append(name)

    def until(cond, secs=600):
        end = time.time() + secs
        while time.time() < end:
            if js(cond):
                return True
            time.sleep(0.5)
        raise TimeoutError(cond)

    try:
        until("typeof S === 'object' && !!S.init", 30)
        js("applyTheme('light')")
        shot("1-start")
        js(f"AC.event('open', {json.dumps(str(MEDIA))})")
        until("!!(S.file && S.view)", 30)
        time.sleep(3)
        LOG.append("player: " + js("JSON.stringify({src: player.src, err: player.error && [player.error.code, player.error.message], "
                                   "ns: player.networkState, rs: player.readyState})"))
        until("player.readyState >= 2", 30)
        js("seek(9.2); setPlaying(true)")
        shot("2-editor-playing", 1.0)
        js("setPlaying(false)")
        LOG.append("word highlighted: " + str(js("document.querySelector('.w.on')?.textContent || null")))
        js("openPanel('p-style')")
        shot("3-style", 2.0)
        js("closePanels(); openPanel('p-export')")
        shot("4-export")
        js("closePanels(); openPanel('p-set')")
        shot("5-settings", 1.5)
        js("closePanels(); openPanel('p-tr')")
        shot("6-transcribe-panel")
        if transcribe:
            js("$('#tr-start').click()")
            until("S.live.length >= 3", 180)
            shot("7-transcribing", 0.3)
            until("S.phase === 'idle' && !!S.view", 600)
            LOG.append(f"lines after transcribing: {js('S.view.lines.length')}")
        # edit: retype a line, check it saved, undo it (blur only commits while the window has focus)
        ctypes.windll.user32.SetForegroundWindow(hwnd)
        first = js("S.view.lines[0].id")
        js(f"(() => {{ const t = document.querySelector('.line[data-id=\"{first}\"] .text'); t.focus(); "
           f"t.innerText = 'Welcome back to our show.'; t.dispatchEvent(new Event('input', {{bubbles: true}})); t.blur(); }})()")
        until(f"S.view.lines[0].words.map(w => w[0]).join(' ') === 'Welcome back to our show.'", 10)
        from autocaption import transcript as T
        LOG.append("edit saved: " + str(T.text(T.load(MEDIA)["lines"][0]) == "Welcome back to our show."))
        js("$('#e-undo').click()")
        until("S.view.lines[0].words.map(w => w[0]).join(' ') === 'Welcome back to the show.'", 10)
        LOG.append("undo ok")
        if "--tidy" in sys.argv:
            js("$('#b-tidy').click()")
            until("S.phase === 'tidy'", 10)
            shot("14-tidying", 2.0)
            until("S.phase === 'idle' && S.view.suggestions.length > 0", 600)
            LOG.append("suggestions: " + js("JSON.stringify(S.view.suggestions.map(x => x.name || x.diff || x.text))"))
            shot("15-suggestions", 0.8)
            js("$('#s-all').click()")
            until("S.view.suggestions.length === 0", 20)
            LOG.append("speakers after accepting: " + js("JSON.stringify(S.view.speakers.map(x => x.name))"))
        window_controls(w, js, hwnd, shot)
        js("applyTheme('dark')")
        shot("8-dark")
        desktop(hwnd, "13-dark-on-screen")
        js("openPanel('p-style')")
        shot("9-style-dark", 2.0)
    except Exception as e:
        LOG.append(f"FAILED: {type(e).__name__}: {e}")
        try:
            shot("x-failure", 0.2)
        except Exception:
            pass
    finally:
        js("applyTheme('auto')")
        api.win_close(True)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    s = config.load()
    theme = s["theme"]
    orig = gui.Api.init

    def init(self):           # start the scenario once the page has asked for its data the first time
        out = orig(self)
        if not getattr(self, "_started", False):
            self._started = True
            threading.Thread(target=scenario, args=(self, "--no-transcribe" not in sys.argv), daemon=True).start()
        return out
    gui.Api.init = init
    if "--tidy" in sys.argv:          # the small model fits next to other work on the GPU; settings stay as they are
        from autocaption import tidy
        suggest = tidy.suggest
        tidy.suggest = lambda t, model=None, *a, **k: suggest(t, model or "gemma-4-E4B-it-qat-UD-Q4_K_XL.gguf", *a, **k)
    gui.main()
    s = config.load()
    s["theme"] = theme
    config.save(s)
    print("\n".join(LOG))


if __name__ == "__main__":
    main()
