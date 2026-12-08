# Copyright 2026 Alexander Lubovenko
# Licensed under the Apache License, Version 2.0

"""
4.34: segments that are a line in some masters and a curve in others.

A designer straightens a curve in one master, or bends a line in another, and
the masters stop matching: the line has no off-curve points, the curve has
two. Built with ufo2ft 3.9, a variable TrueType build stops in cu2qu ("fonts
contains incompatible glyphs") and a CFF2 build stops on the point type
(VarLibCFFPointTypeMergeError); with quadratic outlines (a qcurve) both stop
the same way. The structural checks report such a glyph as three findings,
4.4, 4.5 and 4.9, none of which names the segment.

Drawing the line as a curve whose off-curve points lie on it, at i/(k+1) of
the way for k points (1/3 and 2/3 for a cubic), changes no shape and makes
the masters compatible: built that way, both formats keep the default
master's outline and interpolate the segment.

The finding is made only when that is *all* that differs: the same contours,
in each the same on-curve points, the same components, and every difference
a line in some masters against a curve of one type and one off-curve count
in the others. It is not made when the contours are listed in another order,
or a contour starts elsewhere or runs the other way: then the segments line
up with the wrong partners, and 4.14/4.15 (with `--interpolatable`) or 4.8
are what to look at. Neither needs the optional solver here:

- the start and the direction by the on-curve points, which the fix leaves
  where they are: read as drawn, they must pair with the reference's at least
  as well as from any other start or the other way. A contour of one or two
  on-curve points shows no direction that way; it is read, as
  `contours.align_contour` reads 4.5/4.8's realignments, over its outline
  with the lines drawn as curves;
- the order by the contour statistics `varLib.interpolatable` matches
  contours with: trading a contour that has such a segment with another one
  must not bring the cost under interpolatable's threshold.
"""

from __future__ import annotations

from math import copysign, sqrt
from typing import Sequence

from fontTools.pens.pointPen import PointToSegmentPen
from fontTools.pens.statisticsPen import StatisticsPen

from ..contours import align_contour

#: interpolatable's default threshold: a better contour order counts only when
#: it costs less than this share of the order as drawn.
ORDER_TOLERANCE = 0.95

#: One point: x, y and its UFO segment type (None for an off-curve point).
Point = tuple


def _on_curve(kind) -> bool:
    return kind is not None and kind != "offcurve"


class _Contour:
    """A contour read as segments, counted from its first on-curve point."""

    __slots__ = ("points", "closed", "on", "kinds")

    def __init__(self, points: Sequence[Point], closed: bool, on: list[int], kinds: dict):
        #: The points, a closed contour's rotated to start at its first on-curve point.
        self.points = points
        self.closed = closed
        #: Index in `points` of each on-curve point.
        self.on = on
        #: Segment number -> (type, off-curve count). A segment is numbered by
        #: the on-curve point that ends it; an open contour's first point ends none.
        self.kinds = kinds


def _read(points: Sequence[Point]) -> tuple[_Contour, int] | None:
    """The contour as segments, and how far the points were rotated.

    None for what this check does not judge: no on-curve point, a "move"
    anywhere but first, off-curve points after an open contour's last
    on-curve point, or a line with off-curve points before it.
    """
    if not points:
        return None
    closed = points[0][2] != "move"
    on = [i for i, p in enumerate(points) if _on_curve(p[2])]
    if not on or any(points[i][2] == "move" for i in on[0 if closed else 1 :]):
        return None
    shift = 0
    if closed:
        shift = on[0]
        points = list(points[shift:]) + list(points[:shift])
        on = [i - shift for i in on]
    elif on[-1] != len(points) - 1:
        return None
    kinds = {}
    for number, index in enumerate(on):
        if number == 0 and not closed:
            continue
        previous = on[number - 1] if number else on[-1] - len(points)
        off_curves = index - previous - 1
        kind = points[index][2]
        if kind == "line" and off_curves:
            return None
        kinds[number] = (kind, off_curves)
    return _Contour(points, closed, on, kinds), shift


