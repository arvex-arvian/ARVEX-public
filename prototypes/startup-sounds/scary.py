"""Dark, scary ARVEX boot sounds: diverging glissando swarm, hard cut, then a deep braam.

Run `python scary.py` to write 06 to 10 as .wav files in the current folder (needs numpy only).
"""
import wave

import numpy as np

SR = 44100
rng = np.random.default_rng(11)
HARMONICS = ((1, 1), (2, 0.45), (3, 0.25), (4, 0.12))


def t_(d):
    return np.arange(int(SR * d)) / SR


def osc(freq, kind="saw"):
    ph = np.cumsum(freq) / SR + rng.random()
    if kind == "sine":
        return np.sin(2 * np.pi * ph)
    return 2 * (ph % 1) - 1


def lowpass(x, fc_fn, frame=2048):
    hop = frame // 4
    win = np.hanning(frame)
    out = np.zeros(len(x) + frame)
    nrm = np.zeros(len(x) + frame)
    f = np.fft.rfftfreq(frame, 1 / SR)
    xp = np.concatenate([x, np.zeros(frame)])
    for i in range(0, len(x), hop):
        g = 1 / np.sqrt(1 + (f / fc_fn(i / SR)) ** 4)
        out[i:i + frame] += np.fft.irfft(np.fft.rfft(xp[i:i + frame] * win) * g, frame) * win
        nrm[i:i + frame] += win ** 2
    return (out / np.maximum(nrm, 1e-3))[: len(x)]


def conv(a, b):
    n = len(a) + len(b) - 1
    big = 1 << (n - 1).bit_length()
    return np.fft.irfft(np.fft.rfft(a, big) * np.fft.rfft(b, big), big)[:n]


def reverb(x, dur=3.0, mix=0.35):
    t = t_(dur)
    ir = lowpass(rng.standard_normal(len(t)), lambda tt: 4000 * np.exp(-tt * 1.5) + 400) * np.exp(-t * 6.9 / dur)
    ir /= np.sqrt((ir ** 2).sum())
    wet = conv(x, ir)
    dry = np.zeros(len(wet))
    dry[: len(x)] = x
    return (1 - mix) * dry + mix * wet


def place(buf, x, at):
    i = int(at * SR)
    n = min(len(x), len(buf) - i)
    buf[i:i + n] += x[:n]


def swarm(dur, centre=520, low_end=35, high_end=2800, voices=18, converge=False, cut=True):
    """Voices start in a tight cluster and slide apart (or together), like a swarm tearing open."""
    t = t_(dur)
    p = t / dur
    y = np.zeros(len(t))
    for k in range(voices):
        start = centre * 2 ** rng.uniform(-0.35, 0.35)
        end = (low_end * 2 ** rng.uniform(0, 2.5)) if k % 2 else (high_end * 2 ** rng.uniform(-1.5, 0.2))
        a, b = (end, start) if converge else (start, end)
        f = a * (b / a) ** (p ** rng.uniform(1.0, 1.8))
        tone = sum(osc(f * h * (1 + rng.normal(0, 0.003)), "sine") * g for h, g in HARMONICS)
        level = 1.4 if f[-1] < 200 or f[0] < 200 else 1.0
        y += tone * level * (0.7 + 0.3 * np.sin(2 * np.pi * rng.uniform(3, 8) * t + rng.random() * 6))
    sub = osc(28 + 30 * p, "sine") * p ** 2 * 2.5
    y = y / voices * 2.2 + sub
    y *= np.clip(t / 0.3, 0, 1) * (0.3 + 0.7 * p ** 1.4)
    if cut:
        y[-int(0.01 * SR):] *= np.linspace(1, 0, int(0.01 * SR))
    return Dry(np.tanh(1.6 * y))


class Dry(np.ndarray):
    dry = True

    def __new__(cls, a):
        return np.asarray(a).view(cls)


def braam(dur=1.6, root=36, notes=(0, 7, 13, 18), bright=900):
    """Deep distorted brass-like hit: sawtooth stack with dissonant intervals and a sub boom."""
    t = t_(dur)
    y = np.zeros(len(t))
    for n in notes:
        for d in (-0.08, 0, 0.08):
            y += osc(np.full(len(t), 440 * 2 ** ((root + n + d - 69) / 12)))
    y = lowpass(y, lambda tt: 120 + bright * np.exp(-tt * 2.5) * min(tt / 0.06, 1))
    y = np.tanh(3 * y / len(notes))
    boom_f = 34 + 70 * np.exp(-t * 14)
    y += osc(boom_f, "sine") * 1.2
    return y * np.clip(t / 0.015, 0, 1) * np.exp(-t * 1.6)


def echoes(x, gap=0.7, repeats=3, decay=0.45, darken=True):
    out = np.zeros(len(x) + int(gap * SR * repeats) + 1)
    out[: len(x)] += x
    cur = x
    for r in range(1, repeats + 1):
        if darken:
            cur = lowpass(cur, lambda tt: 600)
        place(out, cur * decay ** r, gap * r)
    return out


def finish(name, x):
    x = x - x.mean()
    x = x / np.max(np.abs(x)) * 0.89
    fade = int(0.3 * SR)
    x[-fade:] *= np.linspace(1, 0, fade)
    right = np.concatenate([np.zeros(300), x[:-300]]) * 0.9 + x * 0.1
    st = np.stack([x, right], 1)
    with wave.open(name + ".wav", "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((st * 32767).astype(np.int16).tobytes())


def song(total, parts):
    buf = np.zeros(int(SR * total))
    for x, at in parts:
        # the swarm stays dry so its hard cut leaves real silence; hits get a big dark room
        place(buf, reverb(x, 0.6, 0.1) if getattr(x, "dry", False) else reverb(x, 3.2, 0.33), at)
    return buf


# 06: closest to the clip: 4 s swarm tearing open, hard cut, silence, deep braam with dark echoes
x = song(12.0, [(swarm(4.0), 0.0), (echoes(braam()), 5.3)])
finish("06-dark-swarm", x)

# 07: longer, slower and lower swarm, then a heavier two-hit braam
x = song(13.0, [(swarm(5.0, centre=380, low_end=25, high_end=2000, voices=22), 0.0),
                (braam(1.2, root=33, notes=(0, 6, 12, 13)), 6.0),
                (echoes(braam(2.0, root=33, notes=(0, 6, 12, 13), bright=1200), 0.8, 2), 6.6)])
finish("07-abyss", x)

# 08: reversed idea: voices collapse inward into a single point, then the braam
x = song(10.5, [(swarm(3.5, centre=300, converge=True), 0.0), (echoes(braam(root=38, notes=(0, 1, 7, 13))), 3.55)])
finish("08-collapse", x)

# 09: short and brutal (good for waking from sleep): 1.6 s swarm straight into the braam
x = song(7.5, [(swarm(1.6, voices=16), 0.0), (echoes(braam(), 0.6, 2), 1.62)])
finish("09-short-shock", x)

# 10: just the braam with long ominous echoes, no swarm
x = song(9.0, [(echoes(braam(2.2, root=31, notes=(0, 6, 13, 19), bright=1300), 0.75, 4, 0.5), 0.0)])
finish("10-braam-only", x)
