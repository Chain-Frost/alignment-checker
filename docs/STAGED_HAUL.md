# Staged dry-tonne haul allocation

`allocate_staged_haul` proposes a continuous haul allocation for an ordered
set of stages, one material revision and one physical state. It extends the
[fixed-stage scope](ALLOCATION.md) using the existing `plan` extra and
[materials ledger](MATERIALS.md). The caller supplies the construction and
operating evidence under [ADR 0011](adr/0011-materials-haul-and-cost.md).

| Input | Interpretation |
| --- | --- |
| `HaulGraphRevision` | Directed arcs and stage-specific operations. Use metres on a common path basis and dry tonnes for stage capacities, stockpile occupancy, and horizon borrow/disposal rights. For rights already committed outside the horizon, enter the remaining approved capacity. |
| `HaulPlan` template | Pinned graph, scenario, coverage and new plan revision. Declare fixed excavation production, fill and disposal consumption, each stockpile's opening mass in the first stage, and its required closing mass in the last stage. Supply a stockpile account at every stage, including idle stages. Use zero placeholders for intermediate opening/closing and borrow production. Leave flows, transformations and inventory event lists unset. |
| `HaulStage.order_evidence` | For any stage with potential stockpile movements, supply a revision authorising dispatch from opening stock to fill or disposal before stockpile receipts from excavation or borrow. The generated plan records the actual order of its inventory events against this evidence. |
| `tuple[HaulAllocationRates, ...]` | Supply one rate set per stage on the same financial basis. Include an evidenced currency rate per dry t·km for each potential arc. A reused arc ID is scoped by stage. |
| `tolerance_t`, `tolerance_cost` | Absolute dry-tonne tolerance for the independent physical ledger and currency tolerance for the objective replay. Model bounds retain their supplied values. |
| `time_limit_s` | Optional positive HiGHS runtime cap in seconds. Building the model, reconstructing paths and auditing events run outside the backend limit. |

Known arc and node closures remove movement opportunities. A closed stockpile
can retain mass under its evidenced capacity. A candidate arc with unresolved
access, capacity, distance, account or rate evidence blocks allocation before
the solve. Stage/account scope and the applicability of material and rates
remain caller responsibilities. The submitted scope includes the entire
potential arc catalogue for the selected stages.

## Formulation and replay

Each stage has a dispatch phase for movements from stockpiles to fill or
disposal, and a receipt phase for movements from excavation or borrow to
stockpiles, fill or disposal. Routes use explicit directed arcs and transit
junctions. Arc and junction capacities apply to the combined phases, and
borrow/disposal rights apply cumulatively across stages. Every fixed source
and sink is enforced by its mass balance.

At each stockpile, subtract all dispatches from opening mass to obtain a
nonnegative remaining mass, then add all receipts to obtain closing mass.
Each interstage carry is one LP variable bounded by both adjoining
capacities. Mass decreases monotonically during dispatch and increases
monotonically during receipt, so capacity must cover both boundary masses.
A schedule requiring same-stage withdrawal of newly arrived stockpile
material or a transfer from one stockpile to another falls outside this
operating scope.

The objective sums arc load × distance in km × rate. Storage carry has zero
objective coefficient. The sparse linear model uses the fixed-stage
normalisation and HiGHS tolerance of 1e-10 in model units. A positive per-tonne
coefficient below the scaled dual tolerance gives a solver failure. Small
objective differences can lie within numerical precision. This objective
covers variable arc charges before financial rounding. Stockpile handling,
transformation, wet loads, vehicle scheduling, and a complete cost ledger
require separate evidence and models.

Path recovery decomposes the solution into stage-qualified haul events.
Positive-cost circulation discarded during recovery causes an objective
discrepancy if its cost exceeds the supplied replay tolerance. The independent
`audit_haul_plan` checks each transfer, physical account, cumulative right,
and ordered stockpile event from the resulting ledger. The arc objective is
recomputed from the ledger's paths and the original rates and distances, and
checked against a sum over the primal arc loads. The backend's reported
objective is retained separately. A changed rate set may alter the optimum and
requires a new allocation revision. An audited allocation establishes replayed
feasibility and objective consistency for the declared scope.

