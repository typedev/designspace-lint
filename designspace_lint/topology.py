# Copyright 2026 Alexander Lubovenko
# Licensed under the Apache License, Version 2.0

"""
Outlines between the masters: buried points that come out of the ink.

Designers hide on-curve points inside ink: the corner of K's arm inside the
stem, the crotch of k drawn as one contour that overlaps itself, the joints
of Ж. Every master looks right, and between them such a point can come out
of the ink and make a notch or a spike. The variable font draws the instances
exactly as varLib interpolates the masters, so the notch is in the font; the
masters alone never show it. Point positions move linearly between masters,
but where an edge lies at the point's height is a product of two linear
terms, so the distance out of the ink is quadratic and largest in between.

Definitions (all in font units):

- a point is **covered** when there is ink on both sides of it: two probes
  just beside its incoming edge, half a unit before the point (nearer when
  another edge is closer than a unit, so the probes stay on the point's side
  of it), one on each side, both filled (nonzero winding over the whole
  glyph, its own contour included). This holds for convex and concave
  corners, counters, contours that overlap themselves and either contour
  direction. A wedge narrower than about 1° at the point is below that
  resolution.
- **depth**: the distance to the nearest edge other than the point's own two
  segments, positive when covered, negative when not. When only one side is
  empty and the point's own segments close that side, at most the width of
  the empty wedge between them: a spike whose edges fold over each other
  between masters opens a crack that narrow inside the ink, and it is not a
  point coming out of the ink by the distance to the ink's edge.
- a point is *outside* when its depth is below ``-threshold``; the threshold
  is the tolerance (1 unit by default; 0 for zero tolerance), never below the
  measuring precision `PRECISION` (curves are flattened to that error).
- a point is **checked** at a location when it is buried (depth above the
  threshold) in at least one master of the glyph -- the designer's intent --
  and is not outside in any master that contributes there (non-zero weight).
  A point the masters disagree on is a transition the designer accepted.
- a **surfacing** point: a checked point outside at a sampled location.
  Every one counts, however small: one unit out already breaks the outline.
- a **wandering** point: buried in some masters, outside in others. Between
  those masters it is not checked (the change may be meant), but it is
  reported on its own, by master, for the designer to decide -- a master
  drawn slightly off (a skewed crossbar's corner half a unit out of its
  stem) looks exactly like this.

Where to look (`sample_locations`): per axis, the masters' values, the axis
ends and the default (the grid), plus the quarters between consecutive
values, and every combination over the axes. Between two masters on an edge
at different fractions of it a point leaves the edge quadratically, most
near the middle, which is why the in-between values matter more than the
masters. The whole product grows as the quarters' count to the power of the
axes: 28 917 locations per glyph on a 4-axis family of 84 masters, 541 125
on a 6-axis one. Above `AUTO_LIMIT` locations (``axes_between="auto"``, the
default) at most two axes sit between grid values at once, 64 000 on that
6-axis family: on both families that found every point the whole product
did, but a point can come out only where three axes are halfway at once,
and the worst depth it reports can be lower (by up to 4 units there).

A corner that lies on the outline in every master -- the corner left where an
overlap was closed -- is buried nowhere, yet between masters it can swing
across another edge, and the outline crosses itself there in a way no master
does (`segment_crossings`, 4.35). Which side of an edge a vertex is on is a
product of two linear terms too, so two segments can cross between two
masters that both keep them apart. It is reported where the ink pinches at
the crossing (filled in two opposite corners around it, empty in the other
two: the outline turns inside out, a spike, a notch or a sliver); two inked
parts that overlap fill three corners, their union, and that is no fault.

The glyph's own contours only: components are not decomposed. Open contours
are measured as closed (that is how a compiler closes them). The outline is
the UFO's: a TrueType build approximates cubic curves with quadratic ones
within a unit, and rounds and optimises the deltas within half a unit, both
inside the default tolerance.

The rule was worked out in Font-Rover on a large multi-axis designspace,
where it found exactly what the designer's hand-made sparse masters had been
added to fix. It is public so that a host can mark the points live, at the
location a view shows, with the same rule the check applies
(`BuriedPointChecker.at`). NumPy does the work for all sampled locations at
once; install ``designspace-lint[topology]``.
"""

from __future__ import annotations

import dataclasses
import itertools
import math
from dataclasses import dataclass, field
from typing import Any, Sequence

import numpy as np

__all__ = [
    "AUTO",
    "AUTO_LIMIT",
    "AXES_BETWEEN",
    "CROSSING_PRECISION",
    "DEFAULT_TOLERANCE",
    "PRECISION",
    "TAG_CONIC",
    "TAG_CUBIC",
    "TAG_ON",
    "BuriedPointChecker",
    "Crossing",
    "GlyphMasters",
    "SurfacingPoint",
    "Loop",
    "Sampling",
    "MIN_VECTOR",
    "TURN_STEP",
    "Turnover",
    "WanderingPoint",
    "curve_loops",
    "segment_turnovers",
    "buried_points_counts",
    "buried_points_surfacing",
    "master_scalars",
    "master_scalars_at",
    "point_at",
    "point_tags",
    "resolve_axes_between",
    "sample_locations",
    "segment_crossings",
    "SmoothBend",
    "smooth_bends",
    "smooth_bends_counts",
    "smooth_master_angles",
]

#: Default tolerance: a point up to this far outside counts as on the edge.
DEFAULT_TOLERANCE = 1.0

#: Measuring precision: curves are flattened to this error, so with zero
#: tolerance a deviation below it cannot be told from the edge.
PRECISION = 0.05

#: Point tags, as FreeType's (FT_CURVE_TAG_*): an on-curve point, an
#: off-curve point of a quadratic curve, an off-curve point of a cubic one.
TAG_ON = 1
TAG_CONIC = 0
TAG_CUBIC = 2

# Locations evaluated together (memory: locations × edges per array).
_CHUNK = 512
# Segments per flattened curve, at most.
_MAX_STEPS = 64
# A master with a smaller |weight| does not take part at a location.
_WEIGHT_EPSILON = 1e-6
# The probes beside a point: this far back along its incoming edge, and this
# fraction of that sideways (about 1°: a thinner wedge is not seen).
_PROBE_BACK = 0.5
_PROBE_SIDE = 0.02
# Nearer than this to another edge the point is on it (below PRECISION anyway)
_PROBE_MIN = 1e-3
# Where the width of an empty wedge at a point is measured, units from it.
_GAP_BACK = (0.5, 1.0, 2.0, 5.0, 10.0)


@dataclass
class GlyphMasters:
    """A glyph's own outline in each master it is interpolated from.

    The value at a normalized location is ``Σ weight × master``, with the
    weights from `master_scalars` (``model.getMasterScalars``), in
    ``sources`` order. Components are not included.
    """

    name: str
    #: The masters that draw it, in the model's order (any labels).
    sources: tuple[str, ...]
    #: A fontTools VariationModel over those masters: the sub-model varLib
    #: builds for a glyph some masters leave out.
    model: Any
    #: (masters, points, 2) float64: every master's points, in UFO order.
    points: np.ndarray
    #: Index of each contour's last point in ``points``.
    contours: np.ndarray
    #: (points,) the tag of each point: `TAG_ON`, `TAG_CONIC` or `TAG_CUBIC`.
    tags: np.ndarray
    #: {axis name: (minimum, default, maximum)} in design space.
    design_axes: dict


@dataclass(frozen=True)
class SurfacingPoint:
    """A buried on-curve point that comes out of the ink between masters."""

    contour: int  # contour index in the glyph
    point: int  # point index in that contour (UFO order)
    depth: float  # how far outside at the worst location, in units (> 0)
    location: dict  # the worst sampled location, normalized
    surfacing: int  # sampled locations where the point is outside
    checked: int  # sampled locations where the point was checked
    masters_buried: tuple[str, ...]  # masters hiding it
    #: {axis name: (from, to)}, normalized: the span of the sampled locations
    #: where the point is outside, on each axis.
    extent: dict = field(default_factory=dict)
    #: `surfacing` and `checked` on a second set of locations, when
    #: `buried_points_surfacing` is given one (``full_locations``): the
    #: lattice of the full masters alone, which a sparse master added for the
    #: glyph does not change. None otherwise.
    surfacing_full: int | None = None
    checked_full: int | None = None


@dataclass(frozen=True)
class WanderingPoint:
    """A point some masters keep inside the ink and others leave outside it."""

    contour: int
    point: int
    masters_buried: tuple[str, ...]  # masters hiding it
    masters_outside: tuple[tuple[str, float], ...]  # (master, units out), worst first

    @property
    def depth(self) -> float:
        """Units out in the worst master."""
        return self.masters_outside[0][1]


def point_tags(contour: Sequence) -> list[int]:
    """The tags of one UFO contour's points, from their segment types.

    ``contour`` is a sequence of points whose last item is the UFO segment
    type ("line", "curve", "qcurve", "move"; None or "offcurve" off the
    curve), such as ``(x, y, segmentType)``. An off-curve point belongs to the
    curve of the next on-curve point after it; a contour of off-curve points
    only is a closed quadratic curve.
    """
    kinds = [p[-1] for p in contour]
    on = [k not in (None, "offcurve") for k in kinds]
    if not any(on):
        return [TAG_CONIC] * len(kinds)
    tags = [TAG_ON] * len(kinds)
    n = len(kinds)
    for i in range(n):
        if on[i]:
            continue
        j = (i + 1) % n
        while not on[j]:
            j = (j + 1) % n
        tags[i] = TAG_CONIC if kinds[j] == "qcurve" else TAG_CUBIC
    return tags


def master_scalars(model, location: dict) -> list[float]:
    """Each master's weight at a normalized location, in the model's master order.

    ``model.getMasterScalars`` where fontTools has it; the same sum otherwise.
    """
    method = getattr(model, "getMasterScalars", None)
    if method is not None:
        return list(method(location))
    out = list(model.getScalars(location))  # pragma: no cover - older fontTools
    for i, weights in reversed(list(enumerate(model.deltaWeights))):  # pragma: no cover
        for j, weight in weights.items():
            out[j] -= out[i] * weight
    return [out[model.mapping[i]] for i in range(len(out))]  # pragma: no cover


def master_scalars_at(model, locations: Sequence[dict]) -> np.ndarray:
    """`master_scalars` at many locations at once: (locations, masters).

    The same products as fontTools' ``supportScalar`` (OpenType rules, no
    extrapolation) and the same sums as ``getMasterScalars``, over arrays.
    """
    if getattr(model, "extrapolate", False):  # pragma: no cover - not what a build does
        return np.array([master_scalars(model, loc) for loc in locations], dtype=float)
    axes = list(model.axisOrder or [])
    for support in model.supports:
        axes.extend(axis for axis in support if axis not in axes)
    column = {axis: i for i, axis in enumerate(axes)}
    values = np.zeros((len(locations), len(axes)))
    for row, location in enumerate(locations):
        for axis, value in location.items():
            if axis in column:
                values[row, column[axis]] = value
    scalars = np.ones((len(locations), len(model.supports)))
    with np.errstate(divide="ignore", invalid="ignore"):
        for r, support in enumerate(model.supports):
            for axis, (lower, peak, upper) in support.items():
                if peak == 0.0 or lower > peak or peak > upper or (lower < 0.0 and upper > 0.0):
                    continue
                v = values[:, column[axis]]
                ratio = np.where(
                    v < peak, (v - lower) / (peak - lower), (v - upper) / (peak - upper)
                )
                factor = np.where(v == peak, 1.0, np.where((v <= lower) | (upper <= v), 0.0, ratio))
                scalars[:, r] *= factor
    for i, weights in reversed(list(enumerate(model.deltaWeights))):
        for j, weight in weights.items():
            scalars[:, j] -= scalars[:, i] * weight
    return scalars[:, [model.mapping[i] for i in range(len(model.mapping))]]


