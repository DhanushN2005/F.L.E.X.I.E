"""Notepad, tracked by its own text. ``BACKEND`` is the real desktop; tests and the eval sandbox put a fake one there.

Windows 11 Notepad shares one process and often one window between tabs, so neither says which tab is Flexie's. The text does:
Flexie only writes into a document it opened and found empty, reads it back, and closes it without asking only while the text
is still exactly what it wrote.
"""
from __future__ import annotations

import ctypes
import logging
import os
import subprocess
import time
from dataclasses import dataclass

logger = logging.getLogger("Flexie.Tasks.Desk")


@dataclass
class Doc:
    hwnd: int
    text: str = ""                      # what Flexie put there; "" = still empty


def same(a: str, b: str) -> bool:
    """Equal apart from line-ending style and trailing blanks (Notepad normalises those)."""
    def lines(t):
        return [x.rstrip() for x in (t or "").replace("\r\n", "\n").replace("\r", "\n").replace("\ufeff", "").strip().split("\n")]
    return lines(a) == lines(b)


class RealDesk:
    """Windows UI Automation. Every method raises RuntimeError with a sentence for the user when it cannot be sure."""

    def _windows(self) -> dict[int, str]:
        from core.ui import uia
        return {w.hwnd: w.title for w in uia.list_windows(60) if w.process.lower() == "notepad.exe"}

    @staticmethod
    def _editor(hwnd: int):
        from core.ui import uia
        snap = uia.snapshot(hwnd)
        boxes = [e for e in snap.elements if e.role in ("document", "edit") and not e.password]
        if not boxes:
            raise RuntimeError("I can't see Notepad's text area")
        return snap, max(boxes, key=lambda e: (e.rect[2] - e.rect[0]) * (e.rect[3] - e.rect[1]))

    def read(self, hwnd: int, limit: int = 200_000) -> str:
        from core.ui import uia
        _snap, box = self._editor(hwnd)
        try:
            pattern = box.com.GetCurrentPattern(10014)                    # TextPattern: line breaks kept
            if pattern:
                return pattern.QueryInterface(uia._gen().IUIAutomationTextPattern).DocumentRange.GetText(limit) or ""
        except Exception as e:  # noqa: BLE001 - classic Notepad has only a value
            logger.debug("text pattern: %s", e)
        value = box.com.GetCurrentPropertyValue(uia.PROPS["value"])
        if not isinstance(value, str):
            raise RuntimeError("I can't read Notepad's text")
        return value

    def open(self) -> Doc:
        before = self._windows()
        exe = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "notepad.exe")
        subprocess.Popen([exe], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        end, asked_tab = time.monotonic() + 12, False
        while time.monotonic() < end:
            time.sleep(0.25)
            now = self._windows()
            new = [h for h in now if h not in before] or [h for h in now if before.get(h) != now[h]]
            for h in new:
                try:
                    if not self.read(h).strip():
                        return Doc(h)
                except Exception as e:  # noqa: BLE001 - still drawing itself
                    logger.debug("notepad not ready: %s", e)
                    continue
                if not asked_tab:                                         # it came back with an old note: take a new tab
                    asked_tab = True
                    self._new_tab(h)
                    before = dict(now)
        raise RuntimeError("Notepad did not open an empty page")

    def _new_tab(self, hwnd: int) -> None:
        from core.ui import uia
        snap = uia.snapshot(hwnd)
        add = next((e for e in snap.elements if e.role == "button" and (e.automation_id == "AddButton" or "new tab" in e.name.lower())),
                   None)
        if add is not None:
            uia.act(snap, add.id, "press", pointer=False)

    def write(self, doc: Doc, text: str) -> None:
        from core.ui import uia
        if not same(self.read(doc.hwnd), doc.text):
            raise RuntimeError("the text in Notepad changed since I opened it, so I left it alone")
        new = (doc.text + "\n\n" + text) if doc.text else text
        snap, box = self._editor(doc.hwnd)
        pattern = uia._pattern(box, uia.P_VALUE, "IUIAutomationValuePattern")
        if pattern is not None and not pattern.CurrentIsReadOnly:
            pattern.SetValue(new.replace("\n", "\r\n"))
        else:                                                            # Windows 11's editor: paste into exactly this window
            self._paste(doc.hwnd, box, ("\n\n" + text) if doc.text else text)
        for _ in range(12):
            time.sleep(0.15)
            if same(self.read(doc.hwnd), new):
                doc.text = new
                return
        raise RuntimeError("Notepad does not show the whole text I put in")

    @staticmethod
    def _paste(hwnd: int, box, text: str) -> None:
        import pyautogui

        from core.ui import uia
        from engines.system import SystemCtrl
        old = SystemCtrl.get_clipboard()
        SystemCtrl.set_clipboard(text.replace("\n", "\r\n"))
        try:
            uia.bring_to_front(uia.Window(hwnd, "", "notepad.exe"))
            box.com.SetFocus()
            time.sleep(0.15)
            if ctypes.windll.user32.GetForegroundWindow() != hwnd:       # never paste into whatever else is in front
                raise RuntimeError("another window came to the front, so I did not paste")
            pyautogui.hotkey("ctrl", "end")
            pyautogui.hotkey("ctrl", "v")
            time.sleep(0.3)
        finally:
            if isinstance(old, str) and old:
                SystemCtrl.set_clipboard(old)

    def is_ours(self, doc: Doc) -> bool | None:
        """True: the text is exactly what Flexie wrote. False: changed. None: gone or unreadable."""
        try:
            if not ctypes.windll.user32.IsWindow(doc.hwnd):
                return None
            return same(self.read(doc.hwnd), doc.text)
        except Exception as e:  # noqa: BLE001
            logger.debug("notepad unreadable: %s", e)
            return None

    def close(self, doc: Doc) -> None:
        """Close Flexie's own tab. Its text is emptied first, so Notepad has nothing unsaved to ask about or restore later."""
        from core.ui import uia
        if self.is_ours(doc) is not True:
            raise RuntimeError("that Notepad page changed, so I left it open")
        snap, box = self._editor(doc.hwnd)
        if doc.text:
            pattern = uia._pattern(box, uia.P_VALUE, "IUIAutomationValuePattern")
            if pattern is not None and not pattern.CurrentIsReadOnly:
                pattern.SetValue("")
            else:
                import pyautogui
                uia.bring_to_front(uia.Window(doc.hwnd, "", "notepad.exe"))
                box.com.SetFocus()
                time.sleep(0.15)
                if ctypes.windll.user32.GetForegroundWindow() != doc.hwnd or self.is_ours(doc) is not True:
                    raise RuntimeError("another window came to the front, so I left Notepad open")
                pyautogui.hotkey("ctrl", "a")
                pyautogui.press("delete")
                time.sleep(0.2)
            if self.read(doc.hwnd).strip():
                raise RuntimeError("I could not clear my text from Notepad, so I left it open")
            doc.text = ""
        snap = uia.snapshot(doc.hwnd)
        tabs = [e for e in snap.elements if e.role == "tabitem"]
        if len(tabs) > 1:                                                # the user's other notes stay open
            current = next((t for t in tabs if "selected" in t.state), None)
            closers = [e for e in snap.elements if e.role == "button" and "close" in e.name.lower() and "tab" in e.name.lower()
                       and current is not None and current.rect[0] <= e.center[0] <= current.rect[2]]
            if not closers:
                raise RuntimeError("I emptied my page but could not close its tab")
            uia.act(snap, closers[0].id, "press", pointer=False)
            return
        uia.window_action(doc.hwnd, "close")
        for _ in range(20):
            time.sleep(0.1)
            if not ctypes.windll.user32.IsWindowVisible(doc.hwnd):
                return
        raise RuntimeError("Notepad did not close")


class FakeDesk:
    """In-memory Notepad for tests and the eval sandbox. ``record(kind, detail)`` sees every action."""

    def __init__(self, record=None):
        self.docs: dict[int, str] = {}
        self.record = record or (lambda kind, detail="": None)

    def read(self, hwnd, limit=0):
        if hwnd not in self.docs:
            raise RuntimeError("Notepad is closed")
        return self.docs[hwnd]

    def open(self) -> Doc:
        hwnd = max(self.docs, default=100) + 1
        self.docs[hwnd] = ""
        self.record("notepad.open", str(hwnd))
        return Doc(hwnd)

    def write(self, doc, text):
        if not same(self.read(doc.hwnd), doc.text):
            raise RuntimeError("the text in Notepad changed since I opened it, so I left it alone")
        doc.text = self.docs[doc.hwnd] = (doc.text + "\n\n" + text) if doc.text else text
        self.record("notepad.write", text[:120].replace("\n", " "))

    def is_ours(self, doc):
        return same(self.docs[doc.hwnd], doc.text) if doc.hwnd in self.docs else None

    def close(self, doc):
        if self.is_ours(doc) is not True:
            raise RuntimeError("that Notepad page changed, so I left it open")
        del self.docs[doc.hwnd]
        self.record("notepad.close", str(doc.hwnd))


BACKEND = RealDesk()
