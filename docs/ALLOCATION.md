# Fixed-stage haul allocation

Use `allocate_haul(graph, template, rates, tolerance_t=..., tolerance_cost=...)`
to propose a minimum variable-haul-cost allocation for one covered stage and
one material revision and state. Install the existing `plan` extra for SciPy.
The solver prepares a fixed plan for the independent
[materials audit](MATERIALS.md) under [ADR 0011](adr/0011-materials-haul-and-cost.md)
and [ADR 0012](adr/0012-independent-assessor.md).

| Input | Interpretation |
| --- | --- |
| `HaulGraphRevision` | Pinned directed network. Arc and stage operation capacities are dry t, distances are m on a common path basis, and route and capacity evidence must apply in the selected stage. Cumulative borrow/disposal rights must reflect commitments outside that stage. |
| `HaulPlan` template | Caller-assigned new plan revision and scenario, one stage, coverage for the submitted graph and account inventory, and homogeneous accounts at terminals. Supply fixed excavation production and fixed fill/disposal consumption in dry t. Set borrow production and all opening/closing quantities to zero. Leave flows and transformations empty. |
| `HaulAllocationRates` | Rate-set, graph and stage revisions, a common `FinancialBasis`, and evidence for each arc cost in currency units per dry t·km. The caller establishes rate applicability to the material and quantity evidence. Assign a new plan revision for a new allocation. |
| `tolerance_t`, `tolerance_cost` | Absolute limits for independent physical audit in dry t and replay of the objective in currency units. These quantities leave model bounds intact. |
| `time_limit_s` | Optional positive HiGHS time limit. Sparse model construction, path recovery and audit run outside this limit. |

Potential movements connect excavation or borrow to fill or disposal,
with intermediate junctions. Known closed or zero-capacity edges and nodes
cannot carry flow. Missing evidence on potential movements or the template
exits before the solve. Material conversion, endogenous disposal demand,
stockpile carryover, treatment and pricing of uses outside arc movements
require their own models.

## Formulation and result

For each potential arc, minimise the sum of its flow in dry t times its
length in km times its rate. Arc flow is nonnegative and bounded by stage
capacity. Node rows enforce junction conservation, fixed excavation
production, exact fill/disposal demand, and node throughput limits. The
borrow quantity is the total material dispatched by that source. Where
applicable, the stage and cumulative capacity both apply. The arc
incidence and node capacity matrices use sparse storage. HiGHS receives
absolute primal and dual feasibility tolerances of 1e-10 in its model units.
Divide nonzero objective coefficients by the largest coefficient before
solving. Zero-cost arcs retain a zero coefficient. If a positive coefficient
would fall below the dual tolerance after scaling, return a solver failure
with the supported-range diagnostic. This can occur even if the most
expensive arc would otherwise be unused. Close alternatives may still fall
within solver precision. `audited` records physical feasibility and
consistent cost replay. It does not certify economic optimality.

Decompose positive arc flows into source-to-sink paths using stable node and
arc ordering. Cyclic circulation need not appear in the plan. Removing any
positive-cost circulation changes the independently replayed objective and
causes rejection if the difference exceeds the supplied cost tolerance.
The path-recovery step can visit arcs repeatedly when many paths share
junctions. The returned numerical objective uses the underlying currency
units before final financial rounding. The [fixed-plan pricing kernel](PRICING.md)
remains the source of evidence for a complete priced ledger.

| Status | Meaning |
| --- | --- |
| `audited` | The recovered plan passes the independent material audit and its recomputed arc cost agrees with the model objective. With no usable arcs and zero requirements, the empty audited plan needs no solver. |
| `missing_evidence` | Applicable account, scope, access, route, capacity or rate evidence is unresolved. |
| `infeasible` | An independently checked exact necessary mass bound proves a contradiction for this fixed graph and template, such as total evidenced source bounds below required demand. |
| `solver_infeasible` | HiGHS reports the model infeasible. The result carries that termination separately from an independently verified contradiction. |
| `solver_limit`, `solver_failure` | The solver reached a limit or could not supply a usable result. |
| `audit_rejected` | The proposal failed the physical audit or objective replay. The result retains the candidate and audit for diagnosis. |

Deterministic input ordering supports replay in the same environment.
Alternative equal-cost allocations may vary with HiGHS versions. The
physical audit checks feasibility of the recovered candidate. Scope and
monetary assumptions govern any interpretation of the model objective.

## Synthetic controls

The two-pit example has an 8 dry t demand. Pits A and B have respective
rights of 5 and 6 dry t and haul 2 km and 1 km into a shared junction.
The outgoing segment is 0.5 km at AUD 2/dry t·km. The independent oracle
checks the feasible interval endpoints for A's production, 2 and 5 dry t.
The baseline pit rates of AUD 1 and AUD 3/dry t·km yield A = 5 t and B = 3 t
at AUD 27. Changing the pit rates to AUD 2 and AUD 1/dry t·km yields A = 2 t
and B = 6 t at AUD 22. Keeping the original physical plan under the revised
rates gives AUD 31 and retains the 5 t and 3 t pit draw.

Focused tests use 1e-9 dry t and 1e-9 AUD absolute tolerances, with exact
route IDs and statuses. They exercise closed access, shared arc and junction
capacity, missing evidence, infeasibility and a purported solver success
that the independent audit rejects. Representative workloads, native 12d
comparison and engineering qualification remain outside these controls.

A Linux Python 3.14 / SciPy 1.18.1 diagnostic used a one-stage chain of
100,000 directed 1 m arcs, 100,001 nodes and one 20 dry t movement.
The complete case recovered 2,000 dry t·km, AUD 4,000 and zero account
residual, in 9.1 s. Closing one middle arc returned HiGHS model
infeasibility in 3.3 s. Peak process RSS was 382 MiB including both fixture
graphs, rates, sparse model and audit. These are single diagnostic runs.
An earlier run before scaling reproduced a 3.1e-9 AUD difference in the
reported solver objective due to accumulation. The objective recheck uses
accurate summation of both the primal arc loads and the recovered paths,
and preserves the backend's reported objective separately for comparison.
