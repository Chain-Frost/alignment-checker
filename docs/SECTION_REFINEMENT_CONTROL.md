# Refine part of a 6 km road and preserve adjoining work

Run `python -m pytest -q tests/test_section_refinement_control.py` on Python 3.14 with the development extras. The [replay](../tests/test_section_refinement_control.py) keeps world positions fixed around a plan edit, relocates downstream stations, compares survey revisions and ranks vertical options on each plan. The criteria, dimensions and elevations are synthetic.

## Preserve the geometry outside the edit

The base road runs east, turns through a quarter circle of radius 100 m and heads north. The [local plan scan](LOCAL_PLAN.md) replaces only the part between (2800, 0) and (3100, 300) m. Tangent positions and directions at those controls stay fixed. With radius R the downstream station shift is (R − 100)(π/2 − 2) m. The 80, 100 and 120 m alternatives shift downstream stations by about +8.584, 0 and −8.584 m respectively. The test uses the plan fixture's predeclared 1e-9 m bound for floating-point station comparisons. A fixed station requirement would also have to limit that shift.

[Re-screen the complete trace](DRAINAGE_UPDATE.md) on every revision. The two synthetic streams lie outside the bend, so its chord cannot create or omit any contact in this fixture. Do not generalise that shortcut. The first crossing remains at 1024 m. The second stays at (3100, 1100) m, 800 m beyond the downstream tie. Each upstream area is two 1038 × 550 m cells, or 1,141,800 m². The approved drainage raster is held fixed by construction, independent of the local survey used for fill. A changed hydrologic source needs new routing and review.

## Refine a survey without moving the road

The two construction windows are straight, 1024 m long and 4 m wide. They are centred on the revised crossing stations. The regional ground is RL 10 m throughout. A reviewed 2 m grid replaces the western window at RL 10.5 m. [The terrain hierarchy](TERRAIN_HIERARCHY.md) checks each entire window. Midpoint samples represent the whole window here only because both surfaces are constant on the assigned regions. The revision book and incremental workflow tracked under #115, #125 and #135 handle separate review and adoption tasks. This replay bypasses cached results.

Start at RL 11 m, hold the middle element including station 2500 m fixed and use [independent vertical edits](LOCAL_VERTICAL.md). Each nonzero edit uses four parabolas tied back to the original grade. Require RL 11.5 m and 12.5 m at the crossings in this example. These are prescribed level checks, not hydraulic design. Rebuild profile and evidence revisions on each plan. Compare all nine combinations of western lifts 0, 0.5 and 1 m with northern lifts 0, 1 and 1.5 m.

## Independent quantity check

A symmetric lift h adds 1024 × 4 × h / 2 m³. Compare the closed form with quadratic integration over each actual element, using rational accumulation of the sampled ordinates. The two admissible pairs are (0.5, 1.5) and (1, 1.5) m. The lower pair minimises window fill on every plan.

| Terrain | Eligible per plan | Minimum window fill (m³) |
|---|---:|---:|
| Regional | 2 of 9 | 12,288 |
| Western survey replacement | 2 of 9 | 10,240 |

The 2,048 m³ change equals 4 × 1024 × 0.5. The test checks 54 evaluations across the three plans and two terrain states. There is no basis here to rank the bends by total corridor cost. Excluded quantities include the bend, batters, other sections and drainage works.

A separate control overlays [geological surfaces](GEOLOGY.md) on an 8 × 4 m buried [trench strip](TRENCH_BALANCE.md). Independent triangulation gives 8 m³ road cut and 78 m³ to the floor. Only 70 m³ is additional excavation. With 8 m³ gross fill and 35 m³ external barrel displacement, compacted demand is 43 m³. This is a separate ownership check and is not added to the window totals. Track representative and native checks under #14 and #129.
