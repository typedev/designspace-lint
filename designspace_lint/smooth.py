# Copyright 2026 Alexander Lubovenko
# Licensed under the Apache License, Version 2.0

"""
Smooth points: how far the outline bends at an on-curve point marked smooth.

A point marked smooth promises a curve without a corner there: the tangent
coming in (from the point before it) and the one going out (to the point
after it) are in line. The flag itself is not compiled -- no font format
keeps it -- so the outline is whatever the coordinates draw. Two numbers say
how much of a corner they draw:

- the **angle**: the turn from the incoming direction (point minus the point
  before) to the outgoing one (the point after minus the point), in degrees,
  0 to 180, unsigned;
- the **offset**: how far the shorter of the two sides ends off the line of
  the other, in units: ``min(|in|, |out|) × sin(angle)`` (the whole shorter
  side past 90°). It is the size of the corner on screen: a 10° turn on a
  3-unit handle is a third of a unit, a 10° turn on a 60-unit handle ten.

A side of zero length (a retracted handle) gives no direction, and both
numbers are 0 there. A smooth point is **bent** in a master (4.38) when it
turns by `SMOOTH_ANGLE` and its offset reaches `SMOOTH_OFFSET`. The offset
floor is the rounding of integer coordinates: half a unit on each coordinate
of the shorter side's end, and as much again from the tilt of the longer
side, can put a straight point up to about 1.4 units off line, and that is no
corner anyone sees.

Between masters (4.37) every point moves linearly, the two sides change
length and direction independently, and two masters that each keep a point
straight can bend it in between: in line in both, but with the handles'
lengths in different ratios and pointing different ways. A sampled location
counts when the point turns there by `BEND_ANGLE` more than in any master
that contributes to it (a master drawn with a corner bends the locations
around it as much, and that is its own 4.38), with the same offset floor.
fontTools' interpolatable (4.17) looks at the midpoint of neighbouring
masters only, and only when the ratios differ by a tenth;
`topology.smooth_bends` samples the whole space as 4.27 does.

It is public so that a host's fix and its live view can measure the same
thing the check does.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

__all__ = [
    "BEND_ANGLE",
    "SMOOTH_ANGLE",
    "SMOOTH_OFFSET",
    "Bend",
    "bend",
    "bent_smooth_points",
    "smooth_points",
]

#: A smooth point turning less than this in a master, in degrees, is straight (4.38).
SMOOTH_ANGLE = 2.0
#: A smooth point turning less than this much more between the masters than
#: in the masters around, in degrees, is straight there (4.37).
BEND_ANGLE = 5.0
#: A smooth point whose shorter side ends nearer than this to the line of the
#: other, in units, is straight: integer coordinates alone put it up to about
#: 1.4 units off.
SMOOTH_OFFSET = 1.5


@dataclass(frozen=True)
class Bend:
    """A smooth point that is bent in one master."""

    contour: int  # contour index in the glyph
    point: int  # point index in that contour (UFO order)
    angle: float  # degrees, 0 to 180
    offset: float  # units


def bend(before: Sequence[float], point: Sequence[float], after: Sequence[float]):
    """``(angle, offset)`` at ``point`` between its neighbours (see the module docstring)."""
    ix, iy = point[0] - before[0], point[1] - before[1]
    ox, oy = after[0] - point[0], after[1] - point[1]
    incoming, outgoing = math.hypot(ix, iy), math.hypot(ox, oy)
    if incoming == 0.0 or outgoing == 0.0:
        return 0.0, 0.0
    cross = ix * oy - iy * ox
    dot = ix * ox + iy * oy
    angle = math.degrees(math.atan2(abs(cross), dot))
    shorter = min(incoming, outgoing)
    offset = shorter if dot < 0 else shorter * abs(cross) / (incoming * outgoing)
    return angle, offset


def smooth_points(contours: Sequence[Sequence], smooth: Sequence[Sequence[bool]]):
    """The on-curve points marked smooth that have a point on each side:
    ``[(contour, point)]``. The sides run to the points before and after it
    in the contour.

    ``contours``: each contour's points, whose last item is the UFO segment
    type (None or "offcurve" off the curve); ``smooth``: each point's flag.
    The ends of an open contour have only one side and are left out.
    """
    found = []
    for c, (contour, flags) in enumerate(zip(contours, smooth, strict=True)):
        n = len(contour)
        if n < 3:
            continue
        is_open = contour[0][-1] == "move"
        for i, (pt, flag) in enumerate(zip(contour, flags, strict=True)):
            if not flag or pt[-1] in (None, "offcurve", "move"):
                continue
            if is_open and i == n - 1:
                continue
            found.append((c, i))
    return found


def bent_smooth_points(
    contours: Sequence[Sequence],
    smooth: Sequence[Sequence[bool]],
    angle: float = SMOOTH_ANGLE,
    offset: float = SMOOTH_OFFSET,
) -> list[Bend]:
    """The smooth points of one master's glyph that are bent, worst angle first."""
    found = []
    for c, i in smooth_points(contours, smooth):
        contour = contours[c]
        n = len(contour)
        a, o = bend(contour[(i - 1) % n], contour[i], contour[(i + 1) % n])
        if a >= angle and o >= offset:
            found.append(Bend(c, i, a, o))
    found.sort(key=lambda b: (-round(b.angle, 6), b.contour, b.point))
    return found
