#!/usr/bin/env python3
"""
Draws puppy_sheet.png - a chibi Rottweiler puppy with the SAME layout as cat_sheet.png
(8 rows, [9, 9, 8, 7, 8, 8, 8, 8] frames, facing left), so desk_kitty.py's ANIMS work as-is.

    .venv/bin/python make_puppy_sheet.py

The puppy is a posable puppet: every frame is a `pose` (body / haunch / 4 legs with simple IK /
tail / head with eyes, mouth and ears). Rows are built from a few key poses plus cycles.
"""
import math, os, sys
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt, QPointF, QRectF
from PySide6.QtGui import (QGuiApplication, QImage, QPainter, QPainterPath, QColor, QPen, QBrush,
                           QRadialGradient, QLinearGradient)

CELL_W, CELL_H = 240, 200
CX, G = 120, 190                       # cell anchor: centre x, ground y
ROWS = [9, 9, 8, 7, 8, 8, 8, 8]

INK = QColor("#120d0c")
BLACK, BLACK_HI, BLACK_FAR = QColor("#2b2422"), QColor("#4a3d39"), QColor("#1c1716")
TAN, TAN_HI, TAN_FAR = QColor("#b9662c"), QColor("#d98d4c"), QColor("#8f4d22")
EYE, NOSE, TONGUE, MOUTH = QColor("#2a160c"), QColor("#141010"), QColor("#ee7f93"), QColor("#4a1c20")
OUT = 2.6


# ------------------------------------------------------------------ poses
def P(**kw):
    base = dict(
        body=(12, -64, 108, 54, 0), haunch=(46, -62, 44, 48, 0), chest=(-30, -56, 34, 40, 0),
        nf=(-30, -58, -32, -7), ff=(-20, -58, -18, -7), nh=(48, -58, 52, -7), fh=(58, -58, 62, -7),
        flen=(28, 28), hlen=(28, 30), tail=(64, -76, -45, 32, -20),
        head=(-44, -100, 38, 0), eyes="open", mouth="closed", ears=0.0, look=(0.0, 0.0),
    )
    base.update(kw)
    return base


SIT = P(body=(6, -60, 72, 86, -8), chest=(-12, -80, 32, 30, 0), haunch=(28, -34, 60, 56, 0),
        nf=(-14, -66, -16, -7), ff=(4, -66, 4, -8), nh=(30, -30, 4, -7), fh=(22, -30, -4, -9),
        flen=(30, 30), hlen=(20, 22), tail=(50, -14, 5, 30, -35), head=(-6, -118, 40, 0))
STAND = P()
LIE = P(body=(14, -27, 116, 44, 0), chest=(-34, -24, 30, 30, 0), haunch=(40, -29, 50, 40, 0),
        nf=(-30, -26, -70, -7), ff=(-22, -28, -62, -9), nh=(40, -24, 8, -7), fh=(48, -26, 18, -9),
        flen=(22, 24), hlen=(20, 22), tail=(70, -28, 8, 30, -25), head=(-44, -64, 38, 0))
LIE_REST = dict(LIE, head=(-62, -40, 37, -10), eyes="closed", ears=6)
SLEEP = P(body=(8, -28, 120, 52, 0), chest=(0, 0, 0, 0, 0), haunch=(36, -30, 58, 46, 0),
          nf=(-24, -22, -54, -7), ff=(-18, -22, -46, -9), nh=(36, -24, 2, -7), fh=(42, -24, 8, -9),
          flen=(18, 20), hlen=(20, 22), tail=(64, -18, 25, 30, 30), head=(-52, -38, 37, -12),
          eyes="closed", ears=8)
BOW = P(body=(10, -58, 104, 50, -18), chest=(-30, -42, 30, 30, 0), haunch=(46, -76, 44, 48, 0),
        nf=(-30, -44, -68, -7), ff=(-22, -46, -60, -8), nh=(48, -72, 54, -7), fh=(58, -72, 64, -7),
        flen=(26, 26), hlen=(34, 36), tail=(64, -92, -70, 32, -10), head=(-54, -60, 38, -6), mouth="tongue")
LEAP = P(body=(8, -74, 116, 50, -6), haunch=(46, -78, 44, 46, 0), chest=(-32, -66, 30, 36, 0),
         nf=(-34, -70, -80, -46), ff=(-26, -70, -74, -38), nh=(50, -72, 94, -50), fh=(58, -72, 100, -42),
         tail=(66, -84, -20, 32, 0), head=(-50, -104, 38, -4), ears=-35, mouth="open")
