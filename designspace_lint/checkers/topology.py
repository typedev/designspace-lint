# Copyright 2026 Alexander Lubovenko
# Licensed under the Apache License, Version 2.0

"""
Outlines between the masters, sampled where the variable font draws them.

Codes (category 4):
- 4.27: an on-curve point the masters hide inside the ink comes out of it
  between them, and the instance there has a notch or a spike
- 4.28: a point some masters hide inside the ink and others leave outside
- 4.32: the vector from a point to the next turns over between masters
- 4.33: a cubic curve loops between masters
- 4.35: two segments cross between masters and in no master, and the
  instance there has a spike, a notch or a sliver
- 4.37: a point marked smooth in every master bends between them, and the
  instance there has a corner (`designspace_lint.smooth`)

The rule and its definitions are in `designspace_lint.topology`. The masters,
their normalized locations and the model are varLib's: the designspace's
sources in order, each glyph over the masters that draw it (the sub-model a
sparse master gets), a non-default master whose glyph is empty counted as
leaving it out, as varLib's gvar does.

Only on request (`--topology`), and with NumPy: it evaluates thousands of
locations per glyph.
"""

from __future__ import annotations

import dataclasses
import logging
from typing import Iterator

from ..model import SEVERITY_DESIGN, CheckResult
from .glyphs import GlyphsChecker, _Outline
from .interpolation import _GlyphSet, _neighbour_pairs

logger = logging.getLogger(__name__)

BURIED_POINT_SURFACES = 27
BURIED_POINT_WANDERS = 28
SEGMENT_TURNS_OVER = 32
CURVE_LOOPS = 33
SEGMENTS_CROSS = 35
SMOOTH_POINT_BENDS = 37

# How many points a finding's text lists; raw_data has them all.
_LISTED = 5
# How many sets of masters keep their sampled weights (locations × masters
# each, a few hundred MB on a large family): glyphs that skip the same
# masters come together rarely enough that a few suffice.
_KEPT_WEIGHTS = 4


def _number(value: float) -> str:
    return f"{value:.0f}" if abs(value - round(value)) < 0.05 else f"{value:.1f}"


def _where(location: dict) -> str:
    return ", ".join(f"{name}={_number(value)}" for name, value in location.items())


def _across(extent: dict) -> str:
    """The axes a point is out along, as ", across Weight 300–700, Width 50–100"."""
    spans = [f"{name} {_number(lo)}–{_number(hi)}" for name, (lo, hi) in extent.items() if hi > lo]
    return ", across " + ", ".join(spans) if spans else ""


def _extent_ends(master_locations, supports):
    """What each end of an extent touches: ``ends(axis, from, to)`` ->
    [kind, kind], "axisEnd", "master" (a value of a master drawing the glyph)
    or None; both values normalized."""

    def kind(axis, value):
        lo, default, hi = supports.get(axis, (0.0, 0.0, 0.0))
        axis_ends = (-1.0 if lo < default else 0.0, 1.0 if hi > default else 0.0)
        if any(abs(value - end) < 1e-9 for end in axis_ends):
            return "axisEnd"
        if any(abs(float(loc.get(axis, 0.0)) - value) < 1e-9 for loc in master_locations):
            return "master"
        return None

    return lambda axis, lo, hi: [kind(axis, lo), kind(axis, hi)]


def _point(contour: int, point: int) -> str:
    return f"point {point} of contour {contour}"


