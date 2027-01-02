# Gross earthworks on compound alignments

Use `alignment_checker.compound_quantities.compound_quantities` with a pinned
`WitnessScope`, explicit `SurveyMesh`, derivation revision, initial left and
right treatment revisions, and signed crossfall. The result reuses the
[existing exact daylight partition and gross measure records](CURVED_QUANTITIES.md).
Station and signed horizontal offset are canonical ground metres. Positive
offset points left and positive crossfall raises the design toward the left.
Terrain and design RLs use the same pinned vertical datum.

Supply a tangent, circular and clothoid sequence with exact canonical lengths
and coincident evaluated positions and tangent directions at element joins.
Curvature can jump at a join. Supply one constant grade, constant crossfall
and independently resolved treatment applicability for both sides over the
complete domain. The method takes applicability as an input. Resolve heights,
zones and any competing treatments before computing quantities.

## Formation and survey domain

The treatment schedule follows the model's independently bound side
transitions, linear method and endpoint policy. Continuous transitions use
linear interpolation of the resolved dimensions. Source and target must
have the same platform slot, ordered leg slots, daylight permissions and
transverse slope in each leg. Widths and the runs and rises of constant-slope
legs can change. In this subset every design face is affine in station and
offset. Interior abrupt transitions retain two inward contacts and contribute
zero area at the seam. Walls and changing transverse slopes require a
different model.

Provide explicit triangle connectivity in station, signed offset and absolute
RL. Each triangle represents an affine surface in those coordinates. See the
[survey interpolation assumptions](CURVED_QUANTITIES.md#survey-evidence)
before using evidence derived from a world-coordinate TIN.

The calculation splits at plan joins, transition endpoints, survey triangle
boundaries, moving survey and design edge intersections, and signed-height
roots along panel boundaries. It resolves the first authorised daylight
independently on each side. Missing coverage within the search extent or
missing first contact withholds gross quantities. Contradictory survey or
unsupported geometry raises `ValueError`. Rational-only event stations
remain available exactly. Inspect `partition.status` before exporting
binary64 split stations.

## Area and volume

With signed curvature κ and signed offset u, the horizontal Jacobian is
`1 − κu`. The calculation requires this factor to be positive throughout
a uniform strip containing the complete search on both sides. It also
requires a cumulative heading-variation bound strictly below π/2. The
bound is the sum of each element's length times the mean of the absolute
endpoint curvatures. At any two stations, the line of constant offset
between them then advances strictly in the direction of the starting
tangent. Distinct station normals within the strip cannot meet. These are
sufficient geometric checks for this integration domain.

At each station the transverse area and volume integrals use that
Jacobian. For a side with signed curvature k in its outward direction,
daylight distance L contributes `L − kL²/2` to horizontal area per metre
of station. Cut and fill separately contribute `A − kM`, where A is
the transverse integral of absolute vertical depth and M is its first
moment about the axis. Zero contours are affine within the split cells.
With affine curvature, the volume integrands on those cells have degree
at most four. An exact rational open five-point Newton-Cotes rule integrates
them.

## Verification and remaining scope

Run `python -m pytest tests/test_compound_quantities.py`. In the synthetic
100 m control the left platform widens from 2 m to 4 m between stations 10
and 90 m. Plan joins at 20 and 60 m bound a clothoid ramping from zero
curvature to 1/64 m⁻¹. Its incoming tangent and outgoing circular arc extend
to the domain limits. An independent polynomial antiderivative gives
915609/1024 m² and 142003179/204800 m³. The tests compare exact rational
results and inward contact distances, reflect the curve and treatment, and
reverse the terrain and batter heights to control gross cut. They also check
tangent equivalence, mesh order, coverage and first-daylight gaps, invalid
scope, incompatible transitions and folded or unsupported sweep geometry.

The result is a scalar horizontal area and gross in-place cut and fill.
Footprint polygons for exclusion clearance, world TIN integration, changes
of batter slope, layers, material ownership, representative convergence and
native comparison require separate evidence. Native 12d qualification remains
under [issue #14](https://github.com/Chain-Frost/alignment-checker/issues/14).
