# Copyright 2026 Alexander Lubovenko
# Licensed under the Apache License, Version 2.0

"""
Smooth points drawn with a corner in a master (4.38) and smooth points that
bend between masters (4.37).

The example: an on-curve point at (300, 0) between a long handle and a short
one. Light draws it straight along x (the long handle coming in), Bold
straight along y (the short handle coming in). Each master is in line; halfway
the incoming side points along x, the outgoing one along y, and the instance
has a corner there.
"""

import math

import pytest

from designspace_lint import lint, smooth
from designspace_lint.checkers.smooth import SMOOTH_POINT_BENT
from designspace_lint.model import CATEGORY_GLYPHS, SEVERITY_DESIGN, SEVERITY_INFO
from designspace_lint.model import effective_severity
from fakes import FakeContour, FakeGlyph, FakePoint, build_designspace

WEIGHT = {"name": "Weight", "tag": "wght", "minimum": 0, "default": 0, "maximum": 1000}
SMOOTH_POINT_BENDS = 37


def _o(before, after, smooth_flag=True, scale=1.0):
    """The contour: P (300, 0) smooth, ``after``, a far handle, R, a far handle, ``before``."""
    s = scale
    points = [
        FakePoint(300 * s, 0, "curve", smooth=smooth_flag),
        FakePoint(after[0] * s, after[1] * s, "offcurve"),
        FakePoint(500 * s, 200 * s, "offcurve"),
        FakePoint(300 * s, 400 * s, "curve"),
        FakePoint(100 * s, 300 * s, "offcurve"),
        FakePoint(before[0] * s, before[1] * s, "offcurve"),
    ]
    return FakeGlyph("o", contours=[FakeContour(points)], unicodes=[0x6F])


ALONG_X = _o(before=(200, 0), after=(310, 0))  # long side in, short side out
ALONG_Y = _o(before=(300, -10), after=(300, 100))  # short side in, long side out


def _entry(*masters):
    """`masters`: (name, weight, glyph)."""
    return build_designspace(
        axes=[WEIGHT],
        sources=[
            {
                "name": name,
                "location": {"Weight": weight},
                "glyphs": {"o": glyph, "space": FakeGlyph("space", unicodes=[0x20])},
            }
            for name, weight, glyph in masters
        ],
    )


def _codes(entry, code, **kwargs):
    return [r for r in lint(entry, **kwargs) if r.category == CATEGORY_GLYPHS and r.code == code]


# --- the measure -------------------------------------------------------------


def test_the_turn_and_the_offset_of_a_point():
    angle, offset = smooth.bend((0, 0), (10, 0), (20, 10))
    assert angle == pytest.approx(45.0)
    assert offset == pytest.approx(10 * math.sin(math.radians(45)))  # the shorter side
    assert smooth.bend((0, 0), (10, 0), (30, 0)) == (0.0, 0.0)
    assert smooth.bend((10, 0), (10, 0), (30, 5)) == (0.0, 0.0)  # a retracted handle
    angle, offset = smooth.bend((0, 0), (10, 0), (5, 1))  # turning back
    assert angle > 90 and offset == pytest.approx(math.hypot(5, 1))


def test_only_on_curve_points_flagged_smooth_with_two_sides_count():
    closed = [(0, 0, "line"), (10, 0, "line"), (10, 10, None), (0, 10, "curve")]
    flags = [True, True, True, False]
    assert smooth.smooth_points([closed], [flags]) == [(0, 0), (0, 1)]
    open_ = [(0, 0, "move"), (10, 0, "line"), (20, 0, "line")]
    assert smooth.smooth_points([open_], [[True, True, True]]) == [(0, 1)]


# --- 4.38: in a master -------------------------------------------------------


