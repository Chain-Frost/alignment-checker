# Joint plan and profile screening on the 8 km corridor

The [earlier replay](engine-8km.md) identified a gap between the 300 m and
350 m offsets on either side of the heritage exclusion. Does following
the actual sampled batter toes change which routes qualify? Does changing
the profile to reduce haul tonne-kilometres justify additional earthworks?

**Both effects matter in this synthetic example.** At the lower wet-area
rate, the cheapest pair is S304 with a profile targeting material balance.
At the higher rate, N306 with a balance profile wins. A uniform corridor
based on the largest half-width along either route would rule out both.

## Results

All columns use the same allowances, including haul. The 350 m comparison
rebuilds the original terrain-fit profile with analytic crossing floors.
The prices in the historical archive used a different scope.

| Wet exposure rate (AUD/m) | Best of the two 350 m profiles | Best terrain-fit profile on 102 plans | Best of all 510 pairs | Saving from 350 m reference |
|---:|---:|---:|---:|---:|
| 1,000 | S350 · $19,655,059.39 | S304 · $19,568,814.43 | S304 balance · $19,491,427.87 | $163,631.52 |
| 4,000 | N350 · $20,743,217.02 | N311 · $20,663,009.62 | N306 balance · $20,490,743.29 | $252,473.73 |

For S304 the profile edit alone adds $2,321.55 of earthworks and removes
$79,708.11 of haul. The terrain-fit profile requires about 4,001 m³ of borrow.
The revised profile has 7.71 m³ of surplus. The high-rate comparison saves
$172,266.33 against N311 by changing both plan and profile.

| Fine-mesh measurement | S304 balance | N306 balance |
|---|---:|---:|
| Reserve from sampled toes after access (m) | 50.591 | 50.381 |
| Uniform half-width comparator, same reserve (m) | 46.507 | 48.291 |
| Cut / fill (m³) | 13,240.92 / 13,233.21 | 21,972.66 / 21,955.75 |
| Haul (dry t·km) | 19,041.62 | 33,353.13 |
| Wet centreline (m) | 475.36 | 220.00 |
| Channel count / total contributing area (km²) | 1 / 20 | 2 / 20 |
| Peak absolute grade (%) | 1.139 | 1.244 |
| Minimum K (m per percentage point) | 152.66 | 99.29 |
| Smallest margin over the crossing floor (m) | 0.067 | 0.000 |

N306 costs $594,675.42 more before wet exposure and avoids 255.36 m of
exposure. The two lines intersect at about $2,328.77/m. This pairwise
comparison does not check every intermediate rate. The N306 crossing
floor is active to numerical precision. It provides no additional
allowance for survey error or hydraulic uncertainty.

Of 510 pairs, 462 passed both sampled clearance gates. The adaptive search
visited 9 southern and 11 northern plans, or 100 pairs. The next 82 plans
were evaluated separately to complete the grid. Both evaluations selected
the same two winners, also the only two members of the observed interval
frontier. S305 balance and N307 balance were the respective runners-up,
only $1,548.44 and $1,200.95 behind. Ranking by the higher of the two mesh
costs retained both winners at $19,491,427.87 and $20,490,768.33. These
small differences warrant testing input uncertainty before choosing a route.

## How the candidates were generated

The synthetic terrain, local ground metres, vertical datum, 1,000 m radii,
fixed ends, 15 vertical intersection points, 240 m curves and historical
rates come from the [benchmark geometry](../../examples/benchmark_geometry.py)
and [decision controls](../../examples/benchmark_decisions.py). All limits
here belong to that exercise. No project rule or engineering default changes.

1. [Search offsets](../../src/alignment_checker/offset_search.py) on each side
   independently. Start at signed offsets of magnitude 300, 311, 325 and
   350 m in increasing signed order. Bisect integer gaps first where any
   ordered profile status changes, then next to the current cost frontier,
   then for unresolved evidence or a lack of eligible candidates. Prefer the
   widest gap, then the lower midpoint. Stop at 16 plans per side or when
   the schedule has no proposal. Preserve omitted intervals explicitly.
2. [Propose profiles](../../examples/refine_8km_profile.py) for each plan.
   Start from the terrain-fit linear programme with analytic crossing floors.
   SciPy SLSQP adjusts the 13 interior levels with a centred section proxy
   at 20 m plus crossings and endpoints. Smooth depth magnitude with
   `hypot(depth, 0.05 m)`. Minimise gross proxy area and repeat with
   double weight on cut, then on fill. Where the signed proxy imbalance
   changes sign, Brent's method interpolates a fifth profile between the
   gross and relevant biased solutions. Its actual cut and fill can differ.
