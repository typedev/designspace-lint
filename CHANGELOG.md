# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.17.0] - 2026-12-12

### Added

- `bend_offset` (`--bend-offset`): 4.37's offset threshold alone, so a host
  can keep 4.38 above the rounding of derived masters (`smooth_offset`) and
  still see short sides that bend between masters, where nothing is
  rounded. None keeps today's behaviour: 4.37 takes `smooth_offset`, else
  the default 1.5. raw_data `offsetThreshold` gives each row's value in
  force; a `glyphs=` run honours it.

### For consumers

- New keyword argument `bend_offset` (default None) on `Linter`, `lint`,
  `iter_lint`, `lint_path`. `smooth_offset` without it means what it meant
  in 0.16.0.

## [0.16.0] - 2026-12-12

Font-Rover's follow-up on the smooth-point checks: their thresholds become
options of the run, and 4.37 names each master's own turn.

### Added

- The smooth-point thresholds are options of the run: `smooth_offset`
  (4.37 and 4.38, units), `smooth_angle` (4.38, degrees) and `bend_angle`
  (4.37, degrees) on `Linter`, `lint`, `iter_lint` and `lint_path`, and
  `--smooth-offset`, `--smooth-angle`, `--bend-angle` on the command line.
  None keeps the defaults (`smooth.SMOOTH_OFFSET` 1.5, `SMOOTH_ANGLE` 2,
  `BEND_ANGLE` 5); a negative value is a ValueError. Masters derived from
  others and rounded again carry more than one rounding's 1.4 units, and a
  host may want them left out. 4.38 applies them master by master: a master
  under them is not in `mastersBent`, and a point no master bends is not
  reported. `angleThreshold` / `offsetThreshold` in raw_data give the values
  in force. A `glyphs=` run honours them.
