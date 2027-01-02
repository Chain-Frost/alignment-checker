# Compare road grade and culvert capacity together

Use a development install and run `python -m pytest -q tests/test_crossing_search.py`.
The [worked study](../tests/test_crossing_search.py) includes the drainage
network, catchment approval, road grade choices, crest evidence, pricing
and expected frontier. All figures below are synthetic.

## Inputs and order of calculation

1. Screen the tangent against the project drainage network. Supply an
   independent complete inventory containing one transverse crossing.
   The study assumes a fixed plan, terrain, stage and design basis.
2. Build [reviewed flows](DESIGN_FLOWS.md) and a separate
   [event register](CROSSING_CASES.md). A flow supplied directly must be
   valid for all compared profiles. Use separate studies if routing,
   survey or design discharges change. Pin the study revision accordingly.
3. Supply the explicit `GradeChoice` set. Each choice needs its own
   layout, subgrade and finished-road revisions. Pin each supplementary
   level including the controlling overflow crest to its layout. Keep
   the road reference offset common. Use canonical station, not a
   displayed chainage with a station equation.
4. Call `crossing_search.search_crossings`. It rebuilds the fixed
   fill formation, [toe positions and inverts](CULVERT_GEOMETRY.md),
   [gross quantities](SURVEY_VOLUMES.md) and every listed
   [installation](CULVERT_CATALOGUE.md). The grade must meet limits
   including any supplied level locks. Unsupported grades have a reason
   in `unsupported`. Do not infer infeasibility from an empty shortlist.
5. Each product has an approved hard minimum in metres for
   `subgrade.internal_crown_gap`. Supply an allowance that accounts
   for the actual roof or wall thickness and required cover. Along
   the straight barrel axis both invert and subgrade vary linearly,
   so the smaller of the two platform-edge separations governs.
   This screens vertical separation along the axis. It cannot verify
   outer barrel corners, headwalls, spacing, structural capacity or skewed
   multi-barrel cover across the entire structure.
6. Hydraulic checks run again for each profile and installation. For a
   case needing external modelling, use the provisional trial inputs to
   commission that model. Rerun with the reviewed `ModelCase` records.
   Never transfer approval to different geometry.
7. Sum the installed metre, arrangement and bulk fill charges together
   before ledger rounding. The bulk rate covers the gross geometric fill
   state in the model. Exclude any items already paid in the installation
   rates. No deductions for culvert displacement, layers or structures
   are made. Exact rational volumes are enclosed at 20 significant decimal
   digits before pricing. Round money using the book, then enclose both
   objectives when converting to binary64. Missing rates withhold cost.
   Cost ledgers themselves make no feasibility assertion.

Read each trial's evidence against the returned scope. A hard failure
cannot be traded for savings. The frontier minimises scoped capital
cost and occupied area. An interval must establish dominance even in
its worst case. The frontier is provisional if `complete` is false.
The calculation enumerates grades times stock arrangements, rebuilding
terrain once per grade for each of geometry and gross quantities. It
retains all trials. Use a bounded project shortlist.

## Independent numerical control

A fully mapped 80,000 m² catchment with approved example coefficient
0.5 and intensity 112.5 mm/h gives 1.25 m³/s. Tailwater is RL 9.9 m.
The 100 m straight reach has transverse level ground at RL 10 m, a
4 m platform and 2H:1V fill batters. Five flat subgrades range from
RL 10.75 to 11.75 m in 0.25 m steps. The example requires 0.25 m of
subgrade freeboard and 0.125 m from internal crown to subgrade.
For fill height h, the normal barrel plan length is 4 + 4h metres.
Gross fill is 100(4h + 2h²) m³. The two toe recesses give inlet and
outlet RLs of 9.875 and 9.75 m.

| Non-dominated option | Subgrade RL (m) | HW RL (m) | Fill (m³) | Occupied (m²) | Scoped AUD |
|---|---:|---:|---:|---:|---:|
| 1200 × 900 mm box | 11.00 | 10.640 | 600 | 800 | 2300.00 |
| 900 mm pipe | 11.25 | 10.976 | 812.5 | 900 | 2212.50 |

With illustrative rates of AUD 1/m³ of fill, AUD 500 fixed works and
AUD 150 or 100 per plan metre for box or pipe respectively, raising the
grade saves AUD 87.50 but occupies 100 m² more. Raising Q to 1.5 m³/s
or doubling the bulk rate separately leaves the lower box option alone
on the frontier. This example establishes neither optimum outside the
ten combinations nor suitability for a real site.
