"""On-screen marks and the status bar (Freefall's companion overlay, OpenSkydive's overlay and stop button).

Marks: a frame, circle, underline or arrow on the control Flexie is about to use or, in guide mode, wants to show,
with an optional short label and step number. Status bar: one line at the top of the screen with the current step and a
Stop button while an on-screen task runs.

Everything is drawn by Tkinter (standard library, no new package) on one thread. Every window is click-through
(WS_EX_TRANSPARENT | WS_EX_LAYERED | WS_EX_NOACTIVATE), never takes focus, and is left out of screenshots
(WDA_EXCLUDEFROMCAPTURE), so it can neither block a click nor confuse the AI. The Stop button works through the input
watcher (core/ui/watch.py): it sees the user's real click there, so a click of Flexie's own can never press it.
FLEXIE_UI_OVERLAY=off turns all of it off, FLEXIE_UI_BAR=off only the bar. Never raises: an action never depends on it.
"""
from __future__ import annotations

import logging
import math
import os
import queue
import threading

logger = logging.getLogger("Flexie.UI")

COLOURS = {"act": "#ff8c1a", "guide": "#22c55e", "dry": "#3b82f6"}
SHAPES = ("frame", "circle", "arrow", "underline")
LABEL_CHARS = 60
KEY = "#010203"                         # the transparent colour
ARROW = 70                              # length of a guide arrow in pixels
_q: queue.Queue = queue.Queue()
_thread: threading.Thread | None = None
_lock = threading.Lock()


def _env_on(name: str) -> bool:
    return os.environ.get(name, "on").strip().lower() not in ("0", "off", "false", "no")


def enabled() -> bool:
    return _env_on("FLEXIE_UI_OVERLAY")


def _style_window(win) -> None:
    """Click-through, no focus, not in the taskbar, not in screenshots."""
    import ctypes
    from ctypes import wintypes
    win.update_idletasks()
    user32 = ctypes.windll.user32
    hwnd = int(win.wm_frame(), 16)
    gwl_exstyle, layered, transparent, noactivate, toolwindow = -20, 0x80000, 0x20, 0x8000000, 0x80
    style = user32.GetWindowLongW(hwnd, gwl_exstyle)
    user32.SetWindowLongW(hwnd, gwl_exstyle, style | layered | transparent | noactivate | toolwindow)
    user32.SetWindowDisplayAffinity(wintypes.HWND(hwnd), 0x11)      # WDA_EXCLUDEFROMCAPTURE (Windows 10 2004+)