# =============================================================================
# Outline structure: flattening as a linear map of the control points
# =============================================================================


@dataclass
class _Outline:
    """The flattened outline as a linear map of the glyph's points.

    Bezier points at fixed parameters are linear in the control points, so
    ``vertices = F @ points`` for any location: build once per glyph.
    """

    F: np.ndarray  # (vertices, points)
    edge_a: np.ndarray  # (edges,) vertex index of each edge's start
    edge_b: np.ndarray  # (edges,) vertex index of each edge's end
    edge_contour: np.ndarray  # (edges,) contour of each edge
    edge_segment: np.ndarray  # (edges,) segment id of each edge
    # [(point index, contour, index in contour, seg_in, seg_out,
    #   prev_v, v, next_v, prev_on_v, next_on_v)]
    on_points: list


def _bezier(controls: list[np.ndarray], t: float) -> np.ndarray:
    """The Bezier point at ``t``, as weights over the glyph's points (de Casteljau)."""
    n = len(controls) - 1
    work = [c.copy() for c in controls]
    for r in range(1, n + 1):
        for i in range(n - r + 1):
            work[i] = (1 - t) * work[i] + t * work[i + 1]
    return work[0]


def _steps(controls: list[np.ndarray], masters: np.ndarray, precision: float = PRECISION) -> int:
    """Segments enough for ``precision``, from the second differences in every master."""
    degree = len(controls) - 1
    if degree < 2:
        return 1
    worst = 0.0
    for i in range(degree - 1):
        # second difference of the control polygon, in every master
        second = controls[i] - 2 * controls[i + 1] + controls[i + 2]  # weights over points
        diff = np.einsum("p,mpk->mk", second, masters)
        worst = max(worst, float(np.max(np.hypot(diff[:, 0], diff[:, 1]))))
    # |B''| <= degree (degree - 1) max|second difference|; chord error <= |B''| / (8 n^2)
    bound = degree * (degree - 1) * worst
    steps = math.ceil(math.sqrt(bound / (8 * precision))) if bound > 0 else 1
    return max(1, min(_MAX_STEPS, steps))


def _build_outline(
    contours: np.ndarray, tags: np.ndarray, masters: np.ndarray, precision: float = PRECISION
) -> _Outline:
    count = len(tags)
    unit = np.eye(count)
    rows: list[np.ndarray] = []
    edge_a: list[int] = []
    edge_b: list[int] = []
    edge_contour: list[int] = []
    edge_segment: list[int] = []
    on_points = []
    segment_id = 0

    start = 0
    for contour_index, end in enumerate(contours):
        indices = list(range(start, int(end) + 1))
        start = int(end) + 1
        if len(indices) < 2:
            continue
        on = [i for i in indices if tags[i] == TAG_ON]
        first_vertex = len(rows)

        if not on:
            # All off-curve (TrueType): quadratics between implied midpoints
            n = len(indices)
            mids = [(unit[indices[k]] + unit[indices[(k + 1) % n]]) / 2 for k in range(n)]
            pieces = [[(mids[k - 1], unit[indices[k]], mids[k])] for k in range(n)]
            segment_starts = [None] * n
        else:
            r = indices.index(on[0])
            order = indices[r:] + indices[:r]
            pieces = []
            segment_starts = []
            k = 0
            while k < len(order):
                s = order[k]
                offs = []
                k += 1
                while k < len(order) and tags[order[k]] != TAG_ON:
                    offs.append(order[k])
                    k += 1
                e = order[k] if k < len(order) else order[0]
                S, E = unit[s], unit[e]
                if not offs:
                    curves = [(S, E)]
                elif tags[offs[0]] == TAG_CONIC or len(offs) == 1:
                    # Quadratic chain with implied on-curve points
                    curves = []
                    prev = S
                    for j, o in enumerate(offs):
                        nxt = E if j == len(offs) - 1 else (unit[o] + unit[offs[j + 1]]) / 2
                        curves.append((prev, unit[o], nxt))
                        prev = nxt
                elif len(offs) == 2:
                    curves = [(S, unit[offs[0]], unit[offs[1]], E)]
                else:
                    # A cubic "super-curve": through its control points (rare)
                    chain = [S] + [unit[o] for o in offs] + [E]
                    curves = [(chain[j], chain[j + 1]) for j in range(len(chain) - 1)]
                pieces.append(curves)
                segment_starts.append(s)

        # Vertices: each segment emits its points after its start; the start
        # of the next segment is the end of this one.
        segment_ids = []
        for curves, _s in zip(pieces, segment_starts, strict=True):
            seg_vertices_start = len(rows)
            rows.append(curves[0][0])  # the segment's start
            for controls in curves:
                n = _steps(list(controls), masters, precision)
                for j in range(1, n + 1):
                    if j == n:
                        rows.append(controls[-1])
                    else:
                        rows.append(_bezier(list(controls), j / n))
            rows.pop()  # the end is the next segment's start
            segment_ids.append((segment_id, seg_vertices_start, len(rows)))
            segment_id += 1

        last_vertex = len(rows)
        vertex_count = last_vertex - first_vertex
        if vertex_count < 2:
            continue
        for sid, v0, v1 in segment_ids:
            for v in range(v0, v1):
                a = v
                b = v + 1 if v + 1 < last_vertex else first_vertex
                edge_a.append(a)
                edge_b.append(b)
                edge_contour.append(contour_index)
                edge_segment.append(sid)

        # On-curve points: their vertex, neighbours and own two segments
        n_seg = len(segment_ids)
        contour_start = indices[0]
        for k, s in enumerate(segment_starts):
            if s is None:
                continue
            if n_seg < 2:
                continue  # a contour of one segment: nothing to bury a point in
            sid_out, v0, v1 = segment_ids[k]
            sid_in, w0, _w1 = segment_ids[k - 1]
            prev_v = v0 - 1 if v0 > first_vertex else last_vertex - 1
            next_v = v0 + 1 if v0 + 1 < last_vertex else first_vertex
            next_on_v = v1 if v1 < last_vertex else first_vertex
            on_points.append(
                (
                    s,
                    contour_index,
                    s - contour_start,
                    sid_in,
                    sid_out,
                    prev_v,
                    v0,
                    next_v,
                    w0,
                    next_on_v,
                )
            )

    return _Outline(
        F=np.array(rows, dtype=np.float64) if rows else np.zeros((0, count)),
        edge_a=np.array(edge_a, dtype=np.int64),
        edge_b=np.array(edge_b, dtype=np.int64),
        edge_contour=np.array(edge_contour, dtype=np.int64),
        edge_segment=np.array(edge_segment, dtype=np.int64),
        on_points=on_points,
    )


# =============================================================================
# Depth of points, for many locations at once
# =============================================================================


