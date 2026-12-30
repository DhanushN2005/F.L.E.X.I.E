"""Your own mouse and keyboard win: touching them pauses interactive mode, Esc twice stops it.

Listen-only Windows low-level hooks (WH_KEYBOARD_LL / WH_MOUSE_LL), installed only while interactive mode is on.
They never block or change an event, with one exception: your click on the status bar's Stop button (overlay.py), which
must not also land in the app under it. The callbacks only store a timestamp, so they cannot slow your typing. Input Flexie itself sends (pyautogui / SendInput) carries Windows' "injected" flag
and is ignored, so Flexie's own clicks do not pause it.

Hook declarations follow Freefall's act/interrupt_win.py (https://github.com/walidboulanouar/freefall, MIT licence,
Copyright (c) 2026 Freefall contributors); the injected-flag test replaces its own tag.
"""
from __future__ import annotations

import ctypes
import logging
import sys
import threading
import time
from collections.abc import Callable
from ctypes import wintypes

logger = logging.getLogger("Flexie.UI")

WH_KEYBOARD_LL, WH_MOUSE_LL, WM_QUIT = 13, 14, 0x0012
WM_KEYDOWN, WM_SYSKEYDOWN = 0x0100, 0x0104
WM_LBUTTONUP = 0x0202
WM_LBUTTONDOWN, WM_RBUTTONDOWN, WM_MBUTTONDOWN, WM_MOUSEWHEEL = 0x0201, 0x0204, 0x0207, 0x020A
LLKHF_INJECTED, LLMHF_INJECTED = 0x10, 0x01
VK_ESCAPE = 0x1B
ULONG_PTR = ctypes.c_size_t
LRESULT = ctypes.c_ssize_t
PAUSE_SECONDS = 2.0            # a real click / key / scroll pauses actions this long
ESC_TWICE_SECONDS = 1.0


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("pt", wintypes.POINT), ("mouseData", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class Watcher:
    """Tracks the user's own input. ``busy()`` while they are using the PC; ``on_stop`` after Esc twice."""

    def __init__(self, on_stop: Callable[[], None] | None = None):
        self.on_stop = on_stop
        self.last_user_input = 0.0
        self._last_esc = 0.0
        self._stop_held = False
        self._thread: threading.Thread | None = None
        self._tid: int | None = None
        self._ready = threading.Event()
        self.error = ""

    # ---- pure logic (tested without hooks)
    def key(self, vk: int, injected: bool) -> None:
        if injected:
            return
        now = time.monotonic()
        self.last_user_input = now
        if vk == VK_ESCAPE:
            if now - self._last_esc <= ESC_TWICE_SECONDS and self.on_stop:
                self._last_esc = 0.0
                threading.Thread(target=self.on_stop, daemon=True, name="ui-esc-stop").start()
            else:
                self._last_esc = now

    def mouse(self, injected: bool) -> None:
        if not injected:
            self.last_user_input = time.monotonic()

    def stop_click(self, down: bool, x: int, y: int, injected: bool) -> bool:
        """The user's own left click on the Stop button: stop the task and keep the click (and its release) from the
        app below. Flexie's own clicks are injected and pass through."""
        if injected:
            return False
        if not down:
            held, self._stop_held = self._stop_held, False
            return held
        from core.ui import overlay
        if not self.on_stop or not overlay.on_stop_button(x, y):
            return False
        self._stop_held = True
        threading.Thread(target=self.on_stop, daemon=True, name="ui-stop-button").start()
        return True

    def busy(self) -> bool:
        return time.monotonic() - self.last_user_input < PAUSE_SECONDS

    # ---- hooks
    def start(self) -> bool:
        if sys.platform != "win32":
            self.error = "not Windows"
            return False
        if self._thread and self._thread.is_alive():
            return True
        self._ready.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name="ui-input-watch")
        self._thread.start()
        self._ready.wait(3)
        return not self.error

    def stop(self) -> None:
        if self._tid:
            ctypes.WinDLL("user32").PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(2)
        self._tid = None

    def _run(self) -> None:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        hookproc = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        user32.SetWindowsHookExW.argtypes = [ctypes.c_int, hookproc, wintypes.HINSTANCE, wintypes.DWORD]
        user32.SetWindowsHookExW.restype = wintypes.HANDLE
        user32.CallNextHookEx.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
        user32.CallNextHookEx.restype = LRESULT
        user32.UnhookWindowsHookEx.argtypes = [wintypes.HANDLE]
        user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        user32.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT,
                                        wintypes.UINT]
        kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        kernel32.GetModuleHandleW.restype = wintypes.HANDLE
        msg = wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)     # create the queue before anyone posts WM_QUIT

        def kb(n, wparam, lparam):
            if n >= 0 and wparam in (WM_KEYDOWN, WM_SYSKEYDOWN):
                try:
                    info = KBDLLHOOKSTRUCT.from_address(lparam)
                    self.key(int(info.vkCode), bool(info.flags & LLKHF_INJECTED))
                except Exception:  # noqa: BLE001
                    pass
            return user32.CallNextHookEx(None, n, wparam, lparam)

        def ms(n, wparam, lparam):
            if n >= 0 and wparam in (WM_LBUTTONDOWN, WM_LBUTTONUP, WM_RBUTTONDOWN, WM_MBUTTONDOWN, WM_MOUSEWHEEL):
                try:
                    info = MSLLHOOKSTRUCT.from_address(lparam)
                    injected = bool(info.flags & LLMHF_INJECTED)
                    if wparam in (WM_LBUTTONDOWN, WM_LBUTTONUP) and self.stop_click(
                            wparam == WM_LBUTTONDOWN, info.pt.x, info.pt.y, injected):
                        return 1
                    if wparam != WM_LBUTTONUP:
                        self.mouse(injected)
                except Exception:  # noqa: BLE001
                    pass
            return user32.CallNextHookEx(None, n, wparam, lparam)

        kb_ref, ms_ref = hookproc(kb), hookproc(ms)          # kept alive in this frame until unhooked
        hmod = kernel32.GetModuleHandleW(None)
        hk = user32.SetWindowsHookExW(WH_KEYBOARD_LL, kb_ref, hmod, 0)
        hm = user32.SetWindowsHookExW(WH_MOUSE_LL, ms_ref, hmod, 0)
        if not hk or not hm:
            self.error = f"could not install input hooks (Windows error {ctypes.get_last_error()})"
            for h in (hk, hm):
                if h:
                    user32.UnhookWindowsHookEx(h)
            self._ready.set()
            return
        self._tid = int(kernel32.GetCurrentThreadId())
        self._ready.set()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                pass
        finally:
            user32.UnhookWindowsHookEx(hk)
            user32.UnhookWindowsHookEx(hm)
