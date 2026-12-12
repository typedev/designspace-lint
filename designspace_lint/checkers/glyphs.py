"""
Glyphs checker - validates glyph compatibility across sources.

Category 4: Glyph validation
Based on designspaceProblems checkGlyphs().

Checks (codes match designspaceProblems):
- 4.0: Different number of contours in glyph
- 4.1: Different components in glyph
- 4.2: Different number of anchors in glyph
- 4.3: Different number of on-curve points on contour
- 4.4: Different number of off-curve points on contour
- 4.5: Curve has wrong type
- 4.7: Default glyph is empty (glyph exists in other sources but not default)
- 4.8: Contour has wrong direction
- 4.9: Incompatible constructions for glyph
- 4.10: Different unicodes in glyph
- 4.19: Same components in a different order
- 4.34: A segment is a line in some masters and a curve in others
  (checkers/line_curve.py)
- 4.22, 4.23: one codepoint on several glyphs, several on one glyph, within a
  master (checkers/unicodes.py)

Copyright 2024-2026 TypeDev
Licensed under the Apache License, Version 2.0
"""

from __future__ import annotations

import logging
from collections import Counter, defaultdict
from typing import TYPE_CHECKING, Iterator

if TYPE_CHECKING:
    from fontParts.world import RFont

from fontPens.digestPointPen import DigestPointStructurePen
from fontTools.pens.recordingPen import RecordingPointPen

from ..contours import align_contour
from ..glyph_order import safe_glyph_order
from ..model import (
    CATEGORY_GLYPHS,
    SEVERITY_STRUCTURAL,
    AnchorDifference,
    CheckResult,
    GlyphProblemType,
)
from .base import BaseChecker
from .components import component_findings
from .line_curve import line_curve_segments
from .smooth import bent_smooth_result
from .unicodes import designspace_skip_export, unicode_findings

logger = logging.getLogger(__name__)

# Error codes (match designspaceProblems)
DIFFERENT_CONTOUR_COUNT = 0  # different number of contours in glyph
DIFFERENT_COMPONENTS = 1  # different components in glyph
DIFFERENT_ANCHORS = 2  # different number of anchors in glyph
DIFFERENT_ON_CURVES = 3  # different number of on-curve points on contour
DIFFERENT_OFF_CURVES = 4  # different number of off-curve points on contour
WRONG_CURVE_TYPE = 5  # curve has wrong type
DEFAULT_GLYPH_EMPTY = 7  # glyph missing from the default master
WRONG_CONTOUR_DIRECTION = 8  # contour has wrong direction
INCOMPATIBLE_GLYPH = 9  # incompatible constructions for glyph
DIFFERENT_UNICODES = 10  # different unicodes in glyph
# Codes past 10 are ours; designspaceProblems stops at 10. They are a public
# contract now (font-rover and other consumers key on them), so numbers are
# only ever added, never reused.
GLYPH_AXIS_SPAN_GAP = 11  # glyph does not reach one end of an axis
GLYPH_EMPTY_IN_SOURCE = 12  # glyph empty in one master, drawn in others
GLYPH_STATIC = 13  # drawn only in the default master, so it never varies
# 14-18 are the --interpolatable checks (checkers/interpolation.py).
COMPONENT_ORDER = 19  # same components, drawn in a different order
# 20-21 are the --construction checks (checkers/construction.py), 22-23 the
# unicode checks within one master (checkers/unicodes.py), 24-26 components
# and open contours (checkers/components.py), 27, 28, 32 and 33 the
# --topology checks, 29-31 contour direction (checkers/direction.py), 35 and
# 37 --topology too, 36 composite widths (checkers/widths.py), 38 smooth points
# drawn with a corner (checkers/smooth.py).
LINE_CURVE_MISMATCH = 34  # a segment is a line in some masters, a curve in others

# Minimum area threshold to consider direction meaningful
MIN_AREA_THRESHOLD = 1000

# 4.0, 4.1, 4.3, 4.4, 4.5 and 4.9 are errors: built with ufo2ft 3.9, a
# variable TrueType build stops in cu2qu ("fonts contains incompatible
# glyphs") or, where cu2qu has nothing to convert (quadratic outlines,
# components), varLib skips the glyph's variations ("incompatible masters;
# skipping") and it stays in the default master's shape; a CFF2 build stops
# on outlines and silently morphs one base into another on components.
INCOMPATIBLE_CONSEQUENCE = (
    " The masters do not interpolate: a variable build stops, or the glyph is left "
    "out of the variations and stays in the default master's shape."
)
COMPONENTS_CONSEQUENCE = (
    " The masters do not interpolate: a TrueType build leaves the glyph out of the "
    "variations, in the default master's shape; a CFF2 build decomposes the "
    "components, then stops or silently morphs one outline into another."
)


def format_groups_location(groups: dict[str, list[str]]) -> str:
    """
    Format location string for grouped problems.

    Shows outliers (smaller groups) with their values.
    Example: "Light (2) ≠ 3 others (3)" or "2 variants"
    """
    if len(groups) < 2:
        return ""

    # Sort groups by size (smallest first = likely outliers)
    sorted_groups = sorted(groups.items(), key=lambda x: len(x[1]))
    total_sources = sum(len(v) for v in groups.values())

    # If smallest group is ≤25% of total, show it as outlier
    smallest_value, smallest_sources = sorted_groups[0]
    if len(smallest_sources) <= total_sources * 0.25:
        if len(smallest_sources) == 1:
            src_display = smallest_sources[0].replace(".ufo", "")
        else:
            src_display = f"{len(smallest_sources)} sources"
        others_count = total_sources - len(smallest_sources)
        return f"{src_display} ({smallest_value}) ≠ {others_count} others"

    # Otherwise just show variant count
    return f"{len(groups)} variants"


def format_binary_location(present_in: list[str], missing_in: list[str]) -> str:
    """
    Format location string for binary (present/missing) problems.

    Example: "missing in Bold, Black" or "missing in 5 sources"
    """
    if not missing_in:
        return ""

    if len(missing_in) <= 2:
        names = [s.replace(".ufo", "") for s in missing_in]
        return f"missing in {', '.join(names)}"
    return f"missing in {len(missing_in)} sources"


def glyph_contour_stats(glyph) -> list[dict]:
    """
    Per-contour statistics, read from the glyph itself.

    Returns a list of dicts, one per contour:
        {'on_curves': int, 'off_curves': int, 'types': tuple}

    This used to parse a DigestPointStructurePen digest, whose items were
    ``("beginPath", ...)`` tuples in fontPens 0.2 and are bare strings in 0.4.
    The parser matched on the tuple form, so against the newer fontPens it
    found no contours at all and the contour-count and point-count checks
    (4.0, 4.3, 4.4, 4.5) silently reported nothing -- no error, no warning,
    just four checks quietly doing nothing. Reading the glyph is both simpler
    and not a bet on another project's internal format; the digest is still
    used where it belongs, as an opaque value to compare structures with.
    """
    stats = []
    for contour in glyph.contours:
        on_curves = 0
        off_curves = 0
        types = []
        for point in contour.points:
            point_type = getattr(point, "type", None)
            if point_type == "offcurve" or point_type is None:
                off_curves += 1
            else:
                on_curves += 1
                types.append(point_type)
        stats.append({"on_curves": on_curves, "off_curves": off_curves, "types": tuple(types)})
    return stats


