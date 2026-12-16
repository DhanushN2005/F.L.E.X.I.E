"""On-screen marks: a coloured frame around the control Flexie is about to use (Freefall's companion overlay).

One small always-on-top window per mark, drawn by Tkinter (standard library, no new package) on its own thread.
The window is click-through (WS_EX_TRANSPARENT | WS_EX_LAYERED | WS_EX_NOACTIVATE), never takes focus, and is gone
before the action runs, so it neither blocks the click nor appears in the next screenshot. In guide mode the mark
stays a few seconds so the user can see where to click. FLEXIE_UI_OVERLAY=off turns it off.
"""
from __future__ import annotations

import logging
import os
import queue
import threading

logger = logging.getLogger("Flexie.UI")

COLOURS = {"act": "#ff8c1a", "guide": "#22c55e", "dry": "#3b82f6"}
_q: queue.Queue = queue.Queue()
_thread: threading.Thread | None = None
_lock = threading.Lock()


def enabled() -> bool:
    return os.environ.get("FLEXIE_UI_OVERLAY", "on").strip().lower() not in ("0", "off", "false", "no")


def _click_through(hwnd: int) -> None:
    import ctypes
    user32 = ctypes.windll.user32
    gwl_exstyle, ws_ex_layered, ws_ex_transparent, ws_ex_noactivate, ws_ex_toolwindow = -20, 0x80000, 0x20, 0x8000000, 0x80
    style = user32.GetWindowLongW(hwnd, gwl_exstyle)
    user32.SetWindowLongW(hwnd, gwl_exstyle, style | ws_ex_layered | ws_ex_transparent | ws_ex_noactivate | ws_ex_toolwindow)


def _run() -> None:
    import tkinter as tk
    root = tk.Tk()
    root.withdraw()

    def poll():
        try:
            while True:
                rect, kind, seconds, done = _q.get_nowait()
                _draw(root, rect, kind, seconds, done)
        except queue.Empty:
            pass
        root.after(40, poll)

    def _draw(root, rect, kind, seconds, done):
        left, top, right, bottom = rect
        pad = 4
        w, h = max(8, right - left + 2 * pad), max(8, bottom - top + 2 * pad)
        win = tk.Toplevel(root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        key = "#010203"
        win.configure(bg=key)
        win.attributes("-transparentcolor", key)
        win.geometry(f"{w}x{h}+{left - pad}+{top - pad}")
        c = tk.Canvas(win, width=w, height=h, bg=key, highlightthickness=0)
        c.pack()
        c.create_rectangle(2, 2, w - 2, h - 2, outline=COLOURS.get(kind, COLOURS["act"]), width=3)
        win.update_idletasks()
        try:
            _click_through(int(win.wm_frame(), 16))
        except Exception:  # noqa: BLE001
            pass

        def close():
            try:
                win.destroy()
            finally:
                if done is not None:
                    done.set()
        win.after(int(seconds * 1000), close)
    poll()
    root.mainloop()


def show(rect, kind: str = "act", seconds: float = 0.45, wait: bool = True) -> None:
    """Mark ``rect`` (left, top, right, bottom screen pixels) for ``seconds``; with ``wait`` return after it is gone.
    Never raises: the overlay is a courtesy, an action never depends on it."""
    global _thread
    if not enabled() or not rect or rect[2] <= rect[0] or rect[3] <= rect[1]:
        return
    try:
        with _lock:
            if _thread is None or not _thread.is_alive():
                _thread = threading.Thread(target=_run, daemon=True, name="ui-overlay")
                _thread.start()
        done = threading.Event() if wait else None
        _q.put((tuple(int(v) for v in rect), kind, seconds, done))
        if done is not None:
            done.wait(seconds + 1.0)
    except Exception as e:  # noqa: BLE001
        logger.debug("overlay failed: %s", e)
