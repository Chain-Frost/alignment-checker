# Dry solids and fixed haul plans

The material kernel implements the fixed-plan portion of [ADR 0011](adr/0011-materials-haul-and-cost.md).
The caller supplies revision-bound measurements, approvals, stages, routes and allocation events. The audit
returns physical evidence for independent consumers, including pricing. Work ownership and the distinction
between placement events and installed snapshots follow [ADR 0014](adr/0014-network-and-ownership.md).

## Measurements and account inputs

| Input | Basis and evidence |
| --- | --- |
| `MaterialRef` and `MaterialState` | Revision and class identify the material. Bank, loose, compacted, stockpiled and processed volumes have distinct bases. |
| `MaterialMeasure` | One measured basis, in m³ or dry t, with a revision reference for coverage and provenance. |
| `ConversionRule` | Approved dry bulk density in t/m³ at the exact material and state. Dry mass is volume × dry density. Volume is dry mass ÷ dry density. |
| `MaterialAccount` | Production, consumption and opening/closing inventory in dry t, scoped to stage, node, material and state. Its evidence references the upstream ownership, quality and application suitability. |
| `MaterialTransformation` | A unique event with an input and explicit outputs, including process residuals. Its approval establishes the allowed transition or processing yield. |
| `MaterialFlow` | A unique event carrying dry t of one material and state along an authored directed route. |
| `Capacity` | Evidence plus a finite limit in dry t or a documented unbounded scope. |

Convert volumes with `measure_dry_mass` and `measure_volume`. An unresolved source or conversion approval yields
`None`. A supplied density for the wrong material or state raises a value error. A dry-tonne account uses
explicit zero for no activity and `None` for an unresolved quantity. Sources may produce mass and fill and disposal
nodes may consume it. A local state change has a separate approved transformation, including loading from bank and
conversion to compacted placement. The caller resolves material suitability from the referenced approvals. The
kernel enforces identity and separate mass balances for each commodity.

## Audit and provenance

Call `audit_haul_plan(graph, plan, tolerance_t=...)` with the pinned plan, graph and a declared absolute
dry-tonne tolerance. Stages are chronological in the supplied plan tuple. Each active node operation and path arc
has stage-specific permissions. Each arc has length in metres on a declared path basis. Unknown access, route or
quantity evidence leaves a finding. Directed path continuity and consistent path bases are checked before the
leg can supply a measured route distance. Dry tonne-kilometres equal dry mass in t × path length in m ÷ 1,000.

Arc bounds apply to total stage movements using that arc. Borrow and disposal bounds apply to draw and receipt
respectively, in the stage and cumulatively across the audited horizon. Opening rights at the beginning of the
audited horizon should already reflect prior committed usage. Stage node limits apply to local production at
sources, local consumption at sinks and through movement of transit traffic. Junction and treatment node limits
use incoming haul throughput. Stockpile bounds apply to combined on-hand mass across materials; the audit
also checks each material and state for negative stock. A stockpile can carry mass across consecutive stages
through explicit matched closing and opening accounts. Inventory order is evidenced separately. Several state
changes under one transformation event are atomic at that node. Inventory peaks and capacity residuals retain
small transfers alongside large stocks or total loads. Peak and usage displays round to binary64 tonnes. If part of a nonnegative contribution is unresolved,
known usage can still establish a hard breach. A stockpile with evidenced event order can exceed its bound
from the known inventory subtotal alone. Report incomplete inventory totals and preserve the evidence gaps.

A result preserves both hard failures and evidence gaps. Its overall status gives a known failure precedence
over unresolved evidence. A failed or unresolved plan can still contain a measured distance or auditable
closing balance. Leg status covers its own path evidence and arc permission. Plan feasibility additionally
depends on shared capacity, node operations, material accounts, processing and inventory. Report each charge
against its specific supported event and reference the overall physical assessment separately
when passing quantities to the pricing kernel.

## Controls and scope

Focused tests use synthetic inputs from ADR 0011. Absolute comparison tolerance is 1e-9 in the relevant local
unit, with exact identities and statuses. The tests verify 220 suitable dry t required for 110 compacted m³,
200 on-site dry t at 2 km plus 20 borrowed dry t at 5 km for 500 dry t·km, and separate disposal of 40 dry t.
They verify the 20 t stockpile boundary and both possible orders of a 10 t receipt and dispatch from
an initial 15 dry t. A 25 t peak fails by 5 t. With missing order the 15 t closing balance remains visible.
They also cover exhausted and unresolved pit capacity, blocked access, carryover, alternative material,
processing residuals, duplicate events and shared arc limits.

A Linux Python 3.14 diagnostic run indexed 100,000 directed arcs over 100,001 nodes in two sequential stages.
It linked two 50,000-arc paths of 2 m per arc through a 20 dry t stockpile, with two 20 dry t movements and one
material. Baseline and replay with one closed arc took 1.98 s and 1.26 s respectively. Process peak RSS, including
fixture construction, was 141 MiB and 142 MiB respectively. Both runs preserved all four exact account balances,
stockpile closing balances of 20 and 0 dry t and 2,000 dry t·km per movement. The closed arc failed the plan.
These figures describe a single run on synthetic sparse paths.

The kernel covers deterministic dry-mass accounting for an already authored plan. Representative calibration,
native comparison, approved project inputs, network search, certified intra-stage inventory bounds, wet vehicle
loading and detailed scheduling lie outside this prototype.
