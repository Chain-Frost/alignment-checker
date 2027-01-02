# Crossing clearance versus embankment footprint

Run `python -m pytest -q tests/test_catchment_corridor.py` in the development
environment. This synthetic road control exercises the editable interchange,
section selection, quantities, swept footprint, [peak checks](HYDRAULIC_SCREEN.md)
and finite profile search. The levels, criteria and rate are fixture inputs.

## Independent calculation

An eastbound 100 m tangent crosses a stream at canonical distance 35 m.
Ground is at 10 m on the fixture datum. For a constant fill height h in metres
the platform is 4 m wide. Two 2H to 1V triangles give a gross fill area of
4h + 2h² square metres. Use AUD 8 per gross cubic metre for placement only.
The internal base layer receives no separate charge. Constant sections justify
a single affine sweep between the end sections. The intermediate section
checks that the model selects the same fill treatment at the crossing.

A synthetic 1 m minimum above the higher reviewed event peak of 10.25 m
requires h ≥ 1.25 m. A protected strip from east 50.1 to 50.2 m starts at
north 4.9 m, between the sampled sections. Any contact is prohibited.
The north toe at 2 + 2h must stay below 4.9 m. The feasible interval is
therefore [1.25, 1.45) m. Placement cost increases throughout it.

| Fill height (m) | Gross fill (m³) | Placement (AUD) | Controlling result |
| ---: | ---: | ---: | --- |
| 0.50 | 250 | 2,000 | Insufficient clearance |
| 1.00 | 600 | 4,800 | Insufficient clearance |
| 1.25 | 812.5 | 6,500 | Eligible |
| 1.50 | 1,050 | 8,400 | Protected strip |
| 1.75 | 1,312.5 | 10,500 | Protected strip |

## Sensitivity and limits

Lowering the governing peak to 10 m admits the 1 m alternative. Removing
its counterpart at 1.25 m in the original five-profile case, or extending
that peak interval to 10.5 m, leaves no confirmed choice. The search must
preserve uncertainty. A separate descending catalogue of 129 heights from
1.5 to 0.5 m in steps of 1/128 m checks both hard outcomes and the objective
for every candidate against the formulas and recovers the same base winner.

The graph and peak data are synthetic. No catchment delineation, hydraulic
simulation, structure sizing or project price estimate is implied. Variable
terrain and nonuniform sections require separate coverage and sweep evidence.
Representative project and native validation remain under #14.
