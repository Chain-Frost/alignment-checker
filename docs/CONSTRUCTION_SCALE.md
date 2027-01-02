# Construction pricing and search scale

## Measured placement and haul (#8, #13)

Use `construction_plan` with an independently approved ConstructionBasis.
It binds the exclusive takeoff, stage-specific deposits, graph, allocation,
scenario and approved quantity-to-rate mapping. Check approval upstream.
Reissue the basis after a change. Supply positive placed volumes only.
Keep fully displaced zero rows in the reconciliation record outside this
package. The project must identify placed items measured as compacted m³
and provide their corresponding approved compacted dry densities. A
quantity state revision such as "placed" is mapped explicitly by the deposit
to its approved compacted density. The state carried on a truck can differ.

Each deposit owns one whole fill account. Rebuild dry tonnes, check against
consumption with the project tolerance and audit movements independently.
A 6 m³ deposit at 2 dry t/m³ needs 12 dry t. At 2.5 km it incurs 30 dry t·km.
At synthetic rates 3 AUD/m³ and 2 AUD per dry t·km the package costs AUD 78.
Use one blended contract rate per stage, material and transported state.
This reprices a fixed allocation. It does not establish haul optimality at
the new rates. Transformations, process losses and split deposits need
separate accounting. Keep excavation, supply, tipping, structures and
other priced work in distinct packages where applicable. Exclude components
already included in placement or haul. Check all packages, mandatory gates
and coverage together with `price_corridor` before comparing alternatives.
Keep unknowns and missing rates ineligible. See `tests/test_construction.py`.

## Finite offset study (#13, #14)

Run `python -m examples.offset_scale` from the source root on Python 3.14.
The synthetic objective in AUD is 10,000 + (x + 10)² + 7k², for an offset
x in whole metres and lift k from 0 through 7 m. Require x + 4k ≥ 3 m.
For each lift project −10 m onto its feasible interval. Comparing these
eight values independently gives x = −5 m and k = 2 m at AUD 10,053.
These values are synthetic. No geometric feasibility outside the declared
test inequality is inferred.

| Half-width (m) | Full profiles | Adaptive profiles | Unvisited offsets |
|---:|---:|---:|---:|
| 128 | 2,056 | 264 | 224 |
| 1,024 | 16,392 | 312 | 2,010 |
| 8,192 | 131,080 | 360 | 16,340 |

The study measures search overhead on cheap analytic evaluations. The
adaptive run checks three anchors then refines. Its gaps may hide better
options on other surfaces. No timing is an acceptance gate. On a shared
Linux Python 3.14.11 runner the median of three full 128 m runs decreased
from 0.797 s at 5dd5c62 to 0.026 s with incremental frontier updates.
The largest exhaustive run took 3.25 s. Expect different host timings.

For fixed objectives, strict interval dominance is transitive. Retain only
previous survivors for each frontier update, keeping all visited evidence
for replay and all revision IDs for duplicate detection. Many incomparable
alternatives can still produce a large frontier. Adaptive gap selection
still scans previous offsets. Test each prefix against a full replay with
mixed objective directions, uncertainty and rejected evidence in
`tests/test_offset_scale.py`. No pruning of unvisited engineering cases is
justified by this example.
