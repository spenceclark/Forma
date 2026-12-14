"""The demo video's music bed: an original, minimal electronic instrumental, synthesised here.

120 bpm, so one bar is two seconds and every scene boundary in video/stage/main.js (all on even
seconds) lands on a bar line. The arrangement follows the cut: it thins out while the request is
on screen, builds through generation, lands when the finished app appears, drops to a dark pad
for "Now switch off the AI." and comes back for "Still working".

    uv run --with numpy --with scipy python video/music.py [out.wav]
"""

import sys
import wave
from pathlib import Path

import numpy as np
from numpy.typing import NDArray
from scipy import signal

Audio = NDArray[np.float64]

SR = 48_000
BEAT = 0.5
BAR = 4 * BEAT
DURATION = 70.0
N = int(DURATION * SR)
BARS = int(DURATION / BAR)
PEAK = 0.75  # about -2.5 dBFS, which puts the whole track near -16 LUFS

# Scene boundaries the arrangement follows (seconds). They mirror video/stage/timeline.js: the
# three blocks, Auto Ontology, the database, the request, the build, the finished app, save,
# the switch-off, the app running without AI, and the closing card.
BLOCKS, GROOVE, DATABASE, DESCRIBE, BUILD, LAND, SAVE, OFF, BACK, CLOSE = (
    6,
    10,
    22,
    30,
    36,
    40,
    50,
    54,
    58,
    66,
)

# One chord per bar: Am7, F, C, G. (bass note, pad and arpeggio notes) as MIDI numbers.
CHORDS: list[tuple[int, list[int]]] = [
    (33, [57, 60, 64, 67]),
    (29, [57, 60, 65, 69]),
    (36, [55, 60, 64, 67]),
    (31, [55, 59, 62, 67]),
]
ARP = [0, 2, 1, 3, 2, 1, 3, 2]

rng = np.random.default_rng(7)


def hz(midi: float) -> float:
    return 440.0 * 2 ** ((midi - 69) / 12)


def seconds(length: float) -> Audio:
    return np.arange(int(length * SR)) / SR


def filtered(x: Audio, kind: str, cutoff: float | tuple[float, float], order: int = 2) -> Audio:
    sos = signal.butter(order, cutoff, btype=kind, fs=SR, output="sos")
    return np.asarray(signal.sosfilt(sos, x, axis=0), dtype=np.float64)


def automation(points: list[tuple[float, float]]) -> Audio:
    """A level for every sample, drawn through (time, level) points."""
    times, levels = zip(*points, strict=True)
    return np.interp(np.arange(N) / SR, times, levels)


def place(track: Audio, sound: Audio, at: float, gain: float = 1.0) -> None:
    start = round(at * SR)
    end = min(len(track), start + len(sound))
    if end > start:
        track[start:end] += gain * sound[: end - start]


def saw(freq: float, t: Audio) -> Audio:
    return 2.0 * ((freq * t) % 1.0) - 1.0


# ---------------------------------------------------------------- sounds
def kick() -> Audio:
    t = seconds(0.34)
    freq = 46 + 90 * np.exp(-t / 0.035)
    body = np.sin(2 * np.pi * np.cumsum(freq) / SR) * np.exp(-t / 0.12)
    return body * np.minimum(1.0, (t[-1] - t) / 0.03)


def hat(decay: float) -> Audio:
    t = seconds(decay * 6)
    return filtered(rng.standard_normal(len(t)), "high", 7500) * np.exp(-t / decay)


def clap() -> Audio:
    t = seconds(0.3)
    noise = filtered(rng.standard_normal(len(t)), "band", (900, 3800))
    return noise * np.exp(-t / 0.07) * (1 - np.exp(-t / 0.002))


def pluck(freq: float) -> Audio:
    """A soft mallet: a sine with two quickly fading overtones."""
    t = seconds(0.7)
    tone = np.sin(2 * np.pi * freq * t)
    tone += 0.45 * np.sin(2 * np.pi * 2 * freq * t) * np.exp(-t / 0.07)
    tone += 0.2 * np.sin(2 * np.pi * 3 * freq * t) * np.exp(-t / 0.04)
    return tone * np.exp(-t / 0.17) * (1 - np.exp(-t / 0.003))


def bass_note(freq: float, length: float) -> Audio:
    t = seconds(length)
    tone = (
        np.sin(2 * np.pi * freq * t) + 0.4 * np.sin(2 * np.pi * 2 * freq * t) + 0.22 * saw(freq, t)
    )
    return tone * (1 - np.exp(-t / 0.005)) * np.exp(-t / (length * 0.55))


def pad_chord(notes: list[int], length: float) -> Audio:
    """Detuned saws, a slow attack and a release that overlaps the next chord. Stereo."""
    t = seconds(length + 0.9)
    left = np.zeros(len(t))
    right = np.zeros(len(t))
    for note in notes:
        f = hz(note)
        left += saw(f * 0.996, t) + 0.6 * saw(f * 1.002, t + 0.013)
        right += saw(f * 1.004, t + 0.007) + 0.6 * saw(f * 0.998, t)
    env = np.minimum(1.0, t / 0.4) * np.minimum(1.0, (t[-1] - t) / 0.9)
    return np.stack([left, right], axis=1) * env[:, None] / len(notes)