| Status | Meaning |
| --- | --- |
| `audited` | Physical ledger and objective replay passed. |
| `missing_evidence` | A required declaration or approval is unresolved. |
| `infeasible` | Directly checked fixed input contradicts a known stage bound or has an impossible balance without decision variables. |
| `solver_infeasible` | HiGHS reports infeasibility of the submitted model. |
| `solver_limit`, `solver_failure` | A limit, unsupported numerical range or backend problem prevented a usable solution. |
| `audit_rejected` | The candidate ledger or arc objective failed independent replay. |

## Synthetic controls

The [focused suite](../tests/test_staged_haul.py) uses a three-stage network
with 11 dry t of excavation, 14 dry t of fill, initial and terminal stock
of 2 and 1 dry t, and a horizon borrow right of 2 dry t. An independent
enumeration considers all integer allocations of draw, dispatch and receipt.
Every junction path reaches the same fixed sink in the fixture, so the
junction and shared arc bounds reduce to a bound on that fixed sink flow.
The remaining integral balances and capacities form a single flow network
with one cumulative borrow edge. This gives an integral optimum for the
continuous fixture without assuming integral solutions for arbitrary models.

The baseline optimum is AUD 64. On the revised rate set, it is AUD 81.
Reversing the evidenced order at the baseline's middle stockpile preserves
the boundary masses and fails peak capacity. Other controls cover replay of
changed routing, passive storage through closure, cumulative rights, solver
limits, missing evidence and shared arc and junction capacities. Engineering
quantity comparisons use predeclared absolute 1e-8 dry t and 1e-6 AUD
tolerances, with exact stage/event identity and status checks.

The scalable chain fixture alternates stockpile receipt and dispatch over
four stages and reuses the same junction and arc IDs where stage scopes
allow. On cloud Linux with CPython 3.14.11 and SciPy 1.18.1, 25,000 arcs per
stage gave 100,000 stage-qualified arcs over 25,002 distinct nodes. Fixture
construction took 2.77 s. Allocation plus ledger replay took 7.45 s, with
cost AUD 8,000, zero mass residuals and closing stock of 20, 0, 20 and 0 dry t.
Each 20 dry t movement ran 50 km. Closing one required third-stage arc gave
HiGHS status 2 in 5.39 s. Peak process RSS was 605 MiB including fixture,
solver and audit. These timings are single synthetic observations.

Reproduce the scale diagnostic with development extras from the checkout root.

```python
from dataclasses import replace
from resource import RUSAGE_SELF, getrusage
from runpy import run_path
from time import perf_counter

control = run_path("tests/test_staged_haul.py")
graph, plan, rates = control["_chain"](25_000)
start = perf_counter()
result = control["_allocate"](graph, plan, rates)
control["_check_chain"](result, 25_000)
print(result.status, result.cost, perf_counter() - start)
index = 62_500
closure = replace(graph.arcs[index], access=control["RuleStatus"].FAIL)
closed = replace(graph, arcs=(*graph.arcs[:index], closure, *graph.arcs[index + 1 :]))
start = perf_counter()
result = control["_allocate"](closed, plan, rates)
assert result.status is control["AllocationStatus"].SOLVER_INFEASIBLE
print(result.solver_status, perf_counter() - start, getrusage(RUSAGE_SELF).ru_maxrss)
```

Representative routing workloads, material and capacity calibration, approval
of construction ordering, and native 12d comparisons remain qualification
work.

## Interpreting a small imbalance

After quantity validation, inspect `result.fixed_mass` even when HiGHS
reports infeasibility. Supply is excavation plus initial stock. Demand
is fixed fill, disposal and required final stock. Net dry tonnes are
summed over the signed input quantities directly. Subtracting two rounded
totals can conceal a smaller residual. A negative net requires borrow
under these accounting assumptions. It can be expected in a feasible
model with approved borrow rights. A balanced horizon alone implies
nothing about the timing or accessibility of material.

Compare the magnitude with the recorded independent audit tolerance and
the scale of the inputs. The tolerance does not relax any LP constraint.
The [mirrored profile investigation](https://github.com/Chain-Frost/alignment-checker/issues/13#issuecomment-8288362692)
exhibited solver infeasibility at about 5.17e-10 t net deficit. Check source
quantities and their numerical derivation before drawing a physical
conclusion. Never automatically add material or change inventory.

The balance is absent if inputs have not passed account validation or
the aggregate mass cannot be represented. An unavailable aggregate
does not override an established closure or a missing-evidence decision.
