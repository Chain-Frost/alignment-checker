# Geological intersections and replacement

Use `geology.classify_geology` when interpreted stratum bases vary across
a reviewed formation footprint. Supply revisioned existing-ground and
design `GeologicalSurface` records, ordered `GeologicalLayer` records and
the geotechnical review revision. Each surface uses its own explicit
triangle connectivity. Vertex triples are east, north and reduced level
in metres in a single project ground-distance frame and vertical datum.
Each layer extends from ground or the preceding layer base to its own
base. Its classification and material come from the project review for
the applied loading, including the influence of any deeper weak layers.

The union of design triangles defines the scope for the calculation.
Review it against the complete construction footprint before calling.
Ground and every layer base must cover that union. Meshes may extend
outside it. A layer may thin to zero where the next geological base
coincides with it. Crossed horizons, overlaps, gaps and conflicting seam
elevations invalidate the calculation. Separately supply `GrossMeasures`
with the exact area, cut and fill controls for the same footprint and
levels. A mismatch with any control withholds the result.

## Geometry and quantities

The kernel intersects all meshes in plan. Inside each resulting polygon,
ground, design and the stratum bases are affine. It splits that polygon
where design crosses ground or any base. Each remaining triangle has
an affine thickness for every measured solid. Its exact volume is plan
area times the mean of the three vertex thicknesses. Arithmetic uses
the exact rational values of the supplied binary64 coordinates.

Excavate from ground down to the lower of ground and design. Continue down
until reaching competent material with positive proven thickness below
that target or contact. At a contact between two layers, use the material
immediately below. This applies across the full footprint, including
boundaries. Keep bank removals by stratum and record the part below the
lower of ground and design as additional excavation. Its geometric volume
is the compacted replacement demand. Gross fill is a separate compacted
demand above existing ground. The kernel checks that total bank excavation
equals gross cut plus replacement.

The result identifies ground, design, frame, horizons and review revisions.
Its `MaterialMeasure` values round once to binary64. Bank measures follow
layer order, with nonzero compacted fill and replacement last. Take these
measures into the state-specific [material workflow](MATERIALS.md).
They establish neither density, dry mass nor reuse suitability. The same
geometric scope must have one owner. Applying both these measures and the
gross cut and fill as separate charges would duplicate excavation and
placement.

## Analytic control

In the [synthetic fixture](../tests/test_geology.py), the footprint is
4 m by 2 m. Formation is below ground by `2 − x` m over the first 2 m
and above it by `x − 2` m over the last 2 m. Gross cut and fill are
4 m³ each. Topsoil thickness is `x/4` m. The unsuitable clay below it
has thickness `1 + x/4` m. Rock is cut from `x = 0` to `x = 2/3`
with depth `1 − 3x/2` m. Integrating these widths and depths gives
4 m³ of topsoil, 12 m³ of clay and 2/3 m³ of rock. Replacement is
38/3 m³ after subtracting the 4 m³ already above formation.
The triangles use opposing diagonals and the expected rational quantities
use exact equality. Run `python -m pytest tests/test_geology.py`.

The model covers continuous, single-valued piecewise planar levels and
vertical excavation and replacement columns. It excludes lateral widening,
discontinuous levels, trench reconciliation, geological interpretation,
geometric datum transforms and native 12d comparison. Pairwise mesh
validation and overlay suit bounded meshes. Corridor-scale performance
and representative geotechnical and 12d comparisons require separate
qualification under [#14](https://github.com/Chain-Frost/alignment-checker/issues/14).
