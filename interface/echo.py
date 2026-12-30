"""Echo cancelling: remove Flexie's own voice from the microphone, so the user can talk over it.

Flexie knows exactly which sound file it is playing. That sound is the reference for WebRTC's echo canceller (AEC3, the
one browsers use for calls); what is left in the microphone is the user. Off unless FLEXIE_ECHO_CANCEL=1 and
``pywebrtc-audio`` is installed. Any problem returns the microphone sound unchanged.
"""
from __future__ import annotations

import logging
import os
import threading
import time

log = logging.getLogger(__name__)
MAX_DRIFT_SECONDS = 0.12       # microphone clock and wall clock further apart than this: line them up again


def enabled() -> bool:
    return os.getenv("FLEXIE_ECHO_CANCEL", "0").strip().lower() in ("1", "true", "yes", "on")


def _processor(rate: int):
    from pywebrtc_audio import AudioProcessor
    return AudioProcessor(sample_rate=rate, echo_cancellation=True, noise_suppression=True)


def decode(path: str):
    """(mono int16 samples, rate) of a sound file, read with the mixer that is already playing it."""
    import numpy as np
    import pygame
    rate, _fmt, channels = pygame.mixer.get_init()
    pcm = np.frombuffer(pygame.mixer.Sound(path).get_raw(), dtype=np.int16)
    return (pcm.reshape(-1, channels).mean(axis=1).astype(np.int16) if channels > 1 else pcm), rate


def resample(pcm, src: int, dst: int):
    import numpy as np
    if src == dst or not len(pcm):
        return pcm
    n = int(len(pcm) * dst / src)
    if src > dst:                                    # average first, so high tones do not fold into the speech range
        k = max(1, round(src / dst))
        pcm = np.convolve(pcm, np.ones(k) / k, mode="same")
    return np.interp(np.arange(n) * (src / dst), np.arange(len(pcm)), pcm).astype(np.int16)


class EchoGuard:
    def __init__(self):
        self._lock = threading.Lock()
        self._ref, self._ref_rate, self._t0, self._pos, self._proc = None, 0, 0.0, None, None
        self._scaled: dict = {}
        self.broken = False

    def playing(self, path: str) -> None:
        """Call right after playback starts. Decoding happens in the background; until it is done nothing is removed."""
        t0 = time.monotonic()
        with self._lock:
            self._ref, self._t0, self._pos, self._scaled = None, t0, None, {}
        if not enabled() or self.broken:
            return

        def load():
            try:
                pcm, rate = decode(path)
            except Exception as e:  # noqa: BLE001
                log.debug("[echo] cannot read the sound being played: %s", e)
                return
            self.reference(pcm, rate, t0)
        threading.Thread(target=load, daemon=True, name="flexie_echo_ref").start()

    def reference(self, pcm, rate: int, t0: float) -> None:
        with self._lock:
            if t0 == self._t0 or self._ref is None:           # a newer sound may have started meanwhile
                self._ref, self._ref_rate, self._t0, self._pos, self._scaled = pcm, rate, t0, None, {}

    def stopped(self) -> None:
        with self._lock:
            self._ref, self._pos = None, None

    def clean(self, chunk: bytes, rate: int, now: float | None = None) -> bytes:
        """The microphone chunk without Flexie's voice."""
        if self.broken or not enabled():
            return chunk
        with self._lock:
            if self._ref is None:
                return chunk
            try:
                import numpy as np
                if self._proc is None or self._proc[0] != rate:
                    self._proc = (rate, _processor(rate))
                ref = self._scaled.get(rate)
                if ref is None:
                    ref = self._scaled[rate] = resample(self._ref, self._ref_rate, rate)
                near = np.frombuffer(chunk, dtype=np.int16)
                # count samples between chunks (steady); the clock is only used to start and to correct a real gap
                clock = int(((time.monotonic() if now is None else now) - self._t0) * rate) - len(near)
                if self._pos is None or abs(clock - self._pos) > MAX_DRIFT_SECONDS * rate:
                    self._pos = clock
                far = np.zeros(len(near), dtype=np.int16)
                a, b = max(0, self._pos), max(0, self._pos + len(near))
                part = ref[a:b]
                start = a - self._pos
                far[start:start + len(part)] = part
                self._pos += len(near)
                return self._proc[1].process(near, far).tobytes()
            except Exception as e:  # noqa: BLE001 - never lose the user's words over this
                self.broken = True
                log.warning("[echo] echo cancelling is off for this session: %s: %s", type(e).__name__, e)
                return chunk
