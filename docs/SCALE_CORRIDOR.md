# Long corridor verification

From a development install run `python -m pytest -qs tests/test_scale_corridor.py`.
Each row gives section count, fill and excess in m³ and elapsed seconds.
The final row gives trials, passes, frontier size and scan seconds. Compare
counts and quantities exactly. Treat timings as observations on the host.

## Mesh control

The road runs east for 24,576 m at local subgrade elevation 11 m. The
crosswise level ground falls linearly from 10.25 to 9.75 m over 1,024 m
and rises symmetrically. Repeat twelve times. The 4 m platform and two
2H:1V batters give gross fill area 4h + 2h² in m² for height h in metres.
The independent mean height is 1 m and the mean squared departure is
0.25²/3 m². The exact fill is 148,480 m³.

For n equal panels per half-wave, all turning points are sampled.
On a linear height ramp the chord of 2h² exceeds its integral mean by
(Δh)²/3, so the total excess is 24,576 × (0.5/n)² / 3 m³.

| Spacing (m) | Sections | End-area excess (m³) |
|---:|---:|---:|
|1024|25|2048|
|512|49|512|
|256|97|128|
|128|193|32|
|64|385|8|
|32|769|2|
|16|1537|0.5|

Every sampled result exceeds a synthetic inclusive cap of 148,480 m³.
The continuous case meets it exactly. A sampled exceedance alone cannot
prove failure here. This error formula requires the stated geometry and
aligned mesh. It is unsuitable for arbitrary terrain or changing treatments.

## Finite comparison control

Use analytic volumes for a separate assessment scan. This isolates ranking
from section cost. Enumerate 33 integer offsets y from −16 to 16 m and
32 mean heights h = i/32 m for i from 16 to 47. For each trial require

- clearance from a protected strip of half-width 3.5 m at maximum fill,
  |y| > 3.5 + 2 + 2(h + 0.25) in metres, with touching forbidden
- a synthetic minimum level expressed as i + y ≥ 40
- volume V ≤ 148,480 m³, equivalent to i ≤ 32.

The last two imply y ≥ 8. At y = 8 only i = 32 remains and its toe
touches the strip. All y from 9 to 16 permit 40 − y ≤ i ≤ 32.
Minimise V and a synthetic charge for 2 dry t/m³ at (1 + y²/32) AUD/t
using numerical offsets in metres. At each offset the lowest eligible
height dominates the higher ones. Along those eight minima volume falls
and charge rises. Expect 1,056 trials, 44 passes and eight frontier entries.
Stopping after 800 trials leaves every eligible trial unseen.

The catalogue uses a closed-form evaluator, without a network haul solve
or hydraulic model. These synthetic checks set no project tolerance or
runtime guarantee. Representative and native checks remain under #14.
