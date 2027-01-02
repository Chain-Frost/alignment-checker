# Geological materials, haul and fixed-plan pricing

Pass the revision-bound output of [geological classification](GEOLOGY.md)
to `allocate_geological_haul` with the approved haul inventory and densities.
The input geometry frame must match the graph frame. The graph and arc rates
must describe one selected stage.

| Input | Required evidence |
| --- | --- |
| `GeologicalBalance` | Positive bank volumes in order by stratum, then any nonzero gross fill and replacement volumes in compacted m³. The adapter reconciles the measurement inventory with the exact gross and replacement quantities. |
| `ConversionRule` | Approved dry tonnes per cubic metre for the exact material revision and measured state. Bank and compacted factors apply independently. |
| `GeologicalHaulClass` | An approved partition with one material, directed stage arc IDs, and named excavation, fill, borrow and spoil terminals as applicable. Evidence covers suitability of the grouped excavated and borrowed material for the declared uses. Loading and compaction each require approval. A geological bearing classification alone does not determine suitability for reuse. |
| `HaulGraphRevision`, `HaulAllocationRates` | Explicit route evidence, operational permissions, dry-tonne capacity and distances in metres. Borrow and spoil require evidenced remaining cumulative rights. Each potentially used arc needs an authored allocation rate in currency per dry t·km. |
| Plan revision, scenario and coverage | The caller assigns a new plan revision and pins the approved scope and scenario. The result retains the original balance, class bindings, conversion factors, rates and independent audit. |

The adapter uses the [staged haul solver](STAGED_HAUL.md) for each disjoint
material partition. Fixed excavation produces dry tonnes. Compacted
demand consumes dry tonnes. Surplus excavation for that same material is
assigned to the declared spoil terminal, and deficits can draw from its
approved borrow terminal. The model requires reuse of compatible cut up
to demand. Disposal to avoid haul and replacement with borrow is outside
this model. Distinct partitions must use disjoint nodes and capacity
rights. Models with shared arcs, junctions or facilities need a joint
capacity formulation.

After solving, the adapter records local bank-to-loose loading and
loose-to-compacted placement as explicit mass-conserving transformations.
Haul legs carry loose material in dry tonnes. Spoil consumes loose dry
tonnes. The aggregate plan is independently audited on the original
graph. One failed partition withholds the aggregate plan while retaining
the available solver outcomes. Missing approvals, densities, rates or
coverage cannot produce an audited result. This workflow covers one
excavation, fill, borrow and spoil terminal per class in one stage.
Empty geological quantities, material substitution, yield loss and
stockpiling require a separate assessment.

## Price accepted quantities

Pass the result to `geological_haul_price_plan` with the owner, pricing
scope evidence, governing haul rule and each required
`GeologicalChargeScope`. Pricing checks the original geological inputs and
full plan, then independently replays the audit on the original graph.
Changes to the volumes, plan identities, event ledger or audited quantities
require a newly assessed result. Choose excavation in bank m³, placement in
compacted m³, borrow in bank dry t, spoil in loose dry t or haul in dry
t·km. Supply a [rate book](PRICING.md) with an exact match on stage, ledger,
material, state and scope. The caller owns the list of required charges
and establishes that the scope includes each distinct accounting
component once. Bank cut and compacted placement already reflect the
geological scope, including additional removal and replacement.

Use `price_plan` for final ledger calculations and fixed-route
repricing. Changing its rate book leaves the audited plan unchanged.
Changing allocation arc rates calls for a fresh allocation. The arc
objective has its own unrounded replay and uses the supplied numeric
tolerance. Final ledgers use the rate book's decimal rounding policy.

## Synthetic control

The 4 m × 2 m [control](../tests/test_geological_haul.py) excavates 4 m³
topsoil, 12 m³ clay and 2/3 m³ rock. It places 4 m³ gross fill plus 38/3 m³
replacement as compacted rock. Synthetic densities give 32 dry t of
spoil, 2 dry t of excavated rock and 12.5 dry t required for fill. The
remaining 10.5 dry t come from borrow. The paths measure 1 km for both
spoil legs, 2 km for site rock and 5 km for borrow, giving 88.5 dry t·km.
The selected haul, placement, borrow and spoil rates total AUD 340.50.
Increasing only the pricing haul rate from AUD 2 to AUD 3 per dry t·km
adds AUD 88.50. The control uses 1e-9 t and currency-unit tolerances for
numerical replay and exact final cents. It exercises missing evidence,
blocked borrow access, unpriced charges and shared-facility rejection.
Representative geotechnical calibration and native 12d comparison remain
under [#14](https://github.com/Chain-Frost/alignment-checker/issues/14).
