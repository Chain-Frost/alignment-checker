# Recovered eight-kilometre feasibility demonstration

RES-03 under [#84](https://github.com/Chain-Frost/alignment-checker/issues/84).
The owner's original `Alignment-Screening.html`, created 2027-01-01, was recovered
on 2027-01-02. This supersedes the earlier unreplayed recovery note.

## Preserved source

- [Original HTML, unchanged](archive/8km/Alignment-Screening.html).
- [Original corridor listing](archive/8km/corridor.py.txt) and [checks listing](archive/8km/checks.py.txt), extracted without edits.
- [All 15 original result records](archive/8km/original-options.json), including sampled plan, terrain, profile and vertical IP levels.
- [Provenance and file digests](archive/8km/manifest.json).
- [Replay runner](../../examples/replay_historical_8km.py) and [source/failure guards](../../tests/test_historical_archive.py).

Original HTML SHA-256:
`c8bbb61ddb0499a9fa4eddcf5754cf774f1cf12629ddd8a4f9b0909cfacf63c2`.
The runner verifies byte hashes, repeats the HTML extraction and checks both
listings and embedded records before execution. Git attributes prevent Windows
newline conversion of immutable assets. The original listing's Python 3.11+
description is historical text; the supported repository and replay environment
remain **Python 3.14 only**.

## Reproduce

From the research PR checkout with a new output directory:

```sh
python -m pip install -e ".[dev]"
python -m examples.replay_historical_8km --output research-replay-8km --full
```

The destination must not exist. The runner copies the verified listings there,
runs the generator and full checks, and saves raw standard output/error,
`options.json` and `replay-report.json`. Failed execution or a difference from
archived values returns nonzero; expected values are never rewritten. Full
solves are opt-in. Routine CI checks source identity and failure reporting.

## Observed Linux replay

The [replay receipt](historical-8km-linux.json) records Python 3.14.11, NumPy
2.6.0 and SciPy 1.18.1. **All 15 complete result dictionaries matched the
original embedded JSON exactly**, including sampled coordinates and levels.
Both original processes returned zero. See [generator output](historical-8km-generator.txt)
and [analytical/refinement output](historical-8km-checks.txt).

| Alternative | Length (m) | Cut (m³) | Fill (m³) | Catchments (km²) | Floodplain proxy (m) |
|---|---:|---:|---:|---|---:|
| S350 | 8,089.57 | 10,718 | 15,017 | 20 | 514 |
| N350 | 8,089.57 | 17,101 | 27,246 | 8 + 12 | 220 |

Five flat-ground solids, mixed cut/fill, crest-profile, endpoint/heading and
curvature checks passed. Halving longitudinal/transverse sampling from 10/0.5 m
to 5/0.25 m gave maximum relative cut/fill differences of 0.22695531% and
0.26548011%, using the original rounded-volume comparison. The S350/N350 cost
switch reproduced at AUD 1,989.8503401360545 per extra metre of floodplain proxy
on the coarse mesh and AUD 1,986.6054421768708/m on the refined mesh. Among the
eligible sampled candidates on each mesh, S350 has the lowest cost at proxy
rates 0 and 1,000, and N350 at 4,000. These are synthetic reproducibility
observations, not engineering acceptance tolerances or project estimates.

The [earlier recovery note](https://github.com/Chain-Frost/alignment-checker/blob/f15bf1d3e5cbef9e986554055e2ead528fd51169/docs/research/historical-demo.md)
reported 75 JavaScript/Python comparisons. The original report contains the
ranking logic but no complete historical test matrix. The new [browser replay](browser-rankings.md)
exercised that logic in Chromium for the four original presets and one new
boundary case. All 75 ranked rows and five summaries matched independent Python
calculations. This reconstructs the test procedure. The separate [Windows
replay](https://github.com/Chain-Frost/alignment-checker/issues/14#issuecomment-8299189148)
matched all 15 study records and passed both scripts.
See [the original decision analysis](original-findings.md).

## Exact study assumptions

The archived source is authoritative. Plans enumerate 0 and ±250, ±300, ±350,
±450, ±600, ±750 and ±900 m offsets. Nonzero IPs are (0,0), (1200,0),
(3000,offset), (6000,offset), (6900,0), (8000,0), with 1,000 m circular radii
and a gate at x=600 m. The direct plan uses endpoints only. Heritage is a
rectangle centred at (4000,0), half-widths 400 and 240 m.

Each plan has 15 vertical IPs and 240 m parabolas. The LP minimises absolute
centreline residuals at 20 m and crossings. Synthetic limits are 3.5% grade,
K 40 m/% and crossing floor 2.5 m above ground. Formation is a flat 12 m
platform with 2.5H:1V batters; first daylight is sought to 65 m each side.
These values are not adopted engineering standards.

Prices are AUD 2,200/m of alignment, 18/m³ gross earthworks, 250,000/channel,
25,000/km² and variable floodplain charge. The original code prices rounded
reported quantities, so the reproduced threshold is not an unrounded estimate.
Reserve subtracts half a station step, maximum sampled batter offset and 5 m
for access. The cost ranking in the checks includes candidates with at least
50 m remaining reserve.

The original solids use 500(12|h| + 2.5h²) m³ at h=0, ±2.31 and ±4 m. Mixed
terrain z=0.1y gives 1,200 m³ each cut/fill. Crest IPs at 0/500/1,000 m and
levels 0/10/0 m give elevations 0/7.6/8.8/7.6/0 at 0/380/500/620/1,000 m.

## Production follow-up

The [8 km production comparison](engine-8km.md) reconstructs the geometry,
checks volumes and crossings, investigates mesh effects and screens additional
offsets. The original scripts and reported quantities remain unchanged.

## Interpretation

The historical model has no conditional zones, material conversion, structural
replacement, curvature volume correction or native exchange. Catchment areas
are synthetic inputs; the floodplain proxy is not a hydraulic calculation.
Enumeration establishes no global route optimum. Keep this experiment separate
from the [new 4 km staged control](../CORRIDOR_CONTROL.md) and production
[conditional formation tests](../../tests/test_transitions.py). Preserve any
future replay discrepancy with its environment under [#14](https://github.com/Chain-Frost/alignment-checker/issues/14).
