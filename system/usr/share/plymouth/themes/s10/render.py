#!/usr/bin/env python3
"""Renders the S10 drop: a drop of black chrome with the two eyes from the bar. Result: frames.zip, next to this file.

Only needed after changing the design (python-numpy, a few minutes):   python3 render.py [frames.zip]
s10-splash takes the boot pictures from frames.zip, s10-drop the ones for the lock screen, so both always match.

The drop is a real surface: distance to the shape -> slope -> what a mirror with that slope reflects in a dark studio
with one soft light above, one low, one at the side. Every picture is the average of several moments (motion blur) and
drawn at double size, so edges stay clean. Units are screen pixels.
"""
import math
import struct
import sys
import zipfile
import zlib
from multiprocessing import Pool
from pathlib import Path

import numpy as np

RING, BALL, DROP, ORBIT = 178, 93, 57, 118      # ring = the clock on the lock screen; one drop; each of three; their circle
REACH = 65                                      # the glow ends exactly here, so pictures never show a border
BOOT_FPS, LOCK_FPS = 50, 72                     # plymouth's own pace; every second refresh of the 144 Hz screen
TAU = 2 * math.pi


def c01(x):
    return np.clip(x, 0, 1)


def smooth(x):
    x = min(1., max(0., x))
    return x * x * (3 - 2 * x)


def glide(x):
    x = min(1., max(0., x))
    return x * x * x * (x * (6 * x - 15) + 10)


def soft(x):
    x = c01(x)
    return x * x * (3 - 2 * x)


def spring(t, pace=1.5, calm=5.5):
    return 0. if t <= 0 else 1 - math.exp(-calm * t) * math.cos(TAU * pace * t)


def draw(size, drops=(), hole=0., tube=BALL, k=0., apart=0., squash=0., light=1., lamp=0.,
         eyes=0., lid=1., look=(0., 0.), grow=0., flat=0.):
    """One moment. drops: (x, y, radius); hole > 0 opens the drop to a ring of that radius and `tube` thickness.
    lamp 1 lifts the studio light off the face. eyes: brightness, lid: 0 closed 1 open, look: where to, in radians."""
    ss = 2
    y, x = np.mgrid[0:size * ss, 0:size * ss].astype(np.float32)
    x, y = (x + .5) / ss - size / 2, (y + .5) / ss - size / 2
    sx, sy = x / (1 + squash), y / (1 - squash)
    if drops:
        fields = []
        for cx, cy, r in drops:
            dx, dy = sx - cx, sy - cy
            q = np.sqrt(dx * dx + dy * dy) + 1e-4
            fields.append((q - r, dx / q, dy / q, r))
        low = np.minimum.reduce([f[0] for f in fields])
        total = gx = gy = depth = 0
        for d, a, b, r in fields:                 # drops melt into each other
            e = np.exp(-(d - low) / k)
            total, gx, gy, depth = total + e, gx + e * a, gy + e * b, depth + e * r
        d = low - k * np.log(total) + k * math.log(len(fields)) * (1 - apart)
        gx, gy, depth = gx / total, gy / total, depth / total
    else:
        q = np.sqrt(sx * sx + sy * sy) + 1e-4
        side = np.sign(q - hole) if hole else 1
        calm = np.sqrt(q * q + min(.8 * tube, 3 * hole) ** 2)
        d, gx, gy, depth = np.abs(q - hole) - tube, sx / calm * side, sy / calm * side, tube
    u = c01(1 + d / np.maximum(depth, .1))
    nx, ny = gx * u, gy * u
    nz = np.sqrt(c01(1 - nx * nx - ny * ny))
    rx, up = 2 * nz * nx, -2 * nz * ny
    low_edge = .42 + .40 * lamp
    v = .030 + .075 * c01(up + .2)
    v = v + (1 - .18 * lamp) * soft((up - low_edge) / .10) * soft((.95 + .2 * lamp - up) / .10) * soft((.80 - np.abs(rx + .12)) / .14)
    v = v + (.50 - .30 * lamp) * soft((-up - .60 - .16 * lamp) / .16) * soft((.97 + .2 * lamp + up) / .12) * soft((.62 - np.abs(rx)) / .2)
    v = v + (.70 - .70 * lamp) * soft((rx - .72) / .10) * soft((.30 - np.abs(up)) / .2)
    v = v + (.35 + .25 * lamp) * (1 - nz) ** 3
    if hole:                                      # no stray sparkle while the hole is still tiny
        v = np.where(q < hole, v * smooth((hole - 85) / 60), v)
    plain = flat ** 5                             # a line this thin has no room for reflections
    v = c01(v * (1 - .8 * plain) + .76 * plain)
    body = c01(.5 - d)
    v = v * body + .105 * c01(1 - np.maximum(d, 0) / REACH) ** 2.6 * (1 - body)

    if eyes > 0:                                  # 10 wide, 15 high, corner 4.6: the eyes on the bar
        nx, ny = np.clip(sx / BALL, -.999, .999), np.clip(sy / BALL, -.999, .999)
        front = np.sqrt(np.maximum(1 - nx * nx - ny * ny, .02))
        px, py = np.arctan2(nx, front) * BALL, np.arcsin(ny) * BALL
        px, py = px + (sx - px) * flat, py + (sy - py) * flat
        px, py = px - look[0] * BALL, py - look[1] * BALL
        w, tall, gap = 31 + 9 * grow, 46.5 + 13.5 * grow, 29.5 + 8.5 * grow
        h = 5 + (tall - 5) * lid
        wide = w * (1 + .10 * (1 - lid))
        r = min(.46 * w, h / 2)
        ax, ay = np.abs(np.abs(px) - gap) - (wide / 2 - r), np.abs(py) - (h / 2 - r)
        e = np.hypot(np.maximum(ax, 0), np.maximum(ay, 0)) + np.minimum(np.maximum(ax, ay), 0) - r
        shine = eyes * (.30 + .70 * lid)
        v = v + (1 - v) * .34 * shine * np.exp(-np.maximum(e, 0) / 8.5) * c01(1 - np.maximum(e, 0) / 45)
        ink = c01(.5 - e) * eyes
        v = v * (1 - ink) + ink
    v = c01(v * light)
    return v.reshape(size, ss, size, ss).mean((1, 3))


