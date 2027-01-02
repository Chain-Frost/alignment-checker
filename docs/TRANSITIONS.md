# Conditional transitions and retaining geometry

This [#8](https://github.com/Chain-Frost/alignment-checker/issues/8)
screening subset uses the project-approved bindings of
[ADR 0008](adr/0008-conditional-formation.md). All offsets and stations
use canonical ground metres. Elevations use the pinned engineering datum.
The example dimensions and tolerances are synthetic controls.

## Assess a transition at supplied sections

Use `transitions.assess_transition` with the resolved `AlignmentGeometry`,
`SectionModel` and exact `SideTransition` from the model. Supply
`SectionInput` observations with distinct trace revisions and terrain
sampled on the pinned plan and profile. Provide the same terrain and zone
catalogue revisions for the full observation inventory, affirmative zone
survey coverage and explicit section and per-side candidate budgets.

For a continuous transition, supply the inward approach at each endpoint
and the required intermediate stations in ascending order. The section
kernel evaluates height and zone eligibility on each actual section,
including the applicable interpolated dimensions. The expected source
and target must win their own endpoints. The model must explicitly
bind compatible parameter interpolation, endpoint policy and component
slots. The transition assessment also compares the actual ordered
component paths on the changing side across passing observations.
A changed path, for example daylight shifting from a later leg to
an earlier leg, requires its own event resolution. An abrupt transition
requires source and target observations at the same station in lower,
then higher approach order, using their corresponding selection rules.

The result preserves each section, its treatment and survey evidence,
and the distinct authored boundary stations. Use these boundaries as
part of the longitudinal partition, together with known plan/profile,
selection, topology and ownership events. A pass covers the supplied
observations. Continuous zone and terrain coverage, event discovery
between observations, swept exclusions and quantity convergence require
their own evidence. Budget exhaustion and missing endpoint evidence
produce unverified results. The assessor cannot infer a batter-to-wall
blend from the endpoint templates.

## Measure authored wall geometry

Use `retaining.measure_retaining_wall` to evaluate one explicit constant
stem and footing prism on one tangent. Supply the event, owner, support,
side, datum, stage, case, criteria, footprint and both course measurement
revisions. Each course supplies outward horizontal offsets, absolute
elevation limits, an item and material state. The stem must seat exactly
on, and lie wholly within, the footing. The section rings use signed
offsets positive left. Each course volume is its rectangular area
times physical tangent length. The continuous plan footprint includes
the entire footing and uses the numerical bounds of [sweep.py](SWEEP.md)
under the supplied area gap and panel budgets. Unsupported support or
unresolved bounds yields unverified measurement.

Supply independently established displaced `QuantityKey` values to
`RetainingAssessment.replacement_event` and reconcile them with
[the structural ledger](STRUCTURES.md). Partition baseline quantities
at both exact event limits. Retain unaffected scopes and use the
footprint bound to assess the installed wall's extent against
exclusions. Whole-corridor footprint assembly still requires the
retained baseline, wall, approaches and associated work. The wall
interface uses authored dimensions and quantities and provides
geometric screening. Geotechnical, drainage, foundation adequacy,
clearance and structural design require separate project evidence.

## Verification controls

At stations 6, 7 and 8 m the synthetic left platform half-width is
2, 3 and 4 m, while the right remains 2 m. With the specified mixed
terrain, the left cut toe reaches offsets +4, +5 and +6 m. The +5 m
toe touches the zone boundary at station 7 m. The local cut areas
are 14/3, 20/3 and 26/3 m² and the right-fill area remains 5/3 m².
An abrupt alternative at 7 m returns both 2 m and 4 m half-width
sections at that station. Missing zone survey and a changed daylight
path remain unverified.

Over [4, 8) m, a 0.5 m by 3 m stem and a 2 m by 0.5 m footing
measure 6 and 4 m³ respectively. The plan footprint is an 8 m²
rectangle and catches an exclusion lying beneath the footing beside
the stem. A separate 10 m³ baseline layer reconciles to 6 m³ retained
plus 4 m³ displaced, with 60 m³ of unrelated fill retained. Compare
local lengths, areas and volumes using the predeclared absolute
1e-9 m, m² and m³ numerical checks. Compare boundaries, categories
and ownership exactly. Representative and native 12d comparison
remain under [#14](https://github.com/Chain-Frost/alignment-checker/issues/14).
