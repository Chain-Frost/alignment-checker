# Gross earthworks on a circular alignment

Use `curved_quantities.curved_quantities` with a `WitnessScope`, a
`SurveyMesh`, a derivation revision, initial left and right treatment
revisions and a constant crossfall. The scope must have one circular or
tangent plan element and one constant grade. Station is canonical
horizontal ground distance in metres. Signed horizontal offset is positive
left and crossfall is rise per metre toward positive offset. Terrain and
design elevations use the pinned vertical datum in metres.

Resolve each side's treatment before calling. The derivation revision
identifies the input survey model and the selected treatment schedule.
The function follows declared, interior abrupt transitions and verifies
the source treatment and endpoint policy at every seam. Each side keeps
its preceding treatment until its own transition. The two inward limits
at a seam may have different design elevations and daylight offsets.
Survey levels must agree where coverage adjoins on either side of the
seam. A seam has zero plan area. This calculation neither selects
applicable treatments from height and zone rules nor models a gradual
transition.

## Survey evidence

Supply explicit triangle connectivity in station, signed offset and RL.
Faces are planar in these coordinates. This is a station–offset terrain
model with its own interpolation and revision. Mapping world-coordinate
TIN vertices into station–offset coordinates and joining them with straight
edges generally changes the terrain surface. For example, on a circle
`E(s,u) = E_c + (R − u) cos(s/R + θ₀)`, so a terrain plane with RL
proportional to easting is generally non-affine in station. A world triangle
edge also need not be straight in the strip. The caller must establish the
actual station–offset model and any error between it and source evidence.

The sweep splits at treatment seams and changes of survey-panel order
or height sign. It retains the exact survey bounds and both inward
contacts at a seam. A coverage gap or missing first contact on either
side withholds all gross quantities. An exact rational result can coexist
with an unrepresentable binary64 station. Inspect `partition.status`
before exporting any split.

## Curvature and integration

With signed curvature κ and signed offset u, the map from station and
offset to horizontal position has Jacobian `1 − κu`. A full turn can
map distinct stations to the same world position. This implementation
requires an absolute turn below the binary64 full-turn constant and a
positive Jacobian over the entire authorised treatment search extent.
These are geometric scope checks. A tangent has κ = 0 and reduces to
the [tangent quantity model](SURVEY_VOLUMES.md).

For each side use its positive outward offset x and daylight distance L.
The section contribution to plan area is `L − kL²/2`, where `k = κ` on
the left and `k = −κ` on the right. For cut and fill separately, let A
be the transverse integral of absolute vertical depth, and M that
depth's first moment about the axis. The section contributes `A − kM`
to its corresponding volume integral over station. Clipping transversely
at every sign change preserves gross cut and fill even when the net
volume is small. On each open station cell, the contact and sign-zero
tracks are affine. Transverse areas have degree at most two in station
and the first moments degree at most three. Exact rational three-node
quadrature integrates these polynomials.

Run `python -m pytest tests/test_curved_quantities.py`. The synthetic
64 m radius control has 50 m at radii 60–68 m and 50 m at radii 58–68 m.
The two annular sectors give `900 − 500/64` m². The fill is
`700 − 400/64` m³. Reversing curvature without swapping sides changes
the correction's sign. The suite also checks mixed cut and fill,
a moving first contact, tangent equivalence and survey gaps.

The footprint output is scalar horizontal area. It cannot establish
clearance from a spatial exclusion. Compound plan geometry, world TIN
integration, gradual treatment changes, footprint polygons, structures,
material and layer ownership, representative convergence and native
comparison remain open. Track native 12d evidence under
[#14](https://github.com/Chain-Frost/alignment-checker/issues/14).