# ---------------------------------------------------------------- arrangement
def build() -> Audio:
    kicks = np.zeros(N)
    hats = np.zeros(N)
    claps = np.zeros(N)
    bass = np.zeros(N)
    arp = np.zeros(N)
    pad = np.zeros((N, 2))
    duck = np.ones(N)

    kick_level = automation(
        [
            (0, 0),
            (GROOVE - 0.01, 0),
            (GROOVE, 0.8),
            (DESCRIBE, 0.8),
            (DESCRIBE + 0.01, 0.55),
            (BUILD, 0.7),
            (LAND - BAR, 0.7),
            (LAND - BAR + 0.01, 0),
            (LAND - 0.01, 0),
            (LAND, 1),
            (OFF - 0.01, 1),
            (OFF, 0),
            (BACK - 0.01, 0),
            (BACK, 1),
            (CLOSE - 0.01, 1),
            (CLOSE, 0),
            (DURATION, 0),
        ]
    )
    hat_level = automation(
        [
            (0, 0),
            (BLOCKS, 0),
            (BLOCKS + 0.01, 0.45),
            (GROOVE, 0.7),
            (DESCRIBE, 0.7),
            (DESCRIBE + 0.01, 0.4),
            (BUILD, 0.5),
            (LAND, 1),
            (OFF - 0.01, 1),
            (OFF, 0.12),
            (BACK - 0.01, 0.12),
            (BACK, 1),
            (CLOSE - 0.01, 1),
            (CLOSE, 0),
            (DURATION, 0),
        ]
    )
    clap_level = automation(
        [
            (0, 0),
            (DATABASE - 0.01, 0),
            (DATABASE, 0.5),
            (DESCRIBE - 0.01, 0.5),
            (DESCRIBE, 0),
            (LAND - 0.01, 0),
            (LAND, 0.8),
            (OFF - 0.01, 0.8),
            (OFF, 0),
            (BACK - 0.01, 0),
            (BACK, 0.8),
            (CLOSE - 0.01, 0.8),
            (CLOSE, 0),
            (DURATION, 0),
        ]
    )
    bass_level = automation(
        [
            (0, 0),
            (BLOCKS, 0),
            (GROOVE, 0.8),
            (LAND - 0.01, 0.8),
            (LAND, 1),
            (OFF - 0.01, 1),
            (OFF, 0),
            (BACK - 0.01, 0),
            (BACK, 1),
            (CLOSE, 1),
            (CLOSE + BAR, 0.7),
            (DURATION, 0.4),
        ]
    )
    arp_level = automation(
        [
            (0, 0.5),
            (BLOCKS, 0.5),
            (GROOVE, 0.55),
            (DATABASE, 0.75),
            (DESCRIBE, 0.75),
            (DESCRIBE + 0.01, 0.4),
            (BUILD, 0.45),
            (LAND, 0.95),
            (OFF - 0.01, 0.95),
            (OFF, 0.22),
            (BACK - 0.01, 0.22),
            (BACK, 0.95),
            (CLOSE, 0.95),
            (CLOSE + 0.01, 0.6),
            (DURATION, 0.5),
        ]
    )
    pad_level = automation([(0, 0), (1.5, 0.8), (LAND - 0.01, 0.8), (LAND, 1), (DURATION, 1)])
    # 0 is a dark pad, 1 a bright one: it opens through the build and closes for the switch-off.
    bright = automation(
        [
            (0, 0.15),
            (GROOVE, 0.35),
            (BUILD, 0.35),
            (LAND, 0.9),
            (SAVE, 0.7),
            (OFF - 0.3, 0.7),
            (OFF + 0.4, 0),
            (BACK - 0.2, 0.05),
            (BACK, 0.9),
            (CLOSE, 0.8),
            (DURATION, 0.3),
        ]
    )

    one_kick = kick()
    closed, open_hat, one_clap = hat(0.018), hat(0.07), clap()
    duck_curve = 1 - 0.5 * np.exp(-seconds(0.4) / 0.11)

    for bar in range(BARS):
        at = bar * BAR
        root, notes = CHORDS[bar % 4]
        last = at >= CLOSE + BAR  # the final bar: one chord, left to ring
        place(pad, pad_chord(notes, BAR * (1.6 if last else 1.0)), at)

        for beat in range(4):
            t = at + beat * BEAT
            level = float(kick_level[round(t * SR)])
            if level > 0:
                place(kicks, one_kick, t, level)
                i = round(t * SR)
                span = min(N - i, len(duck_curve))
                duck[i : i + span] = np.minimum(
                    duck[i : i + span], 1 - level * (1 - duck_curve[:span])
                )
            if beat in (1, 3):
                place(claps, one_clap, t)

        for step in range(16):
            t = at + step * BEAT / 4
            # Hats: steady sixteenths, with an open one on each off-beat.
            place(
                hats,
                open_hat if step % 4 == 2 else closed,
                t,
                0.5 if step % 4 == 2 else (0.34 if step % 2 == 0 else 0.2),
            )
            # Bass: off-beat eighths on the root, so it sits between the kicks.
            if step % 4 == 2 and not last:
                place(bass, bass_note(hz(root), 0.3), t)
            if last and step == 0:
                place(bass, bass_note(hz(root), 1.9), t)
            if step % 8 == 6 and not last:
                place(bass, bass_note(hz(root + 12), 0.18), t, 0.5)

            # Arpeggio: quarter notes in the intro and the switch-off, eighths in the calm
            # sections, sixteenths from the build onwards.
            every = 4 if at < BLOCKS or OFF <= at < BACK else (2 if at < BUILD else 1)
            if step % every == 0 and at < CLOSE:
                note = notes[ARP[(step // every) % len(ARP)]] + 12
                place(arp, pluck(hz(note)), t, 1.0 if step % 4 == 0 else 0.72)
        if at < CLOSE:
            continue
        # Closing card: the chord's top notes, once, instead of the pattern.
        for k, note in enumerate(notes[1:]):
            place(arp, pluck(hz(note + 12)), at + k * BEAT / 2, 0.9)

    # A noise riser into the finished app, and a soft fall as the AI is switched off.
    riser = np.zeros(N)
    t = seconds(LAND - BUILD - 1)
    swell = filtered(rng.standard_normal(len(t)), "high", 2500) * (t / t[-1]) ** 2.2
    place(riser, swell, BUILD + 1, 0.16)
    t = seconds(1.6)
    fall = np.sin(2 * np.pi * np.cumsum(60 + 380 * np.exp(-t / 0.35)) / SR) * np.exp(-t / 0.45)
    place(riser, fall, OFF, 0.3)
    for landing in (LAND, BACK):
        t = seconds(1.8)
        place(
            riser,
            filtered(rng.standard_normal(len(t)), "high", 5000) * np.exp(-t / 0.5),
            landing,
            0.1,
        )

    pad = pad * (pad_level * duck)[:, None]
    pad = (
        filtered(pad, "low", 700) * (1 - bright)[:, None]
        + filtered(pad, "low", 2600) * bright[:, None]
    )
    bass = filtered(bass * bass_level * duck, "low", 900)
    arp = arp * arp_level
    # The arpeggio goes dull with the pad when the AI is switched off.
    arp = filtered(arp, "low", 1200) * (1 - bright) + filtered(arp, "low", 6000) * bright

    # Arpeggio echo: dotted eighths, bouncing left and right.
    echo = np.zeros((N, 2))
    delay = round(0.375 * SR)
    for tap in range(1, 5):
        shifted = np.zeros(N)
        shifted[tap * delay :] = arp[: N - tap * delay]
        echo[:, tap % 2] += shifted * 0.42**tap

    mix = np.zeros((N, 2))
    mix += (kicks * 0.8)[:, None]
    mix += (bass * 0.45)[:, None]
    mix += pad * 0.24
    mix += np.stack([arp * 0.36, arp * 0.31], axis=1) + echo * 0.34
    mix += np.stack([hats * hat_level * 0.1, hats * hat_level * 0.13], axis=1)
    mix += np.stack([claps * clap_level * 0.12, claps * clap_level * 0.1], axis=1)
    mix += riser[:, None]

    # A little room on the melodic parts.
    t = seconds(1.5)
    wet = pad * 0.2 + np.stack([arp * 0.3, arp * 0.3], axis=1) + (claps * clap_level * 0.1)[:, None]
    for channel in range(2):
        impulse = filtered(rng.standard_normal(len(t)) * np.exp(-t / 0.4), "band", (300, 5000))
        impulse /= np.sqrt(np.sum(impulse**2))
        mix[:, channel] += 0.22 * signal.fftconvolve(wet[:, channel], impulse)[:N]

    mix = filtered(mix, "high", 28)
    # Gentle saturation on the loudest peaks only, then down to the bed's level.
    mix = np.tanh(mix * (0.85 / np.max(np.abs(mix))))
    mix *= PEAK / np.max(np.abs(mix))
    fade = np.ones(N)
    fade[: round(0.04 * SR)] = np.linspace(0, 1, round(0.04 * SR))
    tail = round(1.4 * SR)
    fade[-tail:] = np.cos(np.linspace(0, np.pi / 2, tail)) ** 2
    return mix * fade[:, None]


def main() -> None:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "var/video/out/music.wav")
    out.parent.mkdir(parents=True, exist_ok=True)
    audio = build()
    with wave.open(str(out), "wb") as f:
        f.setnchannels(2)
        f.setsampwidth(2)
        f.setframerate(SR)
        f.writeframes((audio * 32767).astype("<i2").tobytes())
    print(f"{out}: {len(audio) / SR:.1f} s, peak {20 * np.log10(np.max(np.abs(audio))):.1f} dBFS")


if __name__ == "__main__":
    main()