# ------------------------------------------------------------------------------------------------ geometry (pure)
def plan(rect, shape: str = "frame", label: str = "", step: int = 0, screen: tuple[int, int] = (1920, 1080)) -> dict:
    """What to draw for a mark: {"box": (left, top, width, height), "items": [...]} with item coordinates inside the
    box. The label sits below the control, or above it when there is no room, and always stays on the screen."""
    left, top, right, bottom = (int(v) for v in rect)
    pad = 6
    text = (f"{step}. " if step else "") + " ".join((label or "").split())[:LABEL_CHARS]
    text = text.strip()
    text_w, text_h = (len(text) * 9 + 20, 28) if text else (0, 0)
    x0, y0, x1, y1 = left - pad, top - pad, right + pad, bottom + pad
    items: list[dict] = []
    if shape == "circle":
        # an ellipse around the rectangle's corners, not one cut into it
        gx, gy = (x1 - x0) * (math.sqrt(2) - 1) / 2, (y1 - y0) * (math.sqrt(2) - 1) / 2
        x0, y0, x1, y1 = int(x0 - gx), int(y0 - gy), int(x1 + gx), int(y1 + gy)
        items.append({"kind": "oval", "at": (x0, y0, x1, y1)})
    elif shape == "underline":
        items.append({"kind": "line", "at": (x0, y1, x1, y1)})
    elif shape == "arrow":
        # from the side with room, pointing at the control's edge
        cy = (top + bottom) // 2
        if left - ARROW >= 0:
            a = (left - ARROW, max(4, cy - ARROW // 2), left - 2, cy)
        elif right + ARROW <= screen[0]:
            a = (right + ARROW, max(4, cy - ARROW // 2), right + 2, cy)
        else:
            a = ((left + right) // 2, max(4, top - ARROW), (left + right) // 2, top - 2)
        items.append({"kind": "arrow", "at": a})
        x0, y0, x1, y1 = (min(x0, a[0] - 8, a[2]), min(y0, a[1] - 8), max(x1, a[0] + 8, a[2]), y1)
    else:
        items.append({"kind": "rect", "at": (x0, y0, x1, y1)})
    if text:
        tx = max(4, min(left, screen[0] - text_w - 4))
        below = y1 + 4
        ty = below if below + text_h <= screen[1] else max(4, y0 - text_h - 4)
        items.append({"kind": "label", "at": (tx, ty, tx + text_w, ty + text_h), "text": text})
        x0, y0, x1, y1 = min(x0, tx), min(y0, ty), max(x1, tx + text_w), max(y1, ty + text_h)
    x0, y0, x1, y1 = x0 - 3, y0 - 3, x1 + 3, y1 + 3
    for it in items:
        a = it["at"]
        it["at"] = (a[0] - x0, a[1] - y0, a[2] - x0, a[3] - y0)
    return {"box": (x0, y0, x1 - x0, y1 - y0), "items": items}


BAR_W, BAR_H, STOP_W = 460, 36, 76
_bar = {"text": "", "stop": False, "rect": None}          # rect: the Stop button on screen while it is shown


def bar_rects(screen_w: int) -> tuple[tuple[int, int, int, int], tuple[int, int, int, int]]:
    """(bar, stop button) as left, top, right, bottom on a screen this wide."""
    left = max(0, (screen_w - BAR_W) // 2)
    bar = (left, 6, left + BAR_W, 6 + BAR_H)
    return bar, (bar[2] - STOP_W, bar[1], bar[2], bar[3])


def on_stop_button(x: int, y: int) -> bool:
    """Is screen point (x, y) on the visible Stop button? Called from the mouse hook: only compares numbers."""
    r = _bar["rect"]
    return bool(r and r[0] <= x < r[2] and r[1] <= y < r[3])


# ------------------------------------------------------------------------------------------------ the drawing thread
def _toplevel(root, box, bg: str):
    import tkinter as tk
    win = tk.Toplevel(root)
    win.overrideredirect(True)
    win.attributes("-topmost", True)
    win.configure(bg=bg)
    win.geometry(f"{box[2]}x{box[3]}+{box[0]}+{box[1]}")
    c = tk.Canvas(win, width=box[2], height=box[3], bg=bg, highlightthickness=0)
    c.pack()
    return win, c


def _run() -> None:
    import tkinter as tk
    root = tk.Tk()
    root.withdraw()
    bar: dict = {}

    def poll():
        try:
            while True:
                job = _q.get_nowait()
                try:
                    job(root, bar)
                except Exception as e:  # noqa: BLE001 - one bad mark must not end the thread
                    logger.debug("overlay job failed: %s", e)
        except queue.Empty:
            pass
        root.after(40, poll)
    poll()
    root.mainloop()


def _draw_mark(root, rect, kind, seconds, done, shape, label, step) -> None:
    try:
        p = plan(rect, shape, label, step, (root.winfo_screenwidth(), root.winfo_screenheight()))
        win, c = _toplevel(root, p["box"], KEY)
        win.attributes("-transparentcolor", KEY)
        colour = COLOURS.get(kind, COLOURS["act"])
        for it in p["items"]:
            a = it["at"]
            if it["kind"] == "rect":
                c.create_rectangle(*a, outline=colour, width=3)
            elif it["kind"] == "oval":
                c.create_oval(*a, outline=colour, width=3)
            elif it["kind"] == "line":
                c.create_line(*a, fill=colour, width=4)
            elif it["kind"] == "arrow":
                c.create_line(*a, fill=colour, width=5, arrow="last", arrowshape=(18, 22, 8))
            else:
                c.create_rectangle(*a, fill="#111827", outline=colour, width=2)
                c.create_text((a[0] + a[2]) // 2, (a[1] + a[3]) // 2, text=it["text"], fill="#ffffff",
                              font=("Segoe UI", -15, "bold"))
        try:
            _style_window(win)
        except Exception:  # noqa: BLE001
            pass
    except Exception:
        if done is not None:
            done.set()
        raise

    def close():
        try:
            win.destroy()
        finally:
            if done is not None:
                done.set()
    win.after(int(seconds * 1000), close)


def _draw_bar(root, bar: dict) -> None:
    text, with_stop = _bar["text"], _bar["stop"]
    if not text:
        _bar["rect"] = None
        if bar:
            bar.pop("win").destroy()
            bar.clear()
        return
    box, stop = bar_rects(root.winfo_screenwidth())
    if not bar:
        win, c = _toplevel(root, (box[0], box[1], BAR_W, BAR_H), "#111827")
        win.attributes("-alpha", 0.94)
        c.create_oval(12, 13, 22, 23, fill=COLOURS["act"], outline="")
        bar.update(win=win, canvas=c, line=c.create_text(32, BAR_H // 2, anchor="w", fill="#ffffff",
                                                         font=("Segoe UI", -14)))
        if with_stop:
            c.create_rectangle(BAR_W - STOP_W, 0, BAR_W, BAR_H, fill="#dc2626", outline="")
            c.create_text(BAR_W - STOP_W // 2, BAR_H // 2, text="Stop", fill="#ffffff", font=("Segoe UI", -14, "bold"))
        try:
            _style_window(win)
        except Exception:  # noqa: BLE001
            pass
    room = (BAR_W - 44 - (STOP_W if with_stop else 0)) // 7
    bar["canvas"].itemconfigure(bar["line"], text=text if len(text) <= room else text[:room - 1] + "…")
    _bar["rect"] = stop if with_stop else None


def _post(job) -> None:
    global _thread
    with _lock:
        if _thread is None or not _thread.is_alive():
            _thread = threading.Thread(target=_run, daemon=True, name="ui-overlay")
            _thread.start()
    _q.put(job)


# ------------------------------------------------------------------------------------------------ what the rest calls
def show(rect, kind: str = "act", seconds: float = 0.45, wait: bool = True, shape: str = "frame", label: str = "",
         step: int = 0) -> None:
    """Mark ``rect`` (left, top, right, bottom screen pixels) for ``seconds``; with ``wait`` return after it is gone."""
    if not enabled() or not rect or rect[2] <= rect[0] or rect[3] <= rect[1]:
        return
    try:
        done = threading.Event() if wait else None
        r = tuple(int(v) for v in rect)
        _post(lambda root, _bar_state: _draw_mark(root, r, kind, seconds, done, shape, label, step))
        if done is not None:
            done.wait(seconds + 1.0)
    except Exception as e:  # noqa: BLE001
        logger.debug("overlay failed: %s", e)


def status(text: str, stop: bool = False) -> None:
    """Show ``text`` in the status bar ('' hides it). ``stop``: with a Stop button (needs the input watcher)."""
    text = " ".join((text or "").split())
    if text and not (enabled() and _env_on("FLEXIE_UI_BAR")):
        return
    if not text and not _bar["text"]:
        return
    _bar.update(text=text, stop=stop)
    if not text:
        _bar["rect"] = None                              # the button is dead at once, before the window is gone
    try:
        _post(_draw_bar)
    except Exception as e:  # noqa: BLE001
        logger.debug("status bar failed: %s", e)
