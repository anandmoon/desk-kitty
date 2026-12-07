#!/usr/bin/env python3
"""
Builds the pets' sound clips from real recordings in sounds_src/ (downloaded from Wikimedia
Commons, licences in sounds_src/credits.json) -> sounds/<pet>/<kind><n>.wav + sounds/CREDITS.md

    .venv/bin/python make_sounds.py

Each clip is a hand-picked time window that gets trimmed to the actual vocalisation,
high-passed (removes handling rumble), faded and peak-normalised. Purrs become seamless loops.
"""
import json, sys
from pathlib import Path

import numpy as np
from scipy.signal import butter, sosfiltfilt

from PySide6.QtCore import QCoreApplication, QUrl, QEventLoop
from PySide6.QtMultimedia import QAudioDecoder, QAudioFormat

SR = 44100
SRC, OUT = Path("sounds_src"), Path("sounds")

#  kind: [(source file, start s, end s), ...]
CLIPS = {
    "kitten": {
        "meow": [("Meow of a Siamese cat - freemaster2.wav", 0.15, 1.20),
                 ("Maullido de gata hembra.ogg", 0.00, 0.80),
                 ("Meow of a pleading cat.oga", 0.20, 1.30),
                 ("Meow of a pleading cat.oga", 3.60, 4.80),
                 ("GettingOutImpatient.ogg", 4.50, 5.50),
                 ("GettingOutImpatient.ogg", 6.10, 7.20)],
        "mew":  [("Meow of a pleading cat.oga", 6.60, 7.60),
                 ("Meow of a pleading cat.oga", 9.35, 10.10),
                 ("GettingOutImpatient.ogg", 2.05, 3.30)],
        "yowl": [("Meow of a pleading cat.oga", 10.10, 11.70),
                 ("GettingOutImpatient.ogg", 7.80, 9.30)],
        "happy": [("Meow of a Siamese cat - freemaster2.wav", 0.15, 1.20)],
        "purr":    [("Purring cat.oga", 0.30, 9.50)],          # sleeping
        "purrpet": [("Whiskers' purr.ogg", 0.40, 9.70)],       # being petted
    },
    "puppy": {
        "bark":  [("Rottweiler Barking.oga", 6.78, 7.12),
                  ("Rottweiler Barking.oga", 8.40, 8.74),
                  ("Rottweiler Barking.oga", 17.72, 18.04),
                  ("Rottweiler Barking.oga", 4.06, 4.70),        # "woof-woof"
                  ("Barking of a dog.ogg", 0.10, 0.45),
                  ("Barking of a dog.ogg", 1.10, 1.45)],
        "yip":   [("Puppy at a night.ogg", 22.18, 22.60),
                  ("Puppy at a night.ogg", 22.70, 23.06),
                  ("Puppy at a night.ogg", 4.60, 4.92),
                  ("Puppy at a night.ogg", 6.50, 6.94),
                  ("Puppy at a night.ogg", 8.97, 9.24)],
        "whine": [("Puppy at a night.ogg", 8.24, 8.90),
                  ("Puppy at a night.ogg", 43.50, 44.84),
                  ("Puppy at a night.ogg", 41.12, 42.30),
                  ("Puppy at a night.ogg", 25.70, 26.34)],
        "howl":  [("Jem howls.ogg", 0.05, 1.20),
                  ("Jem howls.ogg", 3.00, 4.40)],
    },
}
LOOPS = {"purr", "purrpet"}
LEVEL = {"bark": 0.75, "howl": 0.8}           # barks are loud - sit them a bit lower


