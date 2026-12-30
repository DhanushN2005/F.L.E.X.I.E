"""What interactive mode sees: a fresh screen frame each step, and whether an action changed the screen.

Ported from Freefall's capture design (https://github.com/walidboulanouar/freefall, src/freefall/capture/gate.py and
brain/prompt.py; MIT licence, Copyright (c) 2026 Freefall contributors):

* Frame: the primary screen downscaled so its long edge is at most MAX_EDGE (1280) pixels, JPEG quality 70, written
  to a temporary file the agent's vision call reads and deletes. Coordinates the model gives are pixels of THIS
  frame; ``to_screen`` maps them back to real screen pixels.
* Change gate: a 96x60 grey thumbnail; the mean absolute difference of two thumbnails (0..255) says whether the
  screen changed. Freefall keeps a frame when the score is >= 1.5. Flexie uses it after every action, so the agent
  is told "the screen changed" or "nothing visibly changed" (a click that did nothing is caught at once).
"""
from __future__ import annotations

import os
import tempfile
import time
from dataclasses import dataclass

MAX_EDGE = 1280
JPEG_QUALITY = 70
THUMB = (96, 60)
CHANGE_THRESHOLD = 1.5


@dataclass
class Frame:
    path: str                    # JPEG file for the vision call ('' after it was deleted)
    width: int                   # frame pixels (what the model sees)
    height: int
    screen_w: int                # real screen pixels
    screen_h: int
    thumb: object                # grey thumbnail for the change gate
    t: float
    grey: object = None          # the frame in grey, for "did the spot I click change?" (roi_changed)

    @property
    def scale(self) -> float:
        return self.screen_w / max(1, self.width)

    def to_screen(self, x: float, y: float) -> tuple[int, int]:
        return int(round(x * self.screen_w / max(1, self.width))), int(round(y * self.screen_h / max(1, self.height)))

    def to_frame(self, x: float, y: float) -> tuple[int, int]:
        return int(round(x * self.width / max(1, self.screen_w))), int(round(y * self.height / max(1, self.screen_h)))

    def discard(self) -> None:
        if self.path:
            try:
                os.remove(self.path)
            except OSError:
                pass
            self.path = ""


def fit_size(width: int, height: int, max_edge: int = MAX_EDGE) -> tuple[int, int]:
    long_edge = max(width, height)
    if long_edge <= max_edge:
        return width, height
    s = max_edge / long_edge
    return max(1, round(width * s)), max(1, round(height * s))


def thumbnail(img):
    from PIL import Image
    return img.convert("L").resize(THUMB, Image.Resampling.BILINEAR)


def diff_score(a, b) -> float:
    """Mean absolute difference of two grey thumbnails, 0..255 (255 when there is no earlier one)."""
    if a is None or b is None:
        return 255.0
    from PIL import ImageChops, ImageStat
    return float(ImageStat.Stat(ImageChops.difference(a, b)).mean[0])


def excluded_apps() -> set[str]:
    """Programs never captured or acted on (FLEXIE_UI_EXCLUDE, comma list, e.g. "whatsapp,keepass,1password")."""
    import os
    raw = os.environ.get("FLEXIE_UI_EXCLUDE", "keepass,keepassxc,1password,bitwarden,lastpass,dashlane")
    return {x.strip().lower().removesuffix(".exe") for x in raw.split(",") if x.strip()}


def _window_rects(only_pid: int | None = None) -> list[tuple[int, int, tuple[int, int, int, int], str]]:
    """(hwnd, pid, rect, program) of visible top-level windows, front-most first."""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    out = []
    proc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def cb(h, _):
        if user32.IsWindowVisible(h) and not user32.IsIconic(h):
            pid = ctypes.c_ulong()
            user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
            if only_pid is None or pid.value == only_pid:
                r = wintypes.RECT()
                user32.GetWindowRect(h, ctypes.byref(r))
                if r.right - r.left > 1 and r.bottom - r.top > 1:
                    out.append((int(h), pid.value, (r.left, r.top, r.right, r.bottom), ""))
        return True
    user32.EnumWindows(proc(cb), 0)
    return out