HIND_STRETCH = P(body=(12, -62, 108, 54, 4), nh=(48, -58, 88, -12), fh=(58, -58, 90, -18),
                 head=(-46, -96, 38, 4), eyes="half", tail=(64, -72, -20, 32, -10))


def lerp(a, b, t):
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a + (b - a) * t
    if isinstance(a, tuple):
        return tuple(lerp(x, y, t) for x, y in zip(a, b))
    return a if t < 0.5 else b


def mix(a, b, t):
    return {k: lerp(a[k], b[k], t) for k in a}


def with_(pose, **kw):
    q = dict(pose)
    q.update(kw)
    return q


def shift(t, dx=0, dy=0):
    return (t[0] + dx, t[1] + dy) + tuple(t[2:])


# ------------------------------------------------------------------ drawing
def ellipse_path(x, y, w, h, ang):
    path = QPainterPath()
    path.addEllipse(QRectF(-w / 2, -h / 2, w, h))
    from PySide6.QtGui import QTransform
    return QTransform().translate(x, y).rotate(ang).map(path)


def fill(p, path, color, hi=None, out=True):
    if hi is not None:
        r = path.boundingRect()
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        g.setColorAt(0, hi)
        g.setColorAt(0.55, color)
        g.setColorAt(1, color.darker(115))
        brush = QBrush(g)
    else:
        brush = QBrush(color)
    p.setBrush(brush)
    p.setPen(QPen(INK, OUT, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin) if out else Qt.NoPen)
    p.drawPath(path)


def ik(hip, foot, l1, l2, bend):
    hx, hy = hip
    fx, fy = foot
    d = math.hypot(fx - hx, fy - hy)
    d = min(d, l1 + l2 - 0.01)
    if d < 1e-3:
        return (hx, hy)
    a = (l1 * l1 - l2 * l2 + d * d) / (2 * d)
    h = math.sqrt(max(0.0, l1 * l1 - a * a))
    ux, uy = (fx - hx) / d, (fy - hy) / d
    mx, my = hx + ux * a, hy + uy * a
    # perpendicular, pick the side given by bend (-1 knee to the front/left, +1 to the back/right)
    px, py = -uy, ux
    if px * bend < 0:
        px, py = -px, -py
    return (mx + px * h, my + py * h)


