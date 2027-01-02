# Reprice a partitioned formation

Use `recost.reprice_formation` with one owner and stage across the whole
candidate. Split at all geometry joins, terrain, height and zone events,
including the [affine controls](EVENTS.md). Supply distinct inward limits
and trace revisions at every boundary. A partition is a claim of uniform
treatment between samples. Verify that claim independently.

Bind each selected left and right rule tuple and full volume key to an
approved schedule scope. Gross construction to subgrade and placed layers
above it remain distinct. Rates are per cubic metre of the specified state.
The same scope may use the same rate across adjacent partitions. The pricing
kernel checks overlapping work and rounds the combined ledger once.
Use new event, scenario, trace and schedule revisions whenever their inputs
change. A missing binding or unresolved reach suppresses the entire quote.
Missing rates are visible on the incomplete ledger. A volume estimate alone
leaves physical feasibility unverified. Check other hard rules independently.

The synthetic test steps the left platform width from 2 to 4 m at distance
s on a 100 m level alignment. At 1 m fill the two gross areas are 6 and 8 m².
At rates 2 and 3 per m³ plus 4 per m³ of 0.25 m base, the combined placement
amount is 16s + 30(100 − s). At 40 m this is AUD 2,440. No haul, retaining,
waste or reuse charges are implied. Continuously changing rule pairs and
multiple ownership require separate work scopes.

Invalid partitions raise `ValueError` before pricing. This includes a gap
or overlap, an unsplit authored boundary and incompatible sampled treatments
detected by the integrator. In contrast, missing terrain can leave valid
section requests unresolved. In that case inspect the returned assessments
and the absent quote.
