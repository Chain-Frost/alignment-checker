# Horizontal alignment kernel

GEO-01 under [#4](https://github.com/Chain-Frost/alignment-checker/issues/4)
implements the plan half of [ADR 0001](adr/0001-stationing.md), with the
revision identities from [ADR 0013](adr/0013-shared-contracts.md). Inputs are
immutable defining elements in a single local engineering frame. Canonical
chainage is horizontal ground arc length in metres. Headings are radians
counterclockwise from east and curvature is signed in reciprocal metres,
positive to the left. Frame transformations and coverage are the responsibility
of the spatial context and its approved mapping.

## Synthetic verification basis

Use absolute comparison tolerances of 1e-9 m for coordinates, lengths and
inverse positions and 1e-12 rad for wrapped heading differences, as in ADR
0001. Use 1e-12 m⁻¹ for curvature comparisons. These are binary64 fixture
tolerances for well-conditioned local coordinates and metre-scale distances,
with margin over rounding and quadrature error. Assert revision and element
identity, status, boundary inclusion and station-map branch sets exactly.
The fixtures establish no design criteria, source-data accuracy, or native
exchange tolerance.

Controls declared before implementation:

| Control | Independent expectation |
|---|---|
| Tangent and reverse | 100 m eastward from the origin, (40, 0) at 40 m, and the same coordinates at reverse 60 m with westward heading |
| Circular arc | Radius 25 m and length 25π/2 m from the same origin and heading, endpoint (25, 25) heading π/2 for left, and (25, −25) heading −π/2 for right |
| Linear curvature | For a 50 m element with initial curvature 0 and final curvature 0.02 m⁻¹, the tangent angle is t²/2 in normalised distance t. Independent integrated Maclaurin series for cosine and sine give the endpoint ordinates |
| General transition | Independently integrate the cosine and sine series of a quadratic heading polynomial with both endpoint curvatures nonzero and opposite signs |
| Projection | Tangent perpendicular foot and endpoint, exact quarter-circle radial foot including a near-end foot when the endpoint also qualifies, multiple visits on circular geometry, and an independent interior perpendicular foot on a transition |
| Station equation | At canonical 50 m, display jumps from 50 m back to 40 m ahead. Display 45 m has separate canonical matches at 45 m and 55 m, preserved by reversal |
| Coverage | Elements that meet in plan but leave [50, 51) unrepresented give a gap diagnostic. Check overlap, nonzero first start, element degeneracies and a materially underresolved interval independently |
| Unsupported geometry | A family outside tangent, circular arc and linear curvature gives a typed unsupported diagnostic |

## Inputs and queries

Construct a `HorizontalAlignment` with its revisioned `AlignmentDomain`,
immutable `HorizontalElement` tuple, and explicit position and heading
continuity tolerances. The defining parameters belong to each element and
endpoints are derived. The start chainages must partition the domain exactly,
including at joins where the two endpoint coordinates match. A binary64 end
chainage must preserve the element's local length within the supplied
position tolerance or two units in the last place of that length, whichever
is larger. The same allowance applies to the shortest decimal forms of the
chainages, which support ordinary authored decimal joins. Curvature can
jump at a position- and tangent-continuous join. Use `Approach.FROM_LOWER_S`
and `Approach.FROM_HIGHER_S` to obtain the respective one-sided values. Ordinary
queries take the higher side except at the final endpoint. Use `evaluate_many`
for nondecreasing sequences of canonical locations.

```python
from math import pi
from alignment_checker.contracts import EngineeringLocation, RevisionRef
from alignment_checker.horizontal import HorizontalAlignment, HorizontalElement, HorizontalKind
from alignment_checker.project import AlignmentDomain

road = RevisionRef("P", "road", "1")
frame = RevisionRef("P", "local-frame", "1")
length = 25 * pi / 2
arc = HorizontalElement("curve-1", HorizontalKind.ARC, 0, length, 0, 0, 0, 0.04, 0.04)
plan = HorizontalAlignment(AlignmentDomain(road, frame, length), (arc,), 1e-9, 1e-12)
end = plan.evaluate(EngineeringLocation(road, frame, length))
```

Use the existing `StationMap` to resolve display labels before plan
evaluation. Keep every inverse match until the branch is known. A reverse
view maps traversal chainage `s′` to `L − s′`, swaps the approach side, and
rotates the tangent by π and negates signed curvature. Both views retain
canonical location, approach identity and station-map labels. Reversal uses
binary64 subtraction. An interior reverse value that rounds onto a domain
endpoint raises a numerical diagnostic. Use the stored canonical boundary and
explicit approach when selecting an exact internal knot. Evaluated headings
are equivalent modulo 2π and returned in [−π, π].

Use `inverse` to project a point in the assigned engineering frame onto the
centreline. It returns canonical positions in chainage order, with Euclidean
distance and signed left offset. An endpoint may have a nonzero displacement
along the tangent. Supply station and distance tolerances explicitly in
metres. Ties within distance tolerance retain distinct canonical visits, and
a shared junction gives a single record for its chainage. A qualifying
endpoint can appear alongside a nearby, distinct interior minimum. Equal-distance
junction representatives use the higher side when both are candidates. An arc
centre tied for closest raises `AMBIGUOUS_PROJECTION` for a continuum of
matches.

## Calculation and support

Tangents use unit-speed linear displacement. Circular arcs use the
trigonometric chord formula in the start tangent frame, including the
near-zero-turn limit. Clothoids have linear signed curvature and heading
`θ(u) = θ₀ + k₀u + (k₁ − k₀)u²/(2L)`, where `u` is local arc length.
Position is the integral of the heading's cosine and sine on the unit
parameter interval. Install `alignment-checker[plan]` for adaptive SciPy
quadrature and bracketed transition projection. Tangents and arcs use the
standard library.

Inverse evaluation checks elements individually. Tangents use a clamped
perpendicular projection. Arcs compare endpoints and periodic radial
candidates. Transition projection isolates stationary distances using
bounds on the first and second derivatives of `(P − Q)·T`, where `P` is the
curve, `Q` is the query point and `T` is the unit tangent. Bracketed roots
are refined with Brent's method. A nonfinite result, quadrature failure or
unresolved subdivision raises a typed numerical diagnostic. Nearly flat
stationary distances, extreme angular variation and poorly conditioned
coordinate scales can require further numerical qualification. Projection is
a centreline query. Offset curves, frame conversions, elevation, cant,
native families other than the three supported types, and import/export
are outside this kernel.

Point lookup indexes element starts and takes O(log N), while sorted batch
evaluation advances once through the starts, taking O(N + Q). Both
complexities count element selection, with transition evaluations incurring
quadrature cost. A local synthetic run used 100,000 contiguous 10 m eastbound
tangents and 1,000,000 integer-metre queries. Linux x86-64, Python 3.14.11,
AMD EPYC 9V74. Construction took 0.775 s, sorted batch with all samples
retained took 7.047 s, and permuted individual lookup took 6.348 s including
inline coordinate checks. Peak process RSS was 349,916 KiB for the run.
Coordinate discrepancies were zero. These timings are one local observation.
Mixed geometry, projection scale, representative engineering and native 12d
acceptance have separate qualification requirements.
