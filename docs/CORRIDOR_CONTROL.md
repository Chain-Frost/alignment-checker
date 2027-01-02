# Four-kilometre staged corridor control

Run `python -m pytest tests/test_staged_corridor.py` with the development
extras. This synthetic fixed-plan example connects [vertical intersection
editing](PVI.md), [profile assessment](PROFILE_SEARCH.md) and [staged material
allocation](STAGED_HAUL.md). It tests the handoffs under known geometry.
It is not a representative project qualification.

## Inputs and analytic solution

A horizontal tangent runs from 0 to 4,000 m over level ground at 100 m.
The end levels are 100 m. Intersections at stations 1,000 and 3,000 m
have levels 100 − h and 100 + h. Each symmetric curve is 400 m long.
The three candidates have h equal to 2, 4 and 6 m. For this fixture the
required level at 3,000 m is at least 103 m, the grade magnitude limit
is 0.005 and the grade rate limit is 0.0001 per metre. All are synthetic.
The actual crest level is 100 + 0.9h. The low alternative is cheaper
but fails the level check. The high one exceeds the grade bound.

For h = 4 m the unrounded triangular longitudinal cut area is 4,000 m².
The sag removes Δgrade × length² / 24 = 0.008 × 400² / 24 m².
The 12 m wide rectangular section has vertical sides. Cut and fill each
measure 47,360 m³. For this fixture only, assume identical equivalent
dry densities of 2 t/m³, complete suitability and no losses. Both sides
supply a common transfer of 94,720 dry t in one ledger state.

Cut is stored in stage one. Stage two consumes the material as fill.
The near stockpile holds 60,000 t with two 1 km legs. The far stockpile
has evidenced unlimited capacity with two 2 km legs. At AUD 1 per dry
t·km the exact least haul expense is 120,000 + 4 × 34,720 = AUD 258,880.
Closing the second far leg makes this finite model infeasible.
There are no handling, acquisition or construction charges in this example.

## Station refinement

The control independently samples both halves using trapezoidal areas.
Every mesh includes all curve ends. Only the parabola contributes an
integration error. Its constant second derivative gives a dry mass
shortfall of 24 × 0.008 × spacing² / 12.

| Spacing (m) | Transferred dry t | Haul AUD | Shortfall AUD |
|---:|---:|---:|---:|
| 200 | 94,080 | 256,320 | 2,560 |
| 100 | 94,560 | 258,240 | 640 |
| 50 | 94,680 | 258,720 | 160 |
| 25 | 94,710 | 258,840 | 40 |

The expected error reduces by four on halving the spacing. Compare
levels within 1e-10 m, dry tonnes within 1e-8 t and audited costs within
1e-6 AUD for binary64 arithmetic on these inputs. These checks are
separate from discretisation error and approved design limits.

An early run supplied each independently integrated half directly to the
LP. At h = 2 m and 200 m spacing the two halves differed by about
5.17e-10 t, enough for the solver to report infeasibility. The regression
checks both measurements for consistency first. It uses their mean for
the single common mass justified by the exact mirror symmetry. This
fixture convention must never silently reconcile actual project deficits.
Require a documented mass basis and separate residual evidence on projects.