def stroke(p, pts, width, color):
    path = QPainterPath(QPointF(*pts[0]))
    for q in pts[1:]:
        path.lineTo(QPointF(*q))
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(INK, width + OUT * 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPath(path)
    p.setPen(QPen(color, width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPath(path)


def draw_leg(p, spec, lens, width, bend, far):
    hx, hy, fx, fy = spec
    knee = ik((hx, hy), (fx, fy), lens[0], lens[1], bend)
    black, tan = (BLACK_FAR, TAN_FAR) if far else (BLACK, TAN)
    stroke(p, [(hx, hy), knee, (fx, fy - 3)], width, black)
    # lower leg is tan (Rottweiler "socks")
    mid = (knee[0] + (fx - knee[0]) * 0.25, knee[1] + (fy - 3 - knee[1]) * 0.25)
    p.setPen(QPen(tan, width - 1, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawLine(QPointF(*mid), QPointF(fx, fy - 3))
    draw_paw(p, fx, fy, width, far)


def draw_paw(p, fx, fy, width, far):
    w, h = width * 1.25, width * 0.72
    fill(p, ellipse_path(fx - 2, fy - h / 2 + 1, w, h, 0), TAN_FAR if far else TAN, None if far else TAN_HI)
    p.setPen(QPen(INK, 1.3))
    for dx in (-w * 0.2, w * 0.08):
        p.drawLine(QPointF(fx - 2 + dx, fy - h * 0.55), QPointF(fx - 2 + dx, fy - h * 0.15))


def draw_tail(p, spec):
    bx, by, ang, ln, curl = spec
    pts, a, x, y = [(bx, by)], math.radians(ang), bx, by
    for i in range(6):
        a += math.radians(curl) / 6
        x += math.cos(a) * ln / 6
        y += math.sin(a) * ln / 6
        pts.append((x, y))
    stroke(p, pts, 9, BLACK)


def draw_head(p, x, y, R, tilt, eyes, mouth, ears, look):
    p.save()
    p.translate(x, y)
    p.rotate(tilt)

    def ear(ax, ay, side, extra):
        path = QPainterPath(QPointF(-0.30 * R, 0))
        path.cubicTo(-0.20 * R, -0.18 * R, 0.25 * R, -0.20 * R, 0.34 * R, -0.02 * R)
        path.cubicTo(0.36 * R, 0.30 * R, 0.20 * R, 0.62 * R, 0.02 * R, 0.80 * R)
        path.cubicTo(-0.14 * R, 0.62 * R, -0.36 * R, 0.30 * R, -0.30 * R, 0)
        from PySide6.QtGui import QTransform
        tr = QTransform().translate(ax, ay).rotate(side * (14 + extra))
        return tr.map(path)

    fill(p, ear(-0.80 * R, -0.50 * R, 1, ears), BLACK_FAR)                         # far ear (behind)
    skull = ellipse_path(0, 0, 2.08 * R, 1.84 * R, 0)
    g = QRadialGradient(QPointF(-0.3 * R, -0.5 * R), 1.6 * R)
    g.setColorAt(0, BLACK_HI)
    g.setColorAt(0.6, BLACK)
    g.setColorAt(1, BLACK.darker(120))
    p.setBrush(QBrush(g))
    p.setPen(QPen(INK, OUT))
    p.drawPath(skull)

    # tan markings: cheek, eyebrows (clipped to the skull)
    p.save()
    p.setClipPath(skull)
    p.setPen(Qt.NoPen)
    p.setBrush(TAN)
    p.drawEllipse(QPointF(0.46 * R, 0.42 * R), 0.30 * R, 0.24 * R)
    for ex in (-0.50, 0.20):
        p.drawEllipse(QPointF(ex * R, -0.44 * R), 0.13 * R, 0.085 * R)
    p.restore()

    # muzzle
    fill(p, ellipse_path(-0.40 * R, 0.42 * R, 1.18 * R, 0.80 * R, -4), TAN, TAN_HI)

    # eyes
    for ex, er in ((-0.50, 0.16), (0.20, 0.19)):
        cx_, cy_ = ex * R, -0.13 * R
        r = er * R
        if eyes == "closed":
            p.setPen(QPen(INK, 2.4, Qt.SolidLine, Qt.RoundCap))
            p.setBrush(Qt.NoBrush)
            p.drawArc(QRectF(cx_ - r, cy_ - r * 0.9, 2 * r, 1.6 * r), 200 * 16, 140 * 16)
            continue
        p.setPen(QPen(INK, 1.6))
        p.setBrush(EYE)
        if eyes == "half":
            p.save()
            clip = QPainterPath()
            clip.addRect(QRectF(cx_ - r * 2, cy_ - r * 0.1, r * 4, r * 3))
            p.setClipPath(clip)
            p.drawEllipse(QPointF(cx_, cy_), r, r * 1.05)
            p.restore()
            p.setPen(QPen(INK, 2.2, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(cx_ - r, cy_ - r * 0.1), QPointF(cx_ + r, cy_ - r * 0.1))
            continue
        p.drawEllipse(QPointF(cx_, cy_), r, r * 1.05)
        lx, ly = look
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#5c331d"))
        p.drawEllipse(QPointF(cx_ + lx * r * 0.25, cy_ + ly * r * 0.25 + r * 0.25), r * 0.55, r * 0.45)
        p.setBrush(QColor(255, 255, 255, 240))
        p.drawEllipse(QPointF(cx_ - r * 0.32 + lx * r * 0.2, cy_ - r * 0.35 + ly * r * 0.2), r * 0.32, r * 0.32)
        p.drawEllipse(QPointF(cx_ + r * 0.38, cy_ + r * 0.35), r * 0.13, r * 0.13)

    # mouth (drawn before the nose so the nose sits on top)
    nx, ny = -0.74 * R, 0.24 * R
    if mouth in ("open", "tongue", "yawn"):
        big = mouth == "yawn"
        mw, mh = (0.62 * R, 0.52 * R) if big else (0.44 * R, 0.30 * R)
        fill(p, ellipse_path(-0.60 * R, 0.62 * R + (0.06 * R if big else 0), mw, mh, 0), MOUTH)
        if mouth != "open" or big:
            fill(p, ellipse_path(-0.56 * R, 0.78 * R + (0.08 * R if big else 0), 0.26 * R, 0.30 * R, -8),
                 TONGUE, QColor("#ffa3b2"))
            p.setPen(QPen(QColor("#c4566a"), 1.2))
            p.drawLine(QPointF(-0.56 * R, 0.68 * R), QPointF(-0.56 * R, 0.86 * R))
    else:
        p.setPen(QPen(INK, 1.8, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        path = QPainterPath(QPointF(nx, ny + 0.10 * R))
        path.lineTo(nx, ny + 0.24 * R)
        path.quadTo(nx - 0.12 * R, ny + 0.36 * R, nx - 0.22 * R, ny + 0.26 * R)
        path.moveTo(nx, ny + 0.24 * R)
        path.quadTo(nx + 0.16 * R, ny + 0.38 * R, nx + 0.30 * R, ny + 0.26 * R)
        p.drawPath(path)

    # nose
    nose = QPainterPath(QPointF(nx - 0.22 * R, ny - 0.06 * R))
    nose.quadTo(nx, ny - 0.18 * R, nx + 0.22 * R, ny - 0.06 * R)
    nose.quadTo(nx + 0.18 * R, ny + 0.12 * R, nx, ny + 0.13 * R)
    nose.quadTo(nx - 0.18 * R, ny + 0.12 * R, nx - 0.22 * R, ny - 0.06 * R)
    fill(p, nose, NOSE)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(255, 255, 255, 150))
    p.drawEllipse(QPointF(nx - 0.07 * R, ny - 0.06 * R), 0.07 * R, 0.04 * R)

    fill(p, ear(0.74 * R, -0.58 * R, -1, ears), BLACK, BLACK_HI)                   # near ear
    p.restore()


def draw_pose(p, s):
    p.save()
    p.translate(CX, G)
    draw_tail(p, s["tail"])
    draw_leg(p, s["ff"], s["flen"], 13, -1, True)
    draw_leg(p, s["fh"], s["hlen"], 14, 1, True)
    body = ellipse_path(*s["body"])
    fill(p, body, BLACK, BLACK_HI)
    if s["chest"][2] > 0:
        p.save()
        p.setClipPath(body)
        fill(p, ellipse_path(*s["chest"]), TAN, TAN_HI, out=False)
        p.restore()
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(INK, OUT))
        p.drawPath(body)
    draw_leg(p, s["nh"], s["hlen"], 15, 1, False)
    fill(p, ellipse_path(*s["haunch"]), BLACK, BLACK_HI)
    hx, hy, fx, fy = s["nh"]
    draw_paw(p, fx, fy, 15, False)
    draw_leg(p, s["nf"], s["flen"], 14, -1, False)
    hx_, hy_, R, tilt = s["head"]
    draw_head(p, hx_, hy_, R, tilt, s["eyes"], s["mouth"], s["ears"], s["look"])
    p.restore()


# ------------------------------------------------------------------ rows
def row_idle():
    out = []
    for i in range(9):
        q = with_(SIT, tail=(50, -14, 5 + (8 if i % 2 else -6), 30, -35),
                  body=shift(SIT["body"], 0, -0.6 * math.sin(i / 9 * 2 * math.pi)))
        q["eyes"] = {4: "half", 5: "closed", 6: "half"}.get(i, "open")
        if i >= 7:
            q["mouth"] = "tongue"
        q["head"] = (SIT["head"][0], SIT["head"][1] - 0.8 * math.sin(i / 9 * 2 * math.pi), 40, (0, 2, 3, 2, 0, 0, -2, -3, -1)[i])
        out.append(q)
    return out


def row_walk():
    out = []
    for i in range(9):
        ph = i / 9 * 2 * math.pi
        bob = -2 * abs(math.cos(ph))
        A, L = 14, 7

        def foot(base, phase):
            x = base[2] - A * math.sin(phase)
            y = base[3] - L * max(0.0, math.cos(phase))
            return (base[0], base[1] + bob, x, y)

        q = with_(STAND, body=shift(STAND["body"], 0, bob), haunch=shift(STAND["haunch"], 0, bob),
                  chest=shift(STAND["chest"], 0, bob),
                  nf=foot(STAND["nf"], ph), fh=foot(STAND["fh"], ph),
                  ff=foot(STAND["ff"], ph + math.pi), nh=foot(STAND["nh"], ph + math.pi),
                  tail=(64, -76 + bob, -45 + 14 * math.sin(2 * ph), 32, -20),
                  head=(-44, -100 + bob + 1.5 * math.sin(2 * ph), 38, 2 * math.sin(ph)))
        out.append(q)
    return out


def row_run():
    out = []
    for i in range(8):
        ph = i / 8 * 2 * math.pi
        s = math.sin(ph)
        lift = 8 * max(0.0, s)
        pitch = 7 * math.cos(ph)

        def leg(hip, base_x, A, phase, front):
            x = base_x - A * math.sin(phase) if front else base_x + A * math.sin(phase)
            moving_fwd = (math.cos(phase) < 0) if front else (math.cos(phase) > 0)
            y = -7 - lift - (14 if moving_fwd else 0) * abs(math.cos(phase))
            return (hip[0], hip[1] - lift, x, y)

        q = with_(STAND, body=(10, -66 - lift, 120, 50, pitch), haunch=(48, -66 - lift, 44, 46, 0),
                  chest=(-32, -58 - lift, 30, 36, 0),
                  nf=leg((-32, -60), -36, 30, ph, True), ff=leg((-24, -60), -30, 30, ph + 0.5, True),
                  nh=leg((50, -60), 54, 30, ph, False), fh=leg((58, -60), 60, 30, ph + 0.5, False),
                  tail=(68, -76 - lift, -18 + 8 * s, 32, 0),
                  head=(-52, -98 - lift + 3 * math.cos(ph), 38, -pitch * 0.5),
                  ears=-30 - 12 * s, mouth="tongue")
        out.append(q)
    return out


def row_look():
    v = [dict(), dict(look=(-1.2, 0), tilt=-4), dict(look=(-0.4, -1.3), dy=-4, tilt=-8, ears=-6),
         dict(tilt=16, ears=-8), dict(look=(1.3, 0.2), tilt=4), dict(tilt=-14, look=(-0.6, -0.4)),
         dict(mouth="tongue")]
    out = []
    for o in v:
        hx, hy, R, _ = SIT["head"]
        out.append(with_(SIT, head=(hx, hy + o.get("dy", 0), R, o.get("tilt", 0)), look=o.get("look", (0, 0)),
                         ears=o.get("ears", 0), mouth=o.get("mouth", "closed")))
    return out


def row_sleep():
    out = []
    for i in range(8):
        b = math.sin(i / 8 * 2 * math.pi)
        out.append(with_(SLEEP, body=(8, -28 - b, 120 + b, 52 + 2 * b, 0), haunch=(36, -30 - b, 58, 46 + b, 0),
                         head=(-52, -38 - 0.6 * b, 37, -12 + b)))
    return out


def row_wake():
    stand_sit = mix(STAND, SIT, 1.0)
    return [LIE_REST,
            with_(LIE, eyes="closed", mouth="yawn", head=(-44, -66, 38, -10)),
            BOW, LEAP, HIND_STRETCH, STAND,
            with_(mix(STAND, SIT, 0.6), eyes="open"),
            with_(stand_sit, mouth="tongue")]


def row_play_groom():
    out = []
    for i, foot in enumerate([(-14, -7), (-28, -30), (-40, -52), (-46, -68)]):
        out.append(with_(SIT, nf=(-12, -66) + foot, look=(-0.6, -1.0), ears=-4 * i,
                         head=(-6, -118, 40, -3 * i), mouth="open" if i >= 2 else "closed"))
    for i in range(4):
        up = 4 if i == 2 else 0
        out.append(with_(SIT, nf=(-12, -66, -30, -60 - up), head=(-14, -110, 40, -16 + (2 if i % 2 else 0)),
                         mouth="tongue" if i % 2 == 0 else "closed", eyes="half" if i % 2 == 0 else "closed",
                         look=(0, 1)))
    return out


def row_lie_situp():
    out = [LIE, with_(LIE, head=(-44, -64, 38, 5), tail=(70, -30, -10, 30, -25)), with_(LIE, eyes="half"),
           with_(LIE, mouth="tongue", tail=(70, -26, 15, 30, -25))]
    for t in (0.25, 0.5, 0.75, 1.0):
        out.append(mix(LIE, SIT, t))
    return out


def build():
    rows = [row_idle(), row_walk(), row_run(), row_look(), row_sleep(), row_wake(), row_play_groom(), row_lie_situp()]
    assert [len(r) for r in rows] == ROWS, [len(r) for r in rows]
    W, H = CELL_W * max(ROWS), CELL_H * len(ROWS)
    sheet = QImage(W, H, QImage.Format_ARGB32_Premultiplied)
    sheet.fill(Qt.transparent)
    p = QPainter(sheet)
    p.setRenderHint(QPainter.Antialiasing)
    for r, row in enumerate(rows):
        for c, pose in enumerate(row):
            p.save()
            p.translate(c * CELL_W, r * CELL_H)
            draw_pose(p, pose)
            p.restore()
    p.end()
    return sheet


if __name__ == "__main__":
    app = QGuiApplication(sys.argv)
    out = sys.argv[1] if len(sys.argv) > 1 else "puppy_sheet.png"
    build().save(out)
    print("wrote", out)