# ---- the story, one function per scene; t in seconds
def blink(t, at, shut=.09, hold=.03, back=.20):
    """The lid during a blink that starts at `at`: fast down, slow up."""
    return 1 - glide((t - at) / shut) + glide((t - at - shut - hold) / back)


def rest(size=320, **more):
    return draw(size, **{"lamp": 1, "eyes": 1, **more})


TURN = .96                                        # a third of a circle; looks the same after it, so it repeats without a seam
WAKE = 1.86


def wake(t):
    size = max(.02, spring(t - .02))
    lid = glide((t - .52) / .30) * (1 if t < 1.0 else blink(t, 1.02))
    away = glide((t - 1.58) / .22)
    seen = smooth((t - .46) / .10) * (1 - smooth((t - 1.70) / .12))
    lamp = glide((t - .28) / .32) * (1 - glide((t - 1.62) / .24))
    return draw(320, tube=BALL * size, squash=.09 * math.exp(-5 * t) * math.sin(15 * t), light=smooth(t / .10),
                lamp=lamp, eyes=seen, lid=max(0., lid - away))


def three(t, apart):
    p = t / TURN
    turn = TAU / 3 * (p - .115 * math.sin(TAU * p)) - math.pi / 2          # never stops, but breathes
    circle = ORBIT * apart * (1 - .055 * math.cos(TAU * p) * apart)
    r = BALL + (DROP - BALL) * apart
    return draw(500, [(circle * math.cos(turn + i * TAU / 3), circle * math.sin(turn + i * TAU / 3), r) for i in range(3)],
                k=20 + 12 * (1 - apart), apart=apart)


def split(t):
    return three(t, glide(t / TURN * 1.04))


def turn(t):
    return three(t, 1.)


def melt(t):
    return three(t, 1 - glide(t / TURN * 1.04))


def back(t):                                      # one drop again: it wobbles, then looks at you
    return rest(squash=.075 * math.exp(-5 * t) * math.sin(15 * t) * (1 - smooth((t - .7) / .2)), lamp=glide((t - .16) / .42),
                eyes=smooth((t - .20) / .10), lid=glide((t - .26) / .32))


def wink(t):
    return rest(lid=blink(t, 0))


