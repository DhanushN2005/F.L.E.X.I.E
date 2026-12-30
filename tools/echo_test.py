"""Check echo cancelling with your own speakers and microphone:  python -m tools.echo_test

Flexie says a sentence out loud while the microphone listens for eight seconds. Stay quiet for the first four, then say
"stop talking". Nothing is saved or sent anywhere; the recording stays in memory.
"""
from __future__ import annotations

import os
import sys
import tempfile
import time

TEXT = ("This is a test of my echo cancelling. I am talking the whole time, so that the microphone hears me. "
        "Please say stop talking now, while I am still speaking, and I will tell you whether I heard you.")


def loudness(pcm) -> float:
    import numpy as np
    return float(np.sqrt(np.mean(pcm.astype(float) ** 2) + 1.0))


def main() -> int:
    os.environ["FLEXIE_ECHO_CANCEL"] = "1"
    import numpy as np
    import pygame
    import speech_recognition as sr

    from interface import offline_speech
    from interface.echo import EchoGuard
    path = os.path.join(tempfile.gettempdir(), "flexie_echo_test.wav")
    if not offline_speech.synthesize_to_wav(TEXT, path):
        print("The offline voice is not installed: " + offline_speech.kokoro_install_hint())
        return 1
    guard, raw, clean, rate = EchoGuard(), [], [], 16000
    try:
        with sr.Microphone(sample_rate=rate) as mic:
            pygame.mixer.init()
            pygame.mixer.music.load(path)
            pygame.mixer.music.play()
            guard.playing(path)
            end = time.monotonic() + 8.0
            while time.monotonic() < end:
                chunk = mic.stream.read(480)
                raw.append(chunk)
                clean.append(guard.clean(chunk, rate))
            pygame.mixer.music.stop()
            pygame.mixer.quit()
    finally:
        os.remove(path)
    if guard.broken:
        print("Echo cancelling could not start. Is pywebrtc-audio installed?")
        return 1
    before, after = (np.frombuffer(b"".join(x), np.int16) for x in (raw, clean))
    quiet = slice(rate * 2, rate * 4)
    print(f"Flexie's own voice in the microphone: {20 * np.log10(loudness(before[quiet]) / loudness(after[quiet])):.0f} dB quieter "
          "(10 or more is good; near 0 means your headset or sound driver already removes it)")
    print("I heard you say:", offline_speech.transcribe_pcm(after[rate * 4:].tobytes(), rate) or "(nothing)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