- 4.37 points carry `mastersTurn`: `{"sourceName", "angle"}` for each master
  contributing at the worst place, with the point's turn in that master,
  largest first (`mastersAngle` is the first one's angle). Public:
  `topology.SmoothBend.masters_turn`.

### Fixed

- 4.37/4.38: the text formatted the unrounded angle and offset while
  raw_data rounds them to 2 decimals, so the two could differ in the first
  decimal. Both now use the rounded values.

### For consumers

- New keyword arguments `smooth_offset`, `smooth_angle`, `bend_angle`
  (default None) on `Linter`, `lint`, `iter_lint`, `lint_path`. Nothing
  changes for a run that does not pass them.
- New raw key item `mastersTurn` in 4.37's `points`.

## [0.15.0] - 2026-12-11

Font-Rover's request: smooth points that bend. A point the masters mark
smooth and keep straight can turn between them, and the variable font draws
a corner there; fontTools' interpolatable (4.17) misses it when the turn is
away from the midpoint of two neighbouring masters.

### Added

- **4.37 SMOOTH_POINT_BENDS**, warning, group `topology`, in the
  `--topology` phase. An on-curve point marked smooth in every master that
  draws the glyph, with a point on each side, is measured at every sampled
  location as 4.27 samples them (`topology_axes_between`, the full masters'
  lattice for the `…Full` counts). A location counts when the point turns
  there by `smooth.BEND_ANGLE` (5°) more than in any master contributing to
  it, and the shorter side ends at least `smooth.SMOOTH_OFFSET` (1.5) units
  off the line of the other. One finding per glyph and slice.
  - `raw_data`: `glyphName`, `location` / `normalizedLocation` (the worst
    point's worst place), `angleThreshold`, `offsetThreshold`, `axesBetween`,
    `correspondence` (as 4.27), and `points`, worst angle first, each:
    `contour`, `point` (UFO order), `angle` (degrees, 0–180, unsigned: the
    turn from the incoming side to the outgoing one at the worst place),
    `offset` (units), `mastersAngle` (the largest turn among the masters
    contributing there), `location` / `normalizedLocation`, `bending` /
    `checked`, `bendingFull` / `checkedFull`, `extent` / `normalizedExtent` /
    `extentEnds` as in 4.27.
- **4.38 SMOOTH_POINT_BENT**, info, group `components`, in the glyphs phase
  of every run: an on-curve point a master marks smooth turns there by
  `smooth.SMOOTH_ANGLE` (2°) with its shorter side at least
  `smooth.SMOOTH_OFFSET` units off line. The flag is not compiled; the font
  draws the corner. One finding per glyph and slice; `raw_data`:
  `glyphName`, `sourceName` (the worst master), `angleThreshold`,
  `offsetThreshold`, `points` (`contour`, `point`, `angle` and `offset` in
  the worst master, `mastersBent`: `{"sourceName", "angle", "offset"}` per
  master, worst first).
- The offset floor is the rounding of integer coordinates, which alone puts a
  straight point up to about 1.4 units off line.

### For consumers

- New public module `designspace_lint.smooth`: `bend`, `smooth_points`,
  `bent_smooth_points`, `Bend`, `SMOOTH_ANGLE`, `BEND_ANGLE`,
  `SMOOTH_OFFSET`. New in `designspace_lint.topology`: `SmoothBend`,
  `smooth_bends`, `smooth_bends_counts`, `smooth_master_angles`.
- New raw keys `angleThreshold`, `offsetThreshold`; `points` documents the
  4.37 and 4.38 items.
- 4.17 stays as it is, beside 4.37: it is fontTools' test, opt-in, and it
  also looks at points that are straight without the flag.

## [0.14.0] - 2026-12-11

Two requests from Font-Rover's work on corrective sparse masters: a
composite's advance width out of step with its base's at a sparse master
gets its own code, 4.36, and a 4.27 point says where its fault lies, not
only its worst place.

### Added

- **4.36 COMPOSITE_WIDTH_SPARSE**, warning, group `coverage`, in the glyphs
  phase of every run. A family keeps a composite exactly as wide as its base
  (Aacute as A) in every full master, and at a sparse master the variable
  font draws them apart. varLib builds each glyph's advance (HVAR, and gvar's
  phantom points) over the masters whose layer has the glyph. So a sparse
  master that draws the base and not the composite moves the base's width
  alone: the composite keeps the width the other masters interpolate to.
  Built with ufo2ft 3.9, TrueType and CFF2 alike: Light A 400, Bold A 600, a
  sparse layer at weight 500 drawing A 700 and no Aacute gives A 700 and
  Aacute 500 at weight 500. With Aacute drawn there 3 units narrower, 700
  and 697.
  - A master is sparse when it lacks a glyph the default master draws (a
    corrective layer usually; a separate UFO that draws only some glyphs as
    well; a layer that draws every glyph is a full master).
  - The family's rule is read from its full masters: a composite (by the
    default master's components) whose width equals its base's in every full
    master that draws both, at least two of them. A composite wider or
    narrower than its base in some full master is left alone.
  - Reported per composite, base and sparse master that draws the base: when
    the master leaves the composite out and the composite's width there, as
    the font has it (deltas rounded as HVAR stores them), differs from the
    base's; and when the master draws both with different widths.
  - `raw_data`: `glyphName` (the composite), `baseGlyph`, `sourceName`,
    `layerName`, `location` / `normalizedLocation` (the sparse master's),
    `width`, `baseWidth`, `delta` (`baseWidth - width`), `drawnInSparse`.
  - A run scoped with `glyphs=` reports a composite when it or its base is
    among them.
- **4.27 says where the fault lies.** Each item of `raw_data["points"]` now
  also has:
  - `surfacingFull` / `checkedFull`: the same counts on the lattice of the
    full masters alone. `checked` counts locations on the lattice of every
    master that draws the glyph, and each sparse master added for it adds
    its values to that lattice, so the share could rise while the fault
    shrank. The full masters' lattice does not move when a sparse master is
    added. When no sparse master draws the glyph the two pairs are equal. It
    is sampled as the glyph's own (`topology_axes_between`, "auto" resolved
    on the full masters' grid), and only for glyphs that have a point out.
  - `extent` / `normalizedExtent`: axis name -> [from, to], the span of the
    sampled locations where the point comes out, on each axis. A fault that
    is a zone reaching an axis' end shows as one. The text names the axes
    the point is out across.
  - `extentEnds`: axis name -> [kind, kind], each end "axisEnd", "master"
    (the value of a master drawing the glyph) or None.
- New public names in `designspace_lint.topology`:
  - `BuriedPointChecker.depths(locations, weights=None)`: every buried
    point's depth at each location, (locations, points), NaN where the point
    is not checked; `BuriedPointChecker.points` lists the columns'
    `(contour, point)`. A host scoring places itself needs no loop over
    `at`.
  - `buried_points_counts(checker, points, locations, weights=None)`, and
    `full_locations` / `full_weights` on `buried_points_surfacing`: the
    second count.
  - `grid_masters` on `sample_locations` and `resolve_axes_between`: the
    masters (indexes into `GlyphMasters.sources`) whose values make the
    grid.
  - `SurfacingPoint.extent`, `.surfacing_full`, `.checked_full`.

- Measured on a large 4-axis designspace (86 masters, 14 of them sparse,
  2 of those layers). 4.36 judged 6 composite/base pairs, found that 1
  follows its base, and reported nothing: that one's widths agree. Every
  other finding is the same. 4.27 rows carry `extent` and `extentEnds`.
  None of its reported glyphs is drawn by a sparse master, so the
  full-lattice counts equal the others. Timing, best of several runs on a
  noisy machine: 35.8 s without `--topology` (main 36.6 s), 106.5 s with it
  (main 113.1 s), so no measurable cost.

### For consumers

- New code 4.36 in `CODES`: group `coverage`, warning, locators
  `glyphName`, `sourceName`, `layerName`. Raw keys also `baseGlyph`,
  `baseWidth`, `delta`, `drawnInSparse`, `location`, `normalizedLocation`,
  `width`. New `RAW_KEYS` entries: `baseWidth`, `delta`, `drawnInSparse`;
  `RAW_KEYS` for `baseGlyph`, `width`, `location` and `normalizedLocation`
  now mention 4.36.
- 4.27: new keys in each `points` item (see `RAW_KEYS["points"]`):
  `surfacingFull`, `checkedFull`, `extent`, `normalizedExtent`,
  `extentEnds`. The finding's text names the axes a point is out across.
- New public topology names listed above. `SurfacingPoint` gains fields
  with defaults, so code that builds one keeps working.
- No other code changes.

## [0.13.0] - 2026-12-08

Two segments of an outline that cross between masters, where no master
crosses them, get their own code, 4.35, in the `--topology` phase.

### Added

- **4.35 SEGMENTS_CROSS**, warning, group `topology` (with `--topology`
  only). Font-Rover asked for it. Think of an overlap closed into a corner:
  the corner lies on the outline in every master and is buried in none, so
  4.27 has nothing to follow when it swings across another edge between
  masters. 4.32 and 4.33 look at one segment at a time. Which side of an
  edge a vertex lies on is a product of two quantities linear in the master
  weights. So it can change between two masters that agree on it.
  - The glyph is sampled where 4.27 samples it (`topology_axes_between`;
    `raw_data["axesBetween"]`). Every pair of segments is compared, in one
    contour or across two, except segments next to each other in a contour.
  - A crossing counts as new when the two segments and the ones next to
    each cross more often there than in any master. A crossing that every
    master has and that moves onto the neighbouring segment on the way is
    the same crossing. A crossing that a master has is a transition the
    designer drew.
  - It is reported only where it shows: where the ink pinches at the
    crossing. The ink fills two opposite corners around it and leaves the
    other two empty, so the outline turns inside out there (a spike, a notch
    or a sliver). Two inked parts that overlap fill three corners. That is
    their union, and nothing shows wrong, so parts that run into each other
    between masters are not reported (the gap that closes is another
    measure). A buried point that comes out makes such a union as well, and
    stays with 4.27.
  - `depth` is how far the crossing reaches at the worst location: how far
    the region it closes with a neighbouring crossing reaches past the other
    branch of the outline. It is never more than the distance from the
    nearest end of either segment to the other segment, since moving that
    end undoes the crossing. To count, the depth must exceed
    `topology_tolerance` and 0.5 units (twice the flattening error,
    `topology.CROSSING_PRECISION`).
  - A crossing that traces another finding at its worst location is left to
    that finding. That is the case when an end of either segment is a 4.27
    point that comes out at least as far there (less the tolerance), when a
    4.32 vector in either segment or next to it points against the default
    master's there, or when a 4.33 curve among them loops there. A 4.27
    point can come out less far, because 4.27 measures to the nearest edge,
    which can belong to another part of the outline. Then the crossing is
    still reported, and its item names the point in `buriedPoints`.
  - One finding per glyph and discrete slice. `raw_data["crossings"]` lists
    each pair, worst first, with these keys: `segments` (each `{"contour",
    "point", "endPoint"}`), `depth`, `location` / `normalizedLocation`,
    `points` (where the two cross there), `crossing` / `checked` and, when
    there are any, `buriedPoints` (`{"contour", "point", "depth"}`). The
    finding's own `location` / `normalizedLocation` are those of the worst
    pair. `tolerance`, `axesBetween` and `correspondence` are as for 4.27.
  - The rule is public: `topology.segment_crossings(masters, sampling,
    tolerance)` returns `topology.Crossing`s.
  - On a large 4-axis designspace (84 masters) it reports one glyph, the
    figure-two alternate Font-Rover found, drawn as one self-overlapping
    contour. Its closed corner crosses the diagonal's left edge by up to 32
    units, near contrast=100 width=130 weight=900 (slant -20). The intended
    overlaps of its bowl are not reported, and neither are the moments when
    those overlaps move onto the next segment (the pairs Font-Rover counted
    at 109 and 15 locations). On the copy measured, the corner's points are
    buried in some masters, so 4.27 reports them as well: 10.4 units out
    there, measured to the bar's top edge. On GoogleSansFlex it reports two
    glyphs: a sliver where two curves of g's ear cross (6.8 units), and
    six.denominator's stroke against its bowl at the thinnest weight (4.1
    units). One crossing in Khook is left to the 4.27 points it traces. All
    other findings are the same on both families.
  - Timing of a full run with `--topology`: on the 84-master designspace
    87.3 s before, 93.2 s now (+7 %); on GoogleSansFlex 213.9 s before,
    223.4 s now (+4 %). The scan stays cheap because of three things. Every
    sampled location lies in a cell of the master grid, and so does each
    piece of the outline. Two pieces that are apart at every corner of a
    cell are apart everywhere in it, and a blend of their gaps bounds the
    gap at each sample. Pairs that some master crosses are left out of the
    scan, and they are 99.8 % of all crossings found.

### For consumers

- New code 4.35 in `CODES`: group `topology`, warning, `topology_only`,
  locator `glyphName`. Its raw keys are `axesBetween`, `correspondence`,
  `crossings`, `location`, `normalizedLocation` and `tolerance`.
  `RAW_KEYS["crossings"]` describes each item. `RAW_KEYS["location"]` and
  `RAW_KEYS["tolerance"]` now mention 4.35.
- New public names in `designspace_lint.topology`: `segment_crossings`,
  `Crossing` and `CROSSING_PRECISION`.
- `topology_tolerance` (`--topology-tolerance`) also applies to 4.35.
- No other code changes.

## [0.12.0] - 2026-12-08

A segment that is a line in some masters and a curve in others gets its
own code, 4.34, which names the segment, so Font-Rover can draw the line
as a curve.

### Added

- **4.34 LINE_CURVE_MISMATCH**, error, group `compatibility`: a segment that
  is a line in some masters and a curve in others, when that is all that
  differs. Asked for by Font-Rover, which draws the line as a curve. Until
  now such a glyph gave three findings (4.4, 4.5, 4.9), and none named the
  segment. Built with ufo2ft 3.9 (a square whose right side is a line in one
  master and a curve in the other), both builds stop: TrueType in cu2qu
  ("fonts contains incompatible glyphs") and CFF2 on the point type
  (VarLibCFFPointTypeMergeError), with a cubic or a quadratic curve alike.
  With the line drawn as a curve whose off-curve points lie on it, at i/(k+1)
  of the way for k points (1/3 and 2/3 for a cubic), both build, keep the
  default master's outline and interpolate the segment.
  - One finding per glyph; `raw_data["segments"]` lists each segment:
    `contour`, `segment` (the number of the on-curve point that ends it,
    counted over on-curve points from the contour's first on-curve point, so
    the same in every master), `point` (that point's index in the reference,
    the UFO's order), `lineIn` / `curveIn` (master labels), `curveType`
    ("curve" or "qcurve") and `offCurves`. `reference` is the slice's default
    master, as for 4.5/4.8/4.9.
  - Made only when the glyph has the same components and contours in every
    master, the same on-curve points in each contour, and every difference
    is a line against a curve of one type and one off-curve count. A cubic
    against a quadratic curve, curves with different off-curve counts, or
    anything else besides stays 4.4/4.5/4.9.
  - Not made when the contours do not pair as drawn: listed in another order
    (judged as `varLib.interpolatable` judges 4.14, by its contour
    statistics, two contours at a time, so no solver is needed), or starting
    elsewhere or running the other way (judged by the on-curve points, which
    the fix does not move, and for a contour with one or two on-curve points
    by `align_contour` over the outline with the lines drawn as curves). The
    fix would then pair the wrong points, and 4.4/4.5/4.9 (with `realign`
    where it applies), 4.8, and 4.14/4.15 under `--interpolatable` stay.
  - An open contour is counted from its first point, with no closing segment.

### Changed

- A glyph that gets 4.34 no longer gets 4.4, 4.5 or 4.9 for the same
  difference, just as an order-only difference gets 4.19 and not 4.9.

### For consumers

- New code 4.34 in `CODES` (group `compatibility`, error), locator
  `glyphName`, raw keys `reference` and `segments`. `RAW_KEYS["segments"]`
  now describes 4.32's and 4.34's shapes.
- Glyphs whose masters differ only by lines against curves now give one 4.34
  instead of 4.4 + 4.5 + 4.9. A consumer keying on 4.4/4.5 for those sees
  them disappear.

## [0.11.0] - 2026-11-26

The outlines between the masters (`--topology`: buried points that come out
of the ink, segments that turn over, curves that loop), and contour
direction judged in each glyph: filled counters, and bars or accents that
cut holes where they overlap.

### Added

- **The outlines between the masters: `--topology`** (`lint(...,
  topology=True)`, the `topology` phase, group `topology`; NumPy through the
  `topology` extra, off by default). Font-Rover's buried-point check
  (designspace-lint#5), moved here so that the command line and an editor
  apply one rule. A designer hides on-curve points inside the ink, and every
  master looks right, while between them such a point can come out and make a
  notch or a spike that the variable font draws. Each glyph is sampled where
  varLib's model puts the instances: over the masters that draw it (the
  sub-model a sparse master gets; a non-default master with an empty glyph
  counts as leaving it out, as varLib's gvar does), per axis at the masters'
  values, the ends and the default, and the quarters between them, every
  combination over the axes. The whole product grows as a power of the
  axes: 28 917 locations per glyph on the 4-axis designspace below, 541 125
  on 6-axis GoogleSansFlex. Above 50 000 (`topology.AUTO_LIMIT`) at most two
  axes sit between master values at once, 64 000 locations there; on both
  families that found every point the whole product did, with the worst
  depth within 4 units, but a point that comes out only where three axes are
  halfway at once would go unseen. `topology_axes_between`
  (`--topology-axes-between N|all|auto`, default "auto") chooses, and
  `raw_data["axesBetween"]` says what a glyph was sampled with.
  - **4.27 BURIED_POINT_SURFACES**, warning: a point that one master hides at
    least, and that no master around a location leaves outside, comes out of
    the ink there. One finding per glyph; `raw_data["points"]` gives each
    point's contour, point, depth, worst location (user and normalized) and
    the masters that hide it.
  - **4.28 BURIED_POINT_WANDERS**, warning: a point some masters hide and
    others leave outside. Between them it is not checked, since the change
    may be meant; the finding names the masters (`sourceName` is the one the
    point is furthest out in), for the designer to decide.
  - When the glyph's points do not correspond across the masters (a start
    point or a contour order, as `--interpolatable` reports in 4.14/4.15),
    point indexes pair the wrong points, which can make the finding by
    itself: `raw_data["correspondence"]` says so, and the details say to fix
    that first.
  - `topology_tolerance` (`--topology-tolerance`, default 1 unit): how far a
    point may come out and still count as on the edge.
  - On a large 4-axis designspace (84 masters) it finds exactly Font-Rover's
    57 points in 36 glyphs, to the hundredth of a unit, and one point more in
    4.28, in a glyph some full masters leave out: varLib builds it from the
    others, Font-Rover's interpolator does not. A default run takes 34 s,
    with `--topology` 83 s (69 s with two axes at a time); Font-Rover's own
    scan alone took 102 s. On GoogleSansFlex (657 masters, 6 axes) a default
    run takes 87 s, with `--topology` 207 s and 4 % more memory.
- **Segments that turn over and curves that loop between masters**
  (designspace-lint#2, parts 1 and 2; in the `--topology` phase).
  - **4.32 SEGMENT_TURNS_OVER**, warning: the vector from one point to the
    next reverses between masters, so on the way the two points meet and the
    outline has a cusp or a loop: a handle turned through its on-curve point,
    or two handles swapped. Exact, without a fine grid: the model's scalars
    break only at the masters' values, so every point moves straight along
    an edge between them and bilinearly over a face of two axes. Along an
    edge it is reported when it reverses and comes within 1/40 of its change
    per normalized unit (#2's 90° between neighbouring samples of a 41-value
    grid); over a face, when it is zero somewhere inside (a full turn around
    it, which no edge need show). A zero inside three or more axes lies on a
    line that reaches the faces. Vectors shorter than a unit in a master are
    left out. `raw_data["segments"]`: contour, the pair's points, kind
    ("handle", "betweenHandles", "line"), where it is shortest.
  - **4.33 CURVE_LOOPS**, warning: a cubic curve crosses itself at a sampled
    location, tested exactly (B(t1) = B(t2) solved for t1 + t2 and t1·t2;
    agrees with a polyline test on random curves), not inferred from the
    handles, which can cross without a loop. Sampled as 4.27 is, each point
    blended from its cell's corners, which the model makes exact.
    `raw_data["curves"]` names the masters that loop already. Quadratic
    curves are left out (one cannot loop).
  - Built on #2's own experiment in a copy of MutatorSans: the clean font
    has neither; with BoldWide's S given two swapped handles and its D a
    handle turned through its point, 4.32 names both, between BoldCondensed
    and BoldWide, and 4.33 nothing (#2 found the S does not loop). On the
    84-master designspace: 4.32 in 12 glyphs (7 whose points do not
    correspond, said in `correspondence`; the counters of 6 and 9, which
    loop in two masters already; three short lines that reverse), 4.33 in 4,
    all in masters already. On GoogleSansFlex: 4.32 in 3 glyphs, lines whose
    ends some masters draw in the other order (2 and 5 of 216 masters), and
    no loop. Both runs with `--topology` take the same time as before
    (78 s for the phase there, 207 s for the whole run here).
- **Contour direction, judged in each glyph** (group `direction`, in the
  glyphs phase of every run). 4.8 compares the masters with one another;
  these say whether they are right, which they can all be wrong about at
  once. Renderers fill by the nonzero rule, so a counter is a hole because
  it runs against its outer contour, and overlapping ink stays ink only where
  it runs the same way. The convention is PostScript's for both formats:
  ufo2ft 3.9 writes a CFF font as drawn and reverses a TrueType one itself
  (`reverseDirection`, fontmake `--keep-direction`). Built first with a C and
  a cedilla drawn the other way: the overlap has winding 0 in variable
  TrueType and CFF2 fonts and in static ones that keep their overlaps, and a
  CFF build that removes overlaps bakes the hole into the outline (a
  TrueType one happens to fix it, uniting the cedilla's own contour).
  - **4.30 CONTOUR_DIRECTION**, warning: a contour of the glyph runs against
    the convention. Its role comes from how many contours it lies entirely
    inside, components' included, crossing none of their edges: an outer
    contour or an island is ink, a counter a hole. A bar across a stem or a
    slash through an O crosses it, so it is ink. `consequence`:
    "filledCounter" (a counter running like the contour it lies in),
    "cutsInk" (with the holes per master: area, a point inside, bbox), or
    "againstConvention" (it looks as meant, but a TrueType build turns it
    the wrong way; FontBakery's outline_direction warns). Two contours that
    cross inside one contour and run the same way are reported as a pair
    (`ambiguous`): one of them is reversed, or two counters overlap. A
    contour that crosses itself is not judged. Roles are decided in the
    default master, the holes measured in every master.
  - **4.29 PARTS_CANCEL**, warning: a component runs the wrong way in its
    composite and cuts a hole where it overlaps: its base glyph is reversed
    (`cause: "baseReversed"`, `reverse` lists the base's contours) or it is
    mirrored there (`"mirrored"`, with the determinant per master). One
    finding per composite and component, with the holes per master and the
    path down nested composites. For a reversed base, `usedBy` says what
    reversing it does to every composite that draws it: `fixes`,
    `unaffected`, `breaks` (where it is mirrored, or where it is a knockout).
  - **4.31 TRUETYPE_DIRECTION**, warning: the default master is drawn in
    TrueType's direction (most of its glyphs run their largest contour
    clockwise). Said once; 4.29 and 4.30 then follow that direction, so they
    name only the glyphs that differ. Left out of runs scoped to some glyphs.
  - A part that lies entirely inside another's ink and runs against it is a
    knockout, a white digit in a black circle, and drawn so on purpose: no
    hole is reported, and reversing the outer part alone would fill it,
    which `usedBy` says ("breaks", reason "knockout"). GoogleSansFlex's
    black circled digits are drawn this way; its only finding is 4.30 on the
    circle, against the convention, with its nine knockouts. The large 4-axis
    designspace has none. The checks cost under a second on either.
- **`designspace_lint.direction`**, the rule as a public module, so that a
  fix and the check cannot disagree: `expected_directions(glyph, layer,
  convention="postscript")` gives `{contour index: 1 (counter-clockwise),
  -1 (clockwise) or None}` (None: the rule cannot say), with
  `contour_roles`, `crossing_pairs`, `component_pieces`, `lost_ink`,
  `flatten`, `signed_area` and `read_outline` underneath.
- **`designspace_lint.topology`**, the rule as a public module: `GlyphMasters`
  (the same fields as Font-Rover's), `BuriedPointChecker` (`.at(location)`
  for one location, `.wandering()`), `buried_points_surfacing`,
  `sample_locations` and `resolve_axes_between` (what "auto" comes to for a
  glyph), `segment_turnovers`, `curve_loops` and `Sampling` (the grid and
  samples, shared by glyphs of the same masters), `point_at`, `point_tags`,
  and `master_scalars_at`, the
  masters' weights at many locations at once (fontTools' `getMasterScalars`,
  over arrays).

### For consumers

- `CodeInfo.topology_only`, like `interpolatable_only`.
- New group `direction` (4.29-4.31). New `raw_data` keys, in `RAW_KEYS`:
  `componentIndex` (a 4.29 locator, with `baseGlyph`), `componentPath`,
  `cause`, `holes`, `determinant`, `reverse`, `usedBy`, `convention`,
  `clockwiseGlyphs`, `votedGlyphs`; `contours` carries another meaning for
  4.30, which its text gives.
- New `raw_data` keys, in `RAW_KEYS`: `points`, `normalizedLocation`,
  `correspondence`, `axesBetween`, `segments`, `curves`. `location` and `tolerance` carry another meaning for
  4.27/4.28, which their text gives: user values, and units.
- Font-Rover: 4.27/4.28 are its 4.104/4.105, with the same rule, results and
  severities. Its own copies can go, and `GlyphMasters` can be passed to
  `designspace_lint.topology` as it is.

## [0.10.0] - 2026-11-25

The component graph, contour start points and directions read by lining the
points up, point correspondence between neighbouring masters only, every
`raw_data` key documented, and full runs 25-55 % faster.

### Added

- **The component graph of each master, and its open contours** (category 4,
  group `components`, reported by the glyphs phase in every master's own
  layer). Each was built with ufo2ft 3.9, static and variable, TrueType and
  CFF:
  - **4.24 COMPONENT_RING**, error: glyphs that use each other as components,
    or one that uses itself. Every build stops with RecursionError, in
    whichever master the ring is. One finding per ring per master;
    `raw_data["links"]` maps each glyph of the ring to its bases in it.
  - **4.25 MISSING_COMPONENT_BASE**, error: a component whose base the build
    cannot find. CFF and CFF2 stop (MissingComponentError); TrueType drops the
    component with only a log line. A base that a non-default master lacks
    but the default master has is sparse there, not missing, and is not
    reported. `raw_data["missingBases"]`.
  - **4.26 OPEN_CONTOUR**, warning: every build closes an open contour with a
    straight line from its last point to its first. `raw_data["contours"]`.
- **4.5 and 4.9 say when a contour only starts elsewhere.** When a master's
  contour has the default master's points drawn from another start point, or
  the other way round, its curve types differ (4.5, 4.9) and the masters as
  drawn do not build, so both stay errors. Their `raw_data` now carries
  `reference` (the default master's label) and `realign`: for 4.5, per master,
  `{"proposedStart": k, "reversed": bool}`; for 4.9, per master, a list of
  `{"contour": i, "proposedStart": k, "reversed": bool}`. `proposedStart`
  indexes the target contour's points as drawn in the UFO; with `reversed`,
  the contour reads k, k-1, k-2, ... The details name the start too.
- **4.8 carries the same `reference` and `realign`** for a contour that runs
  the other way.
- `designspace_lint.contours`: `align_contour(reference, target)` and
  `readings(...)`, the rule behind both, public so a host's fix and the check
  agree. Of the readings of the target whose point types match the
  reference's, the best is the one whose points lie closest, each contour
  scaled into its own bounding box.
- **4.14 carries `proposedOrder`**: fontTools' matching, for each item of
  the pair's first master (`raw_data["masters"][0]`), the item of the second
  that matches it. Items as interpolatable lists them: the glyph's own
  contours, then one item per component (measured on its decomposed outline),
  so the first entries, one per own contour, index the UFO's contours. It was
  only in the details text.
- **`--json` writes `raw_data`** for every finding: contour indexes, proposed
  start points, the masters of a finding's groups. Sets are written as
  sorted lists.
- `checkers.kerning.group_overlap_findings(groups, source_name=..., location=...)`:
  5.8 for one font, public like `unicode_findings`, so a host that checks a
  standalone UFO need not keep its own copy.
- **Every `raw_data` key is documented.** `CodeInfo.raw_keys` lists every key
  a code's findings may carry (the locators first), and `codes.RAW_KEYS` says
  what each of the 120 keys means, so a fixer, a script or an AI assistant,
  can act on documented data instead of the wording. A test fails any finding
  that carries a key its code does not list.
- `checkers.components.component_findings(layer, ...)`, public like
  `unicode_findings`: the three checks for one layer, so a host checking a
  standalone UFO runs the same rules. `build_layer=False` reports a layer no
  build reads (a background) at warning severity and skips its open contours.
  Also public: `component_graph`, `component_rings`, `reaching_rings`,
  `open_contour_indices`.

### Fixed

- **A component ring no longer stops the construction phase.** It used to end
  with "0.1 the construction checks stopped early: RecursionError" and lose
  every 4.20/4.21 finding; now a glyph whose components lead into a ring is
  left to 4.24, and `construction.component_y_min` returns None for it.
- **4.8 no longer misfires on a contour that overlaps itself.** The sign of
  the area through all its points was the whole test; a contour whose parts
  run opposite ways and nearly cancel has no single direction, and one in a
  large 4-axis designspace read "71 masters CW vs 1 CCW" while every part of
  it ran the same way. Where the default master draws the same point
  structure, a contour now counts as reversed only when its points line up
  best read backwards (`contours.align_contour`).
- **Progress and cancel reach inside every phase that walks the glyphs.** The
  progress callback went to the glyphs phase only, and every other phase
  counted as one unit, so the bar stood still through the point-correspondence
  phase (about a minute on 84 masters) and then jumped. Now the glyphs,
  interpolation and construction phases each count one unit per glyph and
  report every glyph ("Checking point correspondence (12/980)"), and with
  discrete axes the bar runs once over all slices instead of starting over.
  The cancel flag, polled only between phases and findings, is now polled
  per glyph too: a phase with nothing to report used to finish before a
  cancel took effect.
- **The point-correspondence phase compares only neighbouring masters**
  (4.14–4.17). Without scipy, fontTools' interpolatable compares each master
  with the one before it in the list, and the list was sorted by distance from
  the default: the two ends of a slant axis came next to each other, with no
  instance between them, and their near mirror images read as contours in
  another order, start points moved and contours thinning out. The phase now
  builds the tree scipy would (a minimum spanning tree of the normalized
  locations, in pure Python), per glyph over the masters that draw it, and
  runs interpolatable on each of its edges. On a large 4-axis designspace (84
  masters) the findings went from 323 to 25, the same glyphs, codes and
  contours as with scipy. On GoogleSansFlex (657 sources, 441 of them sparse
  layers) it finds all 21 of fontTools-with-scipy's and 11 more: fontTools
  spans its tree over every master, so a glyph most masters lack is compared
  across whatever ancestor has it, while the per-glyph tree compares true
  neighbours (A between width 25 and 100 at one optical size, with no master
  between). scipy is not needed; the `interpolatable` extra (munkres) still
  covers contour matching in glyphs of more than six contours.

### Performance

- **Glyph lookups are about four times cheaper.** Each master's layer and
  glyph names are looked up once per run instead of on every glyph: fontParts
  lists every glyph name to test membership on each `font[name]`, and did so
  twice per lookup.
- **The glyphs phase reads each glyph once per master**, through defcon when
  the glyph has one under it, into a recording that the structure, contour
  and direction checks all read from. fontParts wraps every contour and point
  it hands out, and reading through it was most of the phase.
- **A full run is 25-40 % faster, and with `--interpolatable --construction`
  35-55 %.** A large 4-axis designspace (84 masters): 45 s to 34 s, and 95 s
  to 61 s. GoogleSansFlex (657 sources): 142 s to 87 s, and 419 s to 191 s.
  Its point-correspondence phase alone takes 135 s, against 426 s for
  fontTools' interpolatable with scipy over the same open fonts. Memory is
  unchanged.
- **The point-correspondence phase reads each glyph once per master**, into a
  recording it replays, instead of drawing it through fontParts on every
  comparison. With the neighbour tree above it runs faster than before
  despite comparing more pairs, and faster than fontTools with scipy.

### For consumers

- New codes 4.24, 4.25, 4.26 in `CODES` (group `components`, "Components and
  contours"), with locators `glyphName`, `sourceName`, `layerName`, and for
  4.24 also `glyphNames`.
- 4.14–4.17 now name different master pairs (`raw_data["masters"]`,
  `["pairs"]`): neighbours in the designspace. Where several neighbours are
  equally close the pair can differ from scipy's choice.
- New: `CodeInfo.raw_keys`, `codes.RAW_KEYS`, `contours.align_contour` /
  `readings` / `Alignment`, `checkers.components.component_findings` and
  friends, `checkers.kerning.group_overlap_findings`.
- 4.5, 4.8 and 4.9 may carry `reference` and `realign`; 4.14 carries
  `proposedOrder`. In `realign`, `proposedStart` indexes the contour's points
  as drawn in the UFO. 4.15's own top-level `proposedStart` is unchanged:
  fontTools' index, counted as interpolatable reads the contour (from its
  first on-curve point).
- 4.8 now reports fewer contours: a sign of the area that differs from the
  default master's is no longer enough when the points line up as drawn.
- Progress: the glyph phases report per glyph, so `on_progress` is called far
  more often during `--interpolatable` and `--construction` runs, with
  messages like "Checking point correspondence (12/980)". The total now
  counts one unit per glyph for each glyph phase.
- `BaseChecker._own_glyph` and `_own_keys` are instance methods now, and
  `_own_keys` returns a frozenset (private API, mentioned for anyone who
  subclassed a checker).

## [0.9.0] - 2026-11-23

Glyph compatibility findings that a build does not survive are now errors.

### Changed

- **4.0, 4.1, 4.3, 4.4, 4.5 and 4.9 are errors** (were warnings). Each was
  built with ufo2ft 3.9, two masters with one glyph changed:
  - 4.0 (contour count), 4.3 (on-curve points), 4.4 (off-curve points) and
    4.5 (curve types): the variable TrueType build stops in cu2qu ("fonts
    contains incompatible glyphs"), and the CFF2 build stops as well. With
    quadratic outlines, which cu2qu leaves alone, the TrueType build goes
    through but varLib skips the glyph's variations ("incompatible masters;
    skipping") and it stays in the default master's shape.
  - 4.1 (different components): the TrueType build skips the glyph's
    variations, as for 4.19; CFF2 decomposes the components and silently
    morphs one base into the other.
  - 4.9 (incompatible structures) is reported together with those, for the
    same differences.

  Their `details` now say so. The codes keep their meaning (4.0–4.10 still
  match designspaceProblems); only the default severity changes.
- **4.8 (contour direction) stays a warning**: both builds succeed and the
  glyph varies, through a twisted shape halfway along the axis.
- **4.19 stays an error**: a font that builds with one glyph frozen in one
  master's shape is exactly the silent defect an error is for.

### Removed

- `construction.UNKNOWN` and `construction.ACCENT_CATEGORIES`, deprecated in
  0.8.2. `component_role` returns `BASE` or `ACCENT`; the rule is
  `BASE_CATEGORIES`.

### For consumers

- `CODES[(4, n)].default_severity` and `severities` are now `SEVERITY_STRUCTURAL`
  for n in 0, 1, 3, 4, 5, 9, and the CLI prints them as `error`. A host that
  reads severities from `CODES` (or from `effective_severity`) needs no code
  change, but a glyph with incompatible masters now counts as an error in its
  totals and filters. A host with its own list of blocking codes may want to
  compare it with the new defaults.
- The CLI's exit code is unchanged: 1 whenever there are problems.
- `construction.UNKNOWN` and `ACCENT_CATEGORIES` are gone (see Removed).

## [0.8.4] - 2026-11-23

A 4.10 fix for layer masters.

### Fixed

- **4.10 DIFFERENT_UNICODES** no longer compares layer masters
  (`<source layer="...">`). ufo2ft compiles a layer master without a cmap and
  varLib takes the cmap from the default master, so a layer glyph's unicodes
  never reach the font; editors leave them empty, and every such glyph was
  reported (e.g. "U+0048 vs (none)"). Built with ufo2ft 3.9: the variable font
  maps U+0048 to H whether the layer glyph has no codepoint or a different
  one. Whole-UFO masters are compared as before. Reported by TDKit.

### For consumers

- 4.10 is no longer produced for a glyph whose only disagreeing master is a
  layer master; its `raw_data` groups no longer list layer masters.
- No API changes. `construction.UNKNOWN` and `ACCENT_CATEGORIES` stay
  deprecated and are still due for removal in the next minor release.

### Changed

- CI and the publish workflow use the Node 24 majors of the GitHub actions
  (checkout v7, setup-python v7, upload-artifact v7, download-artifact v8).

## [0.8.3] - 2026-11-02

Codepoints within one master, at Font-Rover's request.

### Added

- **4.22 DUPLICATE_UNICODE** (error): a codepoint given to more than one
  glyph of a master. ufo2ft builds every master's cmap, the default or not, a
  UFO or a layer of one, and stops on the second claimant: "cannot map
  'A.alt' to U+0041; already mapped to 'A'". Until now nothing reported it:
  4.10 compares one glyph across masters. Glyphs in the designspace's
  `public.skipExportGlyphs` claim nothing, since the build drops them first;
  a UFO's own key is ignored in a designspace build, by ufo2ft and fontmake
  alike, so it does not excuse a duplicate here. Background and other
  non-master layers are not checked. A duplicate in one master only also
  gives 4.10 for the glyph whose unicodes now differ; both are right.
- **4.23 MULTIPLE_UNICODES** (information): a glyph with several codepoints.
  Legal (space and no-break space, Omega and Ohm); worth knowing because tools
  that read `glyph.unicode` see only the first.
- Both run in the `glyphs` phase, also on a designspace with a single master.
  They read defcon's `layer.unicodeData`, so no glyph is loaded except those
  with several codepoints.
- `unicode_findings(layer, *, source_name, layer_name=None, location="",
  glyphs=None, glyph_order=None, skip_export=())`: the same check on one
  layer, for a host that checks a standalone UFO. `glyph_order` defaults to
  the layer's font's; pass the UFO's `public.skipExportGlyphs` as
  `skip_export` when the UFO is built on its own.

### For consumers

- New group `unicodes` ("Unicodes") in `GROUPS`; 4.22 and 4.23 are in it.
- 4.22 `raw_data` (all locators): `glyphName` (the first claimant),
  `glyphNames` (every claimant, in the order ufo2ft reads them: `.notdef`,
  then the glyph order, then unlisted names by name, so `[0]` is the glyph
  it keeps), `codepoint` (int), `sourceName`, `layerName` (None for a UFO's
  default layer). One row per master and codepoint; a layer two sources share
  is checked once.
- 4.23 `raw_data` (all locators): `glyphName`, `codepoints` (ints, in the
  glyph's own order, so `[0]` is `glyph.unicode`), `sourceName`, `layerName`.
- `lint(..., glyphs=[...])` reports a 4.22 codepoint when any of its
  claimants is among the glyphs, and 4.23 only for those glyphs.
- To upgrade a uv lock whose index cache predates the release:
  `uv lock --upgrade-package designspace-lint --refresh`.

## [0.8.2] - 2026-10-18

The construction check tells bases from marks by whether they are letters.

### Changed

- **`--construction`: a component is a base when its unicode is a letter**
  (Lu, Ll, Lt, Lo), and a mark otherwise. Fonts encode marks in odd places --
  a hook as U+2440 OCR HOOK (So), a comma accent in the private use area (Co)
  -- and 0.8.1 took those for bases, so a glyph such as `uni1EDE` (hook.uc +
  O-horn) was never reordered. Digits (Nd) and components with no unicode are
  marks too; a "_" ligature weighs as many bases as it has letter parts. The
  rule applies when a glyph has both a letter and a mark.
- 4.21 now notes the components ordered as marks for want of a unicode (and
  marks with no outline to measure); it no longer means "left unordered".
  Its title is now "Component placed without a unicode".

### Deprecated

- `construction.UNKNOWN` (no longer returned by `component_role`) and
  `construction.ACCENT_CATEGORIES` (replaced by `BASE_CATEGORIES`). Both go
  in the next minor release.

### For consumers

- `canonical_component_order` and `component_role` keep their signatures;
  `component_role` returns only `BASE` or `ACCENT` now, with the reason still
  set when no unicode was found. Reason strings are unchanged.
- `raw_data` of 4.20 and 4.21 is unchanged.
- To upgrade a uv lock whose index cache predates the release:
  `uv lock --upgrade-package designspace-lint --refresh`.

## [0.8.1] - 2026-10-18

An opt-in check of how composites are built.

### Added

- **`--construction`: the house order of composites (opt-in).** A convention,
  not a build consequence, so it runs only when asked for
  (`lint(..., construction=True)`). Bases go first, heaviest first; then the
  marks from the bottom of their placed outline up. A component is a mark when
  its base glyph's unicode (or, failing that, its unsuffixed name's) is in
  category Mn, Me, Sk or Lm; a "_" name without a unicode is judged by its
  parts. Unknown components are ordered as marks when the glyph has a known
  base, and left alone otherwise.
  - **4.20 COMPONENT_ORDER_CANONICAL** (warning): masters whose components are
    in another order. `raw_data`: `glyphName`, `locationType: "groups"`,
    `groups` (`order1`, … → source labels, largest first), `current` and
    `expected` (same keys → base glyph names), `expectedDiffers` (true when
    the marks stack differently in different masters, so their expected
    orders differ).
  - **4.21 COMPONENT_ROLE_UNKNOWN** (information): components the rule cannot
    place. `raw_data`: `glyphName`, `components` (list of `index`,
    `baseGlyph`, `reason`, `sources`).
- **`canonical_component_order(glyph, font, layer=None)`** and
  **`component_role(font, base_name)`**, public, in
  `designspace_lint.construction`: the rule itself, for an editor's fix.

### For consumers

- New codes `(4, 20)` and `(4, 21)` in group `construction` ("Composite
  construction"), phase `construction`, locator `glyphName`. Both are
  reported only with `construction=True`; `CodeInfo.construction_only` says
  so, like `interpolatable_only`.
- New `lint`/`iter_lint`/`lint_path`/`Linter` keyword `construction=False`,
  and `"construction"` is accepted by `phases=` and honours `glyphs=` when
  the phase is on.
- No existing code changed its number, severity or meaning.
- To upgrade a uv lock whose index cache predates the release:
  `uv lock --upgrade-package designspace-lint --refresh`.

## [0.8.0] - 2026-10-18

A check for composites whose masters order their components differently.

### Added

- **4.19 COMPONENT_ORDER: the same components in a different order** (error).
  varLib pairs a composite's components by position, so masters that use the
  same bases in another order do not match. Checked with ufo2ft: a TrueType
  build warns "incompatible masters; skipping" and the glyph never varies; a
  CFF2 build decomposes the components and quietly morphs one into the other.
  Until now this surfaced only as 4.9, which did not say why; 4.1 compares
  which components are present and stayed silent. When the order is the only
  difference, 4.19 replaces 4.9 for that glyph; with other differences too,
  both are reported. `raw_data`: `glyphName`, `locationType: "groups"`,
  `groups` (`order1`, `order2`, … → source labels, largest first) and
  `orders` (the same keys → the base glyph names in drawing order).

### Fixed

- **4.1 missed a master without a component when another master used it
  twice.** The repeat counted as a master that had it, so with three masters
  `i dotaccent dotaccent` / `i dotaccent` / `i` reported nothing about the
  third. `presentIn` no longer lists a master twice.

### For consumers

- New code `(4, 19)` `COMPONENT_ORDER` in `CODES`, group `compatibility`,
  severity error, locator `glyphName`. Order-only glyphs that used to show as
  4.9 now show as 4.19 instead.
- 4.1 can now fire where it did not, and its `presentIn` has no duplicates.
- No other code changed its number, severity or meaning.
- To upgrade a uv lock whose index cache predates the release:
  `uv lock --upgrade-package designspace-lint --refresh`.

## [0.7.0] - 2026-09-28

The test suite now covers every code, and the names deprecated in 0.6.0 are
removed.

### Removed

- `glyph_order._raw_glyph_order` and `glyph_order._first_wins`. Use
  `raw_glyph_order` and `dedupe_glyph_order`.
- `GlyphsChecker.check_glyphs()`. Use `lint(designspace, phases=["glyphs"],
  glyphs=[...])`, which also does the discrete-axis slicing itself.

### Added

- **Every live code is produced by at least one test, and the suite enforces
  it.** A full `pytest` run now fails when a code that is not retired was
  never produced. An unexercised check is how four of them went silent before
  0.1.2. 18 codes had no test: 0.0, 1.0, 1.3, 1.8, 1.13, 2.2, 2.7, 3.1, 4.10, 4.17, 5.1, 5.7,
  5.9, 6.1, 6.2, 7.4, 7.6 and 8.0.
- **More locators.**
  - `sourceName` on the per-master kerning (5.x), font info (6.x) and
    unreadable-features (8.0) findings.
  - `instanceIndices` on 10.2: the instances whose labels are all elided.

### Fixed

- **2.7 (layer not found) was skipped when a checker was given only a
  document**, even though the source path fontTools reads is absolute. It now
  needs a document folder only for a relative path.

### For consumers

- The removals above are the only breaking change, and they only affect code
  that did not act on the 0.6.0 deprecation warnings.
- New locators: `sourceName` on 5.0–5.3, 5.5–5.9, 6.0–6.2 and 8.0, and
  `instanceIndices` on 10.2. `raw_data` gained keys and lost none.
- No code changed its number, severity or meaning.
- To upgrade a uv lock whose index cache predates the release:
  `uv lock --upgrade-package designspace-lint --refresh-package designspace-lint`.

## [0.6.0] - 2026-09-28

A public surface for tools that show the findings. It was agreed with
Font-Rover, the editor the checks came from, so that a new release needs no
code changes on its side.

### Added

- **`designspace_lint.codes.CODES`**, a catalogue of every
  `(category, code)`. Each entry has a title, a stable `group` slug and group
  title, the default severity and every severity the code can take, the
  phase, whether it needs `interpolatable`, whether it is `retired`, and its
  `locators`.
  - A test keeps the catalogue in step with the source.
  - The suite checks every finding it produces against the catalogue, and a
    run over the audit's probe designspaces exercises most codes for real.
  - Codes that are declared but never reported (1.5, 1.10–1.12, 2.8, 2.9,
    9.1, 9.2) are listed as retired, and their numbers stay taken.
- **Every result from `lint()` carries an explicit `severity`.**
  `effective_severity(result)` gives the same answer for results from a
  checker called directly. The CLI uses it too.
- **Locators**: `raw_data` keys that are guaranteed per code, listed in
  `CODES[...].locators`.
  - 10.0 and the 3.x instance findings now carry `instanceName` and
    `instanceIndex`.
  - 2.x source findings carry `sourceName`.
  - 4.11 carries `axisName`.
- **Scoped runs**: `lint(..., phases=[...], glyphs=[...])`, also on
  `iter_lint`, `lint_path` and `Linter`. "file" and "geometry" always run,
  and `glyphs=` restricts the glyph phases.
- **Public helpers**:
  - `label_for_source`
  - `raw_glyph_order` and `dedupe_glyph_order`
  - `undeclared_axis_dimensions` and `undeclared_axis_dimensions_from_string`,
    which list what fontTools will drop on read and so what a
    `DesignSpaceDocument.write()` would lose.

### Fixed

- **10.0 no longer flags an instance that has localised style names in any
  language.** The split keeps an instance's own localised names whenever there
  are any, and fvar then adds English from `stylename` itself. 0.5.0 skipped
  only an explicit `xml:lang="en"`, so a document with German names alone got
  a finding for every instance. The DSSketch agent reported it, and it is
  confirmed in `designspaceLib/split.py` and `varLib._add_fvar`.

### For consumers

- New public names: `CODES`, `CodeInfo`, `code_info`, `effective_severity`,
  `label_for_source`, `raw_glyph_order`, `dedupe_glyph_order`,
  `undeclared_axis_dimensions`, `undeclared_axis_dimensions_from_string` and
  `StrayDimension`.
- New parameters `phases=` and `glyphs=` on `lint`, `iter_lint`, `lint_path`
  and `Linter`.
- Deprecated, and removed in 0.7:
  - `glyph_order._raw_glyph_order` and `glyph_order._first_wins`; use the
    public names.
  - Calling `GlyphsChecker(...).check_glyphs()` for a partial recheck; use
    `lint(..., phases=["glyphs"], glyphs=[...])`.
- `raw_data` gained keys and lost none.
- No code changed its number, severity or meaning, apart from the 10.0 fix
  above.

## [0.5.0] - 2026-09-28

Prompted by an independent coverage audit (`docs/audit/2026-09-coverage/`).
Every claim acted on here was checked again against fontTools 4.65 and ufo2ft
3.9 source first, often by building the tables in memory (`VERIFICATION.md`
there). Several claims did not hold as written, and one of ours had gone
stale. The new rules were then run over real documents: the Amstelvar A2 and
reference designspaces, GoogleSansFlex, and 72 local DS5 files with labels.

The version jumps from 0.1.2 to 0.5.0. The work was done in steps that were
never published, and the repository still carries v0.3.x tags from the
application these checks were extracted from.

### Fixed

- **Checks no longer disappear silently.**
  - A check that raised used to be logged and dropped, along with the rest of
    its phase, while the exit code looked normal. It is now a finding of its
    own (**0.1**). Three such crashes were real and are fixed as well:
    - a rule with no `<conditionset>` took every later rule with it;
    - two instances at one location with no family name lost 3.4;
    - an instance naming an unknown location label stopped the glyph-order
      phase.
  - **One discrete slice no longer silences the next.** The structural stop
    was reset once per run, not once per slice. After a problem in the
    upright, every italic slice was checked for its file and nothing else.
  - **A designspace with only discrete axes** reported "no axes defined" in
    every slice and then stopped. Each slice has no axes by construction, so
    the document is now checked once for its axes, before it is split.
  - **A bad `<variable-fonts>` entry no longer blanks the discrete slices.**
    fontTools resolves the declared variable fonts while it splits the
    document, and raises on 1.19 or 1.20. The slices are now cut from a copy
    that declares none.
- **A missing UFO no longer stops the run.** 2.1 and 2.2 are still errors, but
  the masters that did open are checked. On Amstelvar A2 v2, 13 of 150 UFOs
  are missing and the other 137 used to go unexamined. 4.11 says when its span
  was measured without some masters.
- **2.3 and 3.2 could never fire.** fontTools drops a location dimension that
  names an undeclared axis while it reads the file. What is left is a log
  warning and a source quietly moved to that axis' default, usually after an
  axis was renamed. Both checks now read the file itself, and 3.2 covers
  location labels too.
- **Duplicate source locations are compared as varLib compares them (2.6)**,
  with omitted axes filled in. `{Weight: 900}` and `{Weight: 900, Width: 100}`
  at the default Width are one location to varLib ("Locations must be
  unique"), and they used to be two to us.
- **An empty glyph is judged the way varLib builds it (4.12).** When the
  default draws a glyph, varLib reads an empty copy in another master as
  missing and interpolates the outline across it. The copy's advance width
  still interpolates, because HVAR only skips 0xFFFF. So:
  - such a master is no longer compared in the outline checks, which used to
    report 4.0/4.2/4.9 incompatibilities the build never sees (on the Amstelvar
    reference Roman, 4.9 went from 136 to 106 and 4.0 from 82 to 53);
  - it leaves an axis-end gap (4.11) like a missing glyph;
  - 4.12 now says the outline skips the master while the advance width does
    not. It used to say "the shape collapses", which was wrong.
- **Rule glyphs are checked against the default master (7.5)**, minus
  `public.skipExportGlyphs`, which is what varLib checks them against.
  Checking the union of all masters passed a glyph drawn only in a sparse
  master, and the build then refused the rule. This is now an error.
- **7.0 reported the wrong rule.** It flagged an empty `<conditionset/>`,
  which the spec defines as always-on. It missed the case that matters: a rule
  with no conditionset at all, which never applies and which fontTools drops.
- **Font info is compared against the designspace default (6.x)**, not against
  whichever source is listed first.
- **The whole-document checks run once in every designspace**, not once per
  slice.

### Changed

- **A master with no kerning (5.0) is a warning, not a structural error**, and
  says what happens. Since ufo2ft 3.9 (ufo2ft#995) such a master is skipped and
  the kerning interpolates across it. Up to 3.8, every pair resolves to 0
  there, which is what the old message described.
- **A map without an entry at the axis minimum or maximum (1.6, 1.7) is an
  error.** varLib refuses to build it. Neither finding stops the run.

### Added

- **Axes and avar2 (category 1)**
  - **1.15**: an axis map with no entry at the axis default. varLib refuses
    it: "there must be a mapping for the axis default value".
  - **1.16**: a discrete axis whose default is not one of its values. The
    masters at the default fall into no slice.
  - **1.17**: no continuous axis at all. This is information only, because a
    family of static fonts is a fine thing to describe this way.
  - **1.18**: an avar2 mapping whose input is the default location. varLib
    keeps it only as the base of a variation store that it then discards, so
    the mapping never applies and every other mapping is measured from it.
    With Weight 100/400/900, adding `400 → 650` to `900 → 700` moves
    normalized 1.0 from 0.6 to 0.1. Found in Amstelvar A2 v2
    (`YTOS 11 → 10`).
  - **1.19–1.22**: the variable fonts a DS5 document declares.
    - 1.19: an unknown axis; splitting raises on it.
    - 1.20: a range over a discrete axis; splitting raises on this too.
    - 1.21: a subset that selects nothing, so the font is silently never
      built.
    - 1.22: `userdefault="0"`, which fontTools reads as not set
      (`userDefault or axis.default`).
  - **1.23**: two avar2 mappings whose inputs normalize to one point. varLib
    stops with "Locations must be unique", and that includes two
    default-input mappings on different axes.
  - **1.24**: a mapping that names an unknown or discrete axis. The split
    drops it, silently for an input. When the name is an axis tag, the
    finding suggests the axis name.
  - **1.25**: a mapping value past the axis end, which is clamped. This hits
    51 of 93 mappings in the Amstelvar A2 Roman and 37 of 100 in the Italic.
  - **1.26**: an output past the outermost master on that axis. It moves
    nothing, or tapers back toward the default.
  - **1.27**: one mapping's output read as another's input. Deltas are
    evaluated before avar2 applies, so the chain never fires.
  - **1.28**: a hidden axis with masters that no mapping touches
    (information).
  - **1.29**: a visible axis that avar2 makes run backwards. This is decided
    on the avar table compiled in memory from the document, and only when a
    mapping writes to a visible axis.
- **Sources and instances (categories 2, 3)**
  - **2.10 / 3.11**: a source or instance at a discrete-axis value the axis
    does not declare. It belongs to no slice, and fontTools drops it without a
    message.
  - **3.12**: an instance naming a location label that does not exist. The
    file reads, but the split and the build fail on it.
  - **3.13**: two instances with one family and style name at different
    locations.
- **Point by point, on request: `--interpolatable`** (`lint(...,
  interpolatable=True)`). This runs fontTools' `varLib.interpolatable` over
  the masters that are already open, and catches masters that agree on every
  count but interpolate badly.
  - **4.14**: contours in a different order.
  - **4.15**: a contour that starts at a different point, or runs the other
    way.
  - **4.16**: a contour that thins out halfway.
  - **4.17**: a contour that kinks halfway (information).
  - **4.18**: glyphs left unchecked for want of a solver (scipy or munkres;
    the new `interpolatable` extra installs munkres).

  A problem shared by several master pairs is one finding.
  - **Amstelvar reference Roman:** 8 × 4.14, 16 × 4.15, 25 × 4.16 and
    1 × 4.17. The run takes 27 s instead of 13 s.
  - **GoogleSansFlex** (657 masters, where 0.1.2 found nothing): reversed and
    rotated start points in 4 glyphs, `backslash` among them, contour order in
    1 and thinning in 3. The run takes 5 min 20 s.
- **7.7**: two rules that substitute one glyph where their regions overlap.
  varLib does not settle this by declaration order. It numbers the lookups by
  sorting their substitutions, so with `a → a.zzz` declared before
  `a → a.aaa`, the variable font shows `a.aaa` and static instances show
  `a.zzz`. The finding names the rule the variable font will use.
- **Labels, a new category 10**: what the build makes of DS5 axis and
  location labels.
  - **10.0: the instance name the variable font actually gets.** When a
    document has labels, splitting it for the build names each instance from
    the labels at its location, and a `stylename` without `xml:lang="en"` is
    replaced by that name in fvar. This is an error when the name is empty,
    which happens when every label there is elidable and there is no
    `elidedfallbackname`. In the local corpus, 50 of 72 labelled documents
    give their Regular an empty name, and 54 rename at least one instance.
  - **10.1**: a value no label covers. It drops out of the derived name.
  - **10.2**: elidable labels with no `elidedfallbackname`.
  - **10.3**: a label outside its axis or outside a declared variable font. It
    is left out of STAT.
  - **10.4**: a location label that leaves an axis out, so it never names an
    instance.
  - **10.5**: range labels that are inverted, exclude their own value,
    overlap, or also carry a link (STAT then drops the range).
  - **10.6**: style links that point nowhere, or are missing while instances
    depend on the labels for them.
  - **10.7**: two labels at one value, and a discrete value without a label.
- **README: "What it does not see"**: generated features, compiled-table
  limits, renderers, muting. These are the things only a built font shows.

## [0.1.2] - 2026-09-23

### Fixed

- **Four checks had silently stopped working against fontPens 0.4** (4.0
  contour count, 4.3 on-curves, 4.4 off-curves, 4.5 curve type). They read a
  `DigestPointStructurePen` digest and matched on `("beginPath", ...)` tuples;
  fontPens 0.4 emits bare strings, so the parser found no contours and the
  four checks reported nothing — no error, no warning, four checks quietly
  doing nothing. They read the glyph directly now, which is simpler and not a
  bet on another project's internal format. The digest is still used where it
  belongs: as an opaque value for comparing structures (4.9).

  Found by comparing a run inside a host application (fontPens 0.2.4) with a
  run from the command line (0.4.0) over the same designspace: 2013 findings
  against 1821. The suite passed either way, because nothing asserted those
  four codes. Something does now.

## [0.1.1] - 2026-09-23

Found by running 0.1.0 over [Amstelvar](https://github.com/googlefonts/amstelvar-avar2),
a parametric family with 91–93 axes and up to 150 masters — a shape nothing in
the original test set resembled. Four of its five designspaces exposed a
different fault.

### Fixed

- **A source that does not name every axis is no longer an error (2.3).**
  Designspace 5 lets a source list only the axes it is not default on, and
  fontTools fills in the rest — `findDefault` itself relies on that. Reading an
  omitted axis as missing produced **1518 structural errors** on a 93-axis
  designspace and stopped the run before a single glyph was compared. What is
  reported now is the real error: a location naming an axis the document does
  not have.
- **An axis gap needs the glyph to vary on that axis (4.11).** A glyph whose
  masters all sit at one coordinate on an axis carries no delta along it, so
  nothing fades out and nothing reverts; only a glyph that varies and then
  stops short snaps back to the default master's shape. The old reading called
  every untouched glyph in a parametric family a gap: **18609 findings** on the
  italic sources, all of them meaning "this master does not change this glyph",
  which is what the arrangement is for.
- **A malformed kerning key no longer costs the whole kerning category (5.9).**
  One Amstelvar master has a pair with an empty first side; fontParts refuses
  the entire kerning object over it, and the phase died halfway, silently
  taking 517 findings with it. The kerning is now read around the normalizer,
  the unreadable keys are reported as a problem of their own, and the pairs
  that can be read are still checked.

### Added

- **4.13, a glyph drawn only in the default master.** It never varies, which
  is right for `.notdef`, `.null` and composed-accent helpers and an oversight
  for anything else. Reported once per glyph, as information. Previously these
  arrived as one axis-end error per axis: 25 such glyphs produced 150 errors.
- **`CheckResult.severity`**, an optional per-check override of the severity
  the category implies.

### Changed

- **Group members in a different order is informational (5.7).** ufo2ft sorts
  a group's members before use (`tuple(sorted(members))`), so the order never
  reaches the build. It is worth knowing when reading a diff of `groups.plist`
  and not worth an alarm — it was 846 of 1821 findings on one designspace,
  against 43 structural ones.

## [0.1.0] - 2026-09-22

First release. The checks were extracted from the font editor
[font-rover](https://github.com/typedev/font-rover), where they grew out of a
reimplementation of [designspaceProblems](https://github.com/LettError/DesignspaceProblems)
by Erik van Blokland — see [NOTICE](NOTICE).

### Added

- Ten check categories over a designspace and its UFO masters: file, axes,
  sources, instances, glyph compatibility, kerning, font info, rules, features
  and glyph order.
- `lint()` for callers whose fonts are already open, `lint_path()` for callers
  with a path, `iter_lint()` to stream results, and `Linter` for phase and
  progress control.
- A CLI: `designspace-lint <path>`, with `-v`, `-q` and `--json`, exiting 1 on
  problems and 2 when the designspace cannot be read.
- Checks whose rules were verified against fontTools and ufo2ft rather than
  assumed, and whose messages name what the build will do:
  - **4.11** a glyph that does not reach one end of an axis reverts to the
    default master's shape past its last master;
  - **4.12** a glyph left empty next to masters that draw it;
  - **5.0** a master with no kerning, where every pair resolves to 0;
  - **5.8** a glyph in two kerning groups of the same side, whose second group
    ufo2ft discards whole;
  - **8.3** `features.fea` mixed across masters, which silently moves the build
    off the variable-feature path.
- Layer-based designspaces are handled throughout: masters sharing a UFO are
  identified by path *and* layer, and glyphs are read from the layer a master
  actually draws.
- Codes 4.0–4.10 keep the meanings designspaceProblems gave them.