class TopologyChecker(GlyphsChecker):
    """Buried points that come out of the ink between the masters (4.27, 4.28)."""

    #: Units a point may come out and still count as on the edge; set by the engine.
    tolerance: float | None = None
    #: `topology.sample_locations`'s ``axes_between``; set by the engine.
    axes_between: int | str | None = "auto"

    def check(self) -> Iterator[CheckResult]:
        from .. import topology

        entry = self.entry
        if entry is None or len(entry.sources) < 2:
            return
        tolerance = topology.DEFAULT_TOLERANCE if self.tolerance is None else self.tolerance

        for _discrete_loc, sub_doc, sources, pairs in self._slices():
            if len(sources) < 2 or not pairs:
                continue
            default_source = self._default_font_source(sub_doc, sources)
            if default_source is None:
                continue
            # varLib's masters: the document's sources in order, normalized
            # through the axis maps.
            built = self._slice_model(sub_doc, pairs)
            if built is None:
                continue
            axes, supports, masters, locations, model = built
            if default_source not in masters:
                continue
            default_index = masters.index(default_source)
            # The full masters, whose lattice a sparse master does not move
            sparse_ids = self._sparse_masters(masters, default_source)
            full = [id(source) not in sparse_ids for source in masters]
            names = [self._designspace_name(source) for source in masters]
            labels = {
                name: self._label(source) for name, source in zip(names, masters, strict=True)
            }
            user_of = self._user_converter(axes, supports)

            glyph_names = sorted(self._own_keys(default_source))
            if self.only_glyphs is not None:
                glyph_names = [name for name in glyph_names if name in self.only_glyphs]
            sampled: dict[tuple[bool, ...], tuple] = {}
            correspondence = _Correspondence(self, masters, locations, default_index)
            for i, glyph_name in enumerate(glyph_names):
                if self._cancel_requested():
                    return
                try:
                    yield from self._check_glyph(
                        glyph_name,
                        masters,
                        names,
                        labels,
                        default_index,
                        model,
                        supports,
                        sampled,
                        tolerance,
                        user_of,
                        correspondence,
                        full,
                    )
                except Exception as exc:  # one glyph must not stop the scan
                    logger.warning(f"topology check of {glyph_name} failed: {exc}")
                if self._on_glyph_progress:
                    self._on_glyph_progress(i + 1, len(glyph_names))

    # --- one glyph -----------------------------------------------------------

    def _check_glyph(
        self,
        glyph_name,
        masters,
        names,
        labels,
        default_index,
        model,
        supports,
        sampled,
        tolerance,
        user_of,
        correspondence,
        full,
    ) -> Iterator[CheckResult]:
        import numpy as np

        from .. import topology

        outlines = []
        for source in masters:
            glyph = self._own_glyph(source, glyph_name)
            outlines.append(_Outline(glyph) if glyph is not None else None)
        reference = outlines[default_index]
        if reference is None or not reference.contours:
            return
        ends, count = [], 0
        tags = []
        for contour in reference.contours:
            count += len(contour)
            ends.append(count - 1)
            tags.extend(topology.point_tags(contour))

        items = []
        for m, outline in enumerate(outlines):
            if outline is None or (
                m != default_index and not outline.contours and not outline.components
            ):
                # varLib's gvar: a master without the glyph, or an empty one
                # beside a default that is not, leaves the glyph out
                items.append(None)
                continue
            if [len(c) for c in outline.contours] != [len(c) for c in reference.contours]:
                return  # not interpolable: 4.0/4.3 say so
            if [t for c in outline.contours for t in topology.point_tags(c)] != tags:
                return  # 4.4/4.5 say so
            items.append([(x, y) for c in outline.contours for x, y, _kind in c])
        key = tuple(item is not None for item in items)
        if key not in sampled:
            while len(sampled) >= _KEPT_WEIGHTS:
                sampled.pop(next(iter(sampled)))
            sub_model, _ = model.getSubModel(items)
            masters_of = [m for m, present in enumerate(key) if present]
            glyph_masters = topology.GlyphMasters(
                glyph_name, (), sub_model, np.zeros((len(masters_of), 0, 2)), [], [], supports
            )
            used = topology.resolve_axes_between(glyph_masters, self.axes_between)
            sampled[key] = {
                "model": sub_model,
                "masters": masters_of,
                "used": used,
                "sampling": topology.Sampling(glyph_masters, used),
                "locations": None,  # with their weights, for buried points only
                # the full masters' lattice: indexes into masters_of, and the
                # locations with their weights once needed
                "grid": [k for k, m in enumerate(masters_of) if full[m]],
                "full": None,
            }
        prepared = sampled[key]
        sub_model, masters_of, used = prepared["model"], prepared["masters"], prepared["used"]
        glyph_masters = topology.GlyphMasters(
            name=glyph_name,
            sources=tuple(names[m] for m in masters_of),
            model=sub_model,
            points=np.array([items[m] for m in masters_of], dtype=np.float64),
            contours=np.array(ends, dtype=np.int64),
            tags=np.array(tags, dtype=np.int8),
            design_axes=supports,
        )
        every_master_full = len(prepared["grid"]) == len(masters_of)

        def sampled_at():
            """The sampled locations and their weights, worked out once per set of masters."""
            if prepared["locations"] is None:
                locations = topology.sample_locations(glyph_masters, axes_between=used)
                weights = topology.master_scalars_at(sub_model, locations)
                prepared["locations"] = (locations, weights)
            return prepared["locations"]

        def full_lattice():
            """The full masters' lattice, worked out only once something is found."""
            if prepared["full"] is None:
                grid = prepared["grid"]
                full_used = topology.resolve_axes_between(
                    glyph_masters, self.axes_between, grid_masters=grid
                )
                full_locations = topology.sample_locations(
                    glyph_masters, axes_between=full_used, grid_masters=grid
                )
                prepared["full"] = (
                    full_locations,
                    topology.master_scalars_at(sub_model, full_locations),
                )
            return prepared["full"]

        checker = topology.BuriedPointChecker(glyph_masters, tolerance)
        surfacing, wandering = [], []
        if checker.candidates:
            locations, weights = sampled_at()
            surfacing = topology.buried_points_surfacing(
                glyph_masters,
                locations=locations,
                weights=weights,
                checker=checker,
                full_locations=locations if every_master_full else None,
            )
            if surfacing and not every_master_full:
                surfacing = topology.buried_points_counts(checker, surfacing, *full_lattice())
            wandering = sorted(
                checker.wandering(), key=lambda p: (-round(p.depth, 6), p.contour, p.point)
            )
        turnovers = topology.segment_turnovers(glyph_masters, prepared["sampling"])
        loops = topology.curve_loops(glyph_masters, prepared["sampling"])
        crossings = topology.segment_crossings(glyph_masters, prepared["sampling"], tolerance)
        if crossings:
            crossings = _without_traces(
                glyph_masters, crossings, checker, turnovers, loops, tolerance
            )
        bends = []
        smooth = _smooth_everywhere(outlines, items, reference)
        if smooth:
            locations, weights = sampled_at()
            bends = topology.smooth_bends(
                glyph_masters,
                smooth,
                locations=locations,
                weights=weights,
                full_locations=locations if every_master_full else None,
                angle=self.bend_angle,
                offset=self._bend_offset(),
            )
            if bends and not every_master_full:
                bends = topology.smooth_bends_counts(
                    glyph_masters,
                    bends,
                    *full_lattice(),
                    angle=self.bend_angle,
                    offset=self._bend_offset(),
                )
            # rounded once, so the text and raw_data say the same
            bends = [
                dataclasses.replace(
                    b,
                    angle=round(b.angle, 2),
                    offset=round(b.offset, 2),
                    masters_angle=round(b.masters_angle, 2),
                    masters_turn=tuple((name, round(a, 2)) for name, a in b.masters_turn),
                )
                for b in bends
            ]
        if not (surfacing or wandering or turnovers or loops or crossings or bends):
            return

        found = correspondence.problems(glyph_name)
        if surfacing:
            ends_of = _extent_ends(sub_model.origLocations, supports)
            result = self._surfacing_result(
                glyph_name, surfacing, tolerance, user_of, found, ends_of
            )
            result.raw_data["axesBetween"] = used
            yield result
        if wandering:
            location_of = {
                names[m]: user_of(sub_model.origLocations[k]) for k, m in enumerate(masters_of)
            }
            result = self._wandering_result(
                glyph_name, wandering, tolerance, labels, location_of, found
            )
            result.raw_data["axesBetween"] = used
            yield result
        if turnovers:
            yield self._turnover_result(glyph_name, turnovers, user_of, found)
        if loops:
            result = self._loop_result(glyph_name, loops, user_of, labels, found)
            result.raw_data["axesBetween"] = used
            yield result
        if crossings:
            result = self._crossing_result(glyph_name, crossings, tolerance, user_of, found)
            result.raw_data["axesBetween"] = used
            yield result
        if bends:
            ends_of = _extent_ends(sub_model.origLocations, supports)
            result = self._bend_result(glyph_name, bends, user_of, found, ends_of)
            result.raw_data["axesBetween"] = used
            yield result

    def _crossing_result(self, glyph_name, kept, tolerance, user_of, found) -> CheckResult:
        crossings = [crossing for crossing, _buried in kept]
        buried_of = {id(crossing): buried for crossing, buried in kept}

        def what(segment):
            contour, point, end = segment
            return f"the segment from point {point} to {end} of contour {contour}"

        worst = crossings[0]
        where = _where(user_of(worst.location))
        if len(crossings) == 1:
            first, second = worst.segments
            description = (
                f"{what(first)} crosses {what(second)} between masters, "
                f"{worst.depth:.1f} units deep"
            )
        else:
            description = (
                f"{len(crossings)} pairs of segments cross between masters, "
                f"up to {worst.depth:.1f} units deep"
            )
        lines = [
            f"{what(c.segments[0])} and {what(c.segments[1])}: {c.depth:.1f} units at "
            f"{_where(user_of(c.location))} (at {c.crossing} of {c.checked} locations checked)"
            for c in crossings[:_LISTED]
        ]
        if len(crossings) > _LISTED:
            lines.append(f"{len(crossings) - _LISTED} more")
        raw = {
            "glyphName": glyph_name,
            "location": user_of(worst.location),
            "normalizedLocation": dict(worst.location),
            "tolerance": tolerance,
            "crossings": [
                {
                    "segments": [
                        {"contour": contour, "point": point, "endPoint": end}
                        for contour, point, end in c.segments
                    ],
                    "depth": round(c.depth, 2),
                    "location": user_of(c.location),
                    "normalizedLocation": dict(c.location),
                    "points": [[round(x, 2), round(y, 2)] for x, y in c.points],
                    "crossing": c.crossing,
                    "checked": c.checked,
                }
                | (
                    {
                        "buriedPoints": [
                            {"contour": contour, "point": point, "depth": round(depth, 2)}
                            for contour, point, depth in buried_of[id(c)]
                        ]
                    }
                    if buried_of[id(c)]
                    else {}
                )
                for c in crossings
            ],
        }
        if found:
            raw["correspondence"] = found
        return self._make_result(
            code=SEGMENTS_CROSS,
            description=description,
            glyph_name=glyph_name,
            location=where,
            details=(
                "No master has these segments cross; between masters they do, and the "
                "outline there has a spike, a notch or a sliver that no master shows, which "
                "the variable font draws. Usually a corner left on the outline, where an "
                "overlap was closed, swings across another edge. "
                + "; ".join(lines)
                + ". A sparse master at the worst location, or the corner moved back in the "
                "masters around it, fixes it." + self._correspondence_note(found)
            ),
            severity=SEVERITY_DESIGN,
            raw_data=raw,
        )

    def _turnover_result(self, glyph_name, turnovers, user_of, found) -> CheckResult:
        def what(t):
            pair = f"from point {t.point} to {t.next_point} of contour {t.contour}"
            return {
                "handle": f"the handle {pair}",
                "betweenHandles": f"the span between handles {pair}",
                "line": f"the line {pair}",
            }[t.kind]

        first = turnovers[0]
        if len(turnovers) == 1:
            description = f"{what(first)} turns over between masters"
        else:
            description = f"{len(turnovers)} segments turn over between masters"
        lines = [f"{what(t)}, near {_where(user_of(t.location))}" for t in turnovers[:_LISTED]]
        if len(turnovers) > _LISTED:
            lines.append(f"{len(turnovers) - _LISTED} more")
        raw = {
            "glyphName": glyph_name,
            "segments": [
                {
                    "contour": t.contour,
                    "point": t.point,
                    "nextPoint": t.next_point,
                    "kind": t.kind,
                    "location": user_of(t.location),
                    "normalizedLocation": dict(t.location),
                    "places": t.places,
                }
                for t in turnovers
            ],
        }
        if found:
            raw["correspondence"] = found
        return self._make_result(
            code=SEGMENT_TURNS_OVER,
            description=description,
            glyph_name=glyph_name,
            location=_where(user_of(first.location)),
            details=(
                "Between two masters the vector from one point to the next moves "
                "straight from one to the other, and it is zero only where they point "
                "opposite ways: this one reverses, so somewhere on the way the two points "
                "meet and the outline has a cusp or a loop, which the variable font draws. "
                "Usually a handle turned through its on-curve point, or two handles "
                "swapped, in one master. "
                + "; ".join(lines)
                + "."
                + self._correspondence_note(found)
            ),
            severity=SEVERITY_DESIGN,
            raw_data=raw,
        )

    def _loop_result(self, glyph_name, loops, user_of, labels, found) -> CheckResult:
        first = loops[0]
        if len(loops) == 1:
            description = (
                f"the curve from point {first.point} of contour {first.contour} loops "
                "between masters"
            )
        else:
            description = f"{len(loops)} curves loop between masters"
        lines = []
        for loop in loops[:_LISTED]:
            text = (
                f"the curve from point {loop.point} of contour {loop.contour}, widest at "
                f"{_where(user_of(loop.location))} (at {loop.looping} of {loop.checked} "
                "locations checked)"
            )
            if loop.masters_looping:
                text += ", in " + ", ".join(labels.get(m, m) for m in loop.masters_looping[:3])
                if len(loop.masters_looping) > 3:
                    text += f" and {len(loop.masters_looping) - 3} more masters"
                text += " already"
            lines.append(text)
        if len(loops) > _LISTED:
            lines.append(f"{len(loops) - _LISTED} more")
        raw = {
            "glyphName": glyph_name,
            "curves": [
                {
                    "contour": loop.contour,
                    "point": loop.point,
                    "location": user_of(loop.location),
                    "normalizedLocation": dict(loop.location),
                    "looping": loop.looping,
                    "checked": loop.checked,
                    "mastersLooping": list(loop.masters_looping),
                }
                for loop in loops
            ],
        }
        if found:
            raw["correspondence"] = found
        return self._make_result(
            code=CURVE_LOOPS,
            description=description,
            glyph_name=glyph_name,
            location=_where(user_of(first.location)),
            details=(
                "A cubic curve that crosses itself draws a small loop where it should "
                "only bend, and the variable font draws it: "
                + "; ".join(lines)
                + ". Its handles reach too far, or past each other, where the masters "
                "around meet." + self._correspondence_note(found)
            ),
            severity=SEVERITY_DESIGN,
            raw_data=raw,
        )

    @staticmethod
    def _user_converter(axes, supports):
        """Normalized -> user location, through each axis' map (rounded to 0.01)."""

        def convert(location: dict) -> dict:
            user = {}
            for axis in axes:
                value = float(location.get(axis.name, 0.0))
                lo, default, hi = supports[axis.name]
                design = default + value * ((default - lo) if value < 0 else (hi - default))
                user[axis.name] = round(float(axis.map_backward(design)), 2)
            return user

        return convert

    # --- findings ------------------------------------------------------------

    @staticmethod
    def _correspondence_note(found: list[dict]) -> str:
        if not found:
            return ""
        kinds = sorted({p["type"] for p in found})
        what = " and ".join(
            "contours in another order (4.14)"
            if k == "contour_order"
            else "a contour starting elsewhere or running the other way (4.15)"
            for k in kinds
        )
        return (
            f" The masters' points do not correspond, though: {what}. Point by point, as "
            "varLib pairs them, a point travels to another master's other point, which can "
            "make this notch by itself; make the contours correspond first."
        )

    def _bend_offset(self) -> float | None:
        """4.37's offset threshold: ``bend_offset``, else ``smooth_offset``; None for the default."""
        return self.smooth_offset if self.bend_offset is None else self.bend_offset

    def _bend_result(self, glyph_name, bends, user_of, found, ends_of) -> CheckResult:
        from ..smooth import BEND_ANGLE, SMOOTH_OFFSET

        worst = bends[0]
        where = _where(user_of(worst.location))
        if len(bends) == 1:
            description = (
                f"smooth {_point(worst.contour, worst.point)} bends by {worst.angle:.1f}° "
                "between masters"
            )
        else:
            description = (
                f"{len(bends)} smooth points bend between masters, up to {worst.angle:.1f}°"
            )
        extents = {}
        for b in bends:
            low = user_of({axis: lo for axis, (lo, _hi) in b.extent.items()})
            high = user_of({axis: hi for axis, (_lo, hi) in b.extent.items()})
            extents[id(b)] = {axis: [low[axis], high[axis]] for axis in b.extent if axis in low}
        lines = [
            f"{_point(b.contour, b.point)}: {b.angle:.1f}°, the shorter side "
            f"{b.offset:.1f} units off line, at {_where(user_of(b.location))}"
            f"{_across(extents[id(b)])} (at {b.bending} of {b.checked} locations checked; "
            f"{b.masters_angle:.1f}° in the masters there)"
            for b in bends[:_LISTED]
        ]
        if len(bends) > _LISTED:
            lines.append(f"{len(bends) - _LISTED} more")
        raw = {
            "glyphName": glyph_name,
            "location": user_of(worst.location),
            "normalizedLocation": dict(worst.location),
            "angleThreshold": BEND_ANGLE if self.bend_angle is None else self.bend_angle,
            "offsetThreshold": SMOOTH_OFFSET
            if self._bend_offset() is None
            else self._bend_offset(),
            "points": [
                {
                    "contour": b.contour,
                    "point": b.point,
                    "angle": b.angle,
                    "offset": b.offset,
                    "mastersAngle": b.masters_angle,
                    "mastersTurn": [{"sourceName": name, "angle": a} for name, a in b.masters_turn],
                    "location": user_of(b.location),
                    "normalizedLocation": dict(b.location),
                    "bending": b.bending,
                    "checked": b.checked,
                    "bendingFull": b.bending_full,
                    "checkedFull": b.checked_full,
                    "extent": extents[id(b)],
                    "normalizedExtent": {a: [lo, hi] for a, (lo, hi) in b.extent.items()},
                    "extentEnds": {a: ends_of(a, lo, hi) for a, (lo, hi) in b.extent.items()},
                }
                for b in bends
            ],
        }
        if found:
            raw["correspondence"] = found
        return self._make_result(
            code=SMOOTH_POINT_BENDS,
            description=description,
            glyph_name=glyph_name,
            location=where,
            details=(
                "Every master marks these points smooth and keeps them nearly straight; "
                "between the masters they turn, and the variable font draws a corner "
                "there. The handles are in line in each master, but their lengths are in "
                "different ratios and they point different ways, so a blend of them is "
                "not in line. "
                + "; ".join(lines)
                + ". Handles in the same ratio in the masters around, or a sparse master at "
                "the worst location, fix it." + self._correspondence_note(found)
            ),
            severity=SEVERITY_DESIGN,
            raw_data=raw,
        )

    def _surfacing_result(
        self, glyph_name, points, tolerance, user_of, found, ends_of
    ) -> CheckResult:
        worst = points[0]
        where = _where(user_of(worst.location))
        if len(points) == 1:
            description = (
                f"{_point(worst.contour, worst.point)} comes out of the ink by "
                f"{worst.depth:.1f} units between masters"
            )
        else:
            description = (
                f"{len(points)} buried points come out of the ink between masters, "
                f"up to {worst.depth:.1f} units"
            )
        extents = {}
        for p in points:
            low = user_of({axis: lo for axis, (lo, _hi) in p.extent.items()})
            high = user_of({axis: hi for axis, (_lo, hi) in p.extent.items()})
            extents[id(p)] = {axis: [low[axis], high[axis]] for axis in p.extent if axis in low}
        lines = [
            f"{_point(p.contour, p.point)}: {p.depth:.1f} units out at "
            f"{_where(user_of(p.location))}{_across(extents[id(p)])} (at {p.surfacing} of "
            f"{p.checked} locations checked; hidden in {len(p.masters_buried)} "
            f"master{'s' if len(p.masters_buried) != 1 else ''})"
            for p in points[:_LISTED]
        ]
        if len(points) > _LISTED:
            lines.append(f"{len(points) - _LISTED} more")
        raw = {
            "glyphName": glyph_name,
            "location": user_of(worst.location),
            "normalizedLocation": dict(worst.location),
            "tolerance": tolerance,
            "points": [
                {
                    "contour": p.contour,
                    "point": p.point,
                    "depth": round(p.depth, 2),
                    "location": user_of(p.location),
                    "normalizedLocation": dict(p.location),
                    "surfacing": p.surfacing,
                    "checked": p.checked,
                    "surfacingFull": p.surfacing_full,
                    "checkedFull": p.checked_full,
                    "extent": extents[id(p)],
                    "normalizedExtent": {a: [lo, hi] for a, (lo, hi) in p.extent.items()},
                    "extentEnds": {a: ends_of(a, lo, hi) for a, (lo, hi) in p.extent.items()},
                    "mastersBuried": list(p.masters_buried),
                }
                for p in points
            ],
        }
        if found:
            raw["correspondence"] = found
        return self._make_result(
            code=BURIED_POINT_SURFACES,
            description=description,
            glyph_name=glyph_name,
            location=where,
            details=(
                "The masters keep these points inside the ink; between them a point comes "
                "out and makes a notch or a spike, and the variable font draws it there. "
                + "; ".join(lines)
                + ". A sparse master at the worst location, or the point moved deeper into "
                "the ink in the masters around it, fixes it." + self._correspondence_note(found)
            ),
            severity=SEVERITY_DESIGN,
            raw_data=raw,
        )

    def _wandering_result(
        self, glyph_name, points, tolerance, labels, location_of, found
    ) -> CheckResult:
        worst = points[0]
        worst_master = worst.masters_outside[0][0]
        if len(points) == 1:
            description = (
                f"{_point(worst.contour, worst.point)} is buried in "
                f"{len(worst.masters_buried)} master(s) and outside in "
                f"{len(worst.masters_outside)}, up to {worst.depth:.1f} units"
            )
        else:
            description = (
                f"{len(points)} buried points are outside in some masters, "
                f"up to {worst.depth:.1f} units"
            )
        lines = [
            f"{_point(p.contour, p.point)}: out in "
            + ", ".join(f"{labels.get(m, m)} ({d:.1f} units)" for m, d in p.masters_outside[:3])
            + (f" and {len(p.masters_outside) - 3} more" if len(p.masters_outside) > 3 else "")
            + f"; buried in {len(p.masters_buried)}"
            for p in points[:_LISTED]
        ]
        if len(points) > _LISTED:
            lines.append(f"{len(points) - _LISTED} more")
        raw = {
            "glyphName": glyph_name,
            "sourceName": worst_master,
            "location": location_of.get(worst_master, {}),
            "tolerance": tolerance,
            "points": [
                {
                    "contour": p.contour,
                    "point": p.point,
                    "depth": round(p.depth, 2),
                    "location": location_of.get(p.masters_outside[0][0], {}),
                    "mastersOutside": [
                        {"sourceName": m, "depth": round(d, 2)} for m, d in p.masters_outside
                    ],
                    "mastersBuried": list(p.masters_buried),
                }
                for p in points
            ],
        }
        if found:
            raw["correspondence"] = found
        return self._make_result(
            code=BURIED_POINT_WANDERS,
            description=description,
            glyph_name=glyph_name,
            location=labels.get(worst_master, worst_master),
            details=(
                "Some masters keep these points inside the ink, others leave them outside. "
                "Between those masters 4.27 does not check the point: the change may be "
                "meant. If it is not, a master is drawn slightly off. "
                + "; ".join(lines)
                + "."
                + self._correspondence_note(found)
            ),
            severity=SEVERITY_DESIGN,
            raw_data=raw,
        )