def test_a_smooth_point_drawn_with_a_corner_is_reported_with_its_masters():
    cornered = _o(before=(200, 0), after=(310, 20))  # 63° on a 22-unit side
    (finding,) = _codes(_entry(("Light", 0, ALONG_X), ("Bold", 1000, cornered)), SMOOTH_POINT_BENT)

    assert effective_severity(finding) == SEVERITY_INFO
    assert finding.glyph_name == "o"
    raw = finding.raw_data
    assert raw["sourceName"] == "Bold"
    assert raw["angleThreshold"] == smooth.SMOOTH_ANGLE
    (point,) = raw["points"]
    assert (point["contour"], point["point"]) == (0, 0)
    assert point["angle"] == pytest.approx(63.43, abs=0.01)
    assert point["offset"] == pytest.approx(20.0, abs=0.01)  # the 22-unit side, 20 off line
    assert [m["sourceName"] for m in point["mastersBent"]] == ["Bold"]


def test_rounding_on_a_short_handle_is_no_corner():
    # 5.7°, but the short side ends 1 unit off line: integer coordinates do that
    nearly = _o(before=(200, 0), after=(310, 1))
    assert _codes(_entry(("Light", 0, ALONG_X), ("Bold", 1000, nearly)), SMOOTH_POINT_BENT) == []


def test_a_corner_without_the_flag_is_a_corner():
    cornered = _o(before=(200, 0), after=(310, 20), smooth_flag=False)
    plain = _o(before=(200, 0), after=(310, 0), smooth_flag=False)
    entry = _entry(("Light", 0, plain), ("Bold", 1000, cornered))
    assert _codes(entry, SMOOTH_POINT_BENT) == []


# --- 4.37: between masters ---------------------------------------------------

np = pytest.importorskip("numpy")


def _between(entry, **kwargs):
    return _codes(entry, SMOOTH_POINT_BENDS, topology=True, phases=["topology"], **kwargs)


def test_a_point_straight_in_both_masters_bends_between_them():
    (finding,) = _between(_entry(("Light", 0, ALONG_X), ("Bold", 1000, ALONG_Y)))

    assert effective_severity(finding) == SEVERITY_DESIGN
    raw = finding.raw_data
    assert raw["angleThreshold"] == smooth.BEND_ANGLE
    assert raw["offsetThreshold"] == smooth.SMOOTH_OFFSET
    (point,) = raw["points"]
    assert (point["contour"], point["point"]) == (0, 0)
    # halfway: in along (50, 5), out along (5, 50)
    assert point["location"] == {"Weight": 500.0}
    assert point["normalizedLocation"] == {"Weight": 0.5}
    assert point["angle"] == pytest.approx(
        math.degrees(math.atan2(50 * 50 - 5 * 5, 50 * 5 + 5 * 50)), abs=0.01
    )
    assert point["offset"] > 30
    assert point["mastersAngle"] == 0.0
    assert point["mastersTurn"] == [
        {"sourceName": "Light", "angle": 0.0},
        {"sourceName": "Bold", "angle": 0.0},
    ]
    # sampled at 0, the quarters and 1000: bends at the three quarters
    assert (point["bending"], point["checked"]) == (3, 5)
    assert (point["bendingFull"], point["checkedFull"]) == (3, 5)
    assert point["extent"] == {"Weight": [250.0, 750.0]}
    assert point["normalizedExtent"] == {"Weight": [0.25, 0.75]}
    assert point["extentEnds"] == {"Weight": [None, None]}
    assert raw["location"] == point["location"]
    assert "Weight=500" in finding.location


def test_handles_in_the_same_ratio_and_direction_stay_straight():
    bigger = _o(before=(200, 0), after=(310, 0), scale=1.5)
    assert _between(_entry(("Light", 0, ALONG_X), ("Bold", 1000, bigger))) == []


def test_a_corner_drawn_in_a_master_is_left_to_that_master():
    cornered = _o(before=(200, 0), after=(310, 20))
    entry = _entry(("Light", 0, ALONG_X), ("Bold", 1000, cornered))
    assert _between(entry) == []  # never more than in Bold itself
    assert _codes(entry, SMOOTH_POINT_BENT)