class _ContoursOnlyPen:
    """Pass a glyph's contours on to another point pen and drop its components.

    With the components compared separately, as a sorted list, two masters
    that differ only in component order give the same structure.
    """

    def __init__(self, pen):
        self._pen = pen

    def beginPath(self, identifier=None, **kwargs):
        self._pen.beginPath()

    def addPoint(self, pt, segmentType=None, smooth=False, name=None, **kwargs):
        self._pen.addPoint(pt, segmentType=segmentType, smooth=smooth, name=name)

    def endPath(self):
        self._pen.endPath()

    def addComponent(self, baseGlyphName, transformation, identifier=None, **kwargs):
        pass


def draw_points(glyph, pen) -> None:
    """Draw a glyph into a point pen, through defcon when it has one under it.

    fontParts wraps every contour and point it hands out; defcon's own
    drawPoints sends the same calls, in the same order, without the wrappers.
    """
    naked = getattr(glyph, "naked", None)
    if callable(naked):
        try:
            source = naked()
        except Exception:  # pragma: no cover - defensive
            source = None
        if source is not None and hasattr(source, "drawPoints"):
            source.drawPoints(pen)
            return
    glyph.drawPoints(pen)


class _Outline:
    """One master's glyph, read once: its points and components.

    Drawn through defcon when the glyph has one under it: fontParts wraps
    every contour and point it hands out, and reading the structure through
    it was most of the glyphs phase's time. The recording is replayed for the
    structure digests, so they are the ones `glyph.drawPoints` gives.
    """

    __slots__ = ("recording", "contours", "components", "smooth")

    def __init__(self, glyph):
        recording = RecordingPointPen()
        draw_points(glyph, recording)
        self.recording = recording
        #: Each contour as a list of (x, y, segmentType); None for off-curve.
        self.contours: list[list[tuple]] = []
        #: Each component as (base glyph name, transformation).
        self.components: list[tuple[str, tuple]] = []
        #: Each contour's smooth flags, point by point.
        self.smooth: list[list[bool]] = []
        current = flags = None
        for method, args, kwargs in recording.value:
            if method == "beginPath":
                current, flags = [], []
            elif method == "addPoint":
                pt = args[0]
                segment_type = args[1] if len(args) > 1 else kwargs.get("segmentType")
                current.append((pt[0], pt[1], segment_type))
                flags.append(bool(args[2] if len(args) > 2 else kwargs.get("smooth")))
            elif method == "endPath":
                self.contours.append(current)
                self.smooth.append(flags)
                current = flags = None
            elif method == "addComponent":
                transformation = args[1] if len(args) > 1 else kwargs.get("transformation")
                self.components.append((args[0], tuple(transformation)))

    def digest(self, contours_only: bool = False):
        pen = DigestPointStructurePen()
        self.recording.replay(_ContoursOnlyPen(pen) if contours_only else pen)
        return pen.getDigest()

    def contour_stats(self) -> list[dict]:
        """What `glyph_contour_stats` reads, from the recorded points."""
        stats = []
        for contour in self.contours:
            types = tuple(kind for _x, _y, kind in contour if kind not in (None, "offcurve"))
            stats.append(
                {
                    "on_curves": len(types),
                    "off_curves": len(contour) - len(types),
                    "types": types,
                }
            )
        return stats


def _direction(points) -> int:
    """1 for counter-clockwise, -1 for clockwise, 0 for degenerate.

    The sign of the area of the polygon through all its points, handles
    included (the shoelace formula).
    """
    n = len(points)
    if n < 3:
        return 0
    area = 0
    for i in range(n):
        x0, y0 = points[i][0], points[i][1]
        x1, y1 = points[(i + 1) % n][0], points[(i + 1) % n][1]
        area += x0 * y1 - x1 * y0
    return 1 if area > 0 else -1 if area < 0 else 0


def _is_closed(points) -> bool:
    return bool(points) and points[0][2] != "move"


def _hint(alignment) -> dict:
    """What a fix needs: the reading's start in the points as drawn, and its way."""
    return {"proposedStart": alignment.start, "reversed": alignment.reversed}


def _realign_text(contour_hints: dict, reference: str, ci: int) -> str:
    if len(contour_hints) == 1:
        ((name, hint),) = contour_hints.items()
        way = ", read backwards," if hint["reversed"] else ""
        return (
            f" In {name}, contour {ci} has the points of {reference} drawn from another "
            f"start: starting at its point {hint['proposedStart']}{way} it matches. Nothing "
            f"has to be redrawn; move the start point."
        )
    return (
        f" In {len(contour_hints)} masters, contour {ci} has the points of {reference} drawn "
        f"from another start (raw_data realign gives each one's start). Nothing has to be "
        f"redrawn; move the start points."
    )


def _realign_text_all(hints: dict, reference: str) -> str:
    count = sum(len(by_contour) for by_contour in hints.values())
    return (
        f" {count} contour(s) in {len(hints)} master(s) have the points of {reference} drawn "
        f"from another start or the other way; read from the start in raw_data realign "
        f"they match."
    )