def _smooth_everywhere(outlines, items, reference) -> list[tuple[int, int]]:
    """The default master's smooth points that every master drawing the glyph
    marks smooth too: ``[(contour, point)]``."""
    from ..smooth import smooth_points

    drawing = [o for o, item in zip(outlines, items, strict=True) if item is not None]
    flags = [
        [all(o.smooth[c][i] for o in drawing) for i in range(len(contour))]
        for c, contour in enumerate(reference.contours)
    ]
    return smooth_points(reference.contours, flags)


def _without_traces(masters, crossings, checker, turnovers, loops, tolerance=1.0):
    """The crossings that are not the trace of another finding at their worst
    location, each with the 4.27 points among its segments' ends that come out
    there: [(crossing, [(contour, point, depth)])].

    A buried point that comes out drags its segments across the edge it comes
    out through (4.27); a vector that turns over, or a curve that loops,
    draws its segments, or its neighbours, across each other (4.32, 4.33).
    That finding says as much, and fixing it undoes the crossing. A 4.27
    point that comes out less far than the crossing reaches (it measures to
    the nearest edge, which another part of the outline can be) leaves the
    crossing reported, naming the point.
    """
    import numpy as np

    from .. import topology

    order: dict[int, list[tuple[int, int]]] = {}  # contour -> segments as (point, end)
    for contour, point, end in topology._segment_labels(masters):
        order.setdefault(contour, []).append((point, end))

    def around(segment):
        contour, point, end = segment
        own = order.get(contour, [])
        if (point, end) not in own:
            return {segment}
        k = own.index((point, end))
        return {(contour, *own[(k + d) % len(own)]) for d in (-1, 0, 1)}

    def holds(segment, first, second):
        """Whether the pair of consecutive points first -> second lies in the segment."""
        contour, point, end = segment
        start = 0 if contour == 0 else int(masters.contours[contour - 1]) + 1
        n = int(masters.contours[contour]) - start + 1
        return (first - point) % n < (end - point) % n or end == point

    keep = []
    for crossing in crossings:
        location = crossing.location
        near = set().union(*(around(s) for s in crossing.segments))
        ends = {(c, p) for c, point, end in crossing.segments for p in (point, end)}
        trace = False
        buried = []
        if checker.candidates:
            buried = sorted(
                (c, p, depth) for c, p, depth, _xy in checker.at(location) if (c, p) in ends
            )
            trace = any(depth >= crossing.depth - tolerance for _c, _p, depth in buried)
        for turn in turnovers:
            if trace:
                break
            if not any(
                s[0] == turn.contour and holds(s, turn.point, turn.next_point) for s in near
            ):
                continue
            here = np.subtract(
                topology.point_at(masters, location, turn.contour, turn.next_point),
                topology.point_at(masters, location, turn.contour, turn.point),
            )
            default = np.subtract(
                topology.point_at(masters, {}, turn.contour, turn.next_point),
                topology.point_at(masters, {}, turn.contour, turn.point),
            )
            trace = float(np.dot(here, default)) < 0
        for loop in loops:
            if trace:
                break
            segment = next((s for s in near if s[:2] == (loop.contour, loop.point)), None)
            if segment is None:
                continue
            start = 0 if loop.contour == 0 else int(masters.contours[loop.contour - 1]) + 1
            n = int(masters.contours[loop.contour]) - start + 1
            curve = [
                np.array(topology.point_at(masters, location, loop.contour, (loop.point + k) % n))
                for k in range(4)
            ]
            trace = float(topology._loop_span(*curve)) > 0
        if not trace:
            keep.append((crossing, buried))
    return keep


