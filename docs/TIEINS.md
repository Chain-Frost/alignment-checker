# Nonparallel horizontal tie-ins

`tieins.scan_tie_ins` constructs editable single-arc alternatives between
two fixed points and forward tangent headings. It complements the
[chord-aligned route generator](ROUTE_OPT.md) under
[#12](https://github.com/Chain-Frost/alignment-checker/issues/12).
The caller supplies the metric ground frame and approved geometric controls.

| Input | Interpretation |
| --- | --- |
| `TieInProblem.run`, `frame` | Same-project revision references for the geometry recipe and its engineering frame. Assign a new run revision when the endpoint, control or policy inputs change. |
| `start`, `end` | Distinct east/north points in ground metres. Headings indicate forward traversal in radians counterclockwise from east. Headings beyond one full turn are reduced using their sine and cosine. The same reduction applies to editable horizontal elements, route waypoints and spatial tie checks. |
| `position_tolerance_m`, `heading_tolerance_rad` | Explicit absolute numerical allowances for endpoint and join checks. The heading allowance also defines when nearly parallel or antiparallel supports are treated as unresolved. |
| `max_abs_curvature_per_m` | Hard curvature magnitude over each editable element in m⁻¹. |
| `interior` | Optional required [waypoints](ROUTES.md) with fixed positive canonical metre stations, position, heading, approach and their own tolerances. Each must be strictly inside the actual candidate domain. |
| `radii_m`, `budget` | A caller-ordered, finite tuple of distinct positive radii and a positive attempt budget. Every tried radius counts, including rejections. |

## Construction and checks

Intersect the two endpoint tangent support lines. For a signed principal
change of heading δ, the circle of radius R is tangent a distance
R tan(|δ|/2) back from the intersection on both lines. Subtract this
setback from each available forward tangent distance. The circular element
has length R|δ| and signed curvature sign(δ)/R. The supported turn magnitude
lies strictly between zero and π after applying the declared heading tolerance
at both limits. Parallel families and curves that turn through more than π by
design require a different recipe.

An approach distance below the negative position tolerance is nonforward.
A negative distance within that tolerance can collapse to zero, subject to
fresh endpoint and join closure. Preserve positive approach tangents even
when they are shorter than the endpoint position tolerance. An outgoing
tangent too short to form a distinct canonical end may collapse only within
the position tolerance and remains subject to closure. The half-angle
calculation uses a stable form on either side of a right angle. Extremely
small radii or ill-conditioned support can still leave an unresolved
numerical result. The caller's project tolerances govern interpretation.

The outgoing tangent is anchored back from the required endpoint, so the
horizontal kernel independently compares the constructed arc and tangent
at their join. The plan evaluator then rechecks both endpoint positions and
wrapped tangents and all mandatory interior controls. Curvature magnitude
is checked on the emitted elements. Tangent/arc joins have position and
tangent continuity to the declared tolerances and may have curvature jumps.
One-sided curvature controls or transition requirements can be imposed in
subsequent assessment.

Candidate identity uses the exact binary64 radius together with the run
revision, so catalogue ordering does not change the identity of the same
geometry. `TieInScan.plans` contains only verified geometric candidates.
Keep the trials for diagnostics, including a nonforward intersection,
unsupported headings, numeric failure, or a failed endpoint, curvature or
waypoint check. A capped scan retains its evaluated prefix. A complete scan
means the submitted finite catalogue was tried.

Bind the selected geometry and its actual length to the project snapshot,
stationing and profile before evaluating formation. Fresh zone, height,
coverage and [swept footprint](SWEEP.md) checks are necessary for corridor
eligibility. This recipe assigns no earthworks quantities or clearance
outcome. Multi-arc or clothoid connectors, waypoint placement at unknown
stations, and representative and native 12d qualification require separate
work.

## Synthetic verification

For an eastbound start at (0, 0) and northbound end at (30, 40), the
intersection is (30, 0). The exact tangent lengths are 30 − R and 40 − R.
Under a synthetic curvature limit of 0.1 m⁻¹, the feasible radius interval
is [10, 30] m. Total length is 70 + (π/2 − 2)R, so 30 m is shortest in that
interval. A mandatory control at canonical station 25 m evaluates to heading
0.5 rad and point (20 + 10 sin(0.5), 10(1 − cos(0.5))) for radius 10 m,
which is the sole passing radius in the corresponding three-candidate test.

[Focused controls](../tests/test_tieins.py) independently check the rotated
and reflected circle, candidate identity, small and large principal turns,
unwrapped headings, short positive tangents, stop status and a forced
closure failure. The short-tangent fixtures use a 0.3 m endpoint tolerance
and 0.25 m tangents with tighter interior controls. These small synthetic
numerical comparisons use absolute 1e-9 m, 1e-12 rad and 1e-12 m⁻¹ unless
the specific fixture supplies a separate control limit. Categorical statuses
and candidate identities are compared exactly.

Run `python -m pytest tests/test_tieins.py` from a development checkout.