class GlyphsChecker(BaseChecker):
    """
    Validates glyph compatibility across sources.

    Performs detailed analysis of glyph structure differences:
    - Contour and point counts
    - Curve types
    - Contour directions
    - Anchors
    - Components
    - Unicodes

    Uses parallel processing for large glyph sets.
    """

    CATEGORY = CATEGORY_GLYPHS

    def __init__(self, *args, on_glyph_progress=None, **kwargs):
        """
        Initialize GlyphsChecker.

        Args:
            on_glyph_progress: Optional callback (checked: int, total: int) for progress reporting
        """
        super().__init__(*args, **kwargs)
        self._font_cache: dict[str, "RFont"] = {}
        self._on_glyph_progress = on_glyph_progress

    #: Set by the engine for `lint(..., glyphs=[...])`: check only these.
    only_glyphs: set[str] | None = None
    #: The smooth-point thresholds (4.37, 4.38), set by the engine; None for
    #: `smooth`'s defaults.
    smooth_offset: float | None = None
    smooth_angle: float | None = None
    bend_angle: float | None = None
    bend_offset: float | None = None

    def check(self) -> Iterator[CheckResult]:
        """Run all glyph compatibility checks."""
        yield from self._check_unicodes(glyph_names=self.only_glyphs)
        yield from self._check_components(glyph_names=self.only_glyphs)
        yield from self._check_slices(glyph_names=self.only_glyphs)
        yield from self._check_directions(glyph_names=self.only_glyphs)
        yield from self._check_composite_widths(glyph_names=self.only_glyphs)

    def _check_directions(self, glyph_names: set[str] | None) -> Iterator[CheckResult]:
        """4.29-4.31 per slice, judged in its default master (`checkers/direction.py`).

        4.31 is about the whole master, so a run scoped to some glyphs leaves
        it out; the convention it decides still applies.
        """
        from .direction import DirectionChecks

        if self.entry is None or not self.entry.sources:
            return
        for _discrete_loc, sub_doc, sources, _pairs in self._slices():
            default_source = self._default_font_source(sub_doc, sources)
            if default_source is None:
                continue
            checks = DirectionChecks(self, sources, default_source)
            yield from checks.run(glyph_names, whole_master=glyph_names is None)

    def _check_unicodes(self, glyph_names: set[str] | None) -> Iterator[CheckResult]:
        """4.22/4.23 in each master on its own, one master being enough.

        Every master's cmap is built, so every master is checked; two sources
        naming the same layer of the same UFO are checked once.
        """
        entry = self.entry
        if entry is None:
            return
        skip_export = designspace_skip_export(self.doc)
        seen: set[tuple] = set()
        for source in entry.sources:
            if self._cancel_requested():
                return
            layer_name = source.resolve_layer_name(source.master_layer_name())
            key = (self._resolve_path(getattr(source, "path", None)), layer_name)
            if key in seen:
                continue
            seen.add(key)
            try:
                layer = source.get_layer()
            except Exception:  # pragma: no cover - a missing layer is 2.x's finding
                continue
            yield from unicode_findings(
                layer,
                source_name=self._designspace_name(source),
                layer_name=layer_name,
                location=self._label(source),
                glyphs=glyph_names,
                glyph_order=safe_glyph_order(source.font),
                skip_export=skip_export,
            )

    def _check_components(self, glyph_names: set[str] | None) -> Iterator[CheckResult]:
        """4.24-4.26 in each master on its own: the layer its build reads.

        A non-default master takes the glyphs it lacks from the default one
        (they are sparse there), so those count as present for 4.25.
        """
        entry = self.entry
        if entry is None:
            return
        default_source = self._default_font_source()
        default_keys = self._own_keys(default_source)
        seen: set[tuple] = set()
        for source in entry.sources:
            if self._cancel_requested():
                return
            layer_name = source.resolve_layer_name(source.master_layer_name())
            key = (self._resolve_path(getattr(source, "path", None)), layer_name)
            if key in seen:
                continue
            seen.add(key)
            layer, _keys = self._own_layer(source)
            if layer is None:  # pragma: no cover - a missing layer is 2.x's finding
                continue
            yield from component_findings(
                layer,
                source_name=self._designspace_name(source),
                layer_name=layer_name,
                location=self._label(source),
                glyphs=glyph_names,
                fallback=() if source is default_source else default_keys,
            )

    def _slices(self) -> list[tuple[dict, object, list, list]]:
        """The designspace split into interpolable parts, with their sources.

        A discrete axis does not interpolate: each of its values is a separate
        space with its own default and its own extremes, so every rule here is
        a rule about one slice. When the registry has already split the
        document this yields that one slice back unchanged.
        """
        from fontTools.designspaceLib.split import splitInterpolable

        entry = self.entry
        try:
            splits = list(splitInterpolable(self.doc))
        except Exception as exc:  # pragma: no cover - malformed document
            logger.debug(f"splitInterpolable failed: {exc}")
            return [({}, self.doc, list(entry.sources), [])]

        slices = []
        for discrete_loc, sub_doc in splits:
            # Descriptor <-> master is matched once per slice, not once per
            # glyph: the match resolves paths, and doing it inside the glyph
            # loop cost a filesystem call per glyph per master per master.
            pairs = []
            sources = []
            for descriptor in sub_doc.sources:
                matched = self._match_source(descriptor, entry.sources)
                if matched is None or matched in sources:
                    continue
                sources.append(matched)
                pairs.append((descriptor, matched))
            if sources:
                slices.append((discrete_loc, sub_doc, sources, pairs))
        return slices or [({}, self.doc, list(entry.sources), [])]

    def _slice_model(self, sub_doc, pairs):
        """varLib's model of one slice, or None when it cannot be built.

        Returns ``(axes, supports, masters, locations, model)``: the
        continuous axes, {axis name: (minimum, default, maximum)} in design
        space, the masters in document order (varLib's), their normalized
        locations through the axis maps, and a VariationModel over them.
        """
        from fontTools.varLib import models

        axes = [axis for axis in sub_doc.axes if not hasattr(axis, "values")]
        supports = {
            axis.name: tuple(
                axis.map_forward(v) for v in (axis.minimum, axis.default, axis.maximum)
            )
            for axis in axes
        }
        masters = [source for _descriptor, source in pairs]
        try:
            locations = [
                models.normalizeLocation(descriptor.getFullDesignLocation(sub_doc), supports)
                for descriptor, _source in pairs
            ]
            model = models.VariationModel(locations, axisOrder=[axis.name for axis in axes])
        except Exception as exc:  # duplicate locations and the like: 2.x reports them
            logger.debug(f"no variation model for this slice: {exc}")
            return None
        return axes, supports, masters, locations, model

    def _check_composite_widths(self, glyph_names: set[str] | None) -> Iterator[CheckResult]:
        """4.36 per slice: a composite out of step with its base's width in a
        sparse master (`checkers/widths.py`)."""
        from .widths import CompositeWidths

        if self.entry is None or len(self.entry.sources) < 2:
            return
        for _discrete_loc, sub_doc, sources, pairs in self._slices():
            if len(sources) < 2 or not pairs:
                continue
            default_source = self._default_font_source(sub_doc, sources)
            if default_source is None:
                continue
            yield from CompositeWidths(self, sub_doc, pairs, default_source).run(glyph_names)

    def _check_slices(self, glyph_names: set[str] | None) -> Iterator[CheckResult]:
        """Run the per-glyph rules over every interpolable slice."""
        entry = self.entry
        if entry is None:
            logger.debug("GlyphsChecker requires DesignSpaceEntry with loaded fonts")
            return

        if len(entry.sources) < 2:
            return  # Nothing to compare

        for _discrete_loc, sub_doc, sources, pairs in self._slices():
            if len(sources) < 2:
                continue

            default_source = self._default_font_source(sub_doc, sources)
            if default_source is None:
                logger.warning("Could not find default font")
                continue

            present_by_glyph: dict[str, list] = {}
            for source in sources:
                for name in self._own_keys(source):
                    present_by_glyph.setdefault(name, []).append(source)

            if glyph_names is not None:
                present_by_glyph = {
                    name: srcs for name, srcs in present_by_glyph.items() if name in glyph_names
                }

            glyphs_to_check = []
            for glyph_name, present_in in sorted(present_by_glyph.items()):
                if self._cancel_requested():
                    return
                if default_source not in present_in:
                    yield self._missing_in_default_result(glyph_name, present_in, default_source)
                    continue
                outline_in, skipped = self._outline_masters(glyph_name, present_in, default_source)
                yield from self._skipped_outline_results(glyph_name, outline_in, skipped)
                yield from self._check_axis_coverage(glyph_name, sub_doc, pairs, outline_in)
                glyphs_to_check.append((glyph_name, outline_in))

            # Check glyphs sequentially (ThreadPoolExecutor doesn't help due to GIL)
            total_glyphs = len(glyphs_to_check)
            report_interval = max(1, total_glyphs // 100)  # Report every 1%

            for i, (glyph_name, outline_in) in enumerate(glyphs_to_check):
                if self._cancel_requested():
                    return
                try:
                    yield from self._check_glyph(glyph_name, outline_in, default_source)
                except Exception as e:
                    logger.warning(f"Error checking glyph {glyph_name}: {e}")

                # Report progress
                if self._on_glyph_progress and (i % report_interval == 0 or i == total_glyphs - 1):
                    self._on_glyph_progress(i + 1, total_glyphs)

    def _missing_in_default_result(self, glyph_name, present_in, default_source) -> CheckResult:
        """4.7: the glyph exists somewhere but not in the default master.

        varLib copies the default master and builds variations on top of it, so
        a glyph the default does not have is simply absent from the compiled
        font -- silently, however many other masters draw it.
        """
        present_names = [self._label(s) for s in present_in]
        missing_name = self._label(default_source)

        if len(present_names) <= 2:
            location = f"exists in {', '.join(n.replace('.ufo', '') for n in present_names)}"
        else:
            location = f"exists in {len(present_names)} sources"

        return self._make_result(
            code=DEFAULT_GLYPH_EMPTY,
            description=f"missing in default, exists in {len(present_names)} sources",
            glyph_name=glyph_name,
            location=location,
            is_structural=True,
            details=(
                f"Glyph '{glyph_name}' exists in {', '.join(present_names[:3])} but not in the "
                f"default source ({missing_name}); it will be dropped from the variable font"
            ),
            problem_type=GlyphProblemType.MISSING_GLYPH,
            raw_data={
                "glyphName": glyph_name,
                "locationType": "binary",
                "presentIn": present_names,
                "missingIn": [missing_name],
            },
        )

    def _check_axis_coverage(self, glyph_name, sub_doc, pairs, present_in) -> Iterator[CheckResult]:
        """4.11: the glyph does not reach as far along an axis as the space does.

        Missing from a master in the middle is fine -- varLib interpolates the
        glyph from the masters that have it. Missing from a master at the end
        of an axis is not: past the glyph's last master the variation dies away
        and the glyph falls back to the default master's shape, while its
        neighbours keep changing. Nothing in the build warns about it.

        A glyph drawn *only* in the default master is a different thing and is
        not reported: it does not vary at all, which is what `.notdef`, `.null`
        and composed-accent helpers are for. There is nothing to fall back to
        -- the shape it would revert to is the one it already has. Amstelvar's
        reference sources have 25 such glyphs, and reporting them once per
        axis end produced 150 findings that all meant "this glyph is static".
        """
        from ..axis_span import axis_span_gaps

        present_ids = {id(source) for source in present_in}
        all_descs = [descriptor for descriptor, _source in pairs]
        covering_descs = [d for d, source in pairs if id(source) in present_ids]
        if len(covering_descs) == len(all_descs):
            return  # every master draws it; nothing to span-check
        if len(covering_descs) < 2:
            # Drawn only in the default: it does not vary anywhere, which is
            # one fact about the glyph rather than one per axis end.
            yield self._static_glyph_result(glyph_name, pairs, present_in)
            return

        for gap in axis_span_gaps(sub_doc, all_descs, covering_descs):
            end = "maximum" if gap.side == "maximum" else "minimum"
            missing_in = [
                self._label(source) for _d, source in pairs if id(source) not in present_ids
            ]
            yield self._make_result(
                code=GLYPH_AXIS_SPAN_GAP,
                description=(
                    f"missing at {gap.axis} {end} ({gap.required:g}); "
                    f"reverts to the default shape past {gap.covered:g}"
                ),
                glyph_name=glyph_name,
                location=f"{gap.axis} {gap.covered:g} of {gap.required:g}",
                is_structural=True,
                details=(
                    f"Glyph '{glyph_name}' is drawn only up to {gap.axis}={gap.covered:g}, while "
                    f"the masters reach {gap.required:g}. Beyond its last master the glyph goes "
                    f"back to the default master's shape." + self._unopened_note(sub_doc, pairs)
                ),
                problem_type=GlyphProblemType.MISSING_GLYPH,
                raw_data={
                    "glyphName": glyph_name,
                    "locationType": "binary",
                    "axis": gap.axis,
                    "axisName": gap.axis,
                    "side": gap.side,
                    "required": gap.required,
                    "covered": gap.covered,
                    "missingIn": missing_in,
                },
            )

    def _component_order_result(self, glyph_name, component_orders) -> CheckResult:
        """4.19 for a glyph whose masters order the same components differently."""
        ranked = sorted(component_orders.items(), key=lambda item: -len(item[1]))
        groups = {f"order{i + 1}": sources for i, (_order, sources) in enumerate(ranked)}
        orders = {f"order{i + 1}": list(order) for i, (order, _sources) in enumerate(ranked)}
        shown = " vs ".join(", ".join(order) for order in orders.values())
        return self._make_result(
            code=COMPONENT_ORDER,
            description=f"components in a different order ({shown}): the masters do not interpolate",
            glyph_name=glyph_name,
            location=format_groups_location(groups),
            is_structural=False,
            severity=SEVERITY_STRUCTURAL,
            details=(
                f"Glyph '{glyph_name}' has the same components in every master, but not in "
                f"the same order: "
                + "; ".join(
                    f"{', '.join(order)} in {len(groups[key])} source(s)"
                    for key, order in orders.items()
                )
                + ". varLib matches components by position: a TrueType build skips the "
                "glyph's variations ('incompatible masters') and leaves it static, and a "
                "CFF2 build, which decomposes the components, pairs each one's contours "
                "with another's, so one component morphs into the other."
            ),
            problem_type=GlyphProblemType.COMPONENT_MISMATCH,
            raw_data={
                "glyphName": glyph_name,
                "locationType": "groups",
                "groups": groups,
                "orders": orders,
            },
        )

    def _line_curve_result(self, glyph_name, reference, segments) -> CheckResult:
        """4.34 for a glyph whose masters differ only in lines drawn as curves."""
        lines = list(dict.fromkeys(name for seg in segments for name in seg["lineIn"]))
        shown = ", ".join(name.replace(".ufo", "") for name in lines[:2])
        location = f"line in {shown}" if len(lines) <= 2 else f"line in {len(lines)} sources"
        if len(segments) == 1:
            (seg,) = segments
            what = (
                f"contour {seg['contour']}, the segment ending at point {seg['point']}, is a "
                f"line in {_names(seg['lineIn'])} and a curve in {_names(seg['curveIn'])}"
            )
            description = (
                f"contour {seg['contour']}, point {seg['point']}: a line in "
                f"{len(seg['lineIn'])} source(s), a curve in {len(seg['curveIn'])}: the masters "
                f"do not interpolate"
            )
        else:
            what = f"{len(segments)} segments are lines in some masters and curves in others"
            description = f"{what}: the masters do not interpolate"
        return self._make_result(
            code=LINE_CURVE_MISMATCH,
            description=description,
            glyph_name=glyph_name,
            location=location,
            is_structural=False,
            severity=SEVERITY_STRUCTURAL,
            details=(
                f"In glyph '{glyph_name}', {what}; nothing else differs. A line has no "
                f"off-curve points and a curve has some, so the masters do not match: a "
                f"variable TrueType build stops (cu2qu: 'incompatible glyphs') and so does a "
                f"CFF2 build (the point types differ). Drawn as a curve with its off-curve "
                f"points on the line, at 1/3 and 2/3 of the way (k points at i/(k+1)), the "
                f"line keeps its shape and the masters interpolate."
            ),
            problem_type=GlyphProblemType.CURVE_TYPE_MISMATCH,
            raw_data={"glyphName": glyph_name, "reference": reference, "segments": segments},
        )

    @staticmethod
    def _unopened_note(sub_doc, pairs) -> str:
        """Say so when the span was measured without some of the masters.

        A master that could not be opened (2.1) takes no part here, so the
        extent a glyph has to reach is the extent of the masters that did open.
        """
        unopened = len(sub_doc.sources) - len(pairs)
        if unopened <= 0:
            return ""
        return (
            f" {unopened} master(s) of this designspace could not be opened; the span is "
            f"measured without them."
        )

    def _static_glyph_result(self, glyph_name, pairs, present_in) -> CheckResult:
        """4.13: the glyph is drawn only in the default master.

        It will be the same shape at every location, while everything around
        it changes. For `.notdef`, `.null` or a composed-accent helper that is
        exactly right; for a letter it means somebody drew it once and moved
        on. The checks cannot tell those apart, so this is information rather
        than a fault -- but it is reported, because the second case looks like
        nothing at all until the variable font is used.
        """
        drawn_in = self._label(present_in[0]) if present_in else ""
        return self._make_result(
            code=GLYPH_STATIC,
            description="drawn only in the default master: it will not vary",
            glyph_name=glyph_name,
            location=drawn_in.replace(".ufo", ""),
            is_structural=False,
            details=(
                f"Glyph '{glyph_name}' exists in {drawn_in} and in none of the other "
                f"{max(len(pairs) - 1, 0)} masters, so it keeps that shape everywhere in the "
                f"space. Intentional for .notdef and helper glyphs; an oversight for anything "
                f"meant to be drawn."
            ),
            problem_type=GlyphProblemType.MISSING_GLYPH,
            raw_data={"glyphName": glyph_name, "locationType": "binary", "presentIn": [drawn_in]},
        )

    @staticmethod
    def _has_outline(glyph) -> bool:
        """Contours or components: what a compiled glyph has a non-zero count of."""
        return glyph is not None and (len(glyph.contours) > 0 or bool(glyph.components))

    def _outline_masters(self, glyph_name, present_in, default_source) -> tuple[list, list]:
        """Split the masters that have a glyph into those whose outline counts and the rest.

        varLib reads an empty glyph in a non-default master as *missing* from
        that master when the default draws it (`varLib._add_gvar`): the outline
        interpolates across the master as if the glyph were not there. So those
        masters take no part in the outline checks -- comparing their empty
        outline with a drawn one reported an incompatibility the build never
        sees -- and they leave a gap for 4.11 like a missing glyph does.

        When the default itself is empty nothing is skipped, and 4.12 below
        reports the mismatch as it is.
        """
        if not self._has_outline(self._own_glyph(default_source, glyph_name)):
            return present_in, []
        outline_in, skipped = [], []
        for source in present_in:
            if source is default_source or self._has_outline(self._own_glyph(source, glyph_name)):
                outline_in.append(source)
            else:
                skipped.append(source)
        return outline_in, skipped

    def _skipped_outline_results(self, glyph_name, drawn, skipped) -> Iterator[CheckResult]:
        """4.12 for a master whose empty glyph varLib leaves out of the outline.

        Only the outline is left out. The advance width is read from `hmtx`,
        where an empty glyph is an ordinary glyph, so it still takes part in
        HVAR (only a width of 0xFFFF opts out). Built: a square in the default,
        empty with advance 800 in the other master -- no gvar delta, a +300
        HVAR delta. The glyph keeps its shape and its spacing moves.
        """
        for source in skipped:
            glyph = self._own_glyph(source, glyph_name)
            width = getattr(glyph, "width", None)
            label = self._label(source)
            yield self._make_result(
                code=GLYPH_EMPTY_IN_SOURCE,
                description=(
                    f"empty here: the outline skips this master, the advance width "
                    f"{_width(width)} does not"
                ),
                glyph_name=glyph_name,
                location=label.replace(".ufo", ""),
                is_structural=False,
                details=(
                    f"Glyph '{glyph_name}' has no contours and no components in {label}, but "
                    f"the default master draws it. varLib treats the empty outline as missing "
                    f"and interpolates the shape across this master, while the advance width "
                    f"{_width(width)} still interpolates as a master value. Remove the glyph "
                    f"from this master, or draw it."
                ),
                problem_type=GlyphProblemType.EMPTY_GLYPH,
                raw_data={
                    "glyphName": glyph_name,
                    "locationType": "binary",
                    "presentIn": [self._label(s) for s in drawn],
                    "missingIn": [label],
                    "width": width,
                },
            )

    def _empty_glyph_results(self, glyph_name, drawn, empty) -> Iterator[CheckResult]:
        """4.12: the default leaves the glyph empty, and other masters draw it.

        A glyph empty everywhere is an ordinary spacing glyph. When the default
        is empty, varLib does not skip anything (see `_outline_masters`): the
        empty and the drawn outlines cannot be matched, so varLib leaves the
        glyph without variations ("incompatible masters; skipping").

        Takes the two lists from the caller's own pass over the sources --
        fetching every glyph a second time just to look at it is the kind of
        thing that makes an 84-master designspace crawl.
        """
        if not empty or not drawn:
            return

        empty_names = [self._label(s) for s in empty]
        for source in empty:
            yield self._make_result(
                code=GLYPH_EMPTY_IN_SOURCE,
                description=f"empty here, drawn in {len(drawn)} sources: the glyph will not vary",
                glyph_name=glyph_name,
                location=self._label(source).replace(".ufo", ""),
                is_structural=False,
                details=(
                    f"Glyph '{glyph_name}' has no contours and no components in "
                    f"{self._label(source)}, but is drawn in "
                    f"{', '.join(self._label(s) for s in drawn[:3])}. With an empty default "
                    f"varLib cannot match the outlines and leaves the glyph static."
                ),
                problem_type=GlyphProblemType.EMPTY_GLYPH,
                raw_data={
                    "glyphName": glyph_name,
                    "locationType": "binary",
                    "presentIn": [self._label(s) for s in drawn],
                    "missingIn": empty_names,
                },
            )

    def _check_glyph(self, glyph_name: str, sources=None, default_source=None) -> list[CheckResult]:
        """
        Check a single glyph across the sources that draw it.

        Uses DigestPointStructurePen for precise structure comparison,
        matching designspaceProblems logic.

        Args:
            glyph_name: Glyph to compare.
            sources: The masters to compare, defaulting to every loaded one.
                Callers pass one interpolable slice at a time.
            default_source: The slice's default master, the reference that a
                contour's start point and direction are read against.
        """
        entry = self.entry
        if entry is None:
            return []
        if sources is None:
            sources = entry.sources

        results = []

        # Collect digest patterns, contour counts, components, anchors, unicodes
        # Store source names for each value to enable location display
        patterns: dict[tuple, list[str]] = defaultdict(list)  # digest -> [source_names]
        contour_count_sources: dict[int, list[str]] = defaultdict(list)  # count -> [sources]
        component_sources: dict[str, list[str]] = defaultdict(list)  # base_glyph -> [sources]
        anchor_sources: dict[str, list[str]] = defaultdict(list)  # anchor_name -> [sources]
        unicode_sources: dict[tuple, list[str]] = defaultdict(list)  # unicodes -> [sources]
        component_orders: dict[tuple, list[str]] = defaultdict(list)  # base names -> [sources]
        unordered_patterns: set[tuple] = set()  # (contours digest, sorted base names)
        contour_stats: dict[tuple, list[dict]] = {}
        contour_directions: list[tuple[str, tuple]] = []  # (source_name, directions)
        all_source_names: list[str] = []  # Track all sources that have this glyph
        drawn_sources: list = []  # 4.12: sources with an outline ...
        empty_sources: list = []  # ... and sources that leave the glyph empty

        num_sources = 0
        outlines: dict[str, _Outline] = {}  # source label -> its outline
        master_outlines: list[tuple] = []  # (source, outline), for 4.38
        reference = None  # the default master's label, when it draws the glyph

        for source in sources:
            # A layer master draws from its own layer; reading the UFO's
            # default layer would compare one master with another's outline.
            glyph = self._own_glyph(source, glyph_name)
            if glyph is None:
                continue

            num_sources += 1
            source_name = self._label(source)
            all_source_names.append(source_name)

            outline = _Outline(glyph)
            outlines[source_name] = outline
            master_outlines.append((source, outline))
            if source is default_source:
                reference = source_name
            if not outline.contours and not outline.components:
                empty_sources.append(source)
            else:
                drawn_sources.append(source)

            # Get digest using DigestPointStructurePen
            digest = outline.digest()

            # Collect pattern with source names
            patterns[digest].append(source_name)

            # The same structure with component order left out, so that 4.19
            # can tell an order-only difference from a real one.
            base_names = tuple(base for base, _transformation in outline.components)
            unordered_patterns.add((outline.digest(contours_only=True), tuple(sorted(base_names))))
            if outline.contours or base_names:
                component_orders[base_names].append(source_name)

            # Count contours from the glyph, not from the digest: the
            # digest's shape is fontPens' business and it changed under us.
            contour_count = len(outline.contours)
            contour_count_sources[contour_count].append(source_name)

            # Collect components with sources
            for base in base_names:
                component_sources[base].append(source_name)

            # Collect anchors with sources
            for anchor in glyph.anchors:
                if hasattr(anchor, "name") and anchor.name:
                    anchor_sources[anchor.name].append(source_name)

            # Collect unicodes with sources. A layer master is compiled
            # without a cmap (ufo2ft's SPARSE_*_MASTER_TABLES) and varLib takes
            # the cmap from the default master, so a layer glyph's unicodes
            # never reach the font; editors leave them empty. Comparing them
            # would report every layer glyph.
            if not self._is_layer_source(source):
                unis = tuple(sorted(glyph.unicodes)) if glyph.unicodes else ()
                unicode_sources[unis].append(source_name)

            # Parse contour stats for detailed checks (only if needed)
            if digest not in contour_stats:
                contour_stats[digest] = outline.contour_stats()

            # Collect contour directions
            directions = tuple(_direction(points) for points in outline.contours)
            contour_directions.append((source_name, directions))

        if num_sources == 0:
            return results

        # 4.0: Different number of contours
        if len(contour_count_sources) > 1:
            # Build groups dict with string keys for display
            groups = {f"{cnt}": sources for cnt, sources in contour_count_sources.items()}
            location = format_groups_location(groups)

            # Build details
            counts_detail = ", ".join(
                f"{cnt} contours ({len(sources)}x)"
                for cnt, sources in sorted(contour_count_sources.items())
            )
            results.append(
                self._make_result(
                    code=DIFFERENT_CONTOUR_COUNT,
                    description=f"different contour count: {counts_detail}",
                    glyph_name=glyph_name,
                    location=location,
                    is_structural=False,
                    severity=SEVERITY_STRUCTURAL,
                    details=f"Glyph '{glyph_name}' has different contour counts across sources: {counts_detail}."
                    + INCOMPATIBLE_CONSEQUENCE,
                    problem_type=GlyphProblemType.INCOMPATIBLE_GLYPH,
                    raw_data={
                        "glyphName": glyph_name,
                        "locationType": "groups",
                        "groups": {str(k): v for k, v in contour_count_sources.items()},
                    },
                )
            )

        # 4.1: Different components. A base used twice in one master lists
        # that master twice, which must not make up for a master without it.
        for base_glyph, present_in in component_sources.items():
            present_in = list(dict.fromkeys(present_in))
            if len(present_in) < num_sources:
                # Find sources missing this component
                missing_in = [s for s in all_source_names if s not in present_in]
                location = format_binary_location(present_in, missing_in)

                results.append(
                    self._make_result(
                        code=DIFFERENT_COMPONENTS,
                        description=f"component '{base_glyph}' missing in some sources",
                        glyph_name=glyph_name,
                        location=location,
                        is_structural=False,
                        severity=SEVERITY_STRUCTURAL,
                        details=f"Glyph '{glyph_name}' uses component '{base_glyph}' in {len(present_in)} sources, but expected in all {num_sources}."
                        + COMPONENTS_CONSEQUENCE,
                        problem_type=GlyphProblemType.COMPONENT_MISMATCH,
                        raw_data={
                            "glyphName": glyph_name,
                            "baseGlyph": base_glyph,
                            "locationType": "binary",
                            "presentIn": present_in,
                            "missingIn": missing_in,
                        },
                    )
                )

        # 4.2: Different anchors
        for anchor_name, present_in in anchor_sources.items():
            if len(present_in) < num_sources:
                # Find sources missing this anchor
                missing_in = [s for s in all_source_names if s not in present_in]
                location = format_binary_location(present_in, missing_in)

                results.append(
                    self._make_result(
                        code=DIFFERENT_ANCHORS,
                        description=f"anchor '{anchor_name}' missing in {len(missing_in)} sources",
                        glyph_name=glyph_name,
                        location=location,
                        is_structural=False,
                        details=f"Glyph '{glyph_name}' has anchor '{anchor_name}' in {len(present_in)}/{num_sources} sources",
                        problem_type=GlyphProblemType.DIFFERENT_ANCHORS,
                        anchor_differences=[
                            AnchorDifference(
                                anchor_name=anchor_name,
                                present_in=present_in,
                                missing_in=missing_in,
                            )
                        ],
                        raw_data={
                            "glyphName": glyph_name,
                            "anchorName": anchor_name,
                            "locationType": "binary",
                            "presentIn": present_in,
                            "missingIn": missing_in,
                        },
                    )
                )

        # 4.19: the same components in a different order. varLib pairs the
        # components of a composite by index, so the masters do not match.
        order_differs = len(component_orders) > 1 and (
            len({tuple(sorted(Counter(order).items())) for order in component_orders}) == 1
        )
        if order_differs:
            results.append(self._component_order_result(glyph_name, component_orders))

        # 4.9: Incompatible glyph + detailed checks (4.3, 4.4, 4.5). When the
        # order of the components is all that differs, 4.19 has said it; when
        # lines against curves are all, 4.34 says it, naming the segments.
        order_only = order_differs and len(unordered_patterns) == 1
        line_curve = None
        if len(patterns) > 1 and not order_only and reference is not None:
            line_curve = line_curve_segments(
                {name: outline.contours for name, outline in outlines.items()},
                {
                    name: tuple(base for base, _t in outline.components)
                    for name, outline in outlines.items()
                },
                reference,
            )
            if line_curve is not None:
                results.append(self._line_curve_result(glyph_name, reference, line_curve))
        if len(patterns) > 1 and not order_only and line_curve is None:
            hints = self._realign_hints(outlines, reference)
            # Build groups with pattern labels (pattern1, pattern2, etc.)
            pattern_groups = {
                f"pattern{i + 1}": sources
                for i, (_, sources) in enumerate(sorted(patterns.items(), key=lambda x: -len(x[1])))
            }
            location = format_groups_location(pattern_groups)

            # Build details about which sources have which pattern
            pattern_info = []
            for _pattern, sources in patterns.items():
                if len(sources) <= 3:
                    pattern_info.append(f"{len(sources)} sources: {', '.join(sources)}")
                else:
                    pattern_info.append(
                        f"{len(sources)} sources: {sources[0]}, ... +{len(sources) - 1} more"
                    )
            details = (
                f"Glyph '{glyph_name}' has {len(patterns)} different structures: "
                + "; ".join(pattern_info)
            )

            results.append(
                self._make_result(
                    code=INCOMPATIBLE_GLYPH,
                    description=f"incompatible: {len(patterns)} different structures",
                    glyph_name=glyph_name,
                    location=location,
                    is_structural=False,
                    severity=SEVERITY_STRUCTURAL,
                    details=details
                    + "."
                    + INCOMPATIBLE_CONSEQUENCE
                    + (_realign_text_all(hints, reference) if hints else ""),
                    problem_type=GlyphProblemType.INCOMPATIBLE_GLYPH,
                    raw_data={
                        "glyphName": glyph_name,
                        "locationType": "groups",
                        "groups": pattern_groups,
                        **(
                            {
                                "reference": reference,
                                "realign": {
                                    name: [
                                        {"contour": ci, **_hint(alignment)}
                                        for ci, alignment in sorted(by_contour.items())
                                    ]
                                    for name, by_contour in hints.items()
                                },
                            }
                            if hints
                            else {}
                        ),
                    },
                )
            )

            # Detailed checks: collect groups per contour for on-curves, off-curves, types
            # Collect per-contour stats with sources
            on_curves_by_contour: dict[int, dict[int, list[str]]] = defaultdict(
                lambda: defaultdict(list)
            )
            off_curves_by_contour: dict[int, dict[int, list[str]]] = defaultdict(
                lambda: defaultdict(list)
            )
            types_by_contour: dict[int, dict[tuple, list[str]]] = defaultdict(
                lambda: defaultdict(list)
            )

            for pattern, sources in patterns.items():
                stats = contour_stats.get(pattern, [])
                for ci, cs in enumerate(stats):
                    on_curves_by_contour[ci][cs["on_curves"]].extend(sources)
                    off_curves_by_contour[ci][cs["off_curves"]].extend(sources)
                    types_by_contour[ci][cs["types"]].extend(sources)

            # 4.3: Different on-curves per contour
            for ci, groups in on_curves_by_contour.items():
                if len(groups) > 1:
                    str_groups = {str(k): v for k, v in groups.items()}
                    loc = format_groups_location(str_groups)
                    counts_str = " vs ".join(f"{k}" for k in sorted(groups.keys()))
                    results.append(
                        self._make_result(
                            code=DIFFERENT_ON_CURVES,
                            description=f"contour {ci}: {counts_str} on-curves",
                            glyph_name=glyph_name,
                            location=loc,
                            is_structural=False,
                            severity=SEVERITY_STRUCTURAL,
                            details=f"Glyph '{glyph_name}' contour {ci} has different on-curve point counts."
                            + INCOMPATIBLE_CONSEQUENCE,
                            problem_type=GlyphProblemType.INCOMPATIBLE_GLYPH,
                            raw_data={
                                "glyphName": glyph_name,
                                "contourIndex": ci,
                                "locationType": "groups",
                                "groups": str_groups,
                            },
                        )
                    )

            # 4.4: Different off-curves per contour
            for ci, groups in off_curves_by_contour.items():
                if len(groups) > 1:
                    str_groups = {str(k): v for k, v in groups.items()}
                    loc = format_groups_location(str_groups)
                    counts_str = " vs ".join(f"{k}" for k in sorted(groups.keys()))
                    results.append(
                        self._make_result(
                            code=DIFFERENT_OFF_CURVES,
                            description=f"contour {ci}: {counts_str} off-curves",
                            glyph_name=glyph_name,
                            location=loc,
                            is_structural=False,
                            severity=SEVERITY_STRUCTURAL,
                            details=f"Glyph '{glyph_name}' contour {ci} has different off-curve point counts."
                            + INCOMPATIBLE_CONSEQUENCE,
                            problem_type=GlyphProblemType.INCOMPATIBLE_GLYPH,
                            raw_data={
                                "glyphName": glyph_name,
                                "contourIndex": ci,
                                "locationType": "groups",
                                "groups": str_groups,
                            },
                        )
                    )

            # 4.5: Wrong curve type per contour
            for ci, groups in types_by_contour.items():
                if len(groups) > 1:
                    # Use simple labels for type groups
                    str_groups = {f"type{i + 1}": v for i, (_, v) in enumerate(groups.items())}
                    loc = format_groups_location(str_groups)
                    raw = {
                        "glyphName": glyph_name,
                        "contourIndex": ci,
                        "locationType": "groups",
                        "groups": str_groups,
                    }
                    details = (
                        f"Glyph '{glyph_name}' contour {ci} has different curve types."
                        + INCOMPATIBLE_CONSEQUENCE
                    )
                    contour_hints = {
                        name: _hint(by_contour[ci])
                        for name, by_contour in hints.items()
                        if ci in by_contour
                    }
                    if contour_hints:
                        raw["reference"] = reference
                        raw["realign"] = contour_hints
                        details += _realign_text(contour_hints, reference, ci)
                    results.append(
                        self._make_result(
                            code=WRONG_CURVE_TYPE,
                            description=f"contour {ci}: curve type mismatch",
                            glyph_name=glyph_name,
                            location=loc,
                            is_structural=False,
                            severity=SEVERITY_STRUCTURAL,
                            details=details,
                            problem_type=GlyphProblemType.CURVE_TYPE_MISMATCH,
                            raw_data=raw,
                        )
                    )

        # 4.8: Wrong contour direction - group by direction per contour.
        # The sign of a contour's area is only a first guess: a contour that
        # overlaps itself, running one way in some parts and the other way
        # in others, has no single direction, and when the parts nearly
        # cancel the sign is noise. Where the default master draws the same
        # point structure, the guess is checked by lining the points up: a
        # contour counts as reversed only when it reads best backwards.
        if len(contour_directions) > 1:
            dir_names = {1: "CCW", -1: "CW", 0: "flat"}
            ref_dirs = dict(contour_directions).get(reference) if reference else None

            # Collect direction groups per contour
            direction_by_contour: dict[int, dict[int, list[str]]] = defaultdict(
                lambda: defaultdict(list)
            )
            realign_by_contour: dict[int, dict[str, dict]] = defaultdict(dict)
            for source_name, dirs in contour_directions:
                for ci, d in enumerate(dirs):
                    if d == 0:  # Skip flat contours
                        continue
                    if ref_dirs is not None and ci < len(ref_dirs) and ref_dirs[ci] not in (0, d):
                        alignment = self._alignment(outlines, reference, source_name, ci)
                        if alignment is not None:
                            if not alignment.reversed:
                                d = ref_dirs[ci]  # it only looked reversed
                            else:
                                realign_by_contour[ci][source_name] = {
                                    "proposedStart": alignment.start,
                                    "reversed": True,
                                }
                    direction_by_contour[ci][d].append(source_name)

            for ci, groups in direction_by_contour.items():
                if len(groups) > 1:
                    str_groups = {dir_names.get(k, "?"): v for k, v in groups.items()}
                    loc = format_groups_location(str_groups)
                    dir_strs = " vs ".join(dir_names.get(k, "?") for k in sorted(groups.keys()))
                    raw = {
                        "glyphName": glyph_name,
                        "contourIndex": ci,
                        "locationType": "groups",
                        "groups": str_groups,
                    }
                    if realign_by_contour.get(ci):
                        raw["reference"] = reference
                        raw["realign"] = realign_by_contour[ci]

                    results.append(
                        self._make_result(
                            code=WRONG_CONTOUR_DIRECTION,
                            description=f"contour {ci}: {dir_strs}",
                            glyph_name=glyph_name,
                            location=loc,
                            is_structural=False,
                            details=f"Glyph '{glyph_name}' contour {ci} has different directions across sources",
                            problem_type=GlyphProblemType.CONTOUR_DIRECTION,
                            raw_data=raw,
                        )
                    )

        # 4.10: Different unicodes
        if len(unicode_sources) > 1:
            # Build groups with unicode labels
            groups = {}
            for unis, sources in unicode_sources.items():
                if unis:
                    label = ", ".join(f"U+{u:04X}" for u in unis)
                else:
                    label = "(none)"
                groups[label] = sources

            location = format_groups_location(groups)

            # Format details
            uni_strs = list(groups.keys())
            details = f"Glyph '{glyph_name}' has different unicode values: {' vs '.join(uni_strs)}"

            results.append(
                self._make_result(
                    code=DIFFERENT_UNICODES,
                    description=f"unicode mismatch: {len(unicode_sources)} different values",
                    glyph_name=glyph_name,
                    location=location,
                    is_structural=False,
                    details=details,
                    problem_type=GlyphProblemType.DIFFERENT_UNICODES,
                    raw_data={
                        "glyphName": glyph_name,
                        "locationType": "groups",
                        "groups": groups,
                    },
                )
            )

        results.extend(self._empty_glyph_results(glyph_name, drawn_sources, empty_sources))

        bent = bent_smooth_result(self, glyph_name, master_outlines)
        if bent is not None:
            results.append(bent)

        return results

    @classmethod
    def _realign_hints(cls, outlines, reference) -> dict[str, dict[int, object]]:
        """Contours whose structure differs from the reference's only by where
        they start or which way they run: master label -> contour -> Alignment.
        """
        if reference is None or reference not in outlines:
            return {}
        ref = outlines[reference]
        hints: dict[str, dict[int, object]] = {}
        for name, outline in outlines.items():
            if name == reference:
                continue
            for ci, points in enumerate(outline.contours):
                if ci >= len(ref.contours):
                    break
                ref_points = ref.contours[ci]
                if [p[2] for p in points] == [p[2] for p in ref_points]:
                    continue  # same structure: 4.15's business, not 4.5's
                alignment = cls._alignment(outlines, reference, name, ci)
                if alignment is not None and not alignment.is_identity:
                    hints.setdefault(name, {})[ci] = alignment
        return hints

    @staticmethod
    def _alignment(outlines, reference, source_name, ci):
        """How contour `ci` of a master reads best against the reference master.

        None when either contour is missing or open, or no reading of the
        master's contour has the reference's point types.
        """
        if reference is None or source_name == reference:
            return None
        ref = outlines.get(reference)
        target = outlines.get(source_name)
        if ref is None or target is None:
            return None
        if ci >= len(ref.contours) or ci >= len(target.contours):
            return None
        ref_points, target_points = ref.contours[ci], target.contours[ci]
        if not (_is_closed(ref_points) and _is_closed(target_points)):
            return None
        return align_contour(ref_points, target_points)

    def _find_default_font(self):
        """The default master's font, matched by path *and* layer.

        Kept as a thin wrapper over the shared source lookup: a font alone
        cannot say which layer of a shared UFO it came from, so callers that
        need the master itself use ``_default_font_source``.
        """
        source = self._default_font_source()
        return source.font if source is not None else None

    @staticmethod
    def _get_contour_direction(contour) -> int:
        """
        Calculate contour direction using signed area (shoelace formula).

        Returns 1 for counter-clockwise, -1 for clockwise, 0 for degenerate.
        """
        points = [(p.x, p.y) for p in contour.points if p.type is not None]
        n = len(points)
        if n < 3:
            return 0

        area = 0
        for i in range(n):
            j = (i + 1) % n
            area += points[i][0] * points[j][1]
            area -= points[j][0] * points[i][1]

        if area > 0:
            return 1
        elif area < 0:
            return -1
        return 0


def _names(labels: list[str]) -> str:
    """Up to three master labels, then a count."""
    names = [label.replace(".ufo", "") for label in labels]
    if len(names) <= 3:
        return ", ".join(names)
    return f"{', '.join(names[:2])} and {len(names) - 2} more"


def _width(value) -> str:
    """An advance width as it would be written."""
    if value is None:
        return "?"
    return str(int(value)) if float(value).is_integer() else f"{value:g}"
