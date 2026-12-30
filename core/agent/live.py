"""Read a model's reply while it is still being written, so on-screen steps start before it is finished.

A batch reply looks like {"tools": [{...}, {...}], "done": "..."}. Each {...} is complete long before the reply is, so
``LiveReply.actions()`` hands it over at once. Only this exact shape starts early: the reply must begin with the
"tools" list. Anything else (chatter, one tool, a final answer) is left for the normal path, which sees the whole text.

The reply is read on its own thread: a confirmation question or a slow window never stalls the connection, and a stop
is noticed within a twentieth of a second. The idea is Freefall's (it runs each line of the plan as it streams in);
the code is Flexie's own.
"""
from __future__ import annotations

import contextvars
import json
import logging
import re
import threading
import time

logger = logging.getLogger("Flexie.Agent")

_HEAD = re.compile(r'\s*(?:```(?:json)?\s*)?\{\s*"tools"\s*:\s*\[')
QUIET_SECONDS = 30.0            # no new text for this long: the stream is dead


class LiveReply:
    def __init__(self, open_stream):
        self.text = ""
        self.error = ""
        self._open = open_stream
        self._more = threading.Condition()
        self._ended = False
        self._closed = False
        ctx = contextvars.copy_context()
        threading.Thread(target=lambda: ctx.run(self._read), daemon=True, name="live-reply").start()

    def _read(self) -> None:
        stream = None
        try:
            stream = self._open()
            for piece in stream:
                with self._more:
                    self.text += str(piece)
                    self._more.notify_all()
                    if self._closed:
                        break
        except Exception as e:  # noqa: BLE001 - the caller falls back to a normal call
            self.error = type(e).__name__
            logger.info("live reply ended early: %s", self.error)
        finally:
            try:
                if hasattr(stream, "close"):
                    stream.close()
            except Exception:  # noqa: BLE001
                pass
            with self._more:
                self._ended = True
                self._more.notify_all()

    def _wait(self, length: int, stopped) -> bool:
        """Wait for text beyond ``length``. False when the reply ended, went quiet, or the user stopped."""
        end = time.monotonic() + QUIET_SECONDS
        with self._more:
            while len(self.text) <= length:
                if self._ended or self._closed or stopped() or time.monotonic() > end:
                    return False
                self._more.wait(0.05)
        return True

    def actions(self, stopped=lambda: False):
        """Yield each complete object of the leading "tools" list as soon as it has arrived."""
        pos = None
        decoder = json.JSONDecoder()
        while not stopped():
            text = self.text
            if pos is None:
                m = _HEAD.match(text)
                if m:
                    pos = m.end()
                elif len(text) > 60:                   # not a batch
                    return
            if pos is not None:
                while pos < len(text) and text[pos] in " \r\n\t,":
                    pos += 1
                if pos < len(text):
                    if text[pos] != "{":               # the list closed, or it is not a list of objects
                        return
                    try:
                        obj, pos = decoder.raw_decode(text, pos)
                        yield obj
                        continue
                    except ValueError:
                        pass                           # not complete yet
            if not self._wait(len(text), stopped):
                return

    def rest(self, stopped=lambda: False) -> str:
        """The whole reply, once it has ended."""
        while self._wait(len(self.text), stopped):
            pass
        return self.text

    def close(self) -> None:
        """Stop reading: the rest of the reply is not needed."""
        with self._more:
            self._closed = True
            self._more.notify_all()
