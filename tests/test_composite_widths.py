# Copyright 2026 Alexander Lubovenko
# Licensed under the Apache License, Version 2.0

"""
A composite's width out of step with its base's in a sparse master (4.36).

The family keeps Adot (A plus a dot) as wide as A in its full masters, Light
(400) and Bold (600). A corrective layer master at weight 500 widens A to
700. Built with ufo2ft 3.9 (TrueType and CFF2): at 500 A is 700 and Adot,
left out of the layer, 500; with Adot drawn there 3 narrower, 700 and 697.
"""

from designspace_lint import lint
from designspace_lint.checkers.widths import COMPOSITE_WIDTH_SPARSE
from designspace_lint.model import CATEGORY_GLYPHS, SEVERITY_DESIGN, effective_severity
from fakes import FakeGlyph, build_designspace

WEIGHT = {"name": "Weight", "tag": "wght", "minimum": 0, "default": 0, "maximum": 1000}


def _a(width):
    return FakeGlyph("A", width=width, contours=[[(50, 0), (50, 700), (width - 50, 700)]])


def _adot(width):
    return FakeGlyph("Adot", width=width, components=[("A",), ("dot", (1, 0, 0, 1, 200, 0))])


def _full(a, adot):
    dot = FakeGlyph("dot", width=0, contours=[[(0, 800), (0, 850), (50, 850)]])
    return {"A": _a(a), "dot": dot, "Adot": _adot(adot)}


def _family(layer, bold_adot=600, layer_is_ufo=False):
    """Light and Bold UFOs and a master at weight 500 drawing `layer`."""
    medium = (
        {"name": "Medium", "location": {"Weight": 500}, "glyphs": layer}
        if layer_is_ufo
        else {
            "name": "Medium",
            "path": "/tmp/fake/Light.ufo",
            "layer_name": "medium",
            "location": {"Weight": 500},
        }
    )
    light = {"name": "Light", "location": {"Weight": 0}, "glyphs": _full(400, 400)}
    if not layer_is_ufo:
        light["layers"] = {"medium": layer}
    bold = {"name": "Bold", "location": {"Weight": 1000}, "glyphs": _full(600, bold_adot)}
    return build_designspace(axes=[WEIGHT], sources=[light, medium, bold])


def _found(entry, **kwargs):
    return [
        r
        for r in lint(entry, **kwargs)
        if r.category == CATEGORY_GLYPHS and r.code == COMPOSITE_WIDTH_SPARSE
    ]


def test_a_composite_left_out_keeps_the_interpolated_width_while_its_base_widens():
    (finding,) = _found(_family({"A": _a(700)}))
    assert effective_severity(finding) == SEVERITY_DESIGN
    assert finding.glyph_name == "Adot"
    assert finding.raw_data == {
        "glyphName": "Adot",
        "sourceName": "Medium",
        "layerName": "medium",
        "baseGlyph": "A",
        "location": {"Weight": 500.0},
        "normalizedLocation": {"Weight": 0.5},
        "width": 500,
        "baseWidth": 700,
        "delta": 200,
        "drawnInSparse": False,
    }
    assert "Adot keeps the interpolated width" in finding.description
    assert "200 units wider" in finding.description


def test_a_composite_drawn_narrower_than_its_base_in_the_sparse_master():
    (finding,) = _found(_family({"A": _a(700), "Adot": _adot(697)}))
    raw = finding.raw_data
    assert (raw["width"], raw["baseWidth"], raw["delta"], raw["drawnInSparse"]) == (
        697,
        700,
        3,
        True,
    )
    assert finding.description == "Adot and its base A differ by 3 units in Light.ufo [medium]"


def test_widths_that_agree_in_the_sparse_master_are_fine():
    assert not _found(_family({"A": _a(700), "Adot": _adot(700)}))
    # left out, but the interpolated width is the base's there anyway
    assert not _found(_family({"A": _a(500)}))


def test_a_composite_that_does_not_follow_its_base_in_a_full_master_is_left_alone():
    assert not _found(_family({"A": _a(700)}, bold_adot=610))


def test_a_separate_ufo_that_draws_only_some_glyphs_is_a_sparse_master_too():
    (finding,) = _found(_family({"A": _a(700)}, layer_is_ufo=True))
    assert finding.raw_data["layerName"] is None
    assert finding.raw_data["sourceName"] == "Medium"


def test_a_layer_master_that_draws_every_glyph_is_a_full_master():
    # it breaks the family's rule itself, so there is no rule to hold it to
    assert not _found(_family(_full(700, 697)))


def test_a_run_scoped_to_the_base_reports_its_composites():
    assert len(_found(_family({"A": _a(700)}), glyphs=["A"])) == 1
    assert len(_found(_family({"A": _a(700)}), glyphs=["Adot"])) == 1
    assert not _found(_family({"A": _a(700)}), glyphs=["dot"])
