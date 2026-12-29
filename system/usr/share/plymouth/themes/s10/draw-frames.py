#!/usr/bin/python3
"""Draws the pictures the boot animation needs. s10-splash runs it while installing:
    python3 draw-frames.py FOLDER
The drawings come from .local/bin/s10-eclipse, so the lock screen and the boot animation always match.
"""
import math
import sys
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path

import cairo

OUT = Path(sys.argv[1])
sys.dont_write_bytecode = True
_loader = SourceFileLoader("eclipse", str(Path(__file__).resolve().parents[6] / ".local/bin/s10-eclipse"))
art = module_from_spec(spec_from_loader(_loader.name, _loader))
_loader.exec_module(art)
SLICES, WEDGE, FROM = 16, 300, 186               # the corona in 16 slices: each a square, centred this far out
PIECES, PIECE = 90, 40                           # the rim in 90 pieces
EYES, SHUT, TALL = 32, 4, 64                     # eye heights; 58 is normal, the rest is room for a bounce


def save(surface, name):
    surface.write_to_png(str(OUT / f"{name}.png"))


for n in range(SLICES):
    turn = n / SLICES * art.TAU
    picture, cr = art.canvas(WEDGE, WEDGE)
    cr.set_source_surface(art.corona(n, SLICES), WEDGE / 2 - art.SIDE / 2 - round(FROM * math.sin(turn)),
                          WEDGE / 2 - art.SIDE / 2 + round(FROM * math.cos(turn)))
    cr.paint()
    save(picture, f"wedge-{n}")
for n in range(PIECES):
    turn = (n + .5) / PIECES * art.TAU
    picture, cr = art.canvas(PIECE, PIECE)
    half = art.TAU / PIECES / 2 + .0022           # a hair of overlap, or the joints would show
    art.draw_rim(cr, PIECE / 2 - round(art.R * math.sin(turn)), PIECE / 2 + round(art.R * math.cos(turn)), turn - half, turn + half)
    save(picture, f"rim-{n}")
for name, side, size in (("flare", 280, .72), ("burst", 640, 1.75), ("spark", 120, .30)):
    picture, cr = art.canvas(side, side)
    art.draw_flare(cr, side / 2, side / 2, 1., size)
    save(picture, name)
for n in range(EYES):
    picture, cr = art.canvas(190, 190)
    art.draw_eye(cr, 95, 95, SHUT + (TALL - SHUT) * n / (EYES - 1))
    save(picture, f"eye-{n}")
for n, radius in enumerate((.8, 1.2, 1.7)):
    picture, cr = art.canvas(8, 8)
    glow = cairo.RadialGradient(4, 4, 0, 4, 4, radius * 2)
    for at, alpha in ((0, 1), (.4, .7), (1, 0)):
        glow.add_color_stop_rgba(at, .88, .93, 1, alpha)
    cr.set_source(glow)
    cr.paint()
    save(picture, f"star-{n}")
picture, cr = art.canvas(10, 10)
cr.set_source_rgb(1, 1, 1)
cr.arc(5, 5, 4, 0, art.TAU)
cr.fill()
save(picture, "dot")
