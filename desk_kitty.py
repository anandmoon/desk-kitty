#!/usr/bin/env python3
"""
Desk Kitty - a little kitten (or Rottweiler puppy) that lives on your desktop.

    pip install PySide6 pillow numpy scipy
    pythonw desk_kitty.py                 (no console window)
    python  desk_kitty.py --pet puppy     (switch any time: right-click > Pet)
    python  desk_kitty.py --sound         (sounds start muted; or right-click > Sounds)
    python  desk_kitty.py --size 120      (bigger pet)
    python  desk_kitty.py --debug         (exports extracted frames to ./frames_debug/<pet>)
"""
import sys, math, random, time, argparse
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

from PySide6.QtCore import Qt, QTimer, QPoint, QPointF, QRectF, QSettings
from PySide6.QtGui import (QPixmap, QImage, QPainter, QCursor, QIcon, QTransform, QColor, QFont, QGuiApplication,
                           QActionGroup)
from PySide6.QtWidgets import QApplication, QWidget, QSystemTrayIcon, QMenu, QMessageBox

IS_WIN = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"

# ----------------------------------------------------------------- settings
# Pets share one animation layout (ANIMS / EXPECTED_ROWS); each has its own sheet and voice.
SPECIES = {
    "kitten": dict(label="Kitten", sheet="cat_sheet.png", call="kitty"),
    "puppy":  dict(label="Puppy",  sheet="puppy_sheet.png", call="pup"),
}
DEFAULT_SPECIES = "kitten"
CAT_HEIGHT = 90            # on-screen height of the sitting cat (logical px)
GRAVITY = 2600.0
WALK_SPEED = 70.0          # px/s at default size
RUN_SPEED = 270.0
MAX_JUMP = 480             # max height it will leap onto a window
BG_MIN_BRIGHTNESS = 215    # background keying: bright...
BG_MAX_SATURATION = 12     # ...and nearly grey/white
HOLE_MIN_AREA = 120        # enclosed white gaps (e.g. inside a curled tail) bigger than this become transparent

# Sheet rows from top (0) -> animations.  start/end slice the row's frames.
# mode: loop | once | pingpong (once, there and back) | pingpong_loop
ANIMS = {
    "idle":    dict(row=0, fps=8,   mode="loop", hold=(1.5, 4.5)),   # sit + blink
    "walk":    dict(row=1, fps=11,  mode="loop"),
    "run":     dict(row=2, fps=16,  mode="loop"),
    "look":    dict(row=3, fps=4,   mode="once"),                     # sit, look around
    "sleep":   dict(row=4, fps=2.2, mode="loop"),
    "wake":    dict(row=5, fps=8,   mode="once"),                     # wake -> stretch -> sit
    "stretch": dict(row=5, start=2, fps=7, mode="once"),
    "play":    dict(row=6, end=4,   fps=10, mode="pingpong"),         # paw swat
    "groom":   dict(row=6, start=4, fps=5, mode="loop"),
    "lie":     dict(row=7, end=4,   fps=3, mode="pingpong_loop"),
    "sit_up":  dict(row=7, start=4, fps=9, mode="once"),
    "crouch":  dict(row=7, end=1,   fps=1, mode="loop"),
    "air":     dict(row=5, start=3, end=4, fps=1, mode="loop"),
    "dangle":  dict(row=2, start=5, end=6, fps=1, mode="loop"),
}
EXPECTED_ROWS = [9, 9, 8, 7, 8, 8, 8, 8]
# Sounds are triggered by *events*; each pet maps an event to its own sound kinds (a random clip
# from any listed kind that exists; loops use the first kind found). Sound files live in sounds/<pet>/<kind><n>.wav, e.g. sounds/puppy/bark2.wav.
EVENT_SOUNDS = {
    "kitten": dict(greet=("meow",), startle=("mew",), play=("chirp", "mew"), complain=("yowl",),
                   yawn=("yawn", "mew"), happy=("happy",), curious=("mew",), chatter=("meow",),
                   sleep_loop=("purr",), pet_loop=("purrpet", "purr")),
    "puppy":  dict(greet=("bark",), startle=("yip",), play=("yip", "bark"), complain=("whine", "howl"),
                   yawn=("whine",), happy=("yip", "bark"), curious=("whine", "yip"), chatter=("bark", "yip"),
                   sleep_loop=("snore",), pet_loop=("pant",)),
}
LOOP_KINDS = {"purr", "purrpet", "pant", "snore"}
# event played when the pet enters a state: (event, chance).  Clicks / drags add their own.
STATE_SOUNDS = {
    "wake":    ("yawn", 1.0),     # waking up -> big yawn
    "stretch": ("yawn", 0.35),
    "look":    ("curious", 0.35),
    "sit_up":  ("curious", 0.2),
    "play":    ("play", 0.6),     # swatting at the cursor
    "chase":   ("play", 0.5),     # spotted the cursor - on the hunt
    "crouch":  ("play", 0.45),    # about to leap onto a window
}
SKIP_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
                "Windows.UI.Core.CoreWindow", "NotifyIconOverflowWindow"}


APP_VERSION = "1.1.0"
SOUND_VOLUME = 0.55        # 0..1
VOCAL_GAP = 1.4            # min seconds between two meows (so it never gets spammy)
IDLE_MEOW_CHANCE = 0.12    # chance of a random meow when the cat picks its next activity


def clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def resource_path(name):
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / name


# ------------------------------------------------------------------ sounds
# All cat sounds are synthesised at startup (no audio files to ship): a harmonic voice whose
# pitch glides up and down while formant "mouth shapes" move m -> i -> a -> o -> w.
SR = 44100


def _curve(keys, n):
    """Smooth (cosine-eased) curve through [(pos 0..1, value), ...], n samples."""
    u = np.linspace(0, 1, n)
    out = np.empty(n)
    for (p0, v0), (p1, v1) in zip(keys, keys[1:]):
        m = (u >= p0) & (u <= p1)
        w = (1 - np.cos(np.pi * (u[m] - p0) / max(p1 - p0, 1e-9))) / 2
        out[m] = v0 + (v1 - v0) * w
    return out


