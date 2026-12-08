# Copyright 2026 Alexander Lubovenko
# Licensed under the Apache License, Version 2.0

"""
4.34: a segment that is a line in some masters and a curve in others.

Built with ufo2ft 3.9 (two masters, a square whose right side is a line in
one and a cubic or a quadratic curve in the other): the variable TrueType
build stops in cu2qu ("fonts contains incompatible glyphs"), the CFF2 build
on the point type (VarLibCFFPointTypeMergeError). With the line drawn as a
curve whose off-curve points lie on it at i/(k+1), both build, keep the
default master's outline and interpolate the segment.

The finding replaces 4.4/4.5/4.9 only when lines against curves are all that
differs, and the contours pair as drawn: the same order, start and direction.
"""

from designspace_lint import lint
from designspace_lint.checkers.glyphs import (
    DIFFERENT_OFF_CURVES,
    INCOMPATIBLE_GLYPH,
    LINE_CURVE_MISMATCH,
    WRONG_CURVE_TYPE,
    GlyphsChecker,
)
from designspace_lint.model import SEVERITY_STRUCTURAL, effective_severity
from fakes import FakeGlyph, FakePoint, build_designspace

COMPATIBILITY = {DIFFERENT_OFF_CURVES, WRONG_CURVE_TYPE, INCOMPATIBLE_GLYPH, LINE_CURVE_MISMATCH}
WEIGHT = {"name": "Weight", "tag": "wght", "minimum": 0, "default": 0, "maximum": 100}
LIGHT, REGULAR, BOLD = "Light.ufo (Light)", "Regular.ufo (Regular)", "Bold.ufo (Bold)"


def L(x, y):
    return FakePoint(x, y, "line")


def O(x, y):  # noqa: E743 - an off-curve point, as the other one-letter point makers
    return FakePoint(x, y, "offcurve")


def C(x, y):
    return FakePoint(x, y, "curve")


def Q(x, y):
    return FakePoint(x, y, "qcurve")


# Counter-clockwise; the right side, ending at point 2, is the one that bends.
SQUARE = [L(0, 0), L(400, 0), L(400, 400), L(0, 400)]
BULGE = [L(0, 0), L(400, 0), O(480, 130), O(480, 270), C(400, 400), L(0, 400)]


def _findings(*masters, axes=(WEIGHT,), glyph="a"):
    """Category 4 compatibility findings for masters given as (name, location, contours)."""
    entry = build_designspace(
        axes=list(axes),
        sources=[
            {"name": name, "location": location, "glyphs": {glyph: FakeGlyph(glyph, **parts)}}
            for name, location, parts in masters
        ],
    )
    return [r for r in GlyphsChecker(entry=entry).check() if r.code in COMPATIBILITY]


def _two(light, bold):
    return _findings(
        ("Light", {"Weight": 0}, {"contours": light}),
        ("Bold", {"Weight": 100}, {"contours": bold}),
    )


def _only_line_curve(results):
    assert [r.code for r in results] == [LINE_CURVE_MISMATCH], [
        (r.code, r.description) for r in results
    ]
    return results[0]


def test_a_line_in_one_master_and_a_cubic_in_the_other():
    found = _only_line_curve(_two([SQUARE], [BULGE]))
    assert effective_severity(found) == SEVERITY_STRUCTURAL
    assert found.glyph_name == "a"
    assert found.raw_data == {
        "glyphName": "a",
        "reference": LIGHT,
        "segments": [
            {
                "contour": 0,
                "segment": 2,
                "point": 2,
                "lineIn": [LIGHT],
                "curveIn": [BOLD],
                "curveType": "curve",
                "offCurves": 2,
            }
        ],
    }
    assert "point 2" in found.description
    assert "stops" in found.details


def test_a_line_against_a_quadratic_curve():
    one = [L(0, 0), L(400, 0), O(480, 200), Q(400, 400), L(0, 400)]
    (segment,) = _only_line_curve(_two([SQUARE], [one])).raw_data["segments"]
    assert (segment["curveType"], segment["offCurves"]) == ("qcurve", 1)

    three = [L(0, 0), L(400, 0), O(470, 100), O(480, 200), O(470, 300), Q(400, 400), L(0, 400)]
    (segment,) = _only_line_curve(_two([SQUARE], [three])).raw_data["segments"]
    assert (segment["curveType"], segment["offCurves"]) == ("qcurve", 3)


