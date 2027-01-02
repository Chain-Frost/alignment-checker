# Rebuilding the synthetic 8 km corridor

[Research index](README.md) · [Original study and inputs](historical-demo.md) · [Linux results](engine-8km-linux.json) · [Windows results](engine-8km-windows.json) · [Integration PR #145](https://github.com/Chain-Frost/alignment-checker/pull/145)

**The original preference survives both meshes. The preferred offset changes
when the search includes intermediate routes.** Among the 15 original
alternatives, S350 wins at A$1,000 per wet metre and N350 at A$4,000.
On the finer mesh, S311 and N311 are cheaper within the expanded set.
They have only 0.50 m and 0.25 m of spare study reserve. Retain both
350 m routes as comparators until the footprint and exclusion margin
can be established independently. These are synthetic screening estimates.

## Decisions and sensitivity

S and N denote south and north of the direct line. The number is the
magnitude of the lateral offset in metres. Prices below use full-precision
measurements on each mesh and round the final ledger total to cents.
Each saving is relative to the best original route on the **same** mesh.

| Station / lateral step | Wet rate (AUD/m) | Original best | Expanded best | Cost (AUD) | Saving (AUD) | Study reserve (m) |
|---|---:|---|---|---:|---:|---:|
| 10 / 0.50 m | 1,000 | S350 | S313 | 19,465,002.83 | 59,272.00 | 50.00 |
| 10 / 0.50 m | 4,000 | N350 | N314 | 20,426,874.96 | 48,411.48 | 50.50 |
| 5 / 0.25 m | 1,000 | S350 | S311 | 19,461,869.77 | 62,451.96 | 50.50 |
| 5 / 0.25 m | 4,000 | N350 | N311 | 20,422,682.62 | 51,690.54 | 50.25 |

The 50 m minimum eliminates Direct and the four original routes at 250 m
and 300 m. The 10 m mesh brackets the boundary at S312/S313 and N313/N314.
The 5 m mesh brackets both sides at 310/311 m. The half-step deduction
falls from 5 m to 2.5 m. For S311, the trace-based reserve is 53 m and
the study reserve is 50.50 m. For N311, the corresponding numbers are
52.75 m and 50.25 m. The deduction changes with sampling even when the
physical boundary stays fixed. The two meshes probed different intermediate
offsets, so the change in winning cost combines both effects.

The 15-route scan finds no eligible candidate after five assessments.
At the lower exposure rate it first admits N350 on assessment six, then
improves by A$291,011.61 on the seventh with S350 on the coarse mesh.
At the higher rate N350 remains best through completion. With the extra
near-boundary probes, even seven assessments find no eligible candidate
on either mesh. An empty early result is a poor reason to abandon a family.

### Price sensitivity for the 15 original routes

Each row compares the full set of cheapest routes against the historical
published case across 696,681 settings. All five comparisons preserved the
eligible catalogue at all 81 sampled buffer values. Intermediate probes
are excluded from this table.

| Measurements | S350/N350 switch (AUD/m) | Changed winner sets |
|---|---:|---:|
| 10 m, published | 1,989.850 | Reference |
| 10 m, full precision | 1,989.835 | 8 |
| 10 m, curvature-weighted | 1,989.841 | 8 |
| 5 m, published | 1,986.605 | 163 |
| 5 m, full precision | 1,986.569 | 163 |
| 5 m, curvature-weighted | 1,986.575 | 163 |

At the original precision, S350 costs A$19,524,284 at the low rate and
N350 costs A$20,475,300 at the high rate. S350 has one crossing and 514 m
of wet centreline. N350 has two crossings and 220 m of wet centreline.
N350 costs A$585,016 more at zero exposure rate. Dividing by the 294 m
difference explains the switch.

### Numerical reconciliation

- All 15 coarse plans, levels, published quantities and crossing records
  agree within the stated precision. Maximum absolute differences include
  0.004997 m for stored chainage, 0.0049992 m for stored design elevation,
  0.000050 m for VIP levels and 0.000456 percentage points for peak grade.
  On the original coarse plans the maximum grade is 1.90217% and minimum K
  is 64.5368 m/%. The smallest analytic crossing-floor margin is 0.001355 m.
- All 15 refined cut and fill pairs agree at whole cubic metres. The largest
  absolute relative changes, computed as `100 × abs(coarse / fine − 1)`, are 0.22695531% in cut and 0.26548011%
  in fill. Curvature weighting changes either gross quantity by less than
  0.559 m³ for every original option on both meshes.
- At N350 the coarse interpolated floor leaves 0.010439 m above the analytic
  minimum. Solving against analytic ground lowers the high-rate price by
  A$967.51 and changes the sampled half-width from 13.5 to 13.0 m. On the
  finer mesh the corresponding price change is A$46.72. S350 has slack
  at the crossing and its price is unchanged by the extra solve.
- Across 57 solves on each platform the maximum independent discrepancies were below
  2.2 × 10⁻¹⁴ m at daylight, 2.2 × 10⁻¹¹ m³ in integrated quantities and
  8.5 × 10⁻⁹ m² in sampled footprint area. Agreement on the same samples
  cannot establish accuracy between them.

### Runtime and provenance

The [Linux run](https://github.com/Chain-Frost/alignment-checker/actions/runs/53269682633)
used Python 3.14.11 and checked 70,282 sections in 270.86 s overall.
The tested tree was `0fef7d170f50e85f87e443ee48a9d3f854c00572` on
foundation `6854861bbee2cf64b920bf81ba894897f6a42a2c`. The matching Windows run took 371.31 s. The numerical results agreed within
tolerance and every discrete decision and price in cents matched. The table
separates Linux measurement from finite assessment. Times are single observations
on hosted hardware. No performance target follows from them.

| Step | Original 15 (s) | Extra probes (s) | Two analytic-floor solves (s) | Both budget series (s) |
|---|---:|---:|---:|---:|
| 10 m | 29.06 | 21.08 for 11 | 3.83 | 0.026 |
| 5 m | 112.68 | 88.95 for 12 | 14.95 | 0.026 |

## What was tested

RES-09 through RES-15 use the synthetic coordinates, surface, design controls
and prices from [the original example](archive/8km/manifest.json). The
historical scripts remain unchanged and are never imported by this runner.
The archive supplies comparison data. It supplies no levels or rankings to
the solver. The work addresses [#13](https://github.com/Chain-Frost/alignment-checker/issues/13)
with portable evidence under [#14](https://github.com/Chain-Frost/alignment-checker/issues/14).
It introduces no project defaults or production API changes.

### RES-09 and RES-10 · Plan and profile

[Reconstruction](../../examples/benchmark_geometry.py) generates tangents
and circular arcs from intersection points in a synthetic local metre frame.
Each element is divided into equal intervals no longer than the nominated
step. Chainage follows the plan, including arc length. Independent checks
include the 600 m gate, end ties, headings, joins, arc midpoint, crossing
tangent, profile midpoint and grade changes. The profile is the centre of the
flat subgrade. The study specifies no finished-surface offset.

SciPy solves for 15 vertical intersection levels. The objective is the sum
of absolute centreline elevation residuals at 20 m intervals, crossings
and the end. This is a proxy for following terrain. It does not minimise
earthwork cost. Production vertical elements reconstruct the 240 m parabolas.
The runner checks grades up to 3.5%, K of at least 40 m per percentage
point, 1,000 m plan radius and a 2.5 m minimum rise over crossing ground.
All are synthetic controls.

The original crossing floors interpolate sampled centreline ground. Each
profile is also checked directly against the analytic surface. An extra
solve for S350 and N350 on each mesh changes only the floor constraint to
analytic ground. Both main meshes re-solve the profile, so their differences
combine changes in terrain sampling, vertical solution and integration.

### RES-11 · Sections and quantities

The [section sweep](../../examples/benchmark_earthworks.py) uses the
production template and section evaluator. Each edge of the flat 12 m
formation selects its own cut or fill treatment with a 2.5H:1V batter.
The search stops at first daylight within 65 m of the centreline on each
side. Linear strip clipping independently checks the section polygons,
first contacts, moments and integrated quantities. A second area calculation
sums the signed panels connecting successive left and right contacts.

Historical-compatible totals use trapezoids on the sampled sections.
The curvature comparison uses the internal per-section measurement kernel
from `earthworks.integrate_reach` with the signed offset factor
`1 - curvature × offset` and the appropriate one-sided curvature at each
plan join. This couples the example to a private helper. The public reach
integrator requires evidence of event-free intervals. The historical mesh
can straddle a change of treatment or profile element, so this example
cannot certify continuous quantities or coverage between samples.

### RES-12 · Crossings, floodplain and heritage

The [spatial comparison](../../examples/benchmark_spatial.py) intersects
the trace with a fixed drainage network. Northern routes meet two distinct
tributaries with supplied areas of 8 and 12 km². Southern routes meet a
20 km² trunk. Direct encounters their common node once, flagged ambiguous
by the network and retained only under the explicit synthetic junction
convention. Each northern crossing contributes 110 m of wet centreline.
The southern band widens with southerly offset. Catchment areas are supplied
proxies. This study estimates no flow, flood level, freeboard or culvert size.

Three spatial quantities serve different purposes.

- The **study reserve** subtracts half a longitudinal step, the maximum
  sampled one-sided batter search distance and 5 m of access from minimum
  sampled centreline distance to the heritage rectangle. The first sample
  reaching daylight can lie beyond the interpolated contact.
- The **geometric reserve** uses the trace-to-rectangle distance and the
  same uniform envelope, without the half-step deduction. The envelope
  intersection reports heritage overlap and floodplain area. Any heritage
  contact fails the independent exclusion check.
- The **sampled footprint** connects actual daylight contacts. Its area
  excludes the 5 m access allowance and is distinct from the uniform envelope.

### RES-13 and RES-14 · Price and search

[Pricing and finite search](../../examples/benchmark_decisions.py) use six
capital charges in synthetic AUD. Length costs 2,200/m, cut and fill each
cost 18/m³, each channel costs 250,000 plus 25,000/km² of contributing area,
and the last item charges wet centreline metres. There is no balance credit,
shrinkage, haul scheduling, structural replacement or uncertainty allowance.
Reported ledger totals round once to cents using half-even rounding.

Historical rankings use the study reserve alone with a 50 m minimum.
The published case rounds length and reserve to 0.01 m, cut and fill to
whole cubic metres and wet length to 0.1 m before pricing. Intercepts,
each price slope and clearance are checked against the [exact archived
price calculation](../../examples/research_sensitivity.py). The S350/N350
crossing divides their zero-exposure price difference in dollars by the
difference in wet metres. It is a pairwise threshold.

For each of 81 buffers (0–400 m in 5 m steps), 61 earthwork rates
(5–65 AUD/m³) and 141 exposure rates (0–7,000 AUD/m in steps of 50),
the comparison retains all equal cheapest alternatives. It compares
integer cents on the published meshes. The other grid surfaces use
unrounded binary64 amounts with exact equality for ties. Counts describe
the enumerated settings and imply no probability distribution.

The separate production scan interleaves Direct, northern and southern
families ordered within each by excess length and length. It checks plan
controls, profile and actual crossing-floor feasibility, exclusion contact
and the 50 m study reserve. Every eligible assessed price is checked independently
with rational arithmetic. The audited inventory, assessed prefix, stop
reason and all minimum-cost ties must agree. A capped search with no
eligible result establishes nothing about the unassessed routes.

Additional probes bisect the 300–350 m magnitude bracket on each side,
rounding midpoints down to integer metres. Each probe is built and measured
afresh. The bracket ends at adjacent integers. Neither monotonic feasibility
nor global optimality is assumed. Budgets count assessments with precomputed
geometry and quantities. The receipt reports their time separately from
solving and measuring each catalogue.

## RES-15 · Reproduction and acceptance

In a new Python 3.14 environment at the repository root, choose a new output path.

```sh
python -m pip install -e ".[dev]"
python -m pytest -q tests/test_benchmark_geometry.py tests/test_benchmark_earthworks.py tests/test_benchmark_spatial.py tests/test_benchmark_8km.py
python -m examples.benchmark_8km --output engine-replay.json
python -m examples.compare_engine_receipts engine-replay.json
```

The [runner](../../examples/benchmark_8km.py) verifies the archive and
refinement record before use. It requires the engine to import from this checkout and refuses to overwrite an existing result. Receipts
include platform, package versions, input and example hashes, and an
aggregate source digest. The latter hashes each sorted relative production
Python path, a zero byte and the binary SHA-256 of its LF-normalised text.

| Comparison | Acceptance |
|---|---|
| Historical geometry and station values | Half the last printed unit plus 1e-8. Check every stored ordinate, VIP, plan length and peak grade. |
| Historical volume, wet length, reserve and prices | Exact at declared publication precision. The fine log supplies whole cubic metres and selected price controls. |
| Rebuilt geometry | Position 1e-8 m, heading 1e-10 rad, grade 1e-10, grade rate 1e-12 per metre, floor feasibility 1e-7 m and objective 1e-6 m. |
| Independent quantity checks on identical samples | Absolute limits of 1e-9 m for daylight, 1e-9 m² for sections, 1e-7 m³ for volumes and 1e-7 m² for footprint area. |
| Cross-platform replay | Exact identities, counts, eligibility, rankings, prices in cents and winner sets. Absolute tolerance 1e-6 for areas, volumes, K, accumulated objective and price thresholds, 1e-8 for other floats. No relative allowance. |

Normal CI runs the focused controls. Adding `[run-8km]` to a same-repository
PR description before opening, reopening or pushing opts into both complete
[replays](../../.github/workflows/research-replay.yml). Separate jobs retain
the tested commit, tree, parents and JSON for 30 days. The [comparator](../../examples/compare_engine_receipts.py)
checks both logged price controls and the two historical switch rates. It
excludes elapsed time and environment from numerical comparison. Matrix
jobs also require identical checkout identities and source hashes. Replays
against the stored baseline permit newer source revisions. Retain and investigate discrepancies before
updating any reference. Representative projects, native 12d transfer and
independent real-world validation remain outside this synthetic exercise.

## Follow-up study

The [joint plan and profile study](refine-8km.md) tests the 300–350 m gaps with
actual sampled batter footprints, alternative profiles and explicit haul pricing.
The earlier benchmark results above retain their original cost basis.