def _as_curves(contour: _Contour, changes: dict[int, tuple[str, int]]) -> list[Point]:
    """The contour with each changed line drawn as a curve along it.

    `changes` maps a segment number to (curve type, off-curve count). Its k
    off-curve points go at i/(k+1) of the way from the segment's first point
    to its last, so the outline keeps its shape.
    """
    points = contour.points
    out: list[Point] = []
    closing: list[Point] = []  # a closed contour's segment 0 ends the point list
    for number, index in enumerate(contour.on):
        start = None
        # Carry over the off-curve points that lead up to this on-curve point.
        previous = contour.on[number - 1] if number else None
        if previous is not None:
            out.extend(points[previous + 1 : index])
            start = points[previous]
        x, y, kind = points[index]
        change = changes.get(number)
        if change is not None and kind == "line":
            curve_type, count = change
            if number == 0:
                start = points[contour.on[-1]]
            sx, sy = start[0], start[1]
            offs = [
                (sx + (x - sx) * i / (count + 1), sy + (y - sy) * i / (count + 1), None)
                for i in range(1, count + 1)
            ]
            if number == 0:
                closing = offs
            else:
                out.extend(offs)
            kind = curve_type
        out.append((x, y, kind))
    out.extend(points[contour.on[-1] + 1 :])  # segment 0's off-curve points, if any
    out.extend(closing)
    return out


def _normalized(points: Sequence[Point]) -> list[tuple[float, float]]:
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    x0, y0 = min(xs), min(ys)
    w = (max(xs) - x0) or 1.0
    h = (max(ys) - y0) or 1.0
    return [((x - x0) / w, (y - y0) / h) for x, y in zip(xs, ys, strict=True)]


def _on_curves_read_as_drawn(reference: _Contour, target: _Contour) -> bool:
    """Whether the target's on-curve points pair best with the reference's as drawn.

    A closed contour is tried from every start point and both ways; an open
    one only backwards, its start being fixed. Ties go to the drawing.
    """
    ref_xy = _normalized([reference.points[i] for i in reference.on])
    tgt_xy = _normalized([target.points[i] for i in target.on])
    n = len(ref_xy)

    def distance(order) -> float:
        return sum(
            (rx - tgt_xy[j][0]) ** 2 + (ry - tgt_xy[j][1]) ** 2
            for (rx, ry), j in zip(ref_xy, order, strict=True)
        )

    as_drawn = distance(range(n))
    if not reference.closed:
        return as_drawn <= distance(range(n - 1, -1, -1))
    for start in range(n):
        if start and distance([(start + i) % n for i in range(n)]) < as_drawn:
            return False
        if distance([(start - i) % n for i in range(n)]) < as_drawn:
            return False
    return True


def _vector(points: Sequence[Point]):
    """The contour statistics interpolatable matches contours with, or None.

    `varLib.interpolatableHelpers.contour_vector_from_stats` over a
    `StatisticsPen`: signed size, mean, twice the standard deviation, and
    the correlation scaled by the size. None for an open contour.
    """
    if not points or points[0][2] == "move":
        return None
    stats = StatisticsPen()
    pen = PointToSegmentPen(stats, outputImpliedClosingLine=True)
    try:
        pen.beginPath()
        for x, y, kind in points:
            pen.addPoint((x, y), segmentType=kind)
        pen.endPath()
    except Exception:  # pragma: no cover - an outline the pens refuse
        return None
    size = sqrt(abs(stats.area))
    return (
        copysign(size, stats.area),
        stats.meanX,
        stats.meanY,
        stats.stddevX * 2,
        stats.stddevY * 2,
        stats.correlation * size,
    )


def _cost(a, b) -> float:
    return sum((x - y) ** 2 for x, y in zip(a, b, strict=True))


