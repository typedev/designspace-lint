# Copyright 2026 Alexander Lubovenko
# Licensed under the Apache License, Version 2.0

"""
Smooth points drawn with a corner, in the masters themselves.

Code (category 4):
- 4.38: an on-curve point a master marks smooth turns there by at least
  `smooth.SMOOTH_ANGLE`, its shorter side `smooth.SMOOTH_OFFSET` units off
  line (`designspace_lint.smooth`): the font draws the corner the
  coordinates make, whatever the flag says. A flag left on a real corner
  reads the same; either the handles or the flag is wrong.

Part of the glyphs phase, measured on the outline it reads already. 4.37
(`--topology`) is the same turn between the masters.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Sequence

from ..model import SEVERITY_INFO, CheckResult

if TYPE_CHECKING:
    from .glyphs import GlyphsChecker, _Outline

SMOOTH_POINT_BENT = 38

# How many points a finding's text lists; raw_data has them all.
_LISTED = 5


def bent_smooth_result(
    checker: GlyphsChecker, glyph_name: str, outlines: Sequence[tuple[object, _Outline]]
) -> CheckResult | None:
    """4.38 for one glyph over the masters that draw it, or None."""
    from ..smooth import SMOOTH_ANGLE, SMOOTH_OFFSET, bent_smooth_points

    angle = SMOOTH_ANGLE if checker.smooth_angle is None else checker.smooth_angle
    offset = SMOOTH_OFFSET if checker.smooth_offset is None else checker.smooth_offset
    by_point: dict[tuple[int, int], list[tuple[str, str, float, float]]] = {}
    for source, outline in outlines:
        bends = bent_smooth_points(outline.contours, outline.smooth, angle, offset)
        if not bends:
            continue
        name = checker._designspace_name(source)
        label = checker._label(source)
        for b in bends:
            # rounded once, so the text and raw_data say the same
            by_point.setdefault((b.contour, b.point), []).append(
                (name, label, round(b.angle, 2), round(b.offset, 2))
            )
    if not by_point:
        return None
    points = []
    for (contour, point), masters in by_point.items():
        masters.sort(key=lambda m: -m[2])
        points.append((contour, point, masters))
    points.sort(key=lambda p: (-round(p[2][0][2], 6), p[0], p[1]))
    worst_contour, worst_point, worst_masters = points[0]
    worst_name, worst_label, worst_angle, _offset = worst_masters[0]
    where = f"point {worst_point} of contour {worst_contour}"
    if len(points) == 1:
        description = (
            f"smooth {where} has a {worst_angle:.1f}° corner in "
            f"{len(worst_masters)} master{'s' if len(worst_masters) != 1 else ''}"
        )
    else:
        description = f"{len(points)} smooth points have a corner, up to {worst_angle:.1f}°"
    lines = []
    for contour, point, masters in points[:_LISTED]:
        text = f"point {point} of contour {contour}: " + ", ".join(
            f"{label} {angle:.1f}° ({offset:.1f} units)" for _n, label, angle, offset in masters[:3]
        )
        if len(masters) > 3:
            text += f" and {len(masters) - 3} more masters"
        lines.append(text)
    if len(points) > _LISTED:
        lines.append(f"{len(points) - _LISTED} more")
    raw = {
        "glyphName": glyph_name,
        "sourceName": worst_name,
        "angleThreshold": angle,
        "offsetThreshold": offset,
        "points": [
            {
                "contour": contour,
                "point": point,
                "angle": masters[0][2],
                "offset": masters[0][3],
                "mastersBent": [
                    {"sourceName": name, "angle": angle, "offset": offset}
                    for name, _label, angle, offset in masters
                ],
            }
            for contour, point, masters in points
        ],
    }
    return checker._make_result(
        code=SMOOTH_POINT_BENT,
        description=description,
        glyph_name=glyph_name,
        location=worst_label,
        details=(
            "These points are marked smooth, and the handles on their two sides are not "
            "in line: the font draws a corner there (the flag itself is not compiled). "
            + "; ".join(lines)
            + ". Put the handles in line, or take the smooth flag off a corner meant as one."
        ),
        severity=SEVERITY_INFO,
        raw_data=raw,
    )


__all__ = ["SMOOTH_POINT_BENT", "bent_smooth_result"]