def _winding(q: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Nonzero winding of points ``q`` (L, 2) against edges ``a→b`` (L, E, 2)."""
    qx, qy = q[:, None, 0], q[:, None, 1]
    ax, ay, bx, by = a[..., 0], a[..., 1], b[..., 0], b[..., 1]
    cross = (bx - ax) * (qy - ay) - (qx - ax) * (by - ay)
    up = (ay <= qy) & (by > qy) & (cross > 0)
    down = (ay > qy) & (by <= qy) & (cross < 0)
    return up.sum(axis=1) - down.sum(axis=1)


def _nearest(q: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Distance from ``q`` (L, 2) to the nearest of the edges ``a→b`` (L, E, 2): (L,).

    Squared distances, and one square root per location: the root of the
    smallest square is the smallest distance.
    """
    ax, ay = a[..., 0], a[..., 1]
    dx, dy = b[..., 0] - ax, b[..., 1] - ay
    wx, wy = q[:, None, 0] - ax, q[:, None, 1] - ay
    length2 = dx * dx + dy * dy
    with np.errstate(divide="ignore", invalid="ignore"):
        t = np.where(length2 > 0, (wx * dx + wy * dy) / length2, 0.0)
    np.clip(t, 0.0, 1.0, out=t)
    ex = wx - t * dx
    ey = wy - t * dy
    return np.sqrt((ex * ex + ey * ey).min(axis=1))


def _depths(vertices: np.ndarray, outline: _Outline, entry, bounds=None) -> np.ndarray:
    """Depth of one on-curve point at each location (see the module docstring).

    ``vertices``: (L, V, 2). NaN where the point coincides with the vertex
    before it, or has no edge but its own to measure to. ``bounds``: each
    vertex's (min, max) over the locations, when the caller has them.
    """
    (_point, _contour, _index, sid_in, sid_out, prev_v, v, _next_v, _prev_on, _next_on) = entry
    p = vertices[:, v]
    d1 = p - vertices[:, prev_v]
    length = np.hypot(d1[:, 0], d1[:, 1])
    valid = length > 0
    u = d1 / np.where(valid, length, 1)[:, None]

    # Only edges that can matter: those crossing the ray to the right of the
    # probes (winding), and those within reach of the nearest one (distance).
    # Bounding boxes over all the locations at once; the answer is unchanged.
    vmin, vmax = bounds if bounds is not None else (vertices.min(axis=0), vertices.max(axis=0))
    emin = np.minimum(vmin[outline.edge_a], vmin[outline.edge_b])
    emax = np.maximum(vmax[outline.edge_a], vmax[outline.edge_b])
    pmin = p.min(axis=0) - _PROBE_BACK
    pmax = p.max(axis=0) + _PROBE_BACK
    ray = (emax[:, 1] >= pmin[1]) & (emin[:, 1] <= pmax[1]) & (emax[:, 0] >= pmin[0])

    own = (outline.edge_segment == sid_in) | (outline.edge_segment == sid_out)
    others = ray & ~own
    if others.any():
        nearest = _nearest(
            p, vertices[:, outline.edge_a[others]], vertices[:, outline.edge_b[others]]
        )
        reach = float(np.nanmax(nearest))
        near = ~own & np.all(emin - reach <= pmax, axis=1) & np.all(emax + reach >= pmin, axis=1)
    else:
        near = ~own  # nothing on the ray: every other edge
    if not near.any():
        return np.full(len(p), np.nan)
    distance = _nearest(p, vertices[:, outline.edge_a[near]], vertices[:, outline.edge_b[near]])

    # The probes stay closer to the point than half its distance to any other
    # edge, so they lie on the point's side of every one of them: a corner
    # 0.4 u inside a slanted stem must not have a probe half a unit back,
    # already outside the stem.
    back = np.minimum(np.minimum(_PROBE_BACK, length / 2), np.fmax(distance / 2, _PROBE_MIN))
    base = p - back[:, None] * u
    side = np.stack([u[:, 1], -u[:, 0]], axis=1) * (back * _PROBE_SIDE)[:, None]
    a = vertices[:, outline.edge_a[ray]]
    b = vertices[:, outline.edge_b[ray]]
    empty_right = _winding(base + side, a, b) == 0
    empty_left = _winding(base - side, a, b) == 0
    covered = ~empty_right & ~empty_left

    # One side empty: how wide is that wedge between the point's own segments
    normal = np.stack([u[:, 1], -u[:, 0]], axis=1)
    normal = np.where(empty_right[:, None], normal, -normal)
    own_a = vertices[:, outline.edge_a[own]]
    own_b = vertices[:, outline.edge_b[own]]
    widths = np.stack(
        [
            _ray_hit(p - np.minimum(back_at, length)[:, None] * u, normal, own_a, own_b)
            for back_at in _GAP_BACK
        ],
        axis=1,
    )
    finite = np.isfinite(widths)
    gap = np.where(finite.any(axis=1), np.where(finite, widths, 0.0).max(axis=1), np.inf)
    one_side = empty_right ^ empty_left
    out = np.where(one_side, np.minimum(distance, gap), distance)
    depth = np.where(covered, distance, -out)
    return np.where(valid, depth, np.nan)


def _ray_hit(start: np.ndarray, direction: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Distance along unit rays ``start + t·direction`` (L, 2) to the first of
    the edges ``a→b`` (L, E, 2) they cross; inf when none."""
    d = b - a
    rel = a - start[:, None, :]
    denom = direction[:, None, 0] * d[..., 1] - direction[:, None, 1] * d[..., 0]
    safe = np.where(np.abs(denom) > 1e-12, denom, 1.0)
    t = (rel[..., 0] * d[..., 1] - rel[..., 1] * d[..., 0]) / safe
    s = (rel[..., 0] * direction[:, None, 1] - rel[..., 1] * direction[:, None, 0]) / safe
    hit = (np.abs(denom) > 1e-12) & (t > 1e-6) & (s >= 0) & (s <= 1)
    return np.where(hit, t, np.inf).min(axis=1, initial=np.inf)


# =============================================================================
# Locations
# =============================================================================


#: How many axes `sample_locations` puts between grid values at once, when
#: the whole product is too large.
AXES_BETWEEN = 2

#: ``axes_between="auto"``: the whole product up to this many locations per
#: glyph, `AXES_BETWEEN` above it.
AUTO_LIMIT = 50_000

AUTO = "auto"


def _grid(masters: GlyphMasters, quarters: bool, grid_masters: Sequence[int] | None = None):
    """(axis names, grid values per axis, values between them per axis)."""
    axis_names = list(masters.model.axisOrder or [])
    every = [dict(loc) for loc in masters.model.origLocations]
    for loc in every:
        for name in loc:
            if name not in axis_names:
                axis_names.append(name)
    locations = every if grid_masters is None else [every[i] for i in grid_masters]
    for loc in locations:
        for name in loc:
            if name not in axis_names:
                axis_names.append(name)
    steps = (0.25, 0.5, 0.75) if quarters else (0.5,)
    grid, between = [], []
    for name in axis_names:
        values = {0.0}
        values.update(round(float(loc.get(name, 0.0)), 9) for loc in locations)
        lo, default, hi = masters.design_axes.get(name, (0.0, 0.0, 0.0))
        if lo < default:
            values.add(-1.0)
        if hi > default:
            values.add(1.0)
        values = sorted(values)
        grid.append(values)
        between.append(
            [a + f * (b - a) for a, b in zip(values, values[1:], strict=False) for f in steps]
        )
    return axis_names, grid, between


def resolve_axes_between(
    masters: GlyphMasters,
    axes_between: int | str | None = AUTO,
    quarters: bool = True,
    grid_masters: Sequence[int] | None = None,
) -> int | None:
    """What ``axes_between`` comes to for this glyph: an int, or None for the whole product.

    "auto" is the whole product when it has at most `AUTO_LIMIT` locations,
    `AXES_BETWEEN` otherwise. ``grid_masters`` as for `sample_locations`.
    """
    if axes_between != AUTO:
        return axes_between
    _names, grid, between = _grid(masters, quarters, grid_masters)
    whole = math.prod(len(g) + len(b) for g, b in zip(grid, between, strict=True))
    return None if whole <= AUTO_LIMIT else AXES_BETWEEN


def sample_locations(
    masters: GlyphMasters,
    quarters: bool = True,
    axes_between: int | str | None = AUTO,
    grid_masters: Sequence[int] | None = None,
) -> list[dict[str, float]]:
    """Normalized locations to check a glyph at (see the module docstring).

    ``quarters``: the quarters between grid values, or only the midpoints.
    ``axes_between``: at most this many axes between grid values at once;
    None for the whole product; "auto" (`resolve_axes_between`).
    ``grid_masters``: the masters whose values make the grid, as indexes
    into ``masters.sources``; None for all of them. Every master added
    refines the grid, so counts over it grow with each one; the grid of the
    full masters alone is a lattice a sparse master does not move.
    """
    axes_between = resolve_axes_between(masters, axes_between, quarters, grid_masters)
    axis_names, grid, between = _grid(masters, quarters, grid_masters)
    count = len(axis_names)
    limit = count if axes_between is None else min(axes_between, count)
    found = []
    for k in range(limit + 1):
        for off in itertools.combinations(range(count), k):
            per_axis = [between[i] if i in off else grid[i] for i in range(count)]
            found.extend(
                dict(zip(axis_names, combo, strict=True)) for combo in itertools.product(*per_axis)
            )
    return found


# =============================================================================
# The check
# =============================================================================


class BuriedPointChecker:
    """One glyph's buried points, prepared once, checked at any location.

    The outline structure and every point's state in the masters are worked
    out on construction; `at` then checks one normalized location cheaply --
    what a view does on every slider move. `buried_points_surfacing` scans
    many locations with the same preparation.
    """

    def __init__(self, masters: GlyphMasters, tolerance: float = DEFAULT_TOLERANCE):
        self.masters = masters
        self.threshold = max(float(tolerance), PRECISION)
        self.outline = _build_outline(masters.contours, masters.tags, masters.points)
        self.master_vertices = np.einsum("vp,mpk->mvk", self.outline.F, masters.points)
        # (entry, not outside per master, buried per master), for the points
        # buried in at least one master
        self.candidates: list[tuple] = []
        self.master_depths: list[np.ndarray] = []  # per candidate, per master
        if not self.outline.on_points or len(self.outline.edge_a) == 0:
            return
        for entry in self.outline.on_points:
            depth = _depths(self.master_vertices, self.outline, entry)
            buried = depth > self.threshold
            if buried.any():
                not_outside = ~(depth < -self.threshold)  # NaN: not outside
                self.candidates.append((entry, not_outside, buried))
                self.master_depths.append(depth)

    def wandering(self) -> list[WanderingPoint]:
        """Points buried in some masters and outside in others."""
        sources = self.masters.sources
        found = []
        for (entry, not_outside, buried), depth in zip(
            self.candidates, self.master_depths, strict=True
        ):
            if not_outside.all():
                continue
            outside = sorted(
                ((sources[i], float(-depth[i])) for i in np.nonzero(~not_outside)[0]),
                key=lambda item: -item[1],
            )
            hiding = tuple(s for s, b in zip(sources, buried, strict=True) if b)
            found.append(WanderingPoint(entry[1], entry[2], hiding, tuple(outside)))
        return found

    @property
    def points(self) -> list[tuple[int, int]]:
        """``(contour, point)`` of each point buried in some master, in the
        order of the columns of `depths`."""
        return [(entry[1], entry[2]) for entry, _not_outside, _buried in self.candidates]

    def depths(
        self, locations: Sequence[dict[str, float]], weights: np.ndarray | None = None
    ) -> np.ndarray:
        """Every buried point's depth at each location: (locations, `points`).

        Positive inside the ink, negative outside (out when below
        ``-threshold``); NaN where the point is not checked (a master that
        contributes there keeps it outside). The per-place results behind
        `buried_points_surfacing`, for a host that scores locations itself;
        ``weights`` as there.
        """
        out = np.full((len(locations), len(self.candidates)), np.nan)
        if not self.candidates or not len(locations):
            return out
        if weights is None:
            weights = master_scalars_at(self.masters.model, locations)
        for k, where, depth in _depth_chunks(self, weights):
            out[where, k] = depth
        return out

    def at(self, normalized_location: dict[str, float]) -> list[tuple[int, int, float, tuple]]:
        """The points that come out at one location: ``[(contour, point,
        how far out, (x, y))]``, worst first."""
        if not self.candidates:
            return []
        weights = np.asarray(master_scalars(self.masters.model, normalized_location), dtype=float)
        contributing = np.abs(weights) > _WEIGHT_EPSILON
        vertices = np.einsum("m,mvk->vk", weights, self.master_vertices)[None]
        found = []
        for entry, not_outside, _buried in self.candidates:
            if (contributing & ~not_outside).any():
                continue  # a master there keeps the point outside: accepted
            depth = float(_depths(vertices, self.outline, entry)[0])
            if depth < -self.threshold:
                x, y = vertices[0, entry[6]]
                found.append((entry[1], entry[2], -depth, (float(x), float(y))))
        found.sort(key=lambda item: -item[2])
        return found


def _depth_chunks(checker: BuriedPointChecker, weights: np.ndarray, which=None):
    """Depths of the checker's candidates at many locations, chunk by chunk.

    Yields ``(candidate index, location indexes, depths)`` for the locations
    where the candidate is checked. ``which``: the candidates to measure,
    all by default.
    """
    candidates = checker.candidates
    ks = list(range(len(candidates)) if which is None else which)
    if not ks:
        return
    outline = checker.outline
    master_vertices = checker.master_vertices
    flat_vertices = master_vertices.reshape(len(master_vertices), -1)
    for begin in range(0, len(weights), _CHUNK):
        w = weights[begin : begin + _CHUNK]
        contributing = np.abs(w) > _WEIGHT_EPSILON
        checks = {k: ~(contributing & ~candidates[k][1][None, :]).any(axis=1) for k in ks}
        wanted = np.logical_or.reduce(list(checks.values()))
        if not wanted.any():
            continue
        rows = np.nonzero(wanted)[0]
        # One matrix product per chunk, shared by every candidate
        vertices = (w[rows] @ flat_vertices).reshape(len(rows), *master_vertices.shape[1:])
        bounds = None
        for k in ks:
            mine = checks[k][rows]
            if not mine.any():
                continue
            entry = candidates[k][0]
            if mine.all():  # usually: no copy of the vertices, and shared bounds
                if bounds is None:
                    bounds = (vertices.min(axis=0), vertices.max(axis=0))
                depth = _depths(vertices, outline, entry, bounds)
            else:
                depth = _depths(vertices[mine], outline, entry)
            yield k, begin + rows[mine], depth


def _counts(checker, locations, weights, which):
    """(surfacing, checked) per candidate, counted for ``which`` only."""
    if weights is None:
        weights = master_scalars_at(checker.masters.model, locations)
    surfacing = np.zeros(len(checker.candidates), dtype=np.int64)
    checked = np.zeros(len(checker.candidates), dtype=np.int64)
    for k, where, depth in _depth_chunks(checker, weights, which):
        checked[k] += len(where)
        surfacing[k] += int((depth < -checker.threshold).sum())
    return surfacing, checked


def buried_points_counts(
    checker: BuriedPointChecker,
    points: Sequence[SurfacingPoint],
    locations: Sequence[dict[str, float]],
    weights: np.ndarray | None = None,
) -> list[SurfacingPoint]:
    """``points`` with `SurfacingPoint.surfacing_full` and ``checked_full``
    counted on ``locations`` (and ``weights``, or they are worked out).

    What ``full_locations`` does in `buried_points_surfacing`, for a caller
    that wants the second count only once some point comes out.
    """
    index = {point: k for k, point in enumerate(checker.points)}
    which = [index[(p.contour, p.point)] for p in points]
    surfacing, checked = _counts(checker, locations, weights, which)
    return [
        dataclasses.replace(p, surfacing_full=int(surfacing[k]), checked_full=int(checked[k]))
        for p, k in zip(points, which, strict=True)
    ]


def buried_points_surfacing(
    masters: GlyphMasters,
    *,
    tolerance: float = DEFAULT_TOLERANCE,
    quarters: bool = True,
    locations: list[dict[str, float]] | None = None,
    weights: np.ndarray | None = None,
    checker: BuriedPointChecker | None = None,
    full_locations: list[dict[str, float]] | None = None,
    full_weights: np.ndarray | None = None,
) -> list[SurfacingPoint]:
    """Buried points of one glyph that come out at a sampled location, worst first.

    ``weights`` (locations × masters) may be passed when several glyphs share
    the masters and the locations; ``checker`` when the glyph's is prepared
    already (built with ``tolerance``). ``full_locations`` (with
    ``full_weights``, or they are worked out): a second set of locations,
    usually ``sample_locations(..., grid_masters=<the full masters>)``, on
    which the points found are counted again (`SurfacingPoint.surfacing_full`
    and ``checked_full``); passing ``locations`` itself copies the counts.
    """
    if checker is None:
        checker = BuriedPointChecker(masters, tolerance)
    candidates = checker.candidates
    if not candidates:
        return []
    threshold = checker.threshold

    if locations is None:
        locations = sample_locations(masters, quarters)
    if weights is None:
        weights = master_scalars_at(masters.model, locations)

    count = len(candidates)
    worst = np.zeros(count)
    worst_index = np.full(count, -1)
    surfacing = np.zeros(count, dtype=np.int64)
    checked = np.zeros(count, dtype=np.int64)
    outside_at: list[list[np.ndarray]] = [[] for _ in range(count)]

    for k, where, depth in _depth_chunks(checker, weights):
        outside = depth < -threshold
        checked[k] += len(where)
        if outside.any():
            surfacing[k] += int(outside.sum())
            outside_at[k].append(where[outside])
            i = int(np.nanargmin(np.where(outside, depth, np.inf)))
            if -depth[i] > worst[k]:
                worst[k] = float(-depth[i])
                worst_index[k] = int(where[i])

    found = [k for k in range(count) if surfacing[k]]
    surfacing_full = checked_full = None
    if full_locations is locations:
        surfacing_full, checked_full = surfacing, checked
    elif full_locations is not None and found:
        surfacing_full, checked_full = _counts(checker, full_locations, full_weights, found)

    results = []
    for k in found:
        entry, _not_outside, buried = candidates[k]
        hiding = tuple(s for s, b in zip(masters.sources, buried, strict=True) if b)
        rows = np.concatenate(outside_at[k])
        extent = {}
        for axis in locations[int(rows[0])]:
            values = [locations[int(i)][axis] for i in rows]
            extent[axis] = (float(min(values)), float(max(values)))
        results.append(
            SurfacingPoint(
                contour=entry[1],
                point=entry[2],
                depth=float(worst[k]),
                location=dict(locations[int(worst_index[k])]),
                surfacing=int(surfacing[k]),
                checked=int(checked[k]),
                masters_buried=hiding,
                extent=extent,
                surfacing_full=None if surfacing_full is None else int(surfacing_full[k]),
                checked_full=None if checked_full is None else int(checked_full[k]),
            )
        )
    # worst first; ties (to a millionth of a unit) by contour and point
    results.sort(key=lambda p: (-round(p.depth, 6), p.contour, p.point))
    return results


def point_at(
    masters: GlyphMasters, normalized_location: dict[str, float], contour: int, point: int
) -> tuple[float, float]:
    """Where point ``point`` of contour ``contour`` lies at a normalized location."""
    start = 0 if contour == 0 else int(masters.contours[contour - 1]) + 1
    weights = np.asarray(master_scalars(masters.model, normalized_location), dtype=float)
    x, y = weights @ masters.points[:, start + point]
    return float(x), float(y)


# =============================================================================
# Segments that turn over, curves that loop (designspace-lint#2)
# =============================================================================
#
# Between neighbouring grid values (the masters' values, the axis ends and
# the default) every point moves linearly along one axis and bilinearly over
# two: the model's scalars break only at those values. So the vector between
# two consecutive points is known exactly from its value at the grid points:
# a straight path along an edge, a bilinear patch over a face.

#: A vector passes near zero along an edge when it comes within this share of
#: its change per normalized unit (`designspace-lint#2`'s grid of 41 values
#: per axis: a turn of more than 90° between two neighbouring locations).
TURN_STEP = 0.05
#: Vectors shorter than this in any master have no direction to keep (a
#: retracted handle), in font units.
MIN_VECTOR = 1.0


@dataclass(frozen=True)
class Turnover:
    """The vector between two consecutive points turns over between masters."""

    contour: int
    point: int  # index of the pair's first point in the contour (UFO order)
    next_point: int  # and of the second: the next one, the first after the last
    kind: str  # "handle" (on-curve to off-curve), "betweenHandles", "line"
    location: dict  # normalized, where it is shortest
    places: int  # grid edges and faces where it turns over


@dataclass(frozen=True)
class Loop:
    """A cubic curve that crosses itself at sampled locations."""

    contour: int
    point: int  # index of the curve's first on-curve point in the contour
    location: dict  # normalized, where the loop is widest (in its parameter)
    looping: int  # sampled locations where it loops
    checked: int  # sampled locations it was checked at
    masters_looping: tuple[str, ...]  # masters in which it loops already


class Sampling:
    """The grid of a glyph's masters and the locations sampled between them.

    Depends only on the masters' model and axes, so glyphs drawn by the same
    masters share one. The grid is every combination of each axis' grid
    values (the masters' values, the ends, the default); the samples are
    `sample_locations`', each a multilinear blend of its cell's corners,
    which the model makes exact (its scalars break only at grid values).
    """

    def __init__(self, masters: GlyphMasters, axes_between=AUTO, quarters: bool = True):
        self.axes_between = resolve_axes_between(masters, axes_between, quarters)
        self.names, self.grid, _between = _grid(masters, quarters)
        self.shape = tuple(len(g) for g in self.grid)
        self.steps = (0.25, 0.5, 0.75) if quarters else (0.5,)
        corners = [dict(zip(self.names, c, strict=True)) for c in itertools.product(*self.grid)]
        weights = master_scalars_at(masters.model, corners or [{}])
        # mostly zero (a master's own location has one weight): summed sparsely
        self._rows, self._cols = np.nonzero(np.abs(weights) > _WEIGHT_EPSILON)
        self._weights = weights[self._rows, self._cols]
        self._count = len(corners) or 1
        self._groups = None

    def positions(self, points: np.ndarray) -> np.ndarray:
        """Every point at every grid location: (n_0, ..., n_k, points, 2)."""
        flat = points.reshape(len(points), -1)
        out = np.zeros((self._count, flat.shape[1]))
        np.add.at(out, self._rows, self._weights[:, None] * flat[self._cols])
        return out.reshape(*self.shape, *points.shape[1:])

    def groups(self):
        """[(lower (L, axes), fractions (L, axes), corner indexes (L, 2^k), weights (L, 2^k))],
        by which axes sit between grid values."""
        if self._groups is None:
            self._groups = []
            count = len(self.names)
            limit = count if self.axes_between is None else min(self.axes_between, count)
            for k in range(limit + 1):
                for off in itertools.combinations(range(count), k):
                    per_axis = [
                        [(j, f) for j in range(len(self.grid[i]) - 1) for f in self.steps]
                        if i in off
                        else [(j, 0.0) for j in range(len(self.grid[i]))]
                        for i in range(count)
                    ]
                    if any(not p for p in per_axis):
                        continue
                    combos = list(itertools.product(*per_axis))
                    lower = np.array([[j for j, _f in c] for c in combos], dtype=np.int64)
                    lower = lower.reshape(len(combos), count)
                    frac = np.array([[f for _j, f in c] for c in combos]).reshape(
                        len(combos), count
                    )
                    bits = list(itertools.product((0, 1), repeat=k))
                    index = np.repeat(lower[:, None, :], len(bits), axis=1)
                    weight = np.ones((len(combos), len(bits)))
                    for c, pattern in enumerate(bits):
                        for axis, bit in zip(off, pattern, strict=True):
                            index[:, c, axis] += bit
                            weight[:, c] *= frac[:, axis] if bit else 1 - frac[:, axis]
                    if self.shape:
                        linear = np.ravel_multi_index(tuple(np.moveaxis(index, -1, 0)), self.shape)
                    else:
                        linear = np.zeros(index.shape[:2], dtype=np.int64)
                    self._groups.append((lower, frac, linear, weight))
        return self._groups

    def location(self, lower, frac) -> dict:
        """A sample's normalized location, from its row of `groups`."""
        loc = {}
        for a, name in enumerate(self.names):
            j, f = int(lower[a]), float(frac[a])
            lo = self.grid[a][j]
            loc[name] = float(lo + f * (self.grid[a][j + 1] - lo)) if f else float(lo)
        return loc


def _segments(masters: GlyphMasters):
    """Every pair of consecutive points: (contour, point, first, second, kind)."""
    found = []
    start = 0
    for contour, end in enumerate(masters.contours):
        indices = list(range(start, int(end) + 1))
        start = int(end) + 1
        n = len(indices)
        if n < 2:
            continue
        for k in range(n):
            a, b = indices[k], indices[(k + 1) % n]
            on_a, on_b = masters.tags[a] == TAG_ON, masters.tags[b] == TAG_ON
            kind = "line" if on_a and on_b else "handle" if on_a or on_b else "betweenHandles"
            found.append((contour, k, a, b, kind, (k + 1) % n))
    return found


def _cross(u, v):
    return u[..., 0] * v[..., 1] - u[..., 1] * v[..., 0]


def _dot(u, v):
    return u[..., 0] * v[..., 0] + u[..., 1] * v[..., 1]


def segment_turnovers(masters: GlyphMasters, sampling: Sampling | None = None) -> list[Turnover]:
    """Pairs of consecutive points whose vector turns over between the masters.

    Interpolated linearly, ``(1 - t)·a + t·b`` is zero only when ``a`` and ``b``
    point opposite ways; a vector that reverses passes through (nearly) zero
    on the way, and the outline has a cusp or a loop there. Along each grid
    edge it is reported when it reverses and comes within `TURN_STEP` of its
    change per normalized unit (a turn of more than 90° between two locations
    that far apart); over each face of two axes, when it is exactly zero
    somewhere inside (a full turn around the face). A zero inside a cell of
    three or more axes lies on a line that reaches the faces. Vectors shorter
    than `MIN_VECTOR` in any master are left out.
    """
    segments = _segments(masters)
    if not segments or not len(masters.points):
        return []
    first = np.array([s[2] for s in segments])
    second = np.array([s[3] for s in segments])
    in_masters = masters.points[:, second] - masters.points[:, first]
    keep = np.hypot(in_masters[..., 0], in_masters[..., 1]).min(axis=0) >= MIN_VECTOR
    if not keep.any():
        return []
    sampling = Sampling(masters) if sampling is None else sampling
    names, grid = sampling.names, sampling.grid
    positions = sampling.positions(masters.points)
    vectors = positions[..., second[keep], :] - positions[..., first[keep], :]
    count = len(names)
    best: dict[int, tuple[float, dict]] = {}  # kept segment -> (closeness, location)
    places: dict[int, int] = {}

    def note(flags, closeness, where):
        for idx in zip(*np.nonzero(flags), strict=True):
            *cell, seg = idx
            places[seg] = places.get(seg, 0) + 1
            value = float(closeness[tuple(idx)])
            if seg not in best or value < best[seg][0]:
                best[seg] = (value, where(tuple(cell), tuple(idx)))

    for i in range(count):
        if len(grid[i]) < 2:
            continue
        a = np.take(vectors, range(len(grid[i]) - 1), axis=i)
        b = np.take(vectors, range(1, len(grid[i])), axis=i)
        d = b - a
        span = np.diff(grid[i]).reshape([-1 if k == i else 1 for k in range(count)] + [1])
        length2 = _dot(d, d)
        with np.errstate(divide="ignore", invalid="ignore"):
            t0 = np.where(length2 > 0, -_dot(a, d) / length2, -1.0)
        nearest = a + np.clip(t0, 0, 1)[..., None] * d
        m = np.hypot(nearest[..., 0], nearest[..., 1])
        reach = TURN_STEP / 2 * np.sqrt(length2) / span
        flags = (_dot(a, b) < 0) & (t0 > 0) & (t0 < 1) & (m < reach)

        def where(cell, idx, i=i, t0=t0):
            loc = {n: float(grid[k][cell[k]]) for k, n in enumerate(names)}
            lo, hi = grid[i][cell[i]], grid[i][cell[i] + 1]
            loc[names[i]] = float(lo + float(t0[idx]) * (hi - lo))
            return loc

        with np.errstate(divide="ignore", invalid="ignore"):
            note(flags, np.where(reach > 0, m / reach, 0.0), where)

    for i, j in itertools.combinations(range(count), 2):
        if len(grid[i]) < 2 or len(grid[j]) < 2:
            continue
        lo_i, hi_i = range(len(grid[i]) - 1), range(1, len(grid[i]))
        lo_j, hi_j = range(len(grid[j]) - 1), range(1, len(grid[j]))
        v00 = np.take(np.take(vectors, lo_i, axis=i), lo_j, axis=j)
        v10 = np.take(np.take(vectors, hi_i, axis=i), lo_j, axis=j)
        v01 = np.take(np.take(vectors, lo_i, axis=i), hi_j, axis=j)
        v11 = np.take(np.take(vectors, hi_i, axis=i), hi_j, axis=j)
        A, B, C, D = v00, v10 - v00, v01 - v00, v11 - v10 - v01 + v00
        # (A + B s) ∥ (C + D s): a quadratic in s
        q2, q1, q0 = _cross(B, D), _cross(A, D) + _cross(B, C), _cross(A, C)
        scale = np.maximum(np.abs(q2) + np.abs(q1) + np.abs(q0), 1e-12)
        roots = []
        with np.errstate(divide="ignore", invalid="ignore"):
            disc = q1 * q1 - 4 * q2 * q0
            quadratic = np.abs(q2) > 1e-9 * scale
            sq = np.sqrt(np.where(disc >= 0, disc, np.nan))
            roots.append(np.where(quadratic, (-q1 - sq) / (2 * q2), -q0 / q1))
            roots.append(np.where(quadratic, (-q1 + sq) / (2 * q2), np.nan))
        for s in roots:
            inside_s = (s > 0) & (s < 1)
            s_ = np.where(inside_s, s, 0.0)[..., None]
            u, w = A + B * s_, C + D * s_
            ww = _dot(w, w)
            with np.errstate(divide="ignore", invalid="ignore"):
                t = np.where(ww > 0, -_dot(u, w) / ww, np.nan)
            zero = u + np.nan_to_num(t)[..., None] * w
            size = np.maximum(np.hypot(A[..., 0], A[..., 1]), 1.0)
            flags = (
                inside_s & (t > 0) & (t < 1) & (np.hypot(zero[..., 0], zero[..., 1]) < 1e-6 * size)
            )

            def where(cell, idx, i=i, j=j, s=s, t=t):
                loc = {n: float(grid[k][cell[k]]) for k, n in enumerate(names)}
                for axis, frac in ((i, float(s[idx])), (j, float(t[idx]))):
                    lo, hi = grid[axis][cell[axis]], grid[axis][cell[axis] + 1]
                    loc[names[axis]] = float(lo + frac * (hi - lo))
                return loc

            note(flags, np.zeros(flags.shape), where)

    kept = [s for s, k in zip(segments, keep, strict=True) if k]
    found = [
        Turnover(kept[seg][0], kept[seg][1], kept[seg][5], kept[seg][4], best[seg][1], places[seg])
        for seg in sorted(best)
    ]
    return found


def _cubics(masters: GlyphMasters):
    """Every cubic curve: (contour, its first point's index, the four point indexes)."""
    found = []
    start = 0
    for contour, end in enumerate(masters.contours):
        indices = list(range(start, int(end) + 1))
        start = int(end) + 1
        n = len(indices)
        for k in range(n):
            a, b, c, d = (indices[(k + m) % n] for m in range(4))
            if n >= 4 and masters.tags[a] == TAG_ON and masters.tags[d] == TAG_ON:
                if masters.tags[b] == TAG_CUBIC and masters.tags[c] == TAG_CUBIC:
                    found.append((contour, k, (a, b, c, d)))
    return found


def _loop_span(p0, p1, p2, p3) -> np.ndarray:
    """Where a cubic crosses itself: the span t2 - t1 of the parameters that
    meet, or 0 where it does not (exact: B(t1) = B(t2), solved for t1 + t2 and
    t1·t2)."""
    a = -p0 + 3 * p1 - 3 * p2 + p3
    b = 3 * p0 - 6 * p1 + 3 * p2
    c = -3 * p0 + 3 * p1
    axb, axc, aa = _cross(a, b), _cross(a, c), _dot(a, a)
    scale = np.maximum(np.abs(c).max(axis=-1), 1.0) ** 2
    with np.errstate(divide="ignore", invalid="ignore"):
        ok = (np.abs(axb) > 1e-9 * scale) & (aa > 1e-12 * scale)
        sigma = np.where(ok, -axc / axb, 0.0)
        pi = sigma * sigma + _dot(b * sigma[..., None] + c, a) / np.where(ok, aa, 1.0)
        disc = sigma * sigma - 4 * pi
        root = np.sqrt(np.where(disc > 0, disc, 0.0))
    t1, t2 = (sigma - root) / 2, (sigma + root) / 2
    loops = ok & (disc > 0) & (t1 > 1e-6) & (t2 < 1 - 1e-6)
    return np.where(loops, t2 - t1, 0.0)


def curve_loops(
    masters: GlyphMasters, sampling: Sampling | None = None, chunk: int = 4096
) -> list[Loop]:
    """Cubic curves of the glyph that cross themselves at a sampled location.

    Sampled as `sample_locations` samples (``sampling``, built with the
    ``axes_between`` wanted). Tested directly, not inferred from the
    handles: crossed handles do not predict a loop. Quadratic curves are
    left out: one cannot loop.
    """
    cubics = _cubics(masters)
    if not cubics:
        return []
    sampling = Sampling(masters) if sampling is None else sampling
    positions = sampling.positions(masters.points)
    ids = np.array([c[2] for c in cubics])  # (curves, 4)
    used, remap = np.unique(ids, return_inverse=True)
    remap = remap.reshape(ids.shape)
    flat = positions.reshape(-1, *positions.shape[len(sampling.grid) :])[:, used]
    stats = [[0, 0, 0.0, None] for _c in cubics]  # looping, checked, widest, location
    for lower, frac, linear, weight in sampling.groups():
        for begin in range(0, len(lower), chunk):
            lin = linear[begin : begin + chunk]
            w = weight[begin : begin + chunk]
            points = sum(w[:, c, None, None] * flat[lin[:, c]] for c in range(lin.shape[1]))
            curve = points[:, remap]  # (L, curves, 4, 2)
            span = _loop_span(
                curve[..., 0, :], curve[..., 1, :], curve[..., 2, :], curve[..., 3, :]
            )
            for q in range(len(cubics)):
                column = span[:, q]
                stats[q][1] += len(column)
                hits = np.nonzero(column > 0)[0]
                if len(hits):
                    stats[q][0] += len(hits)
                    widest = int(hits[np.argmax(column[hits])])
                    if column[widest] > stats[q][2]:
                        stats[q][2] = float(column[widest])
                        stats[q][3] = sampling.location(lower[begin + widest], frac[begin + widest])
    found = []
    in_masters = _loop_span(*(masters.points[:, ids[:, m]] for m in range(4)))  # (masters, curves)
    for q, (contour, point, _ids) in enumerate(cubics):
        looping, checked, _widest, location = stats[q]
        if looping:
            masters_looping = tuple(
                s for s, v in zip(masters.sources, in_masters[:, q], strict=True) if v > 0
            )
            found.append(Loop(contour, point, location, looping, checked, masters_looping))
    return found


# =============================================================================
# Segments that cross between masters (4.35)
# =============================================================================
#
# Which side of an edge a vertex lies on is a product of two quantities linear
# in the master weights, so it can change between two masters that agree on
# it: two segments can cross where no master crosses them. The corner left
# where an overlap was closed lies on the outline in every master, so 4.27 has
# nothing buried to follow when it swings across another edge.
#
# The outline is flattened (`CROSSING_PRECISION`) into edges and runs of
# edges ("pieces"). Every location sampled lies in a cell of the grid and is a
# multilinear blend of the cell's corners, and so is each piece's extent along
# a fixed direction: two pieces apart along one at every corner of a cell are
# apart everywhere in it, and a blend of their gaps bounds the gap at each
# sample. What is left is tested edge against edge at the samples themselves.


#: Curves are flattened to this error for the crossing test, in units: a
#: crossing shallower than twice this cannot be told from a touch.
CROSSING_PRECISION = 0.25

# The pruning works on runs of this many edges of a segment.
_PIECE_EDGES = 3
# A point this near a line, in units, is on it, so edges along one line
# (parts sitting on the baseline) never cross.
_SNAP = 1e-6
# The directions the pieces' extents are taken along: x, y, the diagonals.
_DIRECTIONS = np.array([[1.0, 0.0], [0.0, 1.0], [1.0, 1.0], [1.0, -1.0]])
# Units: a gap smaller than this counts as a touch for the bound, so that
# rounding never prunes one.
_GAP_MARGIN = 1e-3
# Array elements per batch of the scan (memory).
_BATCH = 4_000_000
# An arc between two crossings longer than this, in edges, bounds no lens worth
# measuring.
_MAX_ARC = 2000
# How far from a crossing the ink around it is probed, at most, in units.
_PROBE_OUT = 0.25


@dataclass(frozen=True)
class Crossing:
    """Two segments of a glyph's outline that cross at sampled locations, and in no master.

    "In no master" is judged with the segments next to each: a crossing that
    only moves onto the neighbouring segment between masters is the same
    crossing, and not reported (see `segment_crossings`).
    """

    #: Each segment as ``(contour, point, end point)``: indexes from 0 in the
    #: UFO's order, the on-curve point the segment starts at and the one it
    #: ends at (for a contour of off-curve points only, its off-curve point
    #: and the next).
    segments: tuple[tuple[int, int, int], tuple[int, int, int]]
    depth: float  # how far the crossing reaches at the worst location, in units
    location: dict  # the worst sampled location, normalized
    points: tuple[tuple[float, float], ...]  # where the two cross there, in units
    crossing: int  # sampled locations where it shows
    checked: int  # sampled locations checked


def _segment_labels(masters: GlyphMasters) -> list[tuple[int, int, int]]:
    """(contour, first point, end point) of every segment, numbered as `_build_outline` numbers them."""
    labels = []
    start = 0
    for contour, end in enumerate(masters.contours):
        indices = list(range(start, int(end) + 1))
        start = int(end) + 1
        n = len(indices)
        if n < 2:
            continue
        on = [k for k, i in enumerate(indices) if masters.tags[i] == TAG_ON]
        if not on:
            labels.extend((contour, k, (k + 1) % n) for k in range(n))
            continue
        for j, k in enumerate(on):
            labels.append((contour, k, on[(j + 1) % len(on)]))
    return labels


class _CrossingOutline:
    """A glyph's outline flattened for the crossing test, as a linear map of its points."""

    def __init__(self, masters: GlyphMasters):
        outline = _build_outline(masters.contours, masters.tags, masters.points, CROSSING_PRECISION)
        self.F = outline.F
        self.ea, self.eb = outline.edge_a, outline.edge_b
        self.edge_segment, self.edge_contour = outline.edge_segment, outline.edge_contour
        self.labels = _segment_labels(masters)
        count = len(self.labels)
        ids = np.arange(count)
        self.segment_contour = np.array([label[0] for label in self.labels], dtype=np.int64)
        self.seg_start = np.searchsorted(self.edge_segment, ids)
        self.seg_end = np.searchsorted(self.edge_segment, ids, side="right")
        self.prev, self.next = ids.copy(), ids.copy()
        self.adjacent = np.eye(count, dtype=bool)
        for contour in np.unique(self.segment_contour):
            own = np.nonzero(self.segment_contour == contour)[0]
            for k, a in enumerate(own):
                b = own[(k + 1) % len(own)]
                self.adjacent[a, b] = self.adjacent[b, a] = True
                self.next[a], self.prev[b] = b, a
        # a contour's edges are consecutive, in order along it
        self.contour_first, self.contour_count = {}, {}
        for contour in np.unique(self.edge_contour):
            own = np.nonzero(self.edge_contour == contour)[0]
            self.contour_first[int(contour)] = int(own[0])
            self.contour_count[int(contour)] = len(own)
        starts = [
            k for s in range(count) for k in range(self.seg_start[s], self.seg_end[s], _PIECE_EDGES)
        ]
        self.piece_start = np.array(starts, dtype=np.int64)
        self.piece_segment = self.edge_segment[self.piece_start]
        self.piece_end = np.minimum(
            self.piece_start + _PIECE_EDGES, self.seg_end[self.piece_segment]
        )
        vertices = np.empty((len(starts), _PIECE_EDGES + 1), dtype=np.int64)
        for p, (a, b) in enumerate(zip(self.piece_start, self.piece_end, strict=True)):
            own = [*self.ea[a:b], self.eb[b - 1]]
            vertices[p] = own + [own[-1]] * (_PIECE_EDGES + 1 - len(own))
        self.piece_vertices = vertices

    def extents(self, vertices: np.ndarray):
        """Each piece's extent along `_DIRECTIONS`: lo, hi, (..., pieces, directions)."""
        along = (vertices @ _DIRECTIONS.T)[..., self.piece_vertices, :]
        return along.min(-2), along.max(-2)

    def segment_edges(self, segments) -> np.ndarray:
        return np.concatenate(
            [np.arange(self.seg_start[s], self.seg_end[s]) for s in segments] or [np.zeros(0, int)]
        ).astype(np.int64)

    def window(self, segment: int) -> set[int]:
        """The segment and the ones next to it in its contour."""
        return {int(self.prev[segment]), int(segment), int(self.next[segment])}


def _orient(p, q, r):
    """Twice the signed area of p, q, r; 0 when r is within `_SNAP` of the line pq."""
    dx, dy = q[..., 0] - p[..., 0], q[..., 1] - p[..., 1]
    area = dx * (r[..., 1] - p[..., 1]) - dy * (r[..., 0] - p[..., 0])
    return np.where(np.abs(area) <= _SNAP * (np.abs(dx) + np.abs(dy)), 0.0, area)


def _edge_pairs(outline: _CrossingOutline, pi: np.ndarray, pj: np.ndarray):
    """Every edge of piece ``pi[k]`` against every edge of ``pj[k]``: (item, e, f)."""
    ni = outline.piece_end[pi] - outline.piece_start[pi]
    nj = outline.piece_end[pj] - outline.piece_start[pj]
    sizes = ni * nj
    item = np.repeat(np.arange(len(pi)), sizes)
    k = np.arange(int(sizes.sum())) - np.repeat(np.cumsum(sizes) - sizes, sizes)
    e = outline.piece_start[pi][item] + k // nj[item]
    f = outline.piece_start[pj][item] + k % nj[item]
    return item, e, f


def _edges_cross(a, b, c, d):
    """Which edges a-b cross c-d, and where along each (0..1). A point on the
    other edge's line counts as on its left, so a crossing through a vertex is
    counted once and edges along one line never cross."""
    o1, o2, o3, o4 = _orient(a, b, c), _orient(a, b, d), _orient(c, d, a), _orient(c, d, b)
    hit = ((o1 >= 0) != (o2 >= 0)) & ((o3 >= 0) != (o4 >= 0))
    u = o3[hit] / (o3[hit] - o4[hit])
    v = o1[hit] / (o1[hit] - o2[hit])
    return hit, u, v


def _crossings_at(outline, vertices, pi, pj, rows=None):
    """Crossings of pieces ``pi`` x ``pj`` at locations ``vertices`` (L, V, 2),
    each pair at every location (or at ``rows``): (row, e, f, u, v)."""
    if rows is None:
        lo, hi = outline.extents(vertices)
        near = np.all((lo[:, pi] <= hi[:, pj]) & (lo[:, pj] <= hi[:, pi]), -1)
        rows, q = np.nonzero(near)
        pi, pj = pi[q], pj[q]
    item, e, f = _edge_pairs(outline, pi, pj)
    r = rows[item]
    hit, u, v = _edges_cross(
        vertices[r, outline.ea[e]],
        vertices[r, outline.eb[e]],
        vertices[r, outline.ea[f]],
        vertices[r, outline.eb[f]],
    )
    return r[hit], e[hit], f[hit], u, v


class _Samples:
    """The sampled locations of a `Sampling`, numbered across its groups."""

    def __init__(self, sampling: Sampling, corner_vertices: np.ndarray):
        self.sampling = sampling
        self.groups = sampling.groups()
        self.offsets = np.cumsum([0] + [len(g[0]) for g in self.groups])
        self.count = int(self.offsets[-1])
        self.corner_vertices = corner_vertices

    def vertices(self, ids: np.ndarray) -> np.ndarray:
        out = np.empty((len(ids), *self.corner_vertices.shape[1:]))
        group = np.searchsorted(self.offsets, ids, side="right") - 1
        for g in np.unique(group):
            mine = np.nonzero(group == g)[0]
            _lower, _frac, linear, weight = self.groups[g]
            rows = ids[mine] - self.offsets[g]
            out[mine] = np.einsum("lc,lcvk->lvk", weight[rows], self.corner_vertices[linear[rows]])
        return out

    def location(self, sample: int) -> dict:
        g = int(np.searchsorted(self.offsets, sample, side="right") - 1)
        lower, frac, _linear, _weight = self.groups[g]
        row = sample - self.offsets[g]
        return self.sampling.location(lower[row], frac[row])


def _scan(outline: _CrossingOutline, masters: GlyphMasters, samples: _Samples, pi, pj):
    """Crossings in the masters (all candidate pairs), and at the samples of
    the pairs no master crosses: (master hits, sample hits), each (row, e, f, u, v)."""
    master_vertices = np.matmul(outline.F, masters.points)
    found = _crossings_at(outline, master_vertices, pi, pj)
    in_masters = found
    if len(found[1]):
        known = np.zeros(outline.adjacent.shape, dtype=bool)
        s, t = outline.edge_segment[found[1]], outline.edge_segment[found[2]]
        known[s, t] = known[t, s] = True
        keep = ~known[outline.piece_segment[pi], outline.piece_segment[pj]]
        pi, pj = pi[keep], pj[keep]
    hits: list[tuple] = []
    if not len(pi):
        return in_masters, hits
    cv = samples.corner_vertices
    C = len(cv)
    lo, hi = outline.extents(cv)
    # gap along each direction, either way round: below 0 the two are apart
    gaps = np.concatenate([hi[:, pi] - lo[:, pj], hi[:, pj] - lo[:, pi]], -1).astype(np.float32)
    apart = np.packbits(gaps < -_GAP_MARGIN, axis=-1, bitorder="little")[..., 0]
    for g, (_lower, frac, linear, weight) in enumerate(samples.groups):
        n = len(linear)
        cell_key = linear[:, 0]
        order = np.lexsort((*frac.T[::-1], cell_key))
        cells = np.unique(cell_key)
        per_cell = n // len(cells)
        rows_of = order.reshape(len(cells), per_cell)  # each cell's samples, in one order
        corners = linear[rows_of[:, 0]]
        lattice = weight[rows_of[0]]  # (samples per cell, corners): the same in every cell
        lattice32 = lattice.astype(np.float32)
        cell_apart = np.bitwise_and.reduce(apart[corners], axis=1)
        uc, uq = np.nonzero(cell_apart == 0)
        step = max(1, _BATCH // (8 * (per_cell + corners.shape[1])))
        for begin in range(0, len(uc), step):
            cu, qu = uc[begin : begin + step], uq[begin : begin + step]
            bound = np.matmul(lattice32, gaps[corners[cu], qu[:, None]])  # (u, samples, 8)
            ui, si = np.nonzero((bound >= -_GAP_MARGIN).all(-1))
            if not len(ui):
                continue
            cell_of = cu[ui]
            used_cells, cell_local = np.unique(cell_of, return_inverse=True)
            a, b = pi[qu[ui]], pj[qu[ui]]
            vertex_ids = np.unique(outline.piece_vertices[np.concatenate([a, b])])
            local = np.full(cv.shape[1], -1)
            local[vertex_ids] = np.arange(len(vertex_ids))
            corner_xy = cv[:, vertex_ids].reshape(C, -1)[corners[used_cells]]
            xy = np.matmul(lattice, corner_xy).reshape(len(used_cells), per_cell, -1, 2)
            item, e, f = _edge_pairs(outline, a, b)
            where = (cell_local[item], si[item])
            hit, u, v = _edges_cross(
                xy[(*where, local[outline.ea[e]])],
                xy[(*where, local[outline.eb[e]])],
                xy[(*where, local[outline.ea[f]])],
                xy[(*where, local[outline.eb[f]])],
            )
            sample = samples.offsets[g] + rows_of[cell_of[item[hit]], si[item[hit]]]
            hits.append((sample, e[hit], f[hit], u, v))
    return in_masters, hits


def _arc(outline: _CrossingOutline, vertices: np.ndarray, contour: int, p: float, q: float):
    """The outline along ``contour`` between positions p and q (edge index +
    fraction), the shorter way round: (points, segments it runs through)."""
    first, n = outline.contour_first[contour], outline.contour_count[contour]

    def point(pos):
        k = int(math.floor(pos)) % n
        a, b = vertices[outline.ea[first + k]], vertices[outline.eb[first + k]]
        return a + (pos - math.floor(pos)) * (b - a)

    forward = (q - p) % n
    lo, length = (p, forward) if forward <= n - forward else (q, n - forward)
    inner = first + (np.arange(int(math.floor(lo)) + 1, int(math.floor(lo + length)) + 1) % n)
    edges = np.concatenate([[first + int(math.floor(lo)) % n], inner])
    points = np.vstack([point(lo), vertices[outline.ea[inner]], point(lo + length)])
    return points, set(np.unique(outline.edge_segment[edges]).tolist())


def _distances(points: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Distance from each point to the nearest of the edges a-b; inf with no edges."""
    if not len(a):
        return np.full(len(points), np.inf)
    d = b - a
    w = points[:, None, :] - a[None]
    length2 = (d * d).sum(-1)
    with np.errstate(divide="ignore", invalid="ignore"):
        t = np.where(length2 > 0, (w * d).sum(-1) / length2, 0.0)
    e = w - np.clip(t, 0.0, 1.0)[..., None] * d
    return np.sqrt((e * e).sum(-1).min(1))


def _lens(outline: _CrossingOutline, vertices: np.ndarray, found, x: int):
    """The shallowest lens crossing ``x`` bounds: a region two arcs of the
    outline close between ``x`` and a neighbouring crossing. (depth, arcs), or
    None. Its depth is how far either arc reaches past the other branch (the
    arcs' segments and the ones next to them)."""
    e, f, u, v = found

    def position(edge, along):
        contour = int(outline.edge_contour[edge])
        return contour, (edge - outline.contour_first[contour]) + float(along)

    ends = [[position(e[k], u[k]), position(f[k], v[k])] for k in range(len(e))]
    events: dict[int, list] = {}
    for k, pair in enumerate(ends):
        for end, (contour, pos) in enumerate(pair):
            events.setdefault(contour, []).append((pos, k, end))
    for contour in events:
        events[contour].sort()
    neighbours = set()
    for end, (contour, _pos) in enumerate(ends[x]):
        row = events[contour]
        i = next(i for i, ev in enumerate(row) if ev[1] == x and ev[2] == end)
        for ev in (row[i - 1], row[(i + 1) % len(row)]):
            if ev[1] != x:
                neighbours.add(ev[1])
    best = None
    for y in sorted(neighbours):
        options = []
        for first, second in ((0, 1), (1, 0)):
            (c1, p1), (c2, p2) = ends[x]
            (d1, q1), (d2, q2) = ends[y][first], ends[y][second]
            if c1 != d1 or c2 != d2:
                continue
            n1, n2 = outline.contour_count[c1], outline.contour_count[c2]
            length = min((q1 - p1) % n1, (p1 - q1) % n1) + min((q2 - p2) % n2, (p2 - q2) % n2)
            options.append((length, c1, p1, q1, c2, p2, q2))
        if not options:
            continue
        _length, c1, p1, q1, c2, p2, q2 = min(options)
        arc1, segments1 = _arc(outline, vertices, c1, p1, q1)
        arc2, segments2 = _arc(outline, vertices, c2, p2, q2)
        if len(arc1) > _MAX_ARC or len(arc2) > _MAX_ARC:
            continue
        reach = 0.0
        for arc, mine, other in ((arc1, segments1, segments2), (arc2, segments2, segments1)):
            branch = set().union(*(outline.window(s) for s in other)) - mine
            edges = outline.segment_edges(sorted(branch))
            distance = _distances(arc, vertices[outline.ea[edges]], vertices[outline.eb[edges]])
            reach = max(reach, float(np.max(np.where(np.isfinite(distance), distance, 0.0))))
        if best is None or reach < best[0]:
            best = (reach, (arc1, arc2))
    return best


def _end_reach(outline: _CrossingOutline, vertices: np.ndarray, s: int, t: int) -> float:
    """How far the nearest end of either segment is from the other: moving it
    that far undoes the crossing, however large the region it closes."""

    def edges(segment):
        own = outline.segment_edges([segment])
        return vertices[outline.ea[own]], vertices[outline.eb[own]]

    (sa, sb), (ta, tb) = edges(s), edges(t)
    return float(
        min(
            _distances(np.array([sa[0], sb[-1]]), ta, tb).min(),
            _distances(np.array([ta[0], tb[-1]]), sa, sb).min(),
        )
    )


def _pinches(
    outline: _CrossingOutline, vertices: np.ndarray, e: int, f: int, u: float, v: float
) -> bool:
    """Whether the ink pinches at the crossing of edges e and f: filled in two
    opposite corners around it and empty in the other two (nonzero winding
    over the glyph's own contours), so the outline turns inside out there.
    Two inked parts that overlap fill three corners: their union, nothing wrong."""
    a, b = vertices[outline.ea[e]], vertices[outline.eb[e]]
    c, d = vertices[outline.ea[f]], vertices[outline.eb[f]]
    le, lf = float(np.hypot(*(b - a))), float(np.hypot(*(d - c)))
    # probes stay on both edges, short of their ends
    reach = 0.25 * min(u * le, (1 - u) * le, v * lf, (1 - v) * lf, 4 * _PROBE_OUT)
    if reach <= 0:
        return False
    x = a + u * (b - a)
    de, df = (b - a) / le, (d - c) / lf
    probes = np.array(
        [x + reach * (de + df), x - reach * (de + df), x + reach * (de - df), x - reach * (de - df)]
    )
    filled = _winding_at(probes, vertices[outline.ea], vertices[outline.eb]) != 0
    return bool(filled[0] == filled[1] and filled[2] == filled[3] and filled[0] != filled[2])


def _winding_at(q: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Nonzero winding of points ``q`` (n, 2) against the edges ``a→b`` (E, 2)."""
    qx, qy = q[:, None, 0], q[:, None, 1]
    cross = (b[:, 0] - a[:, 0]) * (qy - a[:, 1]) - (qx - a[:, 0]) * (b[:, 1] - a[:, 1])
    up = (a[:, 1] <= qy) & (b[:, 1] > qy) & (cross > 0)
    down = (a[:, 1] > qy) & (b[:, 1] <= qy) & (cross < 0)
    return up.sum(1) - down.sum(1)


def segment_crossings(
    masters: GlyphMasters,
    sampling: Sampling | None = None,
    tolerance: float = DEFAULT_TOLERANCE,
) -> list[Crossing]:
    """Pairs of segments of the glyph's own outline that cross at a sampled
    location and in no master, worst first.

    Sampled as `sample_locations` samples (``sampling``, built with the
    ``axes_between`` wanted). Segments next to each other in a contour are
    never compared. A crossing counts as new when the two segments and the
    ones next to each cross more often there than in any master: so a
    crossing every master has that moves onto the next segment on the way is
    not reported, nor is one some master has. Its **depth** is how far it
    reaches: the region it closes with a neighbouring crossing (a lens), as
    far as either side of it goes past the other branch of the outline, and
    no more than the nearest end of either segment is from the other (moving
    that end back undoes it). A crossing deeper than ``tolerance`` (and twice
    `CROSSING_PRECISION`) is reported where it shows: where the lens has ink
    on one side of its outline and none on the other. Two inked parts that
    overlap a little more than in the masters change nothing that shows.
    """
    sampling = Sampling(masters) if sampling is None else sampling
    outline = _CrossingOutline(masters)
    if not len(outline.piece_start) or not len(masters.points):
        return []
    C = int(np.prod(sampling.shape)) if sampling.shape else 1
    corner_vertices = np.matmul(outline.F, sampling.positions(masters.points).reshape(C, -1, 2))
    samples = _Samples(sampling, corner_vertices)
    # candidate pieces: from segments not next to each other, near somewhere
    master_vertices = np.matmul(outline.F, masters.points)
    lo_c, hi_c = outline.extents(corner_vertices)
    lo_m, hi_m = outline.extents(master_vertices)
    lo = np.minimum(lo_c.min(0), lo_m.min(0))
    hi = np.maximum(hi_c.max(0), hi_m.max(0))
    near = np.all((lo[:, None] <= hi[None]) & (lo[None] <= hi[:, None]), -1)
    near &= ~outline.adjacent[outline.piece_segment][:, outline.piece_segment]
    pi, pj = np.nonzero(np.triu(near, 1))
    if not len(pi):
        return []
    in_masters, hits = _scan(outline, masters, samples, pi, pj)
    if not hits:
        return []
    suspects = np.concatenate([h[0] for h in hits])
    suspect_e = np.concatenate([h[1] for h in hits])
    suspect_f = np.concatenate([h[2] for h in hits])

    def pairs(e, f):
        s, t = outline.edge_segment[e], outline.edge_segment[f]
        return np.minimum(s, t), np.maximum(s, t)

    # every crossing at the suspect samples, pairs some master crosses included
    ids = np.unique(suspects)
    vertices = samples.vertices(ids)
    found = _crossings_at(outline, vertices, pi, pj)
    row_of = {int(sample): k for k, sample in enumerate(ids)}
    counts: dict[tuple, int] = {}
    for r, s, t in zip(
        found[0].tolist(), *(x.tolist() for x in pairs(found[1], found[2])), strict=True
    ):
        counts[r, s, t] = counts.get((r, s, t), 0) + 1
    master_counts: dict[tuple, int] = {}
    for r, s, t in zip(
        in_masters[0].tolist(),
        *(x.tolist() for x in pairs(in_masters[1], in_masters[2])),
        strict=True,
    ):
        master_counts[r, s, t] = master_counts.get((r, s, t), 0) + 1
    master_rows = range(len(masters.points))

    def window(s, t):
        return {
            (min(x, y), max(x, y))
            for x in outline.window(s)
            for y in outline.window(t)
            if not outline.adjacent[x, y]
        }

    most_in_a_master: dict[tuple, int] = {}
    new_at: dict[int, set] = {}
    for sample, s, t in set(
        zip(suspects.tolist(), *(x.tolist() for x in pairs(suspect_e, suspect_f)), strict=True)
    ):
        r = row_of[sample]
        around = window(s, t)
        if (s, t) not in most_in_a_master:
            most_in_a_master[s, t] = max(
                (sum(master_counts.get((m, x, y), 0) for x, y in around) for m in master_rows),
                default=0,
            )
        if sum(counts.get((r, x, y), 0) for x, y in around) > most_in_a_master[s, t]:
            new_at.setdefault(r, set()).add((s, t))

    threshold = max(float(tolerance), 2 * CROSSING_PRECISION)
    worst: dict[tuple, list] = {}  # (s, t) -> [depth, row, points, count]
    found_s, found_t = pairs(found[1], found[2])
    for r, new_pairs in sorted(new_at.items()):
        here = found[0] == r
        local = tuple(x[here] for x in found[1:])
        local_s, local_t = found_s[here], found_t[here]
        xy = vertices[r]
        for s, t in sorted(new_pairs):
            mine = np.nonzero((local_s == s) & (local_t == t))[0]
            pinching = [
                int(k)
                for k in mine
                if _pinches(
                    outline, xy, int(local[0][k]), int(local[1][k]), local[2][k], local[3][k]
                )
            ]
            if not pinching:
                continue  # two inked parts overlapping: their union shows nothing wrong
            lenses = [lens for k in pinching if (lens := _lens(outline, xy, local, k)) is not None]
            if not lenses:
                continue  # no region closes: nothing to measure
            depth = min(min(lens[0] for lens in lenses), _end_reach(outline, xy, s, t))
            if depth <= threshold:
                continue
            e, u = local[0][mine], local[2][mine]
            a, b = xy[outline.ea[e]], xy[outline.eb[e]]
            points = tuple((float(x), float(y)) for x, y in a + u[:, None] * (b - a))
            entry = worst.setdefault((s, t), [-1.0, r, points, 0])
            entry[3] += 1
            if depth > entry[0]:
                entry[:3] = [depth, r, points]

    out = [
        Crossing(
            segments=(outline.labels[s], outline.labels[t]),
            depth=float(depth),
            location=samples.location(int(ids[r])),
            points=points,
            crossing=count,
            checked=samples.count,
        )
        for (s, t), (depth, r, points, count) in worst.items()
    ]
    out.sort(key=lambda c: (-round(c.depth, 6), c.segments))
    return out


# =============================================================================
# Smooth points that bend between masters (4.37)
# =============================================================================
#
# The angle and the offset are `designspace_lint.smooth`'s, measured at every
# sampled location on the interpolated points. A location counts when the
# point turns there by `smooth.BEND_ANGLE` more than in any master that
# contributes to it, with an offset of at least `smooth.SMOOTH_OFFSET`: a
# master drawn with a corner (a smooth flag left on one) bends the locations
# around it as much, and that is the master's own finding (4.38).


@dataclass(frozen=True)
class SmoothBend:
    """A smooth point that bends between masters more than in them."""

    contour: int  # contour index in the glyph
    point: int  # point index in that contour (UFO order)
    angle: float  # the turn at the worst location, degrees, 0 to 180, unsigned
    offset: float  # the shorter side's offset there, units
    location: dict  # the worst sampled location (largest angle), normalized
    bending: int  # sampled locations where it bends
    checked: int  # sampled locations it was measured at
    #: the largest angle among the masters contributing at the worst location
    masters_angle: float
    #: {axis name: (from, to)}, normalized: the span of the locations where it bends.
    extent: dict = field(default_factory=dict)
    #: `bending` and `checked` on ``full_locations``, when given; None otherwise.
    bending_full: int | None = None
    checked_full: int | None = None
    #: ((source, angle), ...): each master contributing at the worst location
    #: and the point's turn in it, degrees, largest first.
    masters_turn: tuple = ()


def _turns(before: np.ndarray, point: np.ndarray, after: np.ndarray):
    """(angle in degrees, offset in units), elementwise over (..., 2) arrays:
    `smooth.bend` over arrays."""
    incoming = point - before
    outgoing = after - point
    len_in = np.hypot(incoming[..., 0], incoming[..., 1])
    len_out = np.hypot(outgoing[..., 0], outgoing[..., 1])
    cross = incoming[..., 0] * outgoing[..., 1] - incoming[..., 1] * outgoing[..., 0]
    dot = incoming[..., 0] * outgoing[..., 0] + incoming[..., 1] * outgoing[..., 1]
    angle = np.degrees(np.arctan2(np.abs(cross), dot))
    shorter = np.minimum(len_in, len_out)
    with np.errstate(divide="ignore", invalid="ignore"):
        sine = np.abs(cross) / (len_in * len_out)
    offset = np.where(dot < 0, shorter, shorter * sine)
    empty = (len_in == 0) | (len_out == 0)
    return np.where(empty, 0.0, angle), np.where(empty, 0.0, offset)


def _smooth_indexes(masters: GlyphMasters, points) -> np.ndarray:
    """(3, K): the flat indexes of each point's neighbour before, itself, the one after."""
    ends = np.asarray(masters.contours, dtype=np.int64)
    starts = np.concatenate([[0], ends[:-1] + 1])
    out = []
    for contour, point in points:
        start, n = int(starts[contour]), int(ends[contour] - starts[contour] + 1)
        out.append([start + (point - 1) % n, start + point, start + (point + 1) % n])
    return np.array(out, dtype=np.int64).reshape(-1, 3).T


def smooth_master_angles(masters: GlyphMasters, points) -> np.ndarray:
    """Each point's angle in each master: (masters, points), degrees."""
    before, point, after = _smooth_indexes(masters, points)
    p = masters.points
    return _turns(p[:, before], p[:, point], p[:, after])[0]


def _smooth_chunks(masters, points, weights, angle, offset):
    """Yields ``(rows, angles, offsets, bending, masters' angles)`` chunk by chunk:
    the first three (rows, points), the last as many as ``bending`` has
    true entries, in their order. The masters' angles are worked out only
    where a location turns by ``angle`` at all."""
    before, point, after = _smooth_indexes(masters, points)
    selected = np.concatenate([before, point, after])
    master_points = masters.points[:, selected].reshape(len(masters.points), -1)
    in_masters = smooth_master_angles(masters, points)  # (M, K)
    k = len(points)
    for begin in range(0, len(weights), _CHUNK):
        w = weights[begin : begin + _CHUNK]
        xy = (w @ master_points).reshape(len(w), 3, k, 2)
        angles, offsets = _turns(xy[:, 0], xy[:, 1], xy[:, 2])
        bending = (angles >= angle) & (offsets >= offset)
        if not bending.any():
            continue
        r, q = np.nonzero(bending)
        contributing = np.abs(w[r]) > _WEIGHT_EPSILON  # (hits, M)
        own = np.where(contributing, in_masters[:, q].T, 0.0).max(axis=1)
        keep = angles[r, q] - own >= angle
        bending[r[~keep], q[~keep]] = False
        if bending.any():
            rows = np.arange(begin, begin + len(w))
            yield rows, angles, offsets, bending, own[keep]


def smooth_bends(
    masters: GlyphMasters,
    points: Sequence[tuple[int, int]],
    *,
    angle: float | None = None,
    offset: float | None = None,
    quarters: bool = True,
    locations: list[dict[str, float]] | None = None,
    weights: np.ndarray | None = None,
    full_locations: list[dict[str, float]] | None = None,
    full_weights: np.ndarray | None = None,
) -> list[SmoothBend]:
    """Smooth points of one glyph that bend at a sampled location, worst angle first.

    ``points``: ``[(contour, point)]``, the smooth points to measure (each
    between its two neighbours in the contour; `smooth.smooth_points` finds
    them in a master). ``angle`` and ``offset`` default to
    `smooth.BEND_ANGLE` and `smooth.SMOOTH_OFFSET`. ``locations``,
    ``weights``, ``full_locations`` and ``full_weights`` as for
    `buried_points_surfacing`.
    """
    from .smooth import BEND_ANGLE, SMOOTH_OFFSET

    angle = BEND_ANGLE if angle is None else angle
    offset = SMOOTH_OFFSET if offset is None else offset
    points = list(points)
    if not points:
        return []
    if locations is None:
        locations = sample_locations(masters, quarters)
    if weights is None:
        weights = master_scalars_at(masters.model, locations)
    k = len(points)
    worst = np.full(k, -1.0)
    worst_row = np.full(k, -1)
    worst_offset = np.zeros(k)
    worst_own = np.zeros(k)
    bending_count = np.zeros(k, dtype=np.int64)
    bending_rows: list[list[np.ndarray]] = [[] for _ in range(k)]
    for rows, angles, offsets, bending, own in _smooth_chunks(
        masters, points, weights, angle, offset
    ):
        bending_count += bending.sum(axis=0)
        hit_rows, hit_points = np.nonzero(bending)
        own_of = {
            (int(r), int(q)): float(v) for r, q, v in zip(hit_rows, hit_points, own, strict=True)
        }
        masked = np.where(bending, angles, -1.0)
        best = masked.argmax(axis=0)
        for q in np.nonzero(bending.any(axis=0))[0]:
            r = int(best[q])
            bending_rows[q].append(rows[bending[:, q]])
            if masked[r, q] > worst[q]:
                worst[q] = masked[r, q]
                worst_row[q] = rows[r]
                worst_offset[q] = offsets[r, q]
                worst_own[q] = own_of[(r, int(q))]
    found = [q for q in range(k) if bending_count[q]]
    if not found:
        return []
    full_bending = full_checked = None
    if full_locations is locations:
        full_bending, full_checked = bending_count, len(locations)
    elif full_locations is not None:
        chosen = [points[q] for q in found]
        full_bending = np.zeros(k, dtype=np.int64)
        full_bending[found] = _smooth_counts(
            masters, chosen, full_locations, full_weights, angle, offset
        )
        full_checked = len(full_locations)
    in_masters = smooth_master_angles(masters, points)  # (M, K)

    def masters_turn(q):
        w = weights[int(worst_row[q])]
        turns = [
            (masters.sources[m], float(in_masters[m, q]))
            for m in range(len(w))
            if abs(w[m]) > _WEIGHT_EPSILON
        ]
        turns.sort(key=lambda t: -t[1])
        return tuple(turns)

    results = [
        SmoothBend(
            contour=int(points[q][0]),
            point=int(points[q][1]),
            angle=float(worst[q]),
            offset=float(worst_offset[q]),
            location=dict(locations[int(worst_row[q])]),
            bending=int(bending_count[q]),
            checked=len(locations),
            masters_angle=float(worst_own[q]),
            extent=_extent(locations, np.concatenate(bending_rows[q])),
            bending_full=None if full_bending is None else int(full_bending[q]),
            checked_full=None if full_checked is None else int(full_checked),
            masters_turn=masters_turn(q),
        )
        for q in found
    ]
    results.sort(key=lambda b: (-round(b.angle, 6), b.contour, b.point))
    return results


def _smooth_counts(masters, points, locations, weights, angle, offset) -> np.ndarray:
    if weights is None:
        weights = master_scalars_at(masters.model, locations)
    counts = np.zeros(len(points), dtype=np.int64)
    for _rows, _a, _o, bending, _own in _smooth_chunks(masters, points, weights, angle, offset):
        counts += bending.sum(axis=0)
    return counts


def smooth_bends_counts(
    masters: GlyphMasters,
    bends: Sequence[SmoothBend],
    locations: Sequence[dict[str, float]],
    weights: np.ndarray | None = None,
    *,
    angle: float | None = None,
    offset: float | None = None,
) -> list[SmoothBend]:
    """``bends`` with `SmoothBend.bending_full` and ``checked_full`` counted on
    ``locations``: what `buried_points_counts` is for 4.27."""
    from .smooth import BEND_ANGLE, SMOOTH_OFFSET

    angle = BEND_ANGLE if angle is None else angle
    offset = SMOOTH_OFFSET if offset is None else offset
    if not bends:
        return []
    counts = _smooth_counts(
        masters, [(b.contour, b.point) for b in bends], locations, weights, angle, offset
    )
    return [
        dataclasses.replace(b, bending_full=int(n), checked_full=len(locations))
        for b, n in zip(bends, counts, strict=True)
    ]


def _extent(locations, rows) -> dict:
    """{axis: (from, to)}: the span of the given locations on each axis."""
    extent = {}
    for axis in locations[int(rows[0])]:
        values = [locations[int(i)][axis] for i in rows]
        extent[axis] = (float(min(values)), float(max(values)))
    return extent