def test_a_point_smooth_in_only_some_masters_is_not_measured():
    corner = _o(before=(300, -10), after=(300, 100), smooth_flag=False)
    assert _between(_entry(("Light", 0, ALONG_X), ("Bold", 1000, corner))) == []


def test_a_master_at_the_worst_place_that_keeps_it_straight_narrows_it():
    medium = _o(before=(250, -5), after=(350, 5))  # in line with the incoming side
    (alone,) = _between(_entry(("Light", 0, ALONG_X), ("Bold", 1000, ALONG_Y)))
    found = _between(
        _entry(("Light", 0, ALONG_X), ("Medium", 500, medium), ("Bold", 1000, ALONG_Y))
    )
    assert all(
        p["angle"] < alone.raw_data["points"][0]["angle"]
        for r in found
        for p in r.raw_data["points"]
    )


def test_a_host_can_measure_one_glyph_with_the_same_rule():
    from designspace_lint import topology
    from fontTools.varLib.models import VariationModel

    def flat(glyph):
        return [(p.x, p.y) for c in glyph.contours for p in c.points]

    model = VariationModel([{}, {"Weight": 1.0}], axisOrder=["Weight"])
    masters = topology.GlyphMasters(
        name="o",
        sources=("Light", "Bold"),
        model=model,
        points=np.array([flat(ALONG_X), flat(ALONG_Y)], dtype=np.float64),
        contours=np.array([5], dtype=np.int64),
        tags=np.array(
            topology.point_tags([(p.x, p.y, p.type) for p in ALONG_X.contours[0].points]),
            dtype=np.int8,
        ),
        design_axes={"Weight": (0, 0, 1000)},
    )
    assert topology.smooth_master_angles(masters, [(0, 0)]).tolist() == [[0.0], [0.0]]
    (bend,) = topology.smooth_bends(masters, [(0, 0)])
    assert bend.location == {"Weight": 0.5}
    coarse = topology.sample_locations(masters, quarters=False)
    (counted,) = topology.smooth_bends_counts(masters, [bend], coarse)
    assert (counted.bending_full, counted.checked_full) == (1, 3)


# --- the thresholds are the run's ---------------------------------------------


def _offset_3_and_20():
    """Light: 17° on a 10-unit side, 3 units off line; Bold: 63°, 20 units off."""
    return _entry(
        ("Light", 0, _o(before=(200, 0), after=(310, 3))),
        ("Bold", 1000, _o(before=(200, 0), after=(310, 20))),
    )


def test_the_offset_threshold_applies_master_by_master():
    entry = _offset_3_and_20()
    (both,) = _codes(entry, SMOOTH_POINT_BENT)
    assert [m["sourceName"] for m in both.raw_data["points"][0]["mastersBent"]] == ["Bold", "Light"]

    (bold,) = _codes(entry, SMOOTH_POINT_BENT, smooth_offset=5)
    assert bold.raw_data["offsetThreshold"] == 5
    assert bold.raw_data["angleThreshold"] == smooth.SMOOTH_ANGLE
    assert [m["sourceName"] for m in bold.raw_data["points"][0]["mastersBent"]] == ["Bold"]

    assert _codes(entry, SMOOTH_POINT_BENT, smooth_offset=25) == []  # no master left
    assert _codes(entry, SMOOTH_POINT_BENT, smooth_angle=70) == []


def test_a_run_for_one_glyph_keeps_the_thresholds():
    (finding,) = _codes(_offset_3_and_20(), SMOOTH_POINT_BENT, glyphs=["o"], smooth_offset=5)
    assert finding.raw_data["offsetThreshold"] == 5
    assert len(finding.raw_data["points"][0]["mastersBent"]) == 1