def glance(t):                                    # left, right, and back to you
    x = -.30 * glide(t / .26) + .60 * glide((t - .62) / .34) - .30 * glide((t - 1.34) / .28)
    return rest(look=(x, 0), lid=min(1, blink(t, .60, .10, .02, .20)))


OPEN = 1.62


def opening(t):                                   # the drop opens to the ring; the eyes stay, look at the clock's place and close
    o = glide((t - .16) / .92)
    dip = -.035 * math.sin(math.pi * smooth(t / .30)) if t < .30 else 0
    tube = BALL * (1 + dip) * (1 - o) ** 1.6 + 1.6 * o
    side = glide((t - 1.02) / .24)
    shut = glide((t - 1.34) / .17)
    return draw(500, hole=RING * o, tube=tube, lamp=1, flat=o, grow=o, eyes=1 - smooth((t - 1.47) / .10),
                lid=min(1, blink(t, .10, .10, .05, .30)) * (1 - shut), look=(.17 * side, -.09 * side))


def doze(t):                                      # power off: tired eyes, once more half open, then the drop shrinks to a bead
    lid = 1 - .55 * glide((t - .30) / .35) - .45 * glide((t - .72) / .28) + .42 * glide((t - 1.06) / .24) - .42 * glide((t - 1.40) / .30)
    small = glide((t - 1.78) / .72)
    ready = .035 * math.sin(math.pi * smooth((t - 1.55) / .34)) if 1.55 < t < 1.89 else 0
    return draw(320, tube=BALL * (1 + ready) * (1 - small) + 9 * small, light=smooth(t / .32), lamp=1 - glide((t - 1.60) / .3), flat=small,
                eyes=1 - smooth((t - 1.70) / .14), lid=max(0., lid))


def sleep(t):                                     # and breathes until the laptop is off
    return draw(160, tube=9, flat=1, light=.60 + .40 * math.cos(TAU * t / 2.4))


SCENES = {"wake": (wake, WAKE, 3), "split": (split, TURN, 4), "turn": (turn, TURN, 4), "melt": (melt, TURN, 4), "back": (back, .92, 2),
          "wink": (wink, .34, 2), "glance": (glance, 1.64, 2), "doze": (doze, 2.52, 3), "sleep": (sleep, 2.4, 1),
          "open": (opening, OPEN, 4)}


def picture(job):
    scene, t, step = job
    paint, _, moments = SCENES[scene]
    v = sum(paint(t + step * .6 * i / moments) for i in range(moments)) / moments
    return (v * 255 + .5).astype(np.uint8)


def png(v):
    """8-bit PNG whose 256 colours are the drop's cool white from black to full."""
    def part(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    h, w = v.shape
    lines = np.zeros((h, w + 1), np.uint8)
    lines[:, 0] = 2
    lines[0, 1:], lines[1:, 1:] = v[0], v[1:] - v[:-1]
    colours = bytes(c for i in range(256) for c in (round(i * .965), round(i * .985), i))
    return (b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 3, 0, 0, 0)) + part(b"PLTE", colours)
            + part(b"IDAT", zlib.compress(lines.tobytes(), 9)) + part(b"IEND", b""))


def main():
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("frames.zip")
    jobs, names = [], []
    for scene, (_, length, _) in SCENES.items():
        fps = LOCK_FPS if scene == "open" else BOOT_FPS
        for n in range(round(length * fps)):
            jobs.append((scene, n / fps, 1 / fps))
            names.append((scene, n))
    with Pool() as pool, zipfile.ZipFile(target, "w") as pack:
        y, x = np.mgrid[0:10, 0:10] - 4.5         # one typed character, if a disk password is ever asked
        pack.writestr(zipfile.ZipInfo("boot/dot.png", (2026, 1, 1, 0, 0, 0)), png((c01(4.5 - np.hypot(x, y)) * 255).astype(np.uint8)))
        for (scene, n), v in zip(names, pool.imap(picture, jobs, 2)):
            lock = scene == "open"                # the lock screen wants plain brightness: quick to load, and see-through
            info = zipfile.ZipInfo(f"{'lock' if lock else 'boot'}/{scene}-{n}.{'raw' if lock else 'png'}", (2026, 1, 1, 0, 0, 0))
            pack.writestr(info, v.tobytes() if lock else png(v), zipfile.ZIP_DEFLATED if lock else zipfile.ZIP_STORED, 9)
    print(f"{len(jobs)} pictures, {target.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
