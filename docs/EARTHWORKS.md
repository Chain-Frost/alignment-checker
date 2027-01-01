# Longitudinal earthworks screening

[Issue #8](https://github.com/Chain-Frost/alignment-checker/issues/8) implements
one partition of [ADR 0008](adr/0008-conditional-formation.md). Use the GIS
extra for polygon operations and the plan extra for clothoids.

## Inputs and ownership

Supply an AlignmentGeometry, a pinned owner, a new envelope revision, and
complete ascending SectionSlice records. Each slice carries a passing
SectionResult and a separate tuple of placed layers. Supply all gross polygons.
An empty tuple declares a measured zero. Never use it for missing observations.
The caller owns the event inventory, alignment revision, trace provenance and
evidence that all required physical items are represented.

Split at every plan and profile join, ownership boundary, rule change, structure
interface, onset of a new material or other discontinuity. Evaluate ending
sections from lower chainage and starting sections from higher chainage.
The crossfall plane at the centreline must match the supplied profile. Bind each slice to its actual sample and inward endpoint approach. A rule change is allowed within a continuous transition. Each station must identify the transition and a participating treatment on that side. Require the source at the transition start and target at its end, including when mandatory events divide a transition into several reaches. Apply
the caller's absolute area tolerance in square metres only when checking the
reported area against its polygon. Resolve terrain support and nonconvergence
before integration. Missing or failed evidence invalidates the estimate.

Call integrate_reach for each homogeneous partition. Use total_partition
for an explicitly bounded contiguous sequence of these reaches within one
physical scope. Shared endpoints have no length. Overlap and gaps are errors.
Keep the detailed reaches with the totals so each contribution is traceable.
Where a bridge replaces an embankment, end the earthworks partition at the
abutment, account for the bridge separately and restart at the far abutment.
Never fill that gap by extending the last priced section. The routine does
not infer which items a structure displaces or authorise common ownership
between alignments.

## Calculation

For horizontal engineering arc length s, signed curvature k positive left,
and transverse offset u positive left, the plan map is the centreline plus
u times its left normal. Differentiation gives the area scale 1 − ku.
A section polygon of area A and offset centroid c therefore contributes
A(1 − kc) square metres. Integrate each such measure by composite trapezoids
over the actual station intervals. Require positive local scale across both
edge ranges on each panel. This conservative check can require refinement.
No slope length multiplier applies. Gross cut and fill remain separate and
exclude the placed-layer ledger. Retain material state through valuation.
Bulking, shrinkage, dry solids, haul and pricing are downstream operations.

The plan envelope connects sampled outer limits by straight chords. It is
exact for a straight plan with truly linear edges between events. On a bend,
a chord may omit outer ground or include ground inside the inner arc.
The quarter-turn guard avoids large rotations within a single chord panel.
It is a numerical restriction on this approximation, not an accuracy guarantee.
A clear sampled polygon cannot establish clearance without independent
coverage of the intervening works. Recheck the actual supported footprint
under [the spatial policy](TERRAIN.md). Plan self-intersection, invalid rings,
overlapping interiors in a ledger and incompatible evidence are rejected.

Use nested section grids and compare every material, gross quantities,
footprint and exclusion outcomes. Record the differences alongside the
project's approved convergence policy. A small change in total volume alone
cannot certify convergence. Pairwise polygon checks cost quadratic time in
the number of material polygons per section. Integration streams adjacent
measures, retaining panel contributions for accurate summation.

## Analytic controls and qualification

The tests use 1e-9 m³ absolute comparisons on small local solids for binary64
roundoff and 1e-12 m² reported-area checks in the fixtures. These values carry
no project authority. One metre of width over stations 45–55 m with depth
0.9–1.1 m gives 10 m³ plus a separately reported 2.5 m³ for a 0.25 m layer.
Two half-width annular sectors independently check the signed correction.
For area s² on [0,1], n equal panels overestimate 1/3 by 1/(6n²).
Representative cross sections and native 12d volumes remain unqualified.
