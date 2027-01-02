# Shared-capacity material haul

Use `allocate_shared_haul(graph, template, rates, classes, tolerance_t=..., tolerance_cost=...)`
to allocate continuous dry-tonne movements for one stage and multiple
unchanged material/state pairs. The existing `plan` extra supplies SciPy.
This solver uses the [materials audit](MATERIALS.md) and
[fixed-stage allocation rate contract](ALLOCATION.md) under
[ADR 0011](adr/0011-materials-haul-and-cost.md) and
[ADR 0012](adr/0012-independent-assessor.md).

| Input | Scope and units |
| --- | --- |
| Graph | Directed, stage-qualified arcs with length in metres on one path basis. Arc and node operation capacities are in dry t. Supply the remaining cumulative dry-tonne rights at borrow and disposal after allowing for commitments outside the stage. |
| Plan template | New plan revision and scenario, one stage and evidenced terminal accounts. Declare fixed excavation production, fill consumption and spoil consumption separately by material and state in dry t. Use zero for the borrow production placeholder. |
| Class inventory | One `SharedHaulClass` per material revision and state in the accounts. Pin the graph, stage and scenario revisions. Supply the applicable arc IDs and evidence that the list covers authorised movements in the selected graph, scenario and stage. Each terminal in a usable arc needs that commodity's account. Account evidence covers quantity, ownership and suitability. |
| Rates | Graph- and stage-bound arc prices in currency per dry t·km on one financial basis. Each rate applies to every authorised commodity using its arc. |
| Tolerances and limit | Supply absolute dry t and currency-unit replay tolerances. An optional positive time limit in seconds applies to the HiGHS solve. |

Callers prepare dry-tonne accounts using the approved state-specific densities
and measured quantities. The [geological allocation adapter](GEOLOGICAL_HAUL.md)
remains the workflow for disjoint approved geological classes with explicit
state transformations. A shared-capacity input here starts after the caller
has determined the equivalent dry-tonne terminal obligations, including
any fixed disposal quantity, and approved the common transport state.
Storage, processing, state changes, material substitution, variable disposal
demand, stage-to-stage allocation and wet payload limits require separate
models.

## Formulation and replay

A sparse LP has one nonnegative variable for each authorised commodity–arc
pair. Commodity-specific equality rows conserve mass at junctions, require
all fixed excavation to leave and satisfy each fixed destination demand.
A borrow terminal supplies its dispatched mass. Shared inequalities bound
the sum across commodities for every limited arc and node. Node usage
counts dispatch at sources, receipts at sinks and incoming throughput at
junctions. The tighter evidenced stage or remaining cumulative limit
governs each borrow or disposal node. Known closed and zero-capacity arcs
or nodes are excluded. Missing evidence on any remaining declared arc or
covered quantity withholds the solve.

The objective sums dry tonnes × arc length in kilometres × arc rate.
HiGHS uses absolute primal and dual feasibility tolerances of 1e-10 in
the LP's model units, with cost coefficients scaled by the largest cost.
A positive scaled cost below the supported dual tolerance yields a
solver failure. The caller's tolerances apply at replay and leave the
LP limits unchanged.

The solver reconstructs one ordinary fixed `HaulPlan` with globally
unique events. The independent materials audit checks all balances and
shared rights on the original graph. The allocation also checks the
commodity's permitted arcs on each path and recomputes the arc cost from
the recovered events. A cost is issued only when these checks pass and the
replayed cost agrees with the accurately summed LP loads. The backend
objective is retained separately. `SharedHaulResult` retains the class
inventories and stage rates. Final pricing continues to use the
[fixed-plan pricing model](PRICING.md) with its own charge scopes and
rounding rules. Ties can yield different allocations across solver
versions, and physical replay establishes feasibility within its
declared tolerances.

`infeasible` records an independent necessary mass-bound contradiction.
`solver_infeasible` records a backend termination. `missing_evidence`
identifies incomplete inputs. `solver_limit` and `solver_failure`
record incomplete or unusable solves. `audit_rejected` retains the
recovered plan and audit for diagnosis. Each of these outcomes leaves
the accepted cost unset.

## Synthetic controls

In [the focused test](../tests/test_shared_haul.py), 6 dry t each of rock
and soil travel 3 km through a shared bottleneck with capacity 8 dry t.
The detours are 4 km and 8 km respectively. At AUD 1 per dry t·km, each
tonne of soil saves AUD 5 through the bottleneck and each tonne of rock
saves AUD 1. The optimum assigns 6 t of soil and 2 t of rock to the
bottleneck and diverts the other 4 t of rock. The total is 40 dry t·km
and AUD 40. The same control limits junction throughput independently.
With both detours closed, the required 12 t exceed the 8 t route limit.

A second control moves 4 and 6 dry t over 2 km using one borrow and one
disposal right. Both rights are exhausted at a combined 10 dry t and the
arc cost is AUD 20. Reducing either right to 9 t blocks the plan. Other
checks cover class-specific routing, separate mass conservation and
unresolved inventory, coverage, rates and capacity evidence. Controls
use absolute tolerances of 1e-9 dry t, dry t·km and AUD for small
synthetic quantities, with exact status and path checks. Representative
field and native comparison remain under
[#14](https://github.com/Chain-Frost/alignment-checker/issues/14).