def _order_holds(ref: list, target: list, contours: set[int]) -> bool:
    """Whether the order as drawn stays the better one when one of `contours`
    trades places with another contour, by interpolatable's measure.

    `ref` holds the reference's contour vectors (`_vector`), `target` the
    other master's contours. interpolatable matches every contour at once
    with a solver; trading pairs needs none and finds the case that matters
    here, two contours swapped between masters.
    """
    tgt = [_vector(points) for points in target]
    usable = [i for i in range(len(ref)) if ref[i] is not None and tgt[i] is not None]
    as_drawn = sum(_cost(ref[i], tgt[i]) for i in usable)
    if not as_drawn:
        return True
    for i in contours:
        if i not in usable:
            continue
        for j in usable:
            if j == i:
                continue
            swapped = (
                as_drawn
                - _cost(ref[i], tgt[i])
                - _cost(ref[j], tgt[j])
                + _cost(ref[i], tgt[j])
                + _cost(ref[j], tgt[i])
            )
            if swapped < ORDER_TOLERANCE * as_drawn:
                return False
    return True


def line_curve_segments(
    contours: dict[str, list[list[Point]]],
    components: dict[str, tuple[str, ...]],
    reference: str,
) -> list[dict] | None:
    """The segments that are a line in some masters and a curve in others.

    Args:
        contours: master label -> the glyph's contours, each a list of
            (x, y, segment type) as the UFO draws it.
        components: master label -> the glyph's component base names, in order.
        reference: the label of the slice's default master.

    Returns the segments for 4.34's `raw_data["segments"]`, or None when the
    masters differ in anything else, or not at all, or a contour's order,
    start point or direction differs (see the module docstring).
    """
    ref_contours = contours.get(reference)
    if ref_contours is None or len(set(components.values())) > 1:
        return None
    count = len(ref_contours)
    read: dict[str, list[_Contour]] = {}
    shifts: dict[str, list[int]] = {}
    for label, glyph_contours in contours.items():
        if len(glyph_contours) != count:
            return None
        read[label], shifts[label] = [], []
        for points in glyph_contours:
            parsed = _read(points)
            if parsed is None:
                return None
            read[label].append(parsed[0])
            shifts[label].append(parsed[1])

    labels = list(contours)
    found: list[dict] = []
    changes: dict[int, dict[int, tuple[str, int]]] = {}  # contour -> segment -> curve
    for ci in range(count):
        ref = read[reference][ci]
        if any(
            read[label][ci].closed != ref.closed or len(read[label][ci].on) != len(ref.on)
            for label in labels
        ):
            return None
        for number in ref.kinds:
            kinds = {label: read[label][ci].kinds[number] for label in labels}
            if len(set(kinds.values())) == 1:
                continue
            line_in = [label for label in labels if kinds[label][0] == "line"]
            curves = {kind for kind in kinds.values() if kind[0] != "line"}
            if not line_in or len(curves) != 1:
                return None
            ((curve_type, off_curves),) = curves
            if curve_type not in ("curve", "qcurve") or not off_curves:
                return None
            changes.setdefault(ci, {})[number] = (curve_type, off_curves)
            found.append(
                {
                    "contour": ci,
                    "segment": number,
                    "point": (ref.on[number] + shifts[reference][ci]) % len(ref.points),
                    "lineIn": line_in,
                    "curveIn": [label for label in labels if kinds[label][0] != "line"],
                    "curveType": curve_type,
                    "offCurves": off_curves,
                }
            )
    if not found:
        return None

    def fixed(label: str, ci: int) -> list[Point]:
        return _as_curves(read[label][ci], changes[ci])

    ref_vectors = None
    for label in labels:
        if label == reference:
            continue
        differs = [
            ci
            for ci in changes
            if any(read[label][ci].kinds[n] != read[reference][ci].kinds[n] for n in changes[ci])
        ]
        if not differs:
            continue
        for ci in differs:
            ref, target = read[reference][ci], read[label][ci]
            if not _on_curves_read_as_drawn(ref, target):
                return None
            if ref.closed and len(ref.on) <= 2:
                alignment = align_contour(fixed(reference, ci), fixed(label, ci))
                if alignment is None or not alignment.is_identity:
                    return None
        if ref_vectors is None:
            ref_vectors = [_vector(points) for points in ref_contours]
        if not _order_holds(ref_vectors, contours[label], set(differs)):
            return None
    return found


__all__ = ["ORDER_TOLERANCE", "line_curve_segments"]
