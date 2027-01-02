# Ordered haul and material conversion

Use `audit_conversion_sequence(graph, plan, facilities, tolerance_t=...)`
to screen an authored construction sequence with multiple material classes
and states. This fixed-plan check complements
[single-state staged allocation](STAGED_HAUL.md) under
[ADR 0011](adr/0011-materials-haul-and-cost.md) and
[ADR 0012](adr/0012-independent-assessor.md).

| Input | Meaning |
| --- | --- |
| `HaulGraphRevision` and `HaulPlan` | Pinned graph, scenario, account coverage and stage-specific access. Author exact dry-tonne movements, directed paths and unique event references. List stages in chronological order. |
| `HaulStage.inventory_order` and `order_evidence` | An evidenced total order of all flow and transformation events in that stage, including movements away from stockpiles. |
| `ConversionRecipe` | A pinned approval for one input material revision and state. Each product or residual has a distinct output commodity and a positive exact `Fraction` of input dry solids. The fractions must sum to one. |
| `ConversionFacility` | Approved recipes at one node and stage, with a shared capacity measured in input dry tonnes per stage. The inherited `Capacity` evidence distinguishes a finite bound, an approved unbounded scope and an unresolved bound. |
| `tolerance_t` | Explicit absolute dry-tonne tolerance for mass-balance, availability, yield and capacity residuals. Source uncertainty and calibration belong in the supplied approval and quantity evidence. |

The caller resolves revisions, ownership and suitability in the project
snapshot. For each transformation, provide the exact approval at that
stage and node. A same-name approval at a different revision, a differently
scoped approval or a missing approval leaves the recipe unverified.
`recipe.author_event(stage, event, node_id, input_t)` generates the explicit
product and residual quantities for a supplied batch. The audit compares
each amount with the declared share of that event's input. Remaining
process capacity is the declared bound minus the total input across all
transformation events at that facility during that stage. A missing
approved recipe does not erase the submitted conversion load. Exact capacity
comparisons still apply if a load or remaining capacity cannot be reported as
a finite binary64 number. The affected display value is absent and carries an
unverified reporting finding. An established capacity breach retains its fail
status, with the residual omitted if it is outside the display range.

The sequence credits each stage's fixed local production before the first
event and debits fixed local consumption at the end. A movement debits
its origin and credits its destination atomically. A transformation
debits its input before its products and residues become available. The
order check computes material availability at non-stockpile nodes with
exact sums of the supplied numbers. Reported quantities and residuals
use binary64 dry tonnes. The independent
[material audit](MATERIALS.md) replays stockpile order and capacity,
dry-mass closure by material and state, carryover, paths, access and
node, arc and cumulative rights from the submitted plan. Read
`result.status` for the combined outcome, `result.haul` for material
ledger evidence, and `result.findings` for additional sequence and process
diagnostics. Missing or incomplete ordering leaves the corresponding
chronology unresolved while retaining established route, mass, yield and
capacity findings.

## Synthetic control

A first stage produces 100 dry t of bank rock, hauls it 1 km to the plant,
and splits it into 80 dry t of processed fill and 20 dry t of loose
residual. The product travels 2 km to an 80 t stockpile and the residual
3 km to a tip with 20 t cumulative rights. In the second stage, the
stockpile supplies 80 dry t over 4 km, then the fill node converts it to
compacted fill and places it. The route measures are 100, 160, 60 and
320 dry tonne-kilometres. Plant stage input capacities of 100 and 80 t
are met exactly. Storage peaks at 80 t and finishes empty. Checks use
an absolute tolerance of 1e-9 dry t and exact identities and statuses.

An exhaustive check of the first stage's 24 orders accepts two. The
rock must arrive before treatment and product and residual may leave in
either order after treatment. Treatment before receipt creates a
100 t causal shortfall while the stage still balances. Two batches of
60 and 40 t breach a shared 99 t process limit by 1 t. A 79/21 t
split still conserves mass and breaches both specified yields by 1 t.

The model assesses the submitted schedule and quantities. It assumes
zero movement duration in an ordered event stream, fixed production and
consumption timing, and allows non-stockpile buffers within a stage
with zero inventory at stage boundaries. Only stockpiles support
explicit bounded carryover and intermediate storage capacity. Route and
node access use stage resolution. Mixed-feed recipes, time-dependent
plant operation, equipment scheduling, path search, rate optimisation,
representative calibration and native 12d comparisons remain outside
this control.
