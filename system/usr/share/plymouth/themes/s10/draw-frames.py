#!/usr/bin/python3
"""Draws the pictures the boot animation needs. s10-splash runs it while installing:
    python3 draw-frames.py FOLDER
"""
import math
import random
import sys

import cairo

OUT = sys.argv[1]
W, H, EYE_W, OPEN, TALL, SHUT, FRAMES = 120, 140, 26, 58, 66, 4, 32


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


def canvas(w, h):
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    return surface, cairo.Context(surface)


def tick(number):
    """One of the 60 marks of the ring, already turned to its place. Every fifth is longer."""
    surface, cr = canvas(28, 28)
    major = number % 5 == 0
    cr.translate(14, 14)
    cr.rotate(number * math.pi / 30)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    reach = 7.5 if major else 5
    for width, alpha in ((6, .10), (2.6 if major else 1.8, 1)):
        cr.set_line_width(width)
        cr.set_source_rgba(.93, .96, 1, alpha)
        cr.move_to(0, -reach)
        cr.line_to(0, reach)
        cr.stroke()
    return surface


def aura(size=560):
    """Large, very faint light. Random grain hides the steps an 8-bit screen would show in such a soft gradient."""
    rnd = random.Random(10)
    surface, _cr = canvas(size, size)
    data, stride, half = surface.get_data(), surface.get_stride(), size / 2
    for j in range(size):
        for i in range(size):
            d = math.hypot(i + .5 - half, j + .5 - half) / half
            if d < 1:
                a = 30 * (1 - d * d * (3 - 2 * d)) + rnd.random()
                at = j * stride + i * 4
                data[at:at + 4] = bytes((int(a), int(a * .72), int(a * .58), int(a)))
    surface.mark_dirty()
    return surface


def spark():
    surface, cr = canvas(64, 64)
    glow = cairo.RadialGradient(32, 32, 0, 32, 32, 32)
    for at, alpha in ((0, 1), (.08, .95), (.16, .40), (.45, .10), (1, 0)):
        glow.add_color_stop_rgba(at, .90, .95, 1, alpha)
    cr.set_source(glow)
    cr.paint()
    return surface


def mote():
    surface, cr = canvas(8, 8)
    glow = cairo.RadialGradient(4, 4, 0, 4, 4, 4)
    glow.add_color_stop_rgba(0, 1, 1, 1, .9)
    glow.add_color_stop_rgba(1, .7, .8, 1, 0)
    cr.set_source(glow)
    cr.paint()
    return surface


def letter(char):
    surface, cr = canvas(30, 34)
    cr.select_font_face("Inter", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    cr.set_font_size(23)
    box = cr.text_extents(char)
    cr.move_to(15 - box.width / 2 - box.x_bearing, 26)
    cr.set_source_rgb(.93, .95, 1)
    cr.show_text(char)
    return surface


def dot():
    surface, cr = canvas(10, 10)
    cr.set_source_rgb(1, 1, 1)
    cr.arc(5, 5, 4, 0, 7)
    cr.fill()
    return surface


for number in range(FRAMES):
    eye(SHUT + (TALL - SHUT) * number / (FRAMES - 1)).write_to_png(f"{OUT}/eye-{number}.png")
for number in range(60):
    tick(number).write_to_png(f"{OUT}/tick-{number}.png")
for number, char in enumerate("S10"):
    letter(char).write_to_png(f"{OUT}/letter-{number}.png")
for name, make in (("aura", aura), ("spark", spark), ("mote", mote), ("dot", dot)):
    make().write_to_png(f"{OUT}/{name}.png")