def _voice(dur, pitch, mouth, vib=0.015, rough=0.0, breath=0.04, rng=None):
    """pitch: [(pos, Hz)]; mouth: [(pos, openness 0..1)] - open mouth = 'aa', closed = 'mm/ww'."""
    rng = rng or np.random.default_rng()
    n = int(dur * SR)
    t = np.arange(n) / SR
    f0 = _curve(pitch, n)
    f0 *= 1 + vib * np.sin(2 * np.pi * rng.uniform(5, 7) * t + rng.uniform(0, 6))
    f0 *= 1 + 0.004 * np.convolve(rng.standard_normal(n), np.ones(400) / 20, "same")   # jitter
    phase = 2 * np.pi * np.cumsum(f0) / SR
    op = _curve(mouth, n)
    F1, F2 = 300 + 650 * op, 1100 + 900 * np.sin(np.pi * np.clip(op * 1.1, 0, 1))   # closed / ee / aa
    sig = np.zeros(n)
    for k in range(1, 40):
        fk = k * f0
        if fk.min() > 9000:
            break
        amp = (np.exp(-((fk - F1) / 260) ** 2) + 0.7 * np.exp(-((fk - F2) / 380) ** 2)
               + 0.25 * np.exp(-((fk - 3200) / 700) ** 2) + 0.08 / k)
        amp *= fk < 10000
        sig += amp * np.sin(k * phase)
    if rough:                                      # growly sub-harmonic for yowls
        sig *= 1 + rough * np.sin(phase / 2)
    sig += breath * rng.standard_normal(n) * op
    env = (0.25 + 0.75 * op) * np.minimum(1, t / 0.025) * np.minimum(1, (dur - t) / 0.08)
    return sig * env


def _purr(dur, rng):
    """Low rumbling purr built from ~25 Hz throat pulses, louder on the breath out."""
    n = int(dur * SR)
    t = np.arange(n) / SR
    cycles = max(1, round(dur / 1.6))                        # whole breaths -> loops seamlessly
    breath = np.sin(np.pi * t * cycles / dur) ** 2
    rate = 26 - 3 * (np.sin(2 * np.pi * t * cycles / dur) < 0)
    ph = np.cumsum(rate) / SR
    ph *= round(ph[-1]) / ph[-1]                             # whole number of pulses per loop
    pulse = (0.5 - 0.5 * np.cos(2 * np.pi * ph)) ** 3        # smooth throat pulses (no clicks)
    from scipy.signal import butter, sosfilt
    sig = rng.standard_normal(n) * pulse * (0.3 + 0.7 * breath)
    sig = sosfilt(butter(4, [50, 700], "band", fs=SR, output="sos"), np.concatenate([sig, sig]))[n:]  # wrap-around filter -> seamless loop
    return sig / (np.abs(sig).max() + 1e-9) * 0.7


def synth_sounds(rng=None):
    rng = rng or np.random.default_rng(7)
    r = lambda a, b: rng.uniform(a, b)
    S = {}
    for i in range(4):                             # everyday meows: "mi-aaa-ow"
        p = r(0.85, 1.2)
        S[f"meow{i}"] = _voice(r(0.5, 0.75), [(0, 420 * p), (0.3, 780 * p), (0.65, 690 * p), (1, 430 * p)],
                               [(0, 0.05), (0.18, 0.5), (0.45, 1.0), (0.8, 0.55), (1, 0.05)], rng=rng)
    for i in range(3):                             # tiny "mew?" - curious / surprised
        p = r(0.95, 1.2)
        S[f"mew{i}"] = _voice(r(0.18, 0.26), [(0, 750 * p), (0.6, 1050 * p), (1, 980 * p)],
                              [(0, 0.1), (0.35, 0.85), (1, 0.15)], vib=0.008, rng=rng)
    for i in range(3):                             # chirp / trill "mrrrp!" - hunting, playing, pouncing
        p = r(0.9, 1.15)
        v = _voice(r(0.28, 0.36), [(0, 380 * p), (0.7, 720 * p), (1, 650 * p)],
                   [(0, 0.05), (0.5, 0.45), (0.85, 0.8), (1, 0.1)], vib=0.0, rng=rng)
        tt = np.arange(len(v)) / SR
        S[f"chirp{i}"] = v * (0.55 + 0.45 * np.sin(2 * np.pi * 28 * tt))        # rolled r
    for i in range(2):                             # long complaining "mrrrOOOW" - picked up / thrown
        p = r(0.8, 0.95)
        S[f"yowl{i}"] = _voice(r(0.95, 1.2), [(0, 330 * p), (0.25, 620 * p), (0.6, 560 * p), (1, 300 * p)],
                               [(0, 0.05), (0.3, 1.0), (0.7, 0.7), (1, 0.05)], vib=0.035, rough=0.35, rng=rng)
    v = _voice(1.1, [(0, 520), (0.2, 600), (0.55, 380), (1, 300)],          # sleepy yawn "mrraaauh"
               [(0, 0.05), (0.15, 0.35), (0.45, 1.0), (0.85, 0.6), (1, 0.0)], vib=0.01, breath=0.15, rng=rng)
    S["yawn"] = v
    S["happy"] = _voice(0.4, [(0, 600), (0.4, 860), (1, 700)],              # short happy "mrrow"
                        [(0, 0.05), (0.4, 0.9), (1, 0.1)], vib=0.01, rng=rng)
    S["purr"] = _purr(3.2, rng)
    for k, v in S.items():
        if k != "purr":                            # purr is already normalised
            S[k] = v / max(1e-9, np.abs(v).max()) * 0.85
    return S


