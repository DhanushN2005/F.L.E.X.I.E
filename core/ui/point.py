"""Pointer fallback for interactive mode: find a described item on a screenshot and use the real mouse pointer on it.

Used only when the item is not in the control table (ui_look), e.g. a button inside a web page in the user's own
Chrome, a game, or a canvas app. The screenshot goes to the vision-capable AI provider (Gemini), which answers with
the item's box in Gemini's usual 0-1000 grid; Flexie moves the visible pointer there (so the user sees where it
will act) and clicks or types. The screenshot file is deleted right after.

Like Freefall's pointer lane, the model only points: Flexie decides whether the action is allowed (risk.py), and a
risky label ("Send", "Delete", "Pay") is confirmed first.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import time

PROMPT = (
    "Find this item on the screenshot: {what}\n"
    "Reply with ONE JSON object and nothing else:\n"
    '{{"found": true, "box_2d": [ymin, xmin, ymax, xmax], "label": "the visible text or name of the item"}}\n'
    "box_2d uses a 0-1000 grid over the whole image. If the item is not clearly visible, reply "
    '{{"found": false, "label": ""}}. Never guess.'
)


class NotFound(RuntimeError):
    pass


def parse_box(reply: str, width: int, height: int) -> tuple[int, int, str]:
    """(x, y, label) in screen pixels from the model's reply. Raises NotFound."""
    m = re.search(r"\{.*\}", reply or "", re.S)
    if not m:
        raise NotFound("the vision model gave no answer")
    try:
        data = json.loads(m.group(0))
    except ValueError as e:
        raise NotFound("the vision model's answer was not readable") from e
    box = data.get("box_2d")
    if not data.get("found") or not isinstance(box, list) or len(box) != 4:
        raise NotFound("I can't see that on the screen")
    ymin, xmin, ymax, xmax = (max(0.0, min(1000.0, float(v))) for v in box)
    if ymax <= ymin or xmax <= xmin:
        raise NotFound("the vision model's box was empty")
    x = int((xmin + xmax) / 2 / 1000 * width)
    y = int((ymin + ymax) / 2 / 1000 * height)
    return x, y, str(data.get("label") or "")[:80]


def locate(brain, what: str) -> tuple[int, int, str]:
    """Screenshot, ask the vision model, return the item's centre (x, y) and its label. Raises NotFound."""
    import pyautogui
    shot = pyautogui.screenshot()
    fd, path = tempfile.mkstemp(prefix="flexie_point_", suffix=".png")
    os.close(fd)
    try:
        shot.save(path)
        reply = brain.ask(PROMPT.format(what=what), img_path=path, use_rag=False, max_tokens=200,
                          expect_json=True)
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    return parse_box(reply, shot.width, shot.height)


def use(x: int, y: int, action: str, text: str = "") -> str:
    """Move the visible pointer to (x, y) and act there."""
    import pyautogui
    pyautogui.moveTo(x, y, duration=0.35)          # the user sees where Flexie is about to act
    time.sleep(0.1)
    if action == "double":
        pyautogui.doubleClick()
    elif action == "right":
        pyautogui.rightClick()
    elif action == "hover":
        pass
    else:
        pyautogui.click()
    if action == "type" or text:
        time.sleep(0.15)
        pyautogui.write(text, interval=0.01)
    return f"{action} at ({x}, {y})"
