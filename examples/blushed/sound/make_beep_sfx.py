#!/usr/bin/env python3
"""Card-reader beeps for shot 2 (Ena taps her card at the station door).

    python3 sound/make_beep_sfx.py

Writes sfx/beep_card_single.wav, sfx/beep_card_double.wav, sfx/beep_card_rising.wav:
original synthesised sounds, no licence or credit needed.
"""
import wave
from pathlib import Path

import numpy as np

SR = 44100
SFX = Path(__file__).resolve().parent / "sfx"


def tone(f, dur):
    """A small-speaker beep: square-ish (odd harmonics), soft 4 ms edges."""
    t = np.arange(int(dur * SR)) / SR
    y = sum(np.sin(2 * np.pi * f * k * t) / k for k in (1, 3, 5)) * 0.7
    edge = int(0.004 * SR)
    ramp = np.linspace(0, 1, edge)
    y[:edge] *= ramp; y[-edge:] *= ramp[::-1]
    return y


def seq(*parts):                                   # (freq or None for a gap, seconds)
    return np.concatenate([tone(f, d) if f else np.zeros(int(d * SR)) for f, d in parts])


def room(x):
    """A touch of a tiled entrance: two short echoes."""
    y = np.pad(x, (0, int(0.12 * SR)))
    for delay, g in ((0.031, 0.18), (0.067, 0.08)):
        d = int(delay * SR)
        y[d:] += g * y[: len(y) - d]
    return y


def write(name, x):
    x = room(x)
    x = x / np.max(np.abs(x)) * 10 ** (-3 / 20)
    pcm = (np.repeat(x[:, None], 2, 1) * 32767).astype("<i2")
    with wave.open(str(SFX / f"{name}.wav"), "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes(pcm.tobytes())
    print(f"{name}.wav {len(x) / SR:.2f}s")


write("beep_card_single", seq((2400, 0.12)))
write("beep_card_double", seq((2400, 0.07), (None, 0.05), (2400, 0.07)))
write("beep_card_rising", seq((1800, 0.08), (2700, 0.12)))
