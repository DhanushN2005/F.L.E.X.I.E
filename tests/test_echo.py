"""Echo cancelling: Flexie's own voice leaves the microphone, the user's stays, and a fault never costs a word."""
import importlib.util

import numpy as np
import pytest

from interface import echo

RATE, CHUNK = 16000, 480
needs_lib = pytest.mark.skipif(importlib.util.find_spec("pywebrtc_audio") is None, reason="pywebrtc-audio (optional) is not installed")


def _voice(seconds, seed, pitch):
    """Speech-like: a buzzing tone with changing loudness and some noise."""
    t = np.arange(int(RATE * seconds)) / RATE
    rng = np.random.default_rng(seed)
    loud = np.repeat(rng.uniform(0.1, 1, int(seconds * 8) + 1), RATE // 8)[:len(t)]
    return sum(np.sin(2 * np.pi * pitch * k * t) / k for k in range(1, 12)) * loud * 3000 + rng.normal(size=len(t)) * 300 * loud


def _run(guard, mic):
    out = [guard.clean(mic[i:i + CHUNK].astype(np.int16).tobytes(), RATE, now=guard._t0 + (i + CHUNK) / RATE)
           for i in range(0, len(mic) - CHUNK, CHUNK)]
    return np.frombuffer(b"".join(out), np.int16).astype(float)


def _loud(x):
    return np.sqrt(np.mean(x ** 2) + 1)


@needs_lib
def test_own_voice_goes_and_the_user_stays(monkeypatch):
    monkeypatch.setenv("FLEXIE_ECHO_CANCEL", "1")
    own, user = _voice(6, 1, 120), _voice(1, 2, 210)
    mic = np.r_[np.zeros(1600), own][:len(own)] * 0.4                      # 100 ms later, quieter
    talk = mic.copy()
    talk[RATE * 4:RATE * 5] += user * 0.6
    got = []
    for m in (mic, talk):
        g = echo.EchoGuard()
        g.reference(own.astype(np.int16), RATE, g._t0)
        got.append(_run(g, m))
        assert not g.broken
    part = slice(RATE * 4, RATE * 5)
    assert _loud(mic[part]) > 10 * _loud(got[0][part]) and _loud(got[1][part]) > 5 * _loud(got[0][part])


def test_off_or_nothing_playing_changes_nothing(monkeypatch):
    chunk = np.arange(CHUNK, dtype=np.int16).tobytes()
    g = echo.EchoGuard()
    monkeypatch.setenv("FLEXIE_ECHO_CANCEL", "1")
    assert g.clean(chunk, RATE) == chunk
    g.reference(np.ones(RATE, np.int16), RATE, g._t0)
    monkeypatch.setenv("FLEXIE_ECHO_CANCEL", "0")
    assert g.clean(chunk, RATE) == chunk
    g.stopped()
    assert g._ref is None


def test_a_fault_switches_it_off_and_keeps_the_sound(monkeypatch):
    monkeypatch.setenv("FLEXIE_ECHO_CANCEL", "1")
    monkeypatch.setattr(echo, "_processor", lambda rate: (_ for _ in ()).throw(ImportError("no library")))
    g = echo.EchoGuard()
    g.reference(np.ones(RATE, np.int16), RATE, g._t0)
    chunk = b"\x01\x00" * CHUNK
    assert g.clean(chunk, RATE) == chunk and g.broken


def test_a_newer_sound_replaces_the_older_reference():
    g = echo.EchoGuard()
    g.playing("one")
    old = g._t0
    g._t0 = old + 1
    g.reference(np.ones(5, np.int16), RATE, g._t0)
    g.reference(np.zeros(9, np.int16), RATE, old)                          # decoded late: the first sound is over
    assert len(g._ref) == 5


def test_resample_keeps_length_and_level():
    x = (np.sin(2 * np.pi * 200 * np.arange(44100) / 44100) * 8000).astype(np.int16)
    y = echo.resample(x, 44100, RATE)
    assert abs(len(y) - RATE) < 2 and 0.9 < _loud(y.astype(float)) / _loud(x.astype(float)) < 1.1
