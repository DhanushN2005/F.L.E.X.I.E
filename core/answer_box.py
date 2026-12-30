"""While Flexie waits for a yes / no (``Voice.confirm``), the next thing the user types in the panel or says goes to
that question instead of being queued as a new command.

Live bug: confirm listened on the microphone only, so an answer typed in the panel never arrived and every
"Send it?" counted as "no" after six seconds of silence.
"""
from __future__ import annotations

import queue
import re
import threading
import time

_lock = threading.Lock()
_box: queue.Queue | None = None
_accept = None                 # what counts as an answer to the open question; None = a yes / no
TYPED_WAIT = 20.0              # seconds to answer an open question by voice or by typing


def open_box(accept=None) -> queue.Queue:
    """``accept(text) -> bool`` says what answers this question; without it only yes / no words do."""
    global _box, _accept
    with _lock:
        _box = queue.Queue()
        _accept = accept
        return _box


def close_box(box: queue.Queue | None = None) -> None:
    global _box, _accept
    with _lock:
        if box is None or _box is box:
            _box = None
            _accept = None


def waiting() -> bool:
    return _box is not None


_ANSWER = re.compile(r"^\s*(?:yes|yeah|yep|yup|ya|sure|ok(?:ay)?|confirm(?:ed)?|go(?:\s+ahead)?|do\s+it|send(?:\s+it)?|"
                     r"proceed|approve|no|nope|nah|cancel|stop|don'?t|do\s+not|never\s*mind|abort|wait|not\s+now|"
                     r"clear(?:\s+it)?|later|skip)\b.{0,30}$", re.I)


def is_answer(text) -> bool:
    """A reply to the open question, not a new command ("open youtube" while "Send it?" waits is a new command)."""
    accept = _accept
    if accept is not None:
        try:
            return bool(accept(str(text or "")))
        except Exception:  # noqa: BLE001
            return False
    return bool(_ANSWER.match(str(text or "")))


_COMMAND = re.compile(r"^\s*(?:hey\s+)?(?:flexi\w*[, ]+)?(?:please\s+)?(?:open|close|play|pause|launch|go\s+to|search|send|"
                      r"mute|unmute|volume|set|turn|take\s+a|remind|show|what|how|who|when|where|why)\b", re.I)


def is_free_text(text) -> bool:
    """An answer to "what kind of project?": any words that are not clearly another command."""
    t = str(text or "").strip()
    return bool(t) and not _COMMAND.match(t)


def offer(text) -> bool:
    """Give ``text`` to the open question. True = taken (it must not also run as a command)."""
    with _lock:
        box = _box
    if box is None or not str(text or "").strip():
        return False
    box.put(str(text).strip())
    return True


def wait(box: queue.Queue, timeout: float) -> str:
    try:
        return box.get(timeout=timeout)
    except queue.Empty:
        return ""


def _speaking(voice) -> bool:
    try:
        return voice.is_speaking is True or voice.speech_queue.empty() is False
    except Exception:  # noqa: BLE001
        return False


def listen_or_type(voice, timeout: float = 8, accept=None) -> str:
    """The answer to a question Flexie just asked: spoken, typed in the panel or sent from the phone. "" = none.

    ``voice.listen()`` alone heard the microphone only, so a typed answer was queued as a new command and the
    question timed out as "no answer".
    """
    box = open_box(accept)
    try:
        def by_voice():
            limit = time.monotonic() + 20.0              # do not take Flexie's own question for the answer
            while _speaking(voice) and time.monotonic() < limit:
                time.sleep(0.1)
            try:
                heard = voice.listen(timeout=timeout)
            except Exception:  # noqa: BLE001
                heard = ""
            if heard and str(heard).strip():
                box.put(str(heard).strip())              # this question's own box: a late answer never hits the next one
        threading.Thread(target=by_voice, daemon=True, name="answer-listen").start()
        deadline = time.monotonic() + max(TYPED_WAIT, 0.1)
        hard_stop = deadline + 20.0
        while True:
            now = time.monotonic()
            if _speaking(voice) and now < hard_stop:     # the time to answer starts when the question has been spoken
                deadline = min(hard_stop, now + TYPED_WAIT)
            if now >= deadline:
                return ""
            ans = wait(box, min(0.2, deadline - now))
            if ans:
                return ans
    finally:
        close_box(box)