def test_the_curve_in_the_default_and_the_line_elsewhere():
    (segment,) = _only_line_curve(_two([BULGE], [SQUARE])).raw_data["segments"]
    assert segment["lineIn"] == [BOLD]
    assert segment["curveIn"] == [LIGHT]
    # The reference's own index for the on-curve point that ends the segment.
    assert segment["point"] == 4


def test_the_reference_is_the_default_master_wherever_it_is_listed():
    axis = dict(WEIGHT, default=50)
    found = _only_line_curve(
        _findings(
            ("Light", {"Weight": 0}, {"contours": [SQUARE]}),
            ("Bold", {"Weight": 100}, {"contours": [BULGE]}),
            ("Regular", {"Weight": 50}, {"contours": [SQUARE]}),
            axes=[axis],
        )
    )
    assert found.raw_data["reference"] == REGULAR
    (segment,) = found.raw_data["segments"]
    assert segment["lineIn"] == [LIGHT, REGULAR]
    assert segment["curveIn"] == [BOLD]


def test_segments_in_several_contours_make_one_finding():
    counter = [L(100, 100), L(100, 300), L(300, 300), L(300, 100)]  # clockwise
    bent_counter = [L(100, 100), L(100, 300), O(170, 340), O(230, 340), C(300, 300), L(300, 100)]
    found = _only_line_curve(_two([SQUARE, counter], [BULGE, bent_counter]))
    segments = found.raw_data["segments"]
    assert [(s["contour"], s["segment"], s["point"]) for s in segments] == [(0, 2, 2), (1, 2, 2)]
    assert "2 segments" in found.description


def test_segments_are_counted_from_the_first_on_curve_point():
    # The reference starts with the off-curve points of the curve that closes
    # it: its first on-curve point, (0, 0), is its point 2, and it ends
    # segment 0 there as the square's (0, 0) does.
    closing_curve = [O(-80, 270), O(-80, 130), C(0, 0), L(400, 0), L(400, 400), L(0, 400)]
    (segment,) = _only_line_curve(_two([closing_curve], [SQUARE])).raw_data["segments"]
    assert (segment["segment"], segment["point"]) == (0, 2)
    assert segment["lineIn"] == [BOLD]


def test_an_open_contour_has_no_closing_segment():
    stroke = [FakePoint(0, 0, "move"), L(200, 0), L(400, 200)]
    bent = [FakePoint(0, 0, "move"), L(200, 0), O(300, 0), O(400, 100), C(400, 200)]
    (segment,) = _only_line_curve(_two([stroke], [bent])).raw_data["segments"]
    assert (segment["segment"], segment["point"]) == (2, 2)


def test_a_layer_master_is_compared_as_its_layer():
    entry = build_designspace(
        axes=[WEIGHT],
        sources=[
            {
                "name": "Light",
                "path": "/tmp/fake/Family.ufo",
                "location": {"Weight": 0},
                "glyphs": {"a": FakeGlyph("a", contours=[SQUARE])},
                "layers": {"bold": {"a": FakeGlyph("a", contours=[BULGE])}},
            },
            {
                "name": "Bold",
                "path": "/tmp/fake/Family.ufo",
                "location": {"Weight": 100},
                "layer_name": "bold",
            },
        ],
    )
    results = [r for r in GlyphsChecker(entry=entry).check() if r.code in COMPATIBILITY]
    (segment,) = _only_line_curve(results).raw_data["segments"]
    assert segment["lineIn"] != segment["curveIn"]


def test_a_discrete_slice_says_where_it_came_from(tmp_path):
    entry = build_designspace(
        axes=[WEIGHT, {"name": "Italic", "tag": "ital", "values": [0, 1], "default": 0}],
        sources=[
            {
                "name": name,
                "location": {"Weight": weight, "Italic": italic},
                "glyphs": {"a": FakeGlyph("a", contours=[contour])},
            }
            for name, weight, italic, contour in (
                ("Light", 0, 0, SQUARE),
                ("Bold", 100, 0, SQUARE),
                ("LightItalic", 0, 1, SQUARE),
                ("BoldItalic", 100, 1, BULGE),
            )
        ],
    )
    found = [r for r in lint(entry) if (r.category, r.code) == (4, LINE_CURVE_MISMATCH)]
    assert [r.raw_data["discreteLocation"] for r in found] == [{"Italic": 1}]
    assert found[0].raw_data["reference"] == "LightItalic.ufo (LightItalic)"