class _Correspondence:
    """Whether a glyph's points correspond across the masters, asked only of
    glyphs with a finding: fontTools' interpolatable between neighbouring
    masters, as the --interpolatable phase runs it (4.14, 4.15)."""

    def __init__(self, checker, masters, locations, default_index):
        order = [default_index] + [m for m in range(len(masters)) if m != default_index]
        self._masters = [masters[m] for m in order]
        self._locations = [locations[m] for m in order]
        self._names = [checker._label(source) for source in self._masters]
        self._glyphsets = [_GlyphSet(checker, source) for source in self._masters]
        try:
            self._upem = self._masters[0].font.info.unitsPerEm or 1000
        except Exception:  # pragma: no cover - defensive
            self._upem = 1000

    def problems(self, glyph_name: str) -> list[dict]:
        from fontTools.varLib.interpolatable import test_gen

        from .interpolation import TOLERANCE

        glyphsets = self._glyphsets
        members = tuple(m for m, glyphset in enumerate(glyphsets) if glyphset.has(glyph_name))
        found = []
        try:
            for m1, m2 in _neighbour_pairs(self._locations, members):
                for _name, problem in test_gen(
                    [glyphsets[m1], glyphsets[m2]],
                    glyphs=[glyph_name],
                    names=[self._names[m1], self._names[m2]],
                    ignore_missing=True,
                    tolerance=TOLERANCE,
                    upem=self._upem,
                ):
                    kind = problem.get("type")
                    if kind in ("contour_order", "wrong_start_point"):
                        item = {"type": kind, "masters": [self._names[m1], self._names[m2]]}
                        if problem.get("contour") is not None:
                            item["contour"] = problem.get("contour")
                        found.append(item)
        except Exception as exc:  # no solver for 7+ contours: say nothing
            logger.debug(f"correspondence of {glyph_name} not checked: {exc}")
        finally:
            for glyphset in glyphsets:
                glyphset.release()
        return found