def test_the_text_and_raw_data_give_the_same_numbers():
    (finding,) = _codes(_offset_3_and_20(), SMOOTH_POINT_BENT)
    point = finding.raw_data["points"][0]
    assert f"{point['angle']:.1f}°" in finding.description
    for master in point["mastersBent"]:
        assert f"{master['angle']:.1f}° ({master['offset']:.1f} units)" in finding.details
    (between,) = _between(_entry(("Light", 0, ALONG_X), ("Bold", 1000, ALONG_Y)))
    point = between.raw_data["points"][0]
    assert f"{point['angle']:.1f}°" in between.description
    assert f"{point['offset']:.1f} units off line" in between.details


def test_the_bend_thresholds_are_the_runs():
    entry = _entry(("Light", 0, ALONG_X), ("Bold", 1000, ALONG_Y))  # 78.6° halfway
    (finding,) = _between(entry, bend_angle=10, smooth_offset=2.5)
    assert finding.raw_data["angleThreshold"] == 10
    assert finding.raw_data["offsetThreshold"] == 2.5
    assert _between(entry, bend_angle=80) == []
    assert _between(entry, smooth_offset=1000) == []
    assert _between(entry, glyphs=["o"], bend_angle=80) == []


def test_a_threshold_must_be_a_number_of_zero_or_more():
    from designspace_lint.engine import Linter

    with pytest.raises(ValueError, match="smooth_offset"):
        Linter(designspace=_offset_3_and_20(), smooth_offset=-1)


def test_the_command_line_takes_the_thresholds(monkeypatch, capsys):
    import json

    from designspace_lint import cli

    entry = _offset_3_and_20()
    monkeypatch.setattr("designspace_lint.lint_path", lambda path, **kwargs: lint(entry, **kwargs))
    cli.main(["x.designspace", "--json", "--smooth-offset", "5", "--smooth-angle", "2.5"])
    rows = [r for r in json.loads(capsys.readouterr().out) if r["code"] == "4.38"]
    assert rows[0]["raw_data"]["offsetThreshold"] == 5
    assert rows[0]["raw_data"]["angleThreshold"] == 2.5
    with pytest.raises(SystemExit):
        cli.main(["x.designspace", "--bend-angle", "-3"])
    with pytest.raises(SystemExit):
        cli.main(["x.designspace", "--bend-offset", "x"])


def test_each_contributing_masters_own_turn_is_given():
    slightly = _o(before=(300, -10), after=(303, 100))  # 1.7° in Bold
    (finding,) = _between(_entry(("Light", 0, ALONG_X), ("Bold", 1000, slightly)))
    point = finding.raw_data["points"][0]
    turns = point["mastersTurn"]
    assert [t["sourceName"] for t in turns] == ["Bold", "Light"]  # largest first
    assert turns[0]["angle"] == pytest.approx(1.72, abs=0.01)
    assert point["mastersAngle"] == turns[0]["angle"]


def test_the_bends_between_masters_can_have_their_own_offset():
    entry = _entry(
        ("Light", 0, _o(before=(200, 0), after=(310, 3))),  # 3 units off in Light
        ("Bold", 1000, ALONG_Y),
    )
    run = dict(topology=True, phases=["glyphs", "topology"])
    rows = [r for r in lint(entry, **run, smooth_offset=5, bend_offset=1.5) if r.category == 4]
    assert not [r for r in rows if r.code == SMOOTH_POINT_BENT]  # 3 < 5 in the master
    (between,) = [r for r in rows if r.code == SMOOTH_POINT_BENDS]
    assert between.raw_data["offsetThreshold"] == 1.5
    # without bend_offset, 4.37 takes smooth_offset as before
    (same,) = _between(entry, smooth_offset=5)
    assert same.raw_data["offsetThreshold"] == 5
    assert _between(entry, smooth_offset=1000) == []
    assert _between(entry, smooth_offset=1000, bend_offset=1.5)
    assert _between(entry, glyphs=["o"], smooth_offset=1000, bend_offset=1.5)
