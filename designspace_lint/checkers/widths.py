# Copyright 2026 Alexander Lubovenko
# Licensed under the Apache License, Version 2.0

"""
A composite's advance width out of step with its base's in a sparse master.

Code (category 4):
- 4.36: a family keeps a composite exactly as wide as its base (Aacute as A)
  in every full master, and at a sparse master the variable font draws them
  apart -- the composite left out there keeps the width the other masters
  interpolate to while the base takes the sparse master's own, or both are
  drawn there with different widths.

varLib builds each glyph's advance (HVAR, and the phantom points of gvar)
over the masters whose layer has the glyph: a sparse master that draws the
base and not the composite moves the base's width alone. Built with ufo2ft
3.9, TrueType and CFF2 alike: Light A 400, Bold A 600, a sparse layer at
weight 500 drawing A 700 and no Aacute -- at 500 A is 700 and Aacute 500.

Which composites follow their base is the family's own rule, read from its
full masters (those that draw every glyph the default master draws): a
composite whose width equals its base's in every full master that draws
both, at least two of them, the default among them. A composite that is
wider or narrower than its base in some full master is left alone.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Iterator

from fontTools.misc.roundTools import otRound

from ..model import SEVERITY_DESIGN, CheckResult
from .unicodes import designspace_skip_export

if TYPE_CHECKING:
    from .glyphs import GlyphsChecker

COMPOSITE_WIDTH_SPARSE = 36


class CompositeWidths:
    """4.36 over one interpolable slice."""

    def __init__(self, checker: GlyphsChecker, sub_doc, pairs, default_source):
        self.checker = checker
        self.sub_doc = sub_doc
        self.pairs = pairs
        self.default_source = default_source

    def _width(self, source, name):
        """The advance width the master's hmtx gets, or None when it lacks the glyph."""
        glyph = self.checker._own_glyph(source, name)
        if glyph is None:
            return None
        return otRound(getattr(glyph, "width", 0) or 0)

    def run(self, glyph_names: set[str] | None) -> Iterator[CheckResult]:
        checker = self.checker
        sources = [source for _descriptor, source in self.pairs]
        default_source = self.default_source
        if default_source not in sources:
            return
        sparse_ids = checker._sparse_masters(sources, default_source)
        if not sparse_ids:
            return
        sparse = [source for source in sources if id(source) in sparse_ids]
        full = [source for source in sources if id(source) not in sparse_ids]
        if len(full) < 2:
            return

        # The bases a sparse master draws, and the composites built on them
        # (by the default master's components).
        drawn_by_sparse = set().union(*(checker._own_keys(source) for source in sparse))
        default_keys = checker._own_keys(default_source)
        skip = designspace_skip_export(checker.doc)
        composites: dict[str, list[str]] = {}  # base -> composites
        for name in sorted(default_keys):
            if name in skip:
                continue
            glyph = checker._own_glyph(default_source, name)
            seen = set()
            for component in getattr(glyph, "components", None) or ():
                base = getattr(component, "baseGlyph", None)
                if base in seen or base == name or base not in default_keys:
                    continue
                seen.add(base)
                if base not in drawn_by_sparse:
                    continue
                if glyph_names is not None and name not in glyph_names and base not in glyph_names:
                    continue
                composites.setdefault(base, []).append(name)
        if not composites:
            return

        built = checker._slice_model(self.sub_doc, self.pairs)
        if built is None:
            return
        axes, _supports, masters, locations, model = built
        location_of = {id(source): loc for source, loc in zip(masters, locations, strict=True)}
        user_of = {
            id(source): self._user_location(descriptor.getFullDesignLocation(self.sub_doc), axes)
            for descriptor, source in self.pairs
        }
        width_models: dict[str, tuple] = {}  # glyph -> (sub-model, deltas)

        def interpolated(name, source):
            if name not in width_models:
                widths = [self._width(master, name) for master in masters]
                sub_model, values = model.getSubModel(widths)
                # varLib's HVAR: deltas rounded as they are stored
                width_models[name] = (sub_model, sub_model.getDeltas(values, round=round))
            sub_model, deltas = width_models[name]
            return otRound(sub_model.interpolateFromDeltas(location_of[id(source)], deltas))

        for base in sorted(composites):
            for name in composites[base]:
                if checker._cancel_requested():
                    return
                both = [
                    (self._width(source, name), self._width(source, base))
                    for source in full
                    if name in checker._own_keys(source) and base in checker._own_keys(source)
                ]
                if len(both) < 2 or any(c != b for c, b in both):
                    continue  # the composite does not follow its base's width
                for source in sparse:
                    keys = checker._own_keys(source)
                    if base not in keys:
                        continue
                    drawn = name in keys
                    if drawn:
                        width, base_width = self._width(source, name), self._width(source, base)
                    else:
                        width, base_width = interpolated(name, source), interpolated(base, source)
                    if width == base_width:
                        continue
                    yield self._result(
                        name,
                        base,
                        source,
                        width,
                        base_width,
                        drawn,
                        user_of[id(source)],
                        location_of[id(source)],
                    )

    @staticmethod
    def _user_location(design, axes) -> dict:
        user = {}
        for axis in axes:
            value = design.get(axis.name, axis.map_forward(axis.default))
            user[axis.name] = round(float(axis.map_backward(value)), 2)
        return user

    def _result(
        self, name, base, source, width, base_width, drawn, user, normalized
    ) -> CheckResult:
        checker = self.checker
        label = checker._label(source)
        delta = base_width - width
        units = f"{abs(delta)} unit{'s' if abs(delta) != 1 else ''}"
        side = "wider" if delta > 0 else "narrower"
        if drawn:
            description = f"{name} and its base {base} differ by {units} in {label}"
            consequence = (
                f"Here {name} is {width} and {base} is {base_width}, so the variable font "
                f"draws {base} {units} {side} than {name} at this location."
            )
            fix = f"Give {name} the width of {base} in this master."
        else:
            description = (
                f"{name} keeps the interpolated width at {label}; its base {base} is "
                f"{units} {side} there"
            )
            consequence = (
                f"This master draws {base} and not {name}, so {name}'s advance interpolates "
                f"from the masters that draw it, to {width}, while {base}'s is this master's "
                f"own, {base_width}: the variable font draws them {units} apart here, and around it."
            )
            fix = f"Draw {name} in this master with the width of {base}."
        layer_name = source.resolve_layer_name(source.master_layer_name())
        return checker._make_result(
            code=COMPOSITE_WIDTH_SPARSE,
            description=description,
            glyph_name=name,
            location=label,
            details=(
                f"In every full master {name} is exactly as wide as {base}. "
                + consequence
                + " "
                + fix
            ),
            severity=SEVERITY_DESIGN,
            raw_data={
                "glyphName": name,
                "sourceName": checker._designspace_name(source),
                "layerName": layer_name,
                "baseGlyph": base,
                "location": user,
                "normalizedLocation": dict(normalized),
                "width": width,
                "baseWidth": base_width,
                "delta": delta,
                "drawnInSparse": drawn,
            },
        )