3. Independently rebuild and check each editable profile, including end ties,
   3.5% maximum absolute grade, minimum K of 40 m per percentage point,
   and at least 2.5 m above analytic ground at every synthetic crossing.
   Verify crossing count, location, chainage and contributing area. Freeze
   the levels across the 10 m × 0.50 m and 5 m × 0.25 m meshes so the
   second measurement isolates the effect of sampling.
4. [Measure each side](../../examples/refine_8km_sections.py) of the flat
   12 m platform separately with 2.5H:1V slopes and a 65 m search limit
   from the axis. Clip terrain strips at first daylight. Integrate
   gross cut and fill with signed curvature and first moments, using the
   applicable curvature on each side of a join. Reject missing coverage,
   invalid geometry, folded offsets and stale plan or profile evidence.
5. Check the polygon between the two sampled toe lines against the
   heritage rectangle (east 3,600–4,400 m, north −240 to +240 m).
   Subtract 5 m for access from the shortest footprint distance.
   Require at least 50 m remaining on both meshes. A change of status
   is unverified and cannot win. Pricing cannot compensate for a failure.
   The uniform comparator applies the widest measured half-width everywhere.

## Consistent valuation

The [price calculation](../../examples/refine_8km_cost.py) rounds each
component half-even to AUD cents. Use $2,200/m of alignment, $18/m³ of
combined cut and fill, $250,000/channel plus $25,000/km² of contributing
area, and either $1,000 or $4,000 per metre of wet centreline. The south
has one 20 km² channel and wet length of 220 m plus 0.84 times offset
magnitude. The north has two channels of 8 and 12 km² and 220 m of wet
length. These are cost allowances with no hydraulic sizing.

The additional haul scenario uses one suitable material at 2 dry t/m³
and $2 per dry tonne-kilometre, consistent with the synthetic
[haul price control](../../tests/test_costed_search.py). Assign each panel
by midpoint to a 500 m station bin, using the actual length of the last
bin. Cost movement between bin centres in either direction. Assume zero
within-bin haul, unrestricted links and no purchase or tipping fees. Only
net shortage enters by a 2 km spur before the start and only net excess
leaves by a 2 km spur after the end.

Round cumulative cut and fill separately to multiples of 2⁻²⁰ dry t,
then difference adjacent cumulative masses for the allocation. Keep the
measured volumes for earthworks prices. Reconcile measured volumes with
the ledger to 2.4 × 10⁻⁷ m³. Independently check the production haul
allocation by summing absolute cumulative net mass times link distance,
including both external links. This check relies on the single chain
and positive costs. It does not model staging, material losses, borrow
availability, capacity, real access or a network of alternate paths.

## Reproduce and audit

From a Python 3.14 source checkout, use a new output path for each run.

```sh
python -m pip install -e ".[dev]"
python -m pytest -k "offset_search or refine_8km"
python -m examples.verify_joint_8km docs/research/refine-8km-linux.json
python -m examples.refine_8km --output replay.json
python -m examples.verify_joint_8km replay.json --reference docs/research/refine-8km-linux.json
```

The [Linux reference](refine-8km-linux.json) includes the source fingerprint,
runtime versions, schedules, gaps and costs at both resolutions for every
pair. It stores all 15 levels, limits and component ledgers for each
adaptive candidate, plus any additional finalists and frontier members.
The [verifier](../../examples/verify_joint_8km.py) reconstructs ranking
ties and the interval frontier. It checks detailed charges against
analytical plan lengths, wet lengths, crossing inventory, gross earthwork
and measured tonne-kilometres. To recover quantities for other
grid entries, call `assess_plan(offset)` from the
[driver](../../examples/refine_8km.py) with the signed integer offset in metres.
For example, `assess_plan(-320)` returns all five S320 trials.

Both rankings retain all ties. The driver rebuilds each winner and
remeasures the **fine** mesh with the production section kernels. Require
absolute differences within 10⁻⁷ m³ per gross volume, 10⁻⁷ m² for the
footprint area and 10⁻⁹ m per maximum daylight width. The Linux reference
met these limits. The largest absolute difference in gross volume was
below 10⁻¹⁰ m³. Shared samples cannot validate conditions between stations.

Include `[run-joint-8km]` in the body of a same-repository PR when opening,
reopening or pushing a new head to trigger the [opt-in workflow](../../.github/workflows/joint-study.yml).
It checks the same test merge on Windows and Linux, compares each run with
the stored reference, and compares those new receipts using `--cross-platform`.
The latter requires identical LF-normalised source fingerprints and distinct
Linux and Windows runtime identities. Preserve eligibility, traversal, ties,
frontier and winners. Allow absolute differences of 5 × 10⁻⁶ m in stored
levels, 2 × 10⁻⁵ m in reserves and at most $1 per mesh price for independently
solved profiles. Within each receipt the monetary arithmetic is exact in cents.

This is a finite synthetic screening study under #13 and #14. No continuous
optimum, construction tolerance, project acceptance or native software
comparison follows from these runs.