def _program(pid: int) -> str:
    try:
        import psutil
        return psutil.Process(pid).name().lower().removesuffix(".exe")
    except Exception:  # noqa: BLE001
        return ""


def mask(img, private_pid: int | None = None):
    """Freefall's Private mode: with ``private_pid`` only that app's windows stay visible, the rest is black.
    Windows of excluded programs are always blacked out (painted front-most last so nothing shows through)."""
    from PIL import Image
    if private_pid is not None:
        out = Image.new(img.mode, img.size, 0)
        for _h, _pid, r, _ in reversed(_window_rects(private_pid)):
            box = (max(0, r[0]), max(0, r[1]), min(img.width, r[2]), min(img.height, r[3]))
            if box[2] > box[0] and box[3] > box[1]:
                out.paste(img.crop(box), box[:2])
        img = out
    excl = excluded_apps()
    if excl:
        from PIL import ImageDraw
        draw = ImageDraw.Draw(img)
        names: dict[int, str] = {}
        for _h, pid, r, _ in _window_rects():
            name = names.setdefault(pid, _program(pid))
            if name in excl:
                draw.rectangle(r, fill=0)
    return img


def grab(save: bool = True, private_pid: int | None = None, hide: list | None = None) -> Frame:
    """Take a frame of the primary screen. ``save`` writes the JPEG for a vision call; ``private_pid`` blacks out
    every window but that app's (private mode); ``hide`` boxes (screen pixels, e.g. password fields) are blacked out."""
    import pyautogui
    from PIL import Image
    img = mask(pyautogui.screenshot(), private_pid)
    if hide:
        from PIL import ImageDraw
        draw = ImageDraw.Draw(img)
        for r in hide:
            draw.rectangle(tuple(int(v) for v in r), fill=0)
    w, h = fit_size(img.width, img.height)
    small = img.resize((w, h), Image.Resampling.BILINEAR) if (w, h) != img.size else img
    path = ""
    if save:
        fd, path = tempfile.mkstemp(prefix="flexie_frame_", suffix=".jpg")
        os.close(fd)
        small.convert("RGB").save(path, format="JPEG", quality=JPEG_QUALITY)
    return Frame(path, w, h, img.width, img.height, thumbnail(small), time.monotonic(), small.convert("L"))


ROI_RADIUS = 0.04            # of the frame width (Opendive frameDiff.ts: radius 40/1000)
ROI_MEAN, ROI_PIXEL, ROI_SHARE = 20.0, 25, 0.35


def roi_changed(before: Frame | None, after: Frame | None, x: float, y: float) -> bool | None:
    """Did the area around (x, y) (frame pixels) change between two frames? Opendive refuses a click by coordinates
    when the spot changed since the model saw it (mean grey difference >= 20, or >= 35% of its pixels changed).
    None when either frame has no grey copy."""
    a, b = getattr(before, "grey", None), getattr(after, "grey", None)
    if a is None or b is None or a.size != b.size:
        return None
    from PIL import ImageChops, ImageStat
    r = max(8, int(a.width * ROI_RADIUS))
    box = (max(0, int(x) - r), max(0, int(y) - r), min(a.width, int(x) + r), min(a.height, int(y) + r))
    if box[2] <= box[0] or box[3] <= box[1]:
        return None
    diff = ImageChops.difference(a.crop(box), b.crop(box))
    mean = ImageStat.Stat(diff).mean[0]
    share = ImageStat.Stat(diff.point(lambda p: 255 if p > ROI_PIXEL else 0)).mean[0] / 255.0
    return mean >= ROI_MEAN or share >= ROI_SHARE


def changed(before: Frame | None, after: Frame | None) -> bool | None:
    """True / False when both frames exist, None when it cannot be told."""
    if before is None or after is None:
        return None
    return diff_score(before.thumb, after.thumb) >= CHANGE_THRESHOLD