def write_wav(path, data):
    import wave
    pcm = (np.clip(data, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


class Voice:
    """Plays each pet's sounds: recordings from sounds/<pet>/ first, synthesised kitten sounds as a
    fallback. Off by default. Silently does nothing if Qt Multimedia is unavailable."""

    def __init__(self, enabled=False):
        self.enabled, self.sets, self.species, self.last, self.loop_on = enabled, {}, None, -99.0, None
        try:
            from PySide6.QtMultimedia import QSoundEffect
            self.QSoundEffect = QSoundEffect
        except Exception as e:                                # no audio backend: stay quiet
            print(f"[desk-kitty] sounds disabled: {e}")
            self.QSoundEffect = None

    def _effect(self, path, kind):
        from PySide6.QtCore import QUrl
        e = self.QSoundEffect()
        e.setSource(QUrl.fromLocalFile(str(path)))
        e.setVolume(SOUND_VOLUME * (0.6 if kind in LOOP_KINDS else 1.0))
        if kind in LOOP_KINDS:
            e.setLoopCount(self.QSoundEffect.Loop.Infinite.value)
        return e

    def _load(self, species):
        if species in self.sets or not self.QSoundEffect:
            return
        files = {}
        for f in sorted((resource_path("sounds") / species).glob("*.wav")):
            files.setdefault(f.stem.rstrip("0123456789_-"), []).append(f)
        if species == "kitten" and not files:                 # recordings missing: synthesised fallback
            from PySide6.QtCore import QStandardPaths
            cache = Path(QStandardPaths.writableLocation(QStandardPaths.CacheLocation) or Path.home() / ".cache") \
                / "desk-kitty-sounds"
            cache.mkdir(parents=True, exist_ok=True)
            for name, data in synth_sounds().items():
                path = cache / f"{name}.wav"
                write_wav(path, data)
                files.setdefault(name.rstrip("0123456789"), []).append(path)
        self.sets[species] = {k: [self._effect(f, k) for f in fs] for k, fs in files.items()}

    def set_species(self, species):
        self.stop_all()
        self.species = species
        self._load(species)

    def _kinds(self, event):
        """All clips for an event, pooled across its kinds (e.g. puppy 'play' = yips + barks)."""
        fx = self.sets.get(self.species, {})
        kinds = [k for k in EVENT_SOUNDS.get(self.species, {}).get(event, ()) if fx.get(k)]
        return (kinds[0] if kinds else None), [e for k in kinds for e in fx[k]]

    def say(self, event, chance=1.0, force=False):
        """event: greet | startle | play | complain | yawn | happy | curious | chatter.
        Throttled so the pet never talks over itself."""
        if not self.enabled or random.random() > chance:
            return
        now = time.monotonic()
        if not force and now - self.last < VOCAL_GAP:
            return
        kind, opts = self._kinds(event)
        if not opts:
            return
        for k, effects in self.sets.get(self.species, {}).items():   # one voice at a time
            if k not in LOOP_KINDS:
                for e in effects:
                    if e.isPlaying():
                        e.stop()
        self.last = now
        random.choice(opts).play()

    def loops(self, sleeping, petted):
        """Keeps the right background loop going (purr / pant / snore) - or none."""
        want = self._kinds("pet_loop" if petted else "sleep_loop")[1][:1] if (sleeping or petted) and self.enabled else []
        want = want[0] if want else None
        if want is self.loop_on:
            return
        if self.loop_on is not None:
            self.loop_on.stop()
        self.loop_on = want
        if want is not None:
            want.play()

    def stop_all(self):
        for effects in self.sets.values():
            for es in effects.values():
                for e in es:
                    e.stop()
        self.loop_on = None

    def set_enabled(self, on):
        self.enabled = on
        if not on:
            self.stop_all()


# ----------------------------------------------------------- sprite extraction
def extract_rows(path):
    """Key out the white background, find every sprite, group into rows,
    and place every frame on one shared canvas anchored at the feet."""
    px = np.asarray(Image.open(path).convert("RGBA")).astype(np.int16)
    rgb, alpha = px[..., :3], px[..., 3]
    mx, mn = rgb.max(2), rgb.min(2)
    cand = ((mn >= BG_MIN_BRIGHTNESS) & ((mx - mn) <= BG_MAX_SATURATION)) | (alpha < 16)

    # background = bright pixels connected to the image border (cream fur is fenced in by outlines)
    lbl, _ = ndimage.label(cand)
    edge = np.unique(np.concatenate([lbl[0], lbl[-1], lbl[:, 0], lbl[:, -1]]))
    bg = np.isin(lbl, edge[edge > 0])
    inner = cand & ~bg                                   # enclosed white gaps
    lab_i, n_i = ndimage.label(inner)
    if n_i:
        idx = np.arange(1, n_i + 1)
        areas = ndimage.sum(np.ones_like(mn), lab_i, idx)
        means = ndimage.mean(mn, lab_i, idx)
        bg |= np.isin(lab_i, idx[(areas > HOLE_MIN_AREA) & (means > 246)])

    fg = ndimage.binary_opening(~bg, iterations=1)
    a = np.where(fg, 255.0, 0.0)
    ring = fg & ndimage.binary_dilation(~fg)             # soften light halo on the outer edge
    soft = np.clip((255 - mn) / 70.0, 0, 1) * 255
    a[ring] = np.minimum(a[ring], soft[ring])
    out = np.dstack([rgb, a]).astype(np.uint8)

    # The sheet's rows are packed tightly (ears/tails nearly touch the row above), so cut it
    # into row bands at the emptiest line near each nominal row boundary first. Otherwise
    # cats from neighbouring rows get merged into one "frame" and show up stacked.
    n_rows = len(EXPECTED_ROWS)
    Hs = fg.shape[0]
    prof = ndimage.uniform_filter1d(fg.sum(1).astype(np.float32), 5)
    step = Hs / n_rows
    cuts = [0]
    for k in range(1, n_rows):
        lo, hi = int(k * step - step * 0.35), int(k * step + step * 0.35)
        seg = prof[lo:hi]
        zeros = np.flatnonzero(seg <= seg.min() + 0.5)
        cuts.append(lo + int(zeros[len(zeros) // 2]))
    cuts.append(Hs)
    band_of_y = np.searchsorted(cuts, np.arange(Hs), side="right") - 1

    # a stray component that pokes a few pixels across a cut stays whole with its own row
    raw, n_raw = ndimage.label(fg)
    owner = np.broadcast_to(band_of_y[:, None], fg.shape).copy()
    for i, sl in enumerate(ndimage.find_objects(raw), start=1):
        m = raw[sl] == i
        b = owner[sl][m]
        counts = np.bincount(b, minlength=n_rows)
        if counts.max() >= 0.85 * m.sum():
            owner[sl][m] = int(counts.argmax())

    rows = []
    for b in range(n_rows):
        band_fg = fg & (owner == b)
        lab, _ = ndimage.label(ndimage.binary_dilation(band_fg, iterations=5) & (band_of_y[:, None] == b) | band_fg)
        sprites = []
        for i, sl in enumerate(ndimage.find_objects(lab), start=1):
            if sl is None:
                continue
            mask = (lab[sl] == i) & band_fg[sl]
            if not mask.any():
                continue
            ys, xs = np.nonzero(mask)
            y0, y1 = sl[0].start + ys.min(), sl[0].start + ys.max() + 1
            x0, x1 = sl[1].start + xs.min(), sl[1].start + xs.max() + 1
            crop = out[y0:y1, x0:x1].copy()
            sub = mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
            crop[..., 3] = np.where(sub, crop[..., 3], 0)
            w = crop[..., 3].astype(np.float32)
            cx = float((w.sum(0) * np.arange(x1 - x0)).sum() / max(w.sum(), 1))
            sprites.append(dict(img=crop, area=int(mask.sum()), x0=x0, cy=(y0 + y1) / 2, h=y1 - y0, cx=cx))
        if sprites:
            rows.append(sprites)

    med = np.median([s["area"] for r in rows for s in r])
    rows = [[s for s in r if s["area"] > 0.2 * med] for r in rows]
    rows = [sorted(r, key=lambda s: s["x0"]) for r in rows if r]
    sprites = [s for r in rows for s in r]

    half = max(max(s["cx"], s["img"].shape[1] - s["cx"]) for s in sprites) + 2
    W, H = int(math.ceil(half * 2)), max(s["h"] for s in sprites) + 1
    img_rows = []
    for r in rows:
        out_row = []
        for s in r:
            canvas = np.zeros((H, W, 4), np.uint8)
            h, w = s["img"].shape[:2]
            ox, oy = int(round(W / 2 - s["cx"])), H - h
            ox = clamp(ox, 0, W - w)
            canvas[oy:oy + h, ox:ox + w] = s["img"]
            out_row.append(Image.fromarray(canvas, "RGBA"))
        img_rows.append(out_row)

    counts = [len(r) for r in img_rows]
    if counts != EXPECTED_ROWS:
        print(f"[desk-kitty] found rows {counts}, expected {EXPECTED_ROWS} - run with --debug and adjust ANIMS")
    return img_rows, float(np.median([s["h"] for s in rows[0]]))


def export_debug(rows, folder):
    folder.mkdir(exist_ok=True)
    for r, row in enumerate(rows):
        for i, f in enumerate(row):
            f.save(folder / f"row{r}_frame{i}.png")
    print(f"Exported frames to {folder}  rows: {[len(r) for r in rows]}")


def to_pixmap(pil):
    qi = QImage(pil.tobytes("raw", "RGBA"), pil.width, pil.height, QImage.Format_RGBA8888)
    return QPixmap.fromImage(qi.copy())


class Sprites:
    def __init__(self, rows, ref_h):
        self.rows, self.ref_h, self.anims = rows, ref_h, {}

    def build(self, cat_h):
        s = cat_h / self.ref_h
        W0, H0 = self.rows[0][0].size
        self.w, self.h = max(1, round(W0 * s)), max(1, round(H0 * s))
        res = Image.LANCZOS if s < 1 else Image.NEAREST
        scaled = [[to_pixmap(f.resize((self.w, self.h), res)) for f in row] for row in self.rows]
        flip = QTransform().scale(-1, 1)
        self.anims = {}
        for name, spec in ANIMS.items():
            row = scaled[min(spec["row"], len(scaled) - 1)]
            frames = row[spec.get("start", 0):spec.get("end")] or row[:1]
            n, mode = len(frames), spec["mode"]
            if mode == "pingpong":
                seq = list(range(n)) + list(range(n - 2, -1, -1))
            elif mode == "pingpong_loop":
                seq = list(range(n)) + list(range(n - 2, 0, -1))
            else:
                seq = list(range(n))
            self.anims[name] = dict(left=frames, right=[f.transformed(flip) for f in frames],
                                    seq=seq, fps=spec["fps"], loop=mode in ("loop", "pingpong_loop"),
                                    hold=spec.get("hold"))


class Player:
    def __init__(self):
        self.name, self.a, self.i, self.t, self.done, self.dur = None, None, 0, 0.0, False, 0.1

    def play(self, name, anim):
        self.name, self.a, self.i, self.t, self.done = name, anim, 0, 0.0, False
        self.dur = self._d(0)

    def _d(self, i):
        if i == 0 and self.a["hold"]:
            return random.uniform(*self.a["hold"])
        return 1.0 / self.a["fps"]

    def update(self, dt):
        if self.done or not self.a:
            return
        self.t += dt
        while self.t >= self.dur:
            self.t -= self.dur
            if self.i + 1 < len(self.a["seq"]):
                self.i += 1
            elif self.a["loop"]:
                self.i = 0
            else:
                self.done, self.t = True, 0.0
                break
            self.dur = self._d(self.i)

    def pixmap(self, facing):
        frames = self.a["right"] if facing > 0 else self.a["left"]
        return frames[self.a["seq"][self.i]]


# ------------------------------------------------------------- Windows helpers
def logical_to_phys(x, y):
    s = QGuiApplication.screenAt(QPoint(int(x), int(y))) or QGuiApplication.primaryScreen()
    g, d = s.geometry(), s.devicePixelRatio()
    return int(g.x() + (x - g.x()) * d), int(g.y() + (y - g.y()) * d)


def phys_rect_to_logical(r):
    l, t, rr, b = r
    cx, cy = (l + rr) // 2, t + 2
    scr = QGuiApplication.primaryScreen()
    for s in QGuiApplication.screens():
        g, d = s.geometry(), s.devicePixelRatio()
        if g.x() <= cx < g.x() + g.width() * d and g.y() <= cy < g.y() + g.height() * d:
            scr = s
            break
    g, d = scr.geometry(), scr.devicePixelRatio()
    return (g.x() + (l - g.x()) / d, g.y() + (t - g.y()) / d,
            g.x() + (rr - g.x()) / d, g.y() + (b - g.y()) / d)


if IS_WIN:
    import ctypes
    from ctypes import wintypes
    user32, dwmapi = ctypes.windll.user32, ctypes.windll.dwmapi
    HWND = wintypes.HWND
    for fn in ("IsWindow", "IsWindowVisible", "IsIconic", "GetWindowTextLengthW"):
        getattr(user32, fn).argtypes = [HWND]
    user32.GetClassNameW.argtypes = [HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowRect.argtypes = [HWND, ctypes.POINTER(wintypes.RECT)]
    user32.WindowFromPoint.argtypes = [wintypes.POINT]
    user32.WindowFromPoint.restype = HWND
    user32.GetAncestor.argtypes = [HWND, ctypes.c_uint]
    user32.GetAncestor.restype = HWND
    user32.GetForegroundWindow.restype = HWND
    user32.MonitorFromWindow.argtypes = [HWND, wintypes.DWORD]
    user32.MonitorFromWindow.restype = ctypes.c_void_p
    user32.SetWindowPos.argtypes = [HWND, HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
    dwmapi.DwmGetWindowAttribute.argtypes = [HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, HWND, wintypes.LPARAM)

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]
    user32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.POINTER(MONITORINFO)]

    class Win:
        @staticmethod
        def prepare(h):   # never steal focus, no taskbar button
            get = getattr(user32, "GetWindowLongPtrW", None) or user32.GetWindowLongW
            set_ = getattr(user32, "SetWindowLongPtrW", None) or user32.SetWindowLongW
            get.argtypes, get.restype = [HWND, ctypes.c_int], ctypes.c_ssize_t
            set_.argtypes, set_.restype = [HWND, ctypes.c_int, ctypes.c_ssize_t], ctypes.c_ssize_t
            set_(h, -20, get(h, -20) | 0x08000000 | 0x00000080)   # WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW

        @staticmethod
        def keep_on_top(h):
            user32.SetWindowPos(h, HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)

        @staticmethod
        def z_order():
            out = []
            cb = WNDENUMPROC(lambda h, _: (out.append(h), True)[1])
            user32.EnumWindows(cb, 0)
            return out

        @staticmethod
        def class_name(h):
            buf = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(h, buf, 256)
            return buf.value

        @staticmethod
        def usable(h):
            if not h or not user32.IsWindow(h) or not user32.IsWindowVisible(h) or user32.IsIconic(h):
                return False
            cloaked = ctypes.c_int(0)
            dwmapi.DwmGetWindowAttribute(h, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
            return cloaked.value == 0 and user32.GetWindowTextLengthW(h) > 0

        @staticmethod
        def rect(h):
            r = wintypes.RECT()
            if dwmapi.DwmGetWindowAttribute(h, 9, ctypes.byref(r), ctypes.sizeof(r)) != 0:
                if not user32.GetWindowRect(h, ctypes.byref(r)):
                    return None
            return (r.left, r.top, r.right, r.bottom)

        @staticmethod
        def top_visible(h, lx, ly, own):
            px, py = logical_to_phys(lx, ly + 4)
            w = user32.WindowFromPoint(wintypes.POINT(px, py))
            root = user32.GetAncestor(w, 2) if w else None
            return root in (h, own)

        @staticmethod
        def fullscreen_foreground(own):
            h = user32.GetForegroundWindow()
            if not h or h == own or Win.class_name(h) in SKIP_CLASSES:
                return False
            r = Win.rect(h)
            mi = MONITORINFO()
            mi.cbSize = ctypes.sizeof(MONITORINFO)
            if not r or not user32.GetMonitorInfoW(user32.MonitorFromWindow(h, 2), ctypes.byref(mi)):
                return False
            m = mi.rcMonitor
            return r[0] <= m.left and r[1] <= m.top and r[2] >= m.right and r[3] >= m.bottom


# --------------------------------------------------------------------- the cat
class Pet(QWidget):
    TOP, BOTTOM = 36, 6     # room for z's / hearts above, shadow below

    def __init__(self, sprite_bank, species, cat_h, voice, settings):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowDoesNotAcceptFocus | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        if IS_MAC:
            self.setAttribute(Qt.WA_MacAlwaysShowToolWindow)
        self.bank, self.settings, self.tray = sprite_bank, settings, None
        self.species, self.sp, self.player = species, sprite_bank(species), Player()
        self.facing, self.parts = -1, []
        self.energy, self.sleepy = 0.85, False
        self.state, self.st_t, self.st_dur = "air", 0.0, 0.0
        self.after = self.after_land = None
        self.grounded, self.vx, self.vy, self.spd = False, 0.0, 0.0, 0.0
        self.target, self.run_mode = 0.0, False
        self.perch = self.perch_rect = self.jump_target = self.jump_plan = None
        self.vis_t = self.curio_t = self.zz_t = self.chase_cool = 0.0
        self.cursor, self.cursor_idle, self.mspeed = (0, 0), 99.0, 0.0
        self.clicks, self.press, self.dragging, self.drag_hist = [], None, False, []
        self.hwnd, self.user_hidden = None, False
        self.voice, self.purr_t = voice, 0.0
        self.voice.set_species(species)
        self.set_size(cat_h)
        g = QGuiApplication.primaryScreen().availableGeometry()
        self.x, self.y = g.x() + g.width() * random.uniform(0.3, 0.7), g.y() + self.sp.h + 10
        self.set_state("air", "air")          # drops in from the top
        self.menu = self.build_menu()
        self.last_t = time.perf_counter()
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self.timer.start(16)
        self.house = QTimer(self)
        self.house.timeout.connect(self.housekeeping)
        self.house.start(1000)

    # ---------- setup
    def after_show(self):
        self.hwnd = int(self.winId())
        if IS_WIN:
            Win.prepare(self.hwnd)

    def set_size(self, cat_h):
        self.cat_h, self.k = cat_h, cat_h / 90.0
        self.settings.setValue("size", cat_h)
        self.sp.build(cat_h)
        self.resize(self.sp.w, self.sp.h + self.TOP + self.BOTTOM)
        self.font_ = QFont("Segoe UI") if IS_WIN else QFont(QApplication.font())   # system font elsewhere
        self.font_.setBold(True)
        self.font_.setPixelSize(int(11 * self.k) + 5)
        if self.player.name:
            self.player.play(self.player.name, self.sp.anims[self.player.name])

    def build_menu(self):
        m = QMenu()
        self.act_come = m.addAction(f"Come here, {SPECIES[self.species]['call']}!", self.cmd_come)
        pets = m.addMenu("Pet")
        grp = QActionGroup(m)
        self.pet_actions = {}
        for key, info in SPECIES.items():
            a = pets.addAction(info["label"], lambda key=key: self.set_species(key))
            a.setCheckable(True)
            a.setChecked(key == self.species)
            grp.addAction(a)
            self.pet_actions[key] = a
        m.addAction("Nap time", self.cmd_nap)
        m.addAction("Wake up", self.cmd_wake)
        sz = m.addMenu("Size")
        for label, h in (("Small", 64), ("Medium", 90), ("Large", 130)):
            sz.addAction(label, lambda h=h: self.set_size(h))
        m.addAction("Hide / show kitty", self.cmd_toggle)
        snd = m.addAction("Sounds")
        snd.setCheckable(True)
        snd.setChecked(self.voice.enabled)
        snd.toggled.connect(self.set_sound)
        m.addSeparator()
        m.addAction("About && credits…", self.cmd_about)
        m.addAction("Quit", QApplication.quit)
        return m

    def set_sound(self, on):
        self.voice.set_enabled(on)
        self.settings.setValue("sound", on)

    def set_species(self, key):
        if key == self.species:
            return
        try:
            sp = self.bank(key)
        except Exception as e:
            QMessageBox.warning(None, "Desk Kitty", f"Couldn't load the {SPECIES[key]['label'].lower()}:\n{e}")
            self.pet_actions[self.species].setChecked(True)
            return
        self.species, self.sp = key, sp
        self.voice.set_species(key)
        self.set_size(self.cat_h)
        self.act_come.setText(f"Come here, {SPECIES[key]['call']}!")
        self.pet_actions[key].setChecked(True)
        self.settings.setValue("pet", key)
        if self.tray:
            self.tray.setIcon(QIcon(self.sp.anims["idle"]["left"][0]))
        self.emit("♥")
        self.place()
        self.update()

    # ---------- animation helpers
    def anim(self, name, restart=False):
        if name == self.player.name and not restart:
            return
        self.player.play(name, self.sp.anims[name])

    def face(self, d):
        d = 1 if d > 0 else -1
        self.facing = d

    def set_state(self, st, anim=None, dur=0.0):
        if st != self.state and st in STATE_SOUNDS:
            self.voice.say(*STATE_SOUNDS[st])
        self.state, self.st_t, self.st_dur = st, 0.0, dur
        if anim:
            self.anim(anim, restart=True)

    def emit(self, ch, n=1, color=(255, 110, 150), y=0.75, x=0.12):
        for i in range(n):
            self.parts.append(dict(ch=ch, x=random.uniform(-0.12, 0.12) * self.sp.w + self.facing * self.sp.w * x,
                                   y=-self.sp.h * y, vx=random.uniform(-10, 10), vy=-random.uniform(22, 38),
                                   life=1.6, max=1.6, color=QColor(*color), delay=i * 0.22))

    # ---------- geometry
    def floor_y(self, x, y):
        cands = []
        for s in QGuiApplication.screens():
            g, a = s.geometry(), s.availableGeometry()
            if g.left() <= x <= g.right():
                cands.append(a.y() + a.height())
        if not cands:
            a = QGuiApplication.primaryScreen().availableGeometry()
            return a.y() + a.height()
        below = [b for b in cands if b >= y - 2]
        return min(below) if below else max(cands)

    def screen_avail(self):
        s = QGuiApplication.screenAt(QPoint(int(self.x), int(self.y) - 4)) or QGuiApplication.primaryScreen()
        return s.availableGeometry()

    def walk_bounds(self):
        m = self.sp.w * 0.3
        if self.perch:
            l, _, r, _ = self.perch_rect
        else:
            a = self.screen_avail()
            l, r = a.left(), a.right()
        return l + m, r - m

    def window_rect(self, h):
        if not IS_WIN or not Win.usable(h):
            return None
        r = Win.rect(h)
        return phys_rect_to_logical(r) if r else None

    def place(self):
        self.move(int(round(self.x - self.sp.w / 2)), int(round(self.y - self.sp.h - self.TOP)))

    # ---------- main loop
    def tick(self):
        now = time.perf_counter()
        dt, self.last_t = min(0.05, now - self.last_t), now
        self.track_cursor(dt)
        self.chase_cool = max(0.0, self.chase_cool - dt)
        if self.state != "dragged":
            if self.perch:
                self.update_perch(dt)
            if not self.grounded:
                self.physics(dt)
            else:
                self.st_t += dt
                self.think(dt)
        if self.state == "sleep":
            self.energy = min(1.0, self.energy + dt / 60)
        else:
            self.energy = max(0.0, self.energy - dt / (200 if self.spd > 150 * self.k else 600))
        self.player.update(dt)
        self.purr_t = max(0.0, self.purr_t - dt)
        self.voice.loops(self.state == "sleep", self.purr_t > 0 and self.state != "dragged")
        alive = []
        for p in self.parts:
            if p["delay"] > 0:
                p["delay"] -= dt
            else:
                p["life"] -= dt
                p["x"] += p["vx"] * dt
                p["y"] += p["vy"] * dt
            if p["life"] > 0:
                alive.append(p)
        self.parts = alive
        self.place()
        self.update()

    def track_cursor(self, dt):
        c = QCursor.pos()
        dx, dy = c.x() - self.cursor[0], c.y() - self.cursor[1]
        self.mspeed += (math.hypot(dx, dy) / max(dt, 1e-3) - self.mspeed) * min(1.0, dt * 8)
        self.cursor_idle = 0.0 if (dx or dy) else self.cursor_idle + dt
        self.cursor = (c.x(), c.y())
        self.curio_t += dt
        if self.curio_t > 0.7:
            self.curio_t = 0.0
            if (self.grounded and self.state in ("idle", "walk", "look", "groom")
                    and abs(c.x() - self.x) < 350 * self.k and -60 < self.y - c.y() < 400 * self.k
                    and self.mspeed > 350 and random.random() < 0.15 + 0.35 * self.energy):
                self.start_chase()

    # ---------- physics
    def launch(self, vx, vy, then=None, target=None):
        self.perch = self.perch_rect = None
        self.grounded, self.vx, self.vy = False, vx, vy
        self.after_land, self.jump_target = then, target
        self.set_state("air", "air")
        if abs(vx) > 20:
            self.face(vx)

    def physics(self, dt):
        self.vy = min(self.vy + GRAVITY * dt, 2600.0)
        nx, ny = self.x + self.vx * dt, self.y + self.vy * dt
        v = QGuiApplication.primaryScreen().virtualGeometry()
        half = self.sp.w * 0.3
        if nx < v.left() + half:
            nx, self.vx = v.left() + half, abs(self.vx) * 0.35
        elif nx > v.right() - half:
            nx, self.vx = v.right() - half, -abs(self.vx) * 0.35
        if ny - self.sp.h < v.top():
            ny, self.vy = v.top() + self.sp.h, abs(self.vy) * 0.2
        if self.jump_target and self.vy > 0:
            r = self.window_rect(self.jump_target)
            if r:
                l, t, rr, _ = r
                m = self.sp.w * 0.25
                if self.y <= t + 1 and ny >= t and l + m <= nx <= rr - m:
                    self.x, self.y = nx, t
                    self.perch, self.perch_rect = self.jump_target, r
                    return self.land()
        fy = self.floor_y(nx, self.y)
        if ny >= fy:
            self.x, self.y = nx, fy
            return self.land()
        self.x, self.y = nx, ny

    def land(self):
        self.grounded, self.vx, self.vy, self.spd, self.jump_target = True, 0.0, 0.0, 0.0, None
        then, self.after_land = self.after_land, None
        self.resume(then) if then else self.go_idle(short=True)

    def update_perch(self, dt):
        r = self.window_rect(self.perch)
        ok = r is not None
        if ok:
            l, t, rr, _ = r
            ol, _, orr, _ = self.perch_rect
            if abs((rr - l) - (orr - ol)) < 1:
                self.x += l - ol                          # ride along when the window is dragged
            s = QGuiApplication.screenAt(QPoint(int(self.x), int(t) + 5))
            m = self.sp.w * 0.2
            ok = s is not None and l + m <= self.x <= rr - m and t - s.geometry().top() > self.sp.h * 0.6
            self.vis_t += dt
            if ok and self.vis_t > 0.4:
                self.vis_t = 0.0
                ok = Win.top_visible(self.perch, self.x, t, self.hwnd)
            if ok:
                self.perch_rect, self.y = r, t
        if not ok:                                        # window gone / covered / maximized: fall
            self.perch = self.perch_rect = None
            self.grounded, self.vx, self.vy, self.after_land = False, 0.0, 0.0, None
            self.set_state("air", "air")

    # ---------- behaviour
    def go_idle(self, short=False):
        self.spd = 0.0
        self.set_state("idle", "idle", random.uniform(0.8, 2.0) if short else random.uniform(2.5, 7.0))

    def resume(self, after):
        if after and after[0] == "chase" and after[1] > 0.5:
            self.set_state("chase", None, after[1])
        elif after and after[0] == "sleep":
            self.start_sleep()
        else:
            self.go_idle(short=True)

    def start_walk(self, run):
        lo, hi = self.walk_bounds()
        span = (random.uniform(350, 1000) if run else random.uniform(80, 450)) * self.k
        d = random.choice((-1, 1))
        if ((hi - self.x) if d > 0 else (self.x - lo)) < 60 * self.k:
            d = -d
        self.target, self.run_mode = clamp(self.x + d * span, lo, hi), run
        self.set_state("walk", "run" if run else "walk")

    def start_chase(self):
        if self.grounded:
            self.set_state("chase", None, random.uniform(7, 15))

    def start_sleep(self):
        if self.perch:                                    # naps happen on the taskbar
            return self.jump_down(then=("sleep", 0))
        self.sleepy = True
        self.set_state("lie", "lie", random.uniform(2, 4))

    def jump_down(self, then=None):
        self.launch(self.facing * random.uniform(140, 260) * self.k,
                    -random.uniform(300, 450) * math.sqrt(self.k), then=then)

    def plan_window_jump(self):
        if not IS_WIN or self.perch:
            return None
        cands = []
        for h in Win.z_order()[:50]:
            if h == self.hwnd or not Win.usable(h) or Win.class_name(h) in SKIP_CLASSES:
                continue
            r = self.window_rect(h)
            if not r:
                continue
            l, t, rr, _ = r
            rise = self.y - t
            if rr - l < self.sp.w * 2 or not (70 * self.k < rise < MAX_JUMP * self.k):
                continue
            s = QGuiApplication.screenAt(QPoint(int((l + rr) / 2), int(t) + 5))
            if not s or t - s.geometry().top() < self.sp.h:
                continue
            m = self.sp.w * 0.45
            tx = clamp(self.x + random.uniform(-260, 260) * self.k, l + m, rr - m)
            if abs(tx - self.x) > 520 * self.k or not Win.top_visible(h, tx, t, self.hwnd):
                continue
            cands.append((h, tx, t))
            if len(cands) >= 4:
                break
        return random.choice(cands) if cands else None

    def do_jump(self, plan):
        h, tx, t = plan
        r = self.window_rect(h)
        if not r:
            return self.go_idle(short=True)
        t = r[1]
        extra = 40 * self.k
        vy = -math.sqrt(2 * GRAVITY * (self.y - t + extra))
        T = -vy / GRAVITY + math.sqrt(2 * extra / GRAVITY)
        self.launch((tx - self.x) / T, vy, target=h)

    def choose_next(self):
        tired = 1 - self.energy
        opts = {"walk": 28, "look": 10, "groom": 9, "lie": 6 + 14 * tired, "run": 9 * self.energy,
                "stretch": 5, "sleep": 30 * tired ** 2, "idle": 8}
        if IS_WIN and not self.perch:
            opts["jump_up"] = 8 * self.energy
        if self.perch:
            opts["jump_down"] = 9
        if self.cursor_idle < 2.0:
            opts["chase"] = 12 * self.energy
        pick = random.choices(list(opts), weights=list(opts.values()))[0]
        self.voice.say("chatter", IDLE_MEOW_CHANCE)       # chatty now and then
        if pick in ("walk", "run"):
            self.start_walk(pick == "run")
        elif pick == "look":
            self.set_state("look", "look")
        elif pick == "groom":
            self.set_state("groom", "groom", random.uniform(3, 7))
        elif pick == "lie":
            self.sleepy = False
            self.set_state("lie", "lie", random.uniform(5, 12))
        elif pick == "sleep":
            self.start_sleep()
        elif pick == "stretch":
            self.set_state("stretch", "stretch")
        elif pick == "jump_up":
            plan = self.plan_window_jump()
            if plan:
                self.jump_plan = plan
                self.face(plan[1] - self.x)
                self.set_state("crouch", "crouch", 0.45)
            else:
                self.start_walk(False)
        elif pick == "jump_down":
            self.jump_down()
        elif pick == "chase":
            self.start_chase()
        else:
            self.go_idle()

    def move_smooth(self, tx, top_speed, dt):
        d = tx - self.x
        dist = abs(d)
        if dist < 2:
            self.spd = 0.0
            return True
        want = min(top_speed, max(25 * self.k, dist * 3.0))
        self.spd += (want - self.spd) * min(1.0, dt * 5)
        if dist > 6:
            self.face(d)
        self.x += math.copysign(min(dist, self.spd * dt), d)
        running = self.player.name == "run"
        self.anim("run" if self.spd > (120 if running else 170) * self.k else "walk")
        return abs(tx - self.x) < 2

    def think(self, dt):
        if not self.perch:                                # stay glued to the taskbar
            fy = self.floor_y(self.x, self.y)
            if fy > self.y + 3:
                self.grounded = False
                return self.set_state("air", "air")
            self.y = fy
        st, cx, cy = self.state, self.cursor[0], self.cursor[1]

        if st == "idle":
            if abs(cx - self.x) < 400 * self.k and self.cursor_idle < 1.0 and abs(cx - self.x) > 30:
                self.face(cx - self.x)                    # watches your cursor
            if self.st_t > self.st_dur:
                self.choose_next()
        elif st == "walk":
            top = (RUN_SPEED if self.run_mode else WALK_SPEED) * self.k
            if self.move_smooth(self.target, top, dt):
                self.go_idle()
        elif st == "chase":
            remaining = self.st_dur - self.st_t
            if self.perch and cy > self.y + 150 * self.k:
                return self.jump_down(then=("chase", remaining))
            lo, hi = self.walk_bounds()
            tx = clamp(cx, lo, hi)
            if abs(tx - self.x) > 22 * self.k:
                far = abs(tx - self.x) > 200 * self.k
                self.move_smooth(tx, RUN_SPEED * self.k if far else WALK_SPEED * 1.5 * self.k, dt)
            else:
                self.spd = 0.0
                if abs(cx - self.x) > 6:
                    self.face(cx - self.x)
                above = self.y - cy
                if self.chase_cool <= 0 and -30 * self.k < above < self.sp.h * 1.2 and self.cursor_idle < 1.5:
                    self.chase_cool = random.uniform(0.6, 1.4)
                    self.after = ("chase", remaining)
                    return self.set_state("play", "play")
                if self.chase_cool <= 0 and self.sp.h * 1.2 <= above < 340 * self.k and self.cursor_idle < 1.0:
                    self.chase_cool = 1.2
                    return self.launch((cx - self.x) * 2.0, -math.sqrt(2 * GRAVITY * (above + 10 * self.k)),
                                       then=("chase", remaining))
                self.anim("idle")
            if self.st_t > self.st_dur or self.cursor_idle > 4.0:
                self.set_state("look", "look")
        elif st in ("look", "stretch", "wake", "sit_up"):
            if self.player.done:
                self.go_idle()
        elif st == "play":
            if self.player.done:
                a, self.after = self.after, None
                self.resume(a)
        elif st == "groom":
            if self.st_t > self.st_dur:
                self.go_idle()
        elif st == "lie":
            if self.st_t > self.st_dur:
                if self.sleepy or random.random() < 0.3 + 0.6 * (1 - self.energy):
                    self.sleepy = False
                    self.set_state("sleep", "sleep", random.uniform(30, 120))
                else:
                    self.set_state("sit_up", "sit_up")
        elif st == "sleep":
            self.zz_t += dt
            if self.zz_t > 1.3:
                self.zz_t = 0.0
                self.emit("z", color=(130, 150, 210), y=0.45, x=0.25)
            if self.st_t > self.st_dur:
                self.set_state("wake", "wake")
        elif st == "crouch":
            if self.st_t > self.st_dur:
                self.do_jump(self.jump_plan)

    # ---------- interaction
    def on_click(self):
        now = time.monotonic()
        self.clicks = [t for t in self.clicks if now - t < 2.0] + [now]
        if self.state == "sleep":
            self.emit("!", color=(255, 160, 40))
            self.energy = min(1.0, self.energy + 0.1)
            return self.set_state("wake", "wake")
        if not self.grounded:
            return
        if abs(self.cursor[0] - self.x) > 4:
            self.face(self.cursor[0] - self.x)
        if len(self.clicks) >= 3:                         # petting!
            self.emit("♥", 3)
            self.clicks.clear()
            self.after = None
            self.set_state("play", "play")
            self.purr_t = 4.0
            return self.voice.say("happy", force=True)
        r = random.random()
        if r < 0.35:
            self.emit("♥")
            self.set_state("look", "look")
            self.voice.say("greet", force=True)
        elif r < 0.6:
            self.emit("!", color=(255, 160, 40))
            self.launch(0, -math.sqrt(2 * GRAVITY * 45 * self.k))
            self.voice.say("startle", force=True)         # startled hop
        elif r < 0.85:
            self.after = None
            self.set_state("play", "play")
            self.voice.say("play", force=True)
        else:
            self.set_state("groom", "groom", random.uniform(2, 4))   # pretends not to care

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            g = e.globalPosition()
            self.press, self.dragging = g, False
            self.grab = (self.x - g.x(), self.y - g.y())
        elif e.button() == Qt.RightButton:
            self.menu.popup(e.globalPosition().toPoint())

    def mouseMoveEvent(self, e):
        if self.press is None:
            return
        g = e.globalPosition()
        if not self.dragging and (g - self.press).manhattanLength() > 6:
            self.dragging = True
            self.perch = self.perch_rect = self.jump_target = None
            self.grounded = False
            self.set_state("dragged", "dangle")
            self.voice.say("complain", force=True)        # put me down!
            self.drag_hist = []
        if self.dragging:
            self.x, self.y = g.x() + self.grab[0], g.y() + self.grab[1]
            self.drag_hist.append((time.perf_counter(), self.x, self.y))
            self.drag_hist = self.drag_hist[-8:]

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        if self.dragging:
            now = time.perf_counter()
            h = [p for p in self.drag_hist if now - p[0] < 0.1]
            vx = vy = 0.0
            if len(h) >= 2 and h[-1][0] > h[0][0]:
                vx = (h[-1][1] - h[0][1]) / (h[-1][0] - h[0][0])
                vy = (h[-1][2] - h[0][2]) / (h[-1][0] - h[0][0])
            self.launch(clamp(vx, -2500, 2500), clamp(vy, -2500, 2500))   # wheee
            if math.hypot(vx, vy) > 1400:
                self.voice.say("complain", force=True)
        elif self.press is not None:
            self.on_click()
        self.press, self.dragging = None, False

    # ---------- menu commands
    def cmd_come(self):
        if self.state in ("sleep", "lie"):
            self.set_state("wake", "wake")
        elif self.grounded:
            self.start_chase()
        else:
            self.after_land = ("chase", 10)

    def cmd_nap(self):
        if self.grounded:
            self.start_sleep()
        else:
            self.after_land = ("sleep", 0)

    def cmd_wake(self):
        if self.state in ("sleep", "lie"):
            self.set_state("wake", "wake")

    def cmd_about(self):
        credits = resource_path("sounds") / "CREDITS.md"
        text = credits.read_text(encoding="utf-8") if credits.exists() else "Sound credits file not found."
        box = QMessageBox()
        box.setWindowTitle("About Desk Kitty")
        box.setText(f"<b>Desk Kitty {APP_VERSION}</b><br>A kitten or Rottweiler puppy that lives on your desktop.")
        box.setInformativeText("Built with Qt / PySide6 (LGPL) and FFmpeg (LGPL). "
                               "Pet sounds are real recordings from Wikimedia Commons - details below.")
        box.setDetailedText(text)
        box.exec()

    def cmd_toggle(self):
        self.user_hidden = not self.user_hidden
        self.hide() if self.user_hidden else (self.show(), self.after_show())

    def housekeeping(self):
        if not IS_WIN or self.hwnd is None:
            return
        fs = Win.fullscreen_foreground(self.hwnd)
        if fs and self.isVisible():
            self.hide()                                   # don't bother you in games / videos
        elif not fs and not self.isVisible() and not self.user_hidden:
            self.show()
            self.after_show()
        if self.isVisible():
            Win.keep_on_top(self.hwnd)

    # ---------- drawing
    def paintEvent(self, _):
        if not self.player.a:
            return
        p = QPainter(self)
        # wipe the whole translucent window so no previous frame lingers underneath
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.fillRect(self.rect(), Qt.transparent)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        W, H, T = self.sp.w, self.sp.h, self.TOP
        if self.grounded and self.state != "dragged":
            sw = W * (0.6 if self.state in ("sleep", "lie") else 0.42)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 40))
            p.drawEllipse(QRectF(W / 2 - sw / 2, T + H - 4 * self.k, sw, 8 * self.k))
        p.drawPixmap(0, T, self.player.pixmap(self.facing))   # exactly one cat image per frame
        p.setFont(self.font_)
        for pt in self.parts:
            if pt["delay"] > 0:
                continue
            c = QColor(pt["color"])
            c.setAlphaF(min(1.0, max(0.0, pt["life"] / pt["max"]) * 1.5))
            p.setPen(c)
            p.drawText(QPointF(W / 2 + pt["x"], T + H + pt["y"]), pt["ch"])
        p.end()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pet", choices=list(SPECIES), help="which pet to show (default: last used)")
    ap.add_argument("--size", type=int, help=f"pet height in px (default: last used, else {CAT_HEIGHT})")
    ap.add_argument("--sound", action="store_true", help="turn sounds on (they start muted)")
    ap.add_argument("--debug", action="store_true", help="export the extracted frames to ./frames_debug")
    args = ap.parse_args()

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("Desk Kitty")
    settings = QSettings("DeskKitty", "Desk Kitty")

    cache = {}

    def bank(species):
        if species not in cache:
            sheet = resource_path(SPECIES[species]["sheet"])
            if not sheet.exists():
                raise FileNotFoundError(f"Sprite sheet not found: {sheet}")
            rows, ref_h = extract_rows(sheet)
            if args.debug:
                export_debug(rows, Path.cwd() / "frames_debug" / species)
            cache[species] = Sprites(rows, ref_h)
        return cache[species]

    species = args.pet or settings.value("pet", DEFAULT_SPECIES)
    if species not in SPECIES:
        species = DEFAULT_SPECIES
    size = args.size or int(settings.value("size", CAT_HEIGHT))
    sound = args.sound or str(settings.value("sound", "false")).lower() == "true"
    try:
        bank(species)
    except Exception as e:
        QMessageBox.critical(None, "Desk Kitty", str(e))
        return

    pet = Pet(bank, species, size, Voice(enabled=sound), settings)
    pet.show()
    pet.after_show()

    if QSystemTrayIcon.isSystemTrayAvailable():
        tray = QSystemTrayIcon(QIcon(pet.sp.anims["idle"]["left"][0]), app)
        tray.setToolTip("Desk Kitty")
        tray.setContextMenu(pet.menu)
        tray.show()
        pet.tray = tray
    sys.exit(app.exec())


if __name__ == "__main__":
    main()