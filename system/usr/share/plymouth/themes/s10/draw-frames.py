#!/usr/bin/python3
"""Draws the pictures the boot animation needs. s10-splash runs it while installing:
    python3 draw-frames.py FOLDER
"""
import sys

import cairo

OUT = sys.argv[1]
W, H, EYE_W, OPEN, SHUT, FRAMES = 120, 140, 26, 58, 4, 16


def ease(t):
    return t * t * (3 - 2 * t)


def pill(height):
    """Coverage (0-255) of one eye, as rows."""
    surface = cairo.ImageSurface(cairo.FORMAT_A8, W, H)
    cr = cairo.Context(surface)
    cr.set_antialias(cairo.ANTIALIAS_BEST)
    r, x, y = min(EYE_W, height) / 2, (W - EYE_W) / 2, (H - height) / 2
    for i, (cx, cy) in enumerate(((x + EYE_W - r, y + r), (x + EYE_W - r, y + height - r), (x + r, y + height - r), (x + r, y + r))):
        cr.arc(cx, cy, r, (i - 1) * 1.5707963, i * 1.5707963)
    cr.fill()
    surface.flush()
    data, stride = surface.get_data(), surface.get_stride()
    return [[float(data[j * stride + i]) for i in range(W)] for j in range(H)]


def soften(rows, radius):
    """Three box blurs are as good as a Gaussian one."""
    for _ in range(6):                                # across, turn, down, turn ... three times
        turned = []
        for row in rows:
            size, total, line = len(row), sum(row[:radius + 1]), []
            for i in range(size):
                line.append(total / (2 * radius + 1))
                total += (row[i + radius + 1] if i + radius + 1 < size else 0) - (row[i - radius] if i >= radius else 0)
            turned.append(line)
        rows = [list(column) for column in zip(*turned)]
    return rows


def eye(height):
    solid, halo = pill(height), soften(pill(height), 16)
    strength = .34 * (.35 + .65 * height / OPEN)
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
    data, stride = surface.get_data(), surface.get_stride()
    for j in range(H):
        shade = max(0., min(1., (j - (H - OPEN) / 2) / OPEN))
        tone = 255 - 4 * shade, 255 - 20 * shade, 255 - 26 * shade          # blue, green, red: white, a touch cooler below
        for i in range(W):
            a = solid[j][i] / 255
            g = halo[j][i] / 255 * strength * (1 - a)
            at = j * stride + i * 4
            for n, (body, glow) in enumerate(zip(tone, (255, 178, 150))):
                data[at + n] = min(255, round(body * a + glow * g))
            data[at + 3] = min(255, round((a + g) * 255))
    surface.mark_dirty()
    return surface


def dot():
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 10, 10)
    cr = cairo.Context(surface)
    cr.set_source_rgb(1, 1, 1)
    cr.arc(5, 5, 4, 0, 7)
    cr.fill()
    return surface


def bar():
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 8, 2)
    cr = cairo.Context(surface)
    cr.set_source_rgb(1, 1, 1)
    cr.paint()
    return surface


for number in range(FRAMES):
    eye(SHUT + (OPEN - SHUT) * ease(number / (FRAMES - 1))).write_to_png(f"{OUT}/eye-{number}.png")
bar().write_to_png(f"{OUT}/bar.png")
dot().write_to_png(f"{OUT}/dot.png")
