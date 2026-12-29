#!/usr/bin/env python3
"""Renders the S10 drop: a drop of black chrome with the two eyes from the bar. Result: frames.zip, next to this file.

Only needed after changing the design (python-numpy, a few minutes):   python3 render.py [frames.zip]
s10-splash takes the boot pictures from frames.zip, s10-drop the ones for the lock screen and the power menu, so all of them match.

The drop is a real surface: distance to the shape -> slope -> what a mirror with that slope reflects in a dark studio
with a single soft light above. Every picture is the average of several moments (motion blur) and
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
    """One moment. drops: (x, y, radius, direction, rush); hole > 0 opens the drop to a ring of that radius and `tube` thickness.
    lamp 1 lifts the studio light off the face. eyes: brightness, lid: 0 closed 1 open, look: where to, in radians."""
    ss = 2
    y, x = np.mgrid[0:size * ss, 0:size * ss].astype(np.float32)
    x, y = (x + .5) / ss - size / 2, (y + .5) / ss - size / 2
    sx, sy = x / (1 + squash), y / (1 - squash)
    shade = 1
    if drops:
        fields = []
        for cx, cy, r, way, rush in drops:         # moving fast (rush 1) a drop is long, with a rounder front and a slim tail
            c, n = math.cos(way), math.sin(way)
            long = 1 + .20 * rush
            along, across = ((sx - cx) * c + (sy - cy) * n) / long, (sy - cy) * c - (sx - cx) * n
            across = across * math.sqrt(long) / (1 + .17 * rush * np.clip(along / r, -1.2, 1.2))
            q = np.sqrt(along * along + across * across) + 1e-4
            fields.append((q - r, (along * c - across * n) / q, (along * n + across * c) / q, r))
        low = np.minimum.reduce([f[0] for f in fields])
        total = gx = gy = depth = 0
        for d, a, b, r in fields:                 # drops melt into each other
            e = np.exp(-(d - low) / k)
            total, gx, gy, depth = total + e, gx + e * a, gy + e * b, depth + e * r
        d = low - k * np.log(total) + k * math.log(3) * (1 - apart)
        gx, gy, depth = gx / total, gy / total, depth / total
        shade = soft((np.hypot(gx, gy) - .78) / .20)      # the light sits on the drops, never in the necks between them
    else:
        q = np.sqrt(sx * sx + sy * sy) + 1e-4
        side = np.sign(q - hole) if hole else 1
        calm = np.sqrt(q * q + min(.8 * tube, 3 * hole) ** 2)
        d, gx, gy, depth = np.abs(q - hole) - tube, sx / calm * side, sy / calm * side, tube
    u = c01(1 + d / np.maximum(depth, .1))
    nx, ny = gx * u, gy * u
    nz = np.sqrt(c01(1 - nx * nx - ny * ny))
    up = -2 * nz * ny
    oval = np.hypot((ny + .60 + .05 * lamp) / (.25 - .085 * lamp), nx / (.47 - .13 * lamp))
    echo = np.hypot((ny - .74) / .16, nx / .36)
    v = .022 + .050 * c01(up + .1)                # one soft oval light above, its faint echo below, a thin bright edge: nothing else
    v = v + soft((1.13 - oval) / .26) * shade * (1 - .10 * lamp) + (.12 - .08 * lamp) * soft((1.2 - echo) / .7) * shade
    v = v + (.42 + .20 * lamp) * (1 - nz) ** 3.2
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
WAKE = 1.50


def wake(t):
    size = max(.02, spring(t - .02))
    lid = glide((t - .46) / .32)
    away = glide((t - 1.14) / .20)
    seen = smooth((t - .40) / .10) * (1 - smooth((t - 1.29) / .10))
    lamp = glide((t - .24) / .32) * (1 - glide((t - 1.20) / .29))
    return draw(320, tube=BALL * size, squash=.09 * math.exp(-5 * t) * math.sin(15 * t), light=smooth(t / .10),
                lamp=lamp, eyes=seen, lid=max(0., lid - away))


def three(t, apart):
    p = t / TURN
    turn = TAU / 3 * (p - .115 * math.sin(TAU * p)) - math.pi / 2          # never stops, but breathes
    circle = ORBIT * apart * (1 - .055 * math.cos(TAU * p) * apart)
    r = BALL + (DROP - BALL) * apart
    speed = (1 - .72 * math.cos(TAU * p)) / 1.72                            # 0.16 to 1: a fast drop is long, a slow one round
    rush = (speed - .16) / .84 * apart
    places = [turn + i * TAU / 3 for i in range(3)]
    return draw(500, [(circle * math.cos(a), circle * math.sin(a), r, a + math.pi / 2 - .22 * rush, rush) for a in places],
                k=15 + 17 * (1 - apart), apart=apart)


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
                lid=1 - shut, look=(.17 * side, -.09 * side))


def doze(t):                                      # power off: heavy eyes close, the drop shrinks to a bead of light
    lid = 1 - .62 * glide(t / .42) - .38 * glide((t - .46) / .24)
    small = glide((t - .78) / .66)
    ready = .04 * math.sin(math.pi * smooth((t - .60) / .32)) if .60 < t < .92 else 0
    return draw(320, tube=BALL * (1 + ready) * (1 - small) + 9 * small, lamp=1 - glide((t - .66) / .3), flat=small,
                eyes=1 - smooth((t - .70) / .10), lid=max(0., lid))


def sleep(t):                                     # and breathes until the laptop is off
    return draw(160, tube=9, flat=1, light=.60 + .40 * math.cos(TAU * t / 2.4))


def ready(t):                                     # restart: eyes shut, and off it goes (split, then turn)
    return draw(320, lamp=1 - glide(t / .30), eyes=1 - smooth((t - .18) / .10), lid=1 - glide(t / .20))


def pearl(t):                                     # the drop of the power menu; its eyes are live and drawn there
    return draw(320, lamp=1)


BOOT = {"wake": (wake, WAKE, 3), "split": (split, TURN, 4), "turn": (turn, TURN, 4), "melt": (melt, TURN, 4), "back": (back, .92, 2),
        "wink": (wink, .34, 2), "glance": (glance, 1.64, 2), "sleep": (sleep, 2.4, 1)}          # start-up and switching off
LOCK = {"open": (opening, OPEN, 4)}                                                             # first lock screen
POWER = {"pearl": (pearl, .01, 1), "doze": (doze, 1.46, 3), "ready": (ready, .30, 2), "split": (split, TURN, 4), "turn": (turn, TURN, 4)}
SETS = {"boot": (BOOT, BOOT_FPS), "lock": (LOCK, LOCK_FPS), "power": (POWER, LOCK_FPS)}


def picture(job):
    group, scene, t, step = job
    paint, _, moments = SETS[group][0][scene]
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
    for group, (scenes, fps) in SETS.items():
        for scene, (_, length, _) in scenes.items():
            for n in range(max(1, round(length * fps))):
                jobs.append((group, scene, n / fps, 1 / fps))
                names.append((group, scene, n))
    with Pool() as pool, zipfile.ZipFile(target, "w") as pack:
        y, x = np.mgrid[0:10, 0:10] - 4.5         # one typed character, if a disk password is ever asked
        pack.writestr(zipfile.ZipInfo("boot/dot.png", (2026, 1, 1, 0, 0, 0)), png((c01(4.5 - np.hypot(x, y)) * 255).astype(np.uint8)))
        for (group, scene, n), v in zip(names, pool.imap(picture, jobs, 2)):
            raw = group != "boot"                 # the desktop wants plain brightness: quick to load, and see-through
            info = zipfile.ZipInfo(f"{group}/{scene}-{n}.{'raw' if raw else 'png'}", (2026, 1, 1, 0, 0, 0))
            pack.writestr(info, v.tobytes() if raw else png(v), zipfile.ZIP_DEFLATED if raw else zipfile.ZIP_STORED, 9)
    print(f"{len(jobs)} pictures, {target.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
