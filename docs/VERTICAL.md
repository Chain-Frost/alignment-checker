# Vertical alignment profile

The profile implements grade lines and parabolic crest and sag curves on the
canonical interval in [ADR 0001](adr/0001-stationing.md). It accepts the plan
length from the resolved alignment domain. Its segment boundaries can differ
from those of the plan. Bind the profile and any offset mappings to the
supplied immutable alignment revision, frame, physical reference and vertical
datum. Keep the original source references and import assumptions with that
revision.

| Input | Meaning |
| --- | --- |
| Element start and end | Shared canonical boundaries in horizontal engineering metres, in increasing order starting at zero and ending at the supplied plan length. |
| Start elevation | Metres in the declared vertical datum. |
| Start and end grades | Rise per horizontal engineering metre. Positive grades rise in canonical traversal. Use fractional grades, so 2% is 0.02. |
| Join tolerances | Optional absolute elevation (m) and grade (dimensionless) tolerances supplied by the caller. Both default to exact comparison. |
| Declared grade breaks | Exact internal canonical boundaries at which the caller explicitly authorizes a grade discontinuity. |
| Reference offsets | Explicit constant centreline offsets in metres to a particular target level model revision, kind and component in the same datum. |

Boundary membership is exact. Gaps, overlaps and incomplete coverage are
errors, even if the adjoining elevations and grades agree. Accepted join
residuals use the limits declared for the input revision. The evaluator
returns each element's own limiting values and does not snap boundaries or
adjust input elevations or grades. At an internal boundary the approach
selects the corresponding element. At either alignment endpoint only the
approach from inside the domain is valid.

Reverse traversal maps its station t to canonical L − t using binary64
subtraction. It swaps approaches and the sign of grade. Elevation and the
second derivative stay the same at the corresponding canonical position.
Use a canonical query for exact knot selection. A reverse distance obtained
by subtraction can round to a neighbouring canonical value when converted
back. Interior reverse queries that round to a canonical endpoint fail with
a numerical-range diagnostic.

## Evaluation and analytic controls

For an element with horizontal length L and local horizontal distance x,
the grade line has constant grade g₀. For a parabola with end grade g₁:

- The grade is g(x) = g₀ + (g₁ − g₀)x/L.
- The elevation is z(x) = z₀ + x(g₀ + g(x))/2.
- The grade rate d²z/ds² is (g₁ − g₀)/L in inverse metres.
- An interior maximum (crest) or minimum (sag) occurs where opposite-signed
  end grades yield x/L = −g₀/(g₁ − g₀). A zero grade at a segment endpoint
  remains an endpoint observation. A flat line has no isolated extremum.

Check an approved grade range using the minimum and maximum endpoint grades
over all elements. Grade is affine within each element, so this includes
every interior grade and both sides of every break. Compare the returned
bounds to project criteria in the assessor. The profile defines no default
engineering limits.

The verification fixtures use absolute tolerances of 1e-9 m for synthetic
elevations and stations, 1e-12 for dimensionless grade and 1e-12 m⁻¹ for
grade rate. These allowances cover binary64 arithmetic on well-conditioned,
local fixtures up to a few hundred metres. Test branch and element identity,
classification, coverage, failure codes and exact station membership without
a tolerance. The allowances apply to oracle comparisons, separate from
project continuity criteria, data accuracy and native interchange tolerances.

| Control | Independently derived observation |
| --- | --- |
| 100 m grade line | `z = 10 + 0.02s` gives 10.8 m at 40 m and 12 m at 100 m. At reverse distance 60 m the elevation at the corresponding canonical 40 m is 10.8 m and the grade is −0.02. |
| Station equation | Back label 50 and ahead label 40 at 50 m gives two locations for display label 45, canonical 45 and 55 m. Their levels are 10.9 and 11.1 m. |
| Piecewise profile | The central parabola over [20,60] m is `11 + 0.05x − 0.001x²`, where `x = s − 20`. The grade matches +0.05 at 20 m and −0.03 at 60 m. The joins are at elevations 11 and 11.4 m. The crest is at canonical 45 m and 11.625 m. The parabola's grade rate is −0.002 m⁻¹ and the adjoining lines have zero grade rate. Negating the grades and relative elevation gives a mirrored sag. |
| Explicit reference offset | Finished surface 10.8 m with a −0.45 m subgrade offset yields 10.35 m. Missing railhead mapping and a mismatched datum raise distinct errors. |
| Coverage and continuity | A profile ending at 100 m can still fail on an internal [50,51) m gap, an overlap, a discontinuous join or an unapproved grade break. |

This scope evaluates known mathematical elements using binary64. Inputs and
derived endpoint and extremum values must be representable as finite numbers.
It supplies no geodetic transform, crossfall/offset-pivot model, spatial
trajectory integration, native profile import, representative project
comparison or engineering qualification. Native editability and qualified
datum operation require their own evidence.
