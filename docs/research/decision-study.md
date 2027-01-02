# How the preferred corridor changes

This is a new sensitivity study of the [15 archived route records](archive/8km/original-options.json).
It uses the rounded quantities and rates in the [original demonstration](historical-demo.md).
It does not model a specific client's risks. A heritage buffer is a hard eligibility
condition in this example. There is no averaging across buffers.

## Decision at the original 50 m buffer

At AUD 18/m³ for gross earthworks and AUD 1,000/m for floodplain works,
S350 costs AUD 291,016 less than N350. The northern alternative incurs
AUD 585,016 more before floodplain charges but avoids 294 m of exposure.
Their cost difference in AUD is

```text
N350 minus S350 = 250000 + 18612 × earthworks rate − 294 × floodplain rate
```

The crossing is at AUD 1,989.85/m on these inputs. On the archived slider,
S350 still wins by AUD 11,716 at 1,950/m and N350 wins by AUD 2,984 at
2,000/m. The [refined original calculation](original-findings.md) puts the
switch at about 1,986.61/m. The mesh and the display resolution both matter
when comparing close alternatives.

For a fixed buffer, define **regret** as the cost of committing to a route
minus the minimum eligible cost if the rates were known. At 50 m the worst
regret of S350 over the whole rate rectangle is AUD 1,714,940, attained at
5/m³ and 7,000/m. The worst for N350 is AUD 1,459,780, attained at 65/m³ and
0/m. N350 minimises maximum regret among all ten eligible routes. A planner
using the baseline rates would instead choose S350. Retain both in the
shortlist when the plausible rates span the crossing, then investigate the
channel and floodplain quantities that drive the decision.

## Results over the full slider grid

The table counts **rate pairs per individual buffer**, with both winners
counted for a tie. Rates are a deliberately broad sensitivity grid. The counts
are neither probabilities nor empirical frequencies. The displayed bands
apply to the discrete buffer settings only.

| Buffer settings (m) | Number of settings | Eligible routes | Baseline winner | Southern wins | Northern wins | Minimum worst regret (AUD) | Route attaining it |
|---|---:|---:|---|---:|---:|---:|---|
| 0–35 | 8 | 12 | S300 | 4,109 | 4,493 | 1,350,060 | N300 |
| 40–85 | 10 | 10 | S350 | 3,770 | 4,831 | 1,459,780 | N350 |
| 90–185 | 20 | 8 | S450 | 3,286 | 5,315 | 1,658,940 | N450 |
| 190–335 | 30 | 6 | S600 | 2,866 | 5,735 | 1,961,450 | N600 |
| 340–400 | 13 | 4 | S750 | 2,683 | 5,918 | 2,319,340 | N750 |

Only the matching north/south pair wins in each band. At the first eight
buffer settings S300 and N300 tie at AUD 21,870,980 when the earthworks rate
is 50 and the floodplain rate is 4,350. There are no other ties. Outside the
5 m grid, the actual clearance matters. For instance, at 87 m S350 is eligible
and N350 is excluded because its clearance is 86.5 m. Never use the grouped
table as a continuous eligibility test.

## Reproduce and check

Run from the repository root under Python 3.14.

```sh
python -m examples.research_sensitivity
python -m pytest -q tests/test_research_sensitivity.py
```

[Script](../../examples/research_sensitivity.py) · [Full result by route](sensitivity.json) ·
[Regression checks](../../tests/test_research_sensitivity.py) · [Five browser scenarios](browser-rankings.md).

1. Verify the four archive hashes and extraction. Use exact decimal inputs,
   integer cents and millimetres. A route is eligible when its recorded
   reserve clearance is at least the chosen buffer.
2. Use 81 buffers from 0 to 400 m by 5 m, 61 rates from 5 to 65 AUD/m³ by
   1, and 141 rates from 0 to 7,000 AUD/m by 50. The script groups the 81
   buffers by identical feasible sets and evaluates all 8,601 rate pairs
   per set. These cover 696,681 settings.
3. Sum 2,200 AUD per metre of route, 250,000 AUD per crossing, 25,000 AUD
   per km² of summed area, gross cut plus fill times its rate, and floodplain
   length times its rate. Preserve all exact ties. The fixed crossing charges
   are synthetic, including the area proxy. No drainage design follows.
4. Independently check the maximum regret of each route. Each pairwise cost
   difference is affine in both rates, so each reaches its maximum at one
   of the four corners. The largest of these pairwise maxima must agree with
   the exhaustive result. The script fails on disagreement.
5. A separate NumPy calculation evaluated all 81 buffers individually,
   building price matrices from the original records and rounding final costs
   to cents. All winning counts and per-route worst regrets agreed. The
   archived browser was operated only for the five documented scenarios.

This study keeps geometry and treatment fixed. If a price changes the haul
allocation, or a flood elevation changes formation, bridge extent or eligibility,
perform a new assessment. The finite set cannot establish a globally optimal
corridor. Prices, objective choice and approval of alternatives remain project
decisions.
