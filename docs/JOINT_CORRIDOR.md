# Six-kilometre route and profile control

Run `python -m pytest -q tests/test_joint_corridor.py` with the development
extras. This synthetic catalogue links the joint search, editable geometry,
formation selection, earthworks, swept exclusion checks and candidate-specific
[reviewed peak comparisons](HYDRAULIC_SCREEN.md). It is separate from the
[100 m sensitivity control](CATCHMENT_CORRIDOR.md).

Nine parallel eastbound tangents have northings y from −12 to 12 m in 3 m
increments. The two terminal windows accept 12 m radial displacement and
require exact east headings. Each plan has twelve constant fill heights h
from 0.5 through 1.875 m in 0.125 m increments above ground at datum level
10 m. The proposal budget covers the starting level and eleven explicit
seeds per plan. Continuous search beyond those seeds is capped. Check the
actual plan × height inventory before claiming finite completeness.

## Independent eligibility calculations

- At 2 km the two synthetic peaks are 9.25 and 10.25 − y/32 m on the same
  datum. With a 1 m minimum clearance, the governing inequality is
  32h + y ≥ 40 for these candidates.
- A protected rectangle from east 3001 to 3002 m and north −1 to 1 m
  prohibits any contact. The 4 m platform and 2H to 1V fill batters give
  a half-width of 2 + 2h. The centreline must satisfy |y| > 3 + 2h.
  The constant section makes a full straight sweep exact.
- Gross volume V = 6000h(4 + 2h) m³. A single source supplies at most
  120,000 dry tonnes at 2 dry t/m³. The fixture prices a single movement
  at AUD 1 per dry tonne-kilometre over 1 + (y/6)² km. This is a prescribed
  distance schedule, without network assignment or separate layer charges.

Twelve of 108 pairs satisfy all three conditions. Minimising haul cost
and gross volume leaves the following non-dominated alternatives.

| Northing (m) | Fill (m) | Gross fill (m³) | Haul (AUD) |
| ---: | ---: | ---: | ---: |
| 6 | 1.125 | 42,187.5 | 168,750 |
| 9 | 1.000 | 36,000 | 234,000 |
| 12 | 0.875 | 30,187.5 | 301,875 |

The coarse proposal favours the central alignment and lower levels.
Re-evaluation rejects those alternatives where clearance or land controls
fail. The catalogue tests exact dyadic inputs and totals. It supplies no
project rates, native validation, continuous optimum or general convergence
claim. Curved routes and variable terrain require other support evidence.