def decode(path):
    dec = QAudioDecoder()
    fmt = QAudioFormat()
    fmt.setSampleRate(SR)
    fmt.setChannelCount(1)
    fmt.setSampleFormat(QAudioFormat.Float)
    dec.setAudioFormat(fmt)
    dec.setSource(QUrl.fromLocalFile(str(path.resolve())))
    chunks, err, loop = [], [], QEventLoop()

    def ready():
        while dec.bufferAvailable():
            b = dec.read()
            f = b.format()
            fl = f.sampleFormat() == QAudioFormat.Float
            a = np.frombuffer(bytes(b.constData()), np.float32 if fl else np.int16).astype(np.float32)
            if not fl:
                a /= 32768
            if f.channelCount() > 1:
                a = a.reshape(-1, f.channelCount()).mean(1)
            assert f.sampleRate() == SR, f.sampleRate()
            chunks.append(a)

    dec.bufferReady.connect(ready)
    dec.finished.connect(loop.quit)
    dec.error.connect(lambda e: (err.append(dec.errorString()), loop.quit()))
    dec.start()
    loop.exec()
    if err:
        raise RuntimeError(f"{path}: {err[0]}")
    return np.concatenate(chunks)


def highpass(x, hz):
    return sosfiltfilt(butter(4, hz, "high", fs=SR, output="sos"), x)


def trim(x):
    """Cut leading/trailing silence inside the chosen window (keeps short pads)."""
    hop = int(SR * 0.005)
    env = np.sqrt(np.convolve(x ** 2, np.ones(hop * 2) / (hop * 2), "same"))
    on = np.flatnonzero(env > env.max() * 0.06)
    if not len(on):
        return x
    a = max(0, on[0] - int(SR * 0.02))
    b = min(len(x), on[-1] + int(SR * 0.08))
    return x[a:b]


def fade(x, fin=0.008, fout=0.06):
    n_in, n_out = min(len(x) // 4, int(SR * fin)), min(len(x) // 3, int(SR * fout))
    x = x.copy()
    x[:n_in] *= np.linspace(0, 1, n_in)
    x[-n_out:] *= np.linspace(1, 0, n_out) ** 1.5
    return x


def make_loop(x, xf=0.6):
    """Seamless loop: crossfade the tail into the head (equal-power)."""
    n = int(SR * xf)
    t = np.linspace(0, np.pi / 2, n)
    head, tail = x[:n], x[-n:]
    body = x[n:-n]
    return np.concatenate([body, tail * np.cos(t) + head * np.sin(t)])


def write_wav(path, data):
    import wave
    pcm = (np.clip(data, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


def main():
    QCoreApplication.instance() or QCoreApplication(sys.argv[:1])
    cache = {}
    used = {}
    for pet, kinds in CLIPS.items():
        d = OUT / pet
        d.mkdir(parents=True, exist_ok=True)
        for old in d.glob("*.wav"):
            old.unlink()
        for kind, clips in kinds.items():
            for i, (src, a, b) in enumerate(clips, start=1):
                if src not in cache:
                    cache[src] = decode(SRC / src)
                x = cache[src][int(a * SR):int(b * SR)].astype(np.float64)
                x = highpass(x, 60 if kind in LOOPS else 120)
                if kind in LOOPS:
                    x = make_loop(x)
                    x = x / (np.abs(x).max() + 1e-9) * 0.7
                else:
                    x = fade(trim(x))
                    x = x / (np.abs(x).max() + 1e-9) * 0.9 * LEVEL.get(kind, 1.0)
                name = f"{kind}{i}.wav"
                write_wav(d / name, x)
                used.setdefault(src, []).append(f"{pet}/{name}")
                print(f"{pet}/{name:12} {len(x) / SR:5.2f}s  <- {src} [{a:.2f}-{b:.2f}]")
    credits = {c["file"]: c for c in json.loads((SRC / "credits.json").read_text())}
    lines = ["# Sound credits", "",
             "All pet sounds are real recordings from Wikimedia Commons, trimmed and level-matched.",
             "Clips made from CC BY-SA recordings are themselves shared under the same licence.", ""]
    for src, outs in sorted(used.items()):
        c = credits[src]
        lines += [f"- **{src}** by {c['author']} - {c['license']}"
                  + (f" ({c['license_url']})" if c.get("license_url") else ""),
                  f"  Source: {c['source']}", f"  Used for: {', '.join(outs)}", ""]
    (OUT / "CREDITS.md").write_text("\n".join(lines))
    print("wrote", OUT / "CREDITS.md")


if __name__ == "__main__":
    main()