# --- What stays 4.4/4.5/4.9 ---


def test_a_cubic_against_a_quadratic_curve_is_not_this():
    quadratic = [L(0, 0), L(400, 0), O(480, 200), Q(400, 400), L(0, 400)]
    codes = {r.code for r in _two([BULGE], [quadratic])}
    assert LINE_CURVE_MISMATCH not in codes
    assert {WRONG_CURVE_TYPE, INCOMPATIBLE_GLYPH} <= codes


def test_curves_with_different_off_curve_counts_are_not_this():
    one = [L(0, 0), L(400, 0), O(480, 200), Q(400, 400), L(0, 400)]
    two = [L(0, 0), L(400, 0), O(480, 130), O(480, 270), Q(400, 400), L(0, 400)]
    codes = {
        r.code
        for r in _findings(
            ("Light", {"Weight": 0}, {"contours": [SQUARE]}),
            ("Regular", {"Weight": 50}, {"contours": [one]}),
            ("Bold", {"Weight": 100}, {"contours": [two]}),
        )
    }
    assert LINE_CURVE_MISMATCH not in codes
    assert DIFFERENT_OFF_CURVES in codes


def test_anything_else_differing_keeps_the_structural_findings():
    # A line against a curve, and a component only one master has.
    codes = {
        r.code
        for r in _findings(
            ("Light", {"Weight": 0}, {"contours": [SQUARE], "components": [("acute",)]}),
            ("Bold", {"Weight": 100}, {"contours": [BULGE]}),
        )
    }
    assert LINE_CURVE_MISMATCH not in codes
    assert INCOMPATIBLE_GLYPH in codes


def test_a_contour_drawn_from_another_start_is_not_this():
    # The bulge drawn from (400, 0): its curve is segment 1, the square's
    # line there is the bottom. Fixing that line would twist the contour.
    rotated = [L(400, 0), O(480, 130), O(480, 270), C(400, 400), L(0, 400), L(0, 0)]
    codes = {r.code for r in _two([SQUARE], [rotated])}
    assert LINE_CURVE_MISMATCH not in codes
    assert WRONG_CURVE_TYPE in codes


def test_a_contour_drawn_the_other_way_is_not_this():
    clockwise = [L(0, 0), L(0, 400), L(400, 400), O(480, 270), O(480, 130), C(400, 0)]
    codes = {r.code for r in _two([SQUARE], [clockwise])}
    assert LINE_CURVE_MISMATCH not in codes
    assert WRONG_CURVE_TYPE in codes


def test_a_two_point_contour_drawn_the_other_way_is_not_this():
    # A half-moon: flat on top, round below. Drawn back from the same start,
    # its two on-curve points pair as before; only the outline tells.
    half = [L(0, 0), O(100, -300), O(300, -300), C(400, 0)]
    moon = [C(0, 0), O(100, 300), O(300, 300), C(400, 0), O(300, -300), O(100, -300)]
    codes = {r.code for r in _two([half], [moon])}
    assert LINE_CURVE_MISMATCH not in codes

    # The same moon drawn the same way round is the finding.
    moon_ccw = [C(0, 0), O(100, -300), O(300, -300), C(400, 0), O(300, 300), O(100, 300)]
    _only_line_curve(_two([half], [moon_ccw]))


def test_contours_in_another_order_are_not_this():
    # An i: a stem of lines, a dot of curves. Bold lists the dot first, so
    # the stem would be paired with the dot, line by curve.
    stem = [L(0, 0), L(100, 0), L(100, 500), L(0, 500)]
    dot = [
        C(50, 600),
        O(80, 600),
        O(100, 620),
        C(100, 650),
        O(100, 680),
        O(80, 700),
        C(50, 700),
        O(20, 700),
        O(0, 680),
        C(0, 650),
        O(0, 620),
        O(20, 600),
    ]
    codes = {r.code for r in _two([stem, dot], [dot, stem])}
    assert LINE_CURVE_MISMATCH not in codes
    assert INCOMPATIBLE_GLYPH in codes
