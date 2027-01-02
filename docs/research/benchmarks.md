# Portable numerical and performance controls

[Issue #14](https://github.com/Chain-Frost/alignment-checker/issues/14) records historical coordinator sweeps. The runner below is **RECONSTRUCTED** from the published descriptions and the existing synthetic fixtures. The historical scripts, full input streams and raw outputs were unavailable. The table records where the reconstruction specifies additional fixture details.

From the repository root, in a Python 3.14 environment with development extras installed, run:

```sh
python -m pip install -e ".[dev]"
python -m examples.research_benchmarks > research-benchmarks.json
python -m examples.research_benchmarks --control tangent --cases 1002
python -m pytest tests/test_research_benchmarks.py
```

The full run is opt-in. Use `--help` to list controls. `--cases` selects a deterministic prefix for one control. For `tangent`, it builds a shorter fixture with the corresponding endpoint and centres the exclusion between its middle stations. The CLI returns 0 after every selected control passes, 1 for failed comparisons or invalid evidence, and 2 for invalid arguments. Reports contain units, comparison counts, absolute tolerances, maximum deltas and the observed and expected values at the worst case. Cases are indexed from zero. Nonfinite results, missing evidence or an unexpected number of observations invalidate the control with an error in the report. The report also records seeds, interpreter and dependency versions, OS, package checkout commit and dirty state when available, and the runner's SHA-256 digest.

## Comparison basis

All quantities use synthetic local east/north coordinates in metres and a local vertical datum. Each tolerance below is an absolute numerical allowance for its fixture. No relative allowances, elapsed time limits or engineering design limits apply.

| Control | Cases and independent expectation | Absolute tolerance |
| --- | --- | --- |
| `vertical` | 10,000, seed 702. Length 1–800 m inclusive, uniform station on the curve, grades uniform from −0.12 to 0.12 and initial elevation uniform from −80 to 500 m. A 60-digit decimal polynomial and derivative use the exact binary input values. | 1e−12 m and 1e−15 m/m. These allow binary64 rounding in elevation and grade over the stated ranges. |
| `prism` | 1,500, seed 83. On a 10 m reach from canonical 45 to 55 m, place a 4 m wide level platform with 2H:1V fill batters over a plane at elevation 11−h m, with h uniform from 0.01 to 1.99 m. Verify gross fill 10h(4+2h) m³, cut zero and sampled plan area 10(4+4h) m². The reconstruction uses the public corridor kernel with a directly built tangent and formation. | Historic fixture allowance 1e−9 m³ and 1e−9 m². Cut is exact. |
| `tangent` | 100,000 ordered 1 m samples along a 99,999 m eastbound tangent. Repeated batch, scalar and contiguous 1,000-station partitions agree on the full samples and exact Cartesian coordinates and endpoint approaches. Require one panel with correct end stations, zero area gap and both bounds geometrically equal to the analytic 99,999 m by 4 m strip. A 20 mm exclusion centred between stations at 49,999.5 m and spanning northings 1–1.25 m must fail both contact policies. | Exact. The bounder is configured with a 1e−6 m² area-gap budget and a 16-panel cap. |
| `allocation` | 200, seed 15. Two borrow sources have caps of 5 and 6 dry t and haul via a shared junction. Draw a and b as quarter increments in [0,5] AUD/(dry t·km) and q as quarter increments in [0.25,11] dry t. The independent oracle minimises 2xa+(q−x)b+q at x=max(0,q−6) and x=min(5,q). Require a passing production audit. | 1e−9 AUD for the objective and 1e−9 dry t in the production audit. |
| `criteria` | 22,464 comparisons. Enumerate integer observations in all closed intervals within [78,103] and all lower/upper limit pairs from 79 to 100 in increments of 3. Compare individual classifications, conflicts and eligibility with direct pointwise comparisons. | Exact. |
| `circle` | 6,000, seed 51. Independently construct a query on a circle normal and verify canonical chainage and signed offset. The reconstruction draws length from [10,200] m, signed turn magnitude from [0.05,1.3] rad, fractional chainage from [0.05,0.95] and signed offsets up to 5% of radius. | 1e−9 m for projection station and signed offset. |
| `translated-arc` | 10,000, seed 601. Use the same analytic circle-normal oracle and reconstructed turn, station and offset ranges. Add an eastbound tangent to place arc starts uniformly in [10,000,100,000] m. Lengths stay in [10,200] m. | Historic 1e−9 m fixture allowance. |
| `transition` | 200, seed 51. Independent Fresnel integrals check east and north for zero-start-curvature clothoids. The reconstruction resets the seed for this control and draws lengths from [10,200] m, signed end curvature magnitude from [0.05/L,1.3/L] and a uniform station. | 1e−9 m per coordinate. |
| `raster` | 10,000, seed 73. Independent plane z=2x+3y+10 on a 32×42 raster with origin (100,200), column step (2,1), row step (1,−2) and a tile seam at column 21. The reconstruction samples the full interior in fractional row and column coordinates. | 1e−9 m, allowing rounding in the affine coordinates and interpolation. |
| `polygon` | 500 footprints against 400 unit boxes and two contact policies, yielding 1,000 comparisons. The reconstruction resets seed 73 and generates quarter-metre boxes to allow exact independent overlap lengths and areas, including boundary contacts. Compare hit identities, areas, coverage and status. | Exact. |

The tangent timer covers the four query calls and result materialisation with the input locations already prepared. It retains all four results for the exact equality checks. The process peak RSS includes imports and other process allocations. Linux reports KiB using `getrusage`. Other platforms report an explicit `unsupported` status for this reading. Performance fields are separate from numerical comparisons.

## Historical observations

The [additional reproduction](additional-replays.md) executes the complete
#13 budget experiment, staged-price and stockpile checks, and #12 tie-ins.

- Gate D recorded 22,464 matching criteria comparisons and maximum vertical discrepancies of 1.14e−13 m and 1.39e−17 m/m. It recorded 6,000 circular inverse cases, 200 transitions and 10,000 translated arc cases. The translated sweep initially found 234 misses. The retest at `971fa1a` passed all three horizontal sweeps. The raster and polygon sweeps reported a 2.28e−13 m maximum elevation error and 1,000 exact overlap classifications. [Issue #14, Gate D](https://github.com/Chain-Frost/alignment-checker/issues/14#issuecomment-8285282518)
- The prism sweep recorded maximum errors at most 1.14e−13 in each respective unit. The same comment recorded separate LandXML 1.2 XSD checks. [Issue #14, prism and XML](https://github.com/Chain-Frost/alignment-checker/issues/14#issuecomment-8286563969)
- The tangent run recorded exact scalar, batch and partition agreement. The call times were 0.340 s cold, 0.425 s repeat, 0.447 s scalar and 0.605 s tiled, with process peak RSS of 81,468 KiB. The continuous strip attained zero gap in one panel and found the thin polygon under both contact policies. [Issue #14, tangent](https://github.com/Chain-Frost/alignment-checker/issues/14#issuecomment-8287097651)
- The allocation sweep recorded zero objective error against endpoint enumeration. A separate sparse 100,000-arc workload reported 20 dry t, 2,000 dry t·km and AUD 4,000 with zero mass residual. [Issue #14, allocation](https://github.com/Chain-Frost/alignment-checker/issues/14#issuecomment-8287736390)
- A separate joint refinement control showed that refining near a boundary changes the winning candidate. Competitive unresolved candidates still require reporting. [Issue #13, joint refinement](https://github.com/Chain-Frost/alignment-checker/issues/13#issuecomment-8287723885)

## Recorded reconstructed run

[benchmark-results-linux.json](benchmark-results-linux.json) records the full Linux run. It includes the exact runtime versions and the fingerprint of the executed runner.

The [4 km staged corridor control](../CORRIDOR_CONTROL.md) and [historical 8 km example](historical-demo.md) have their own inputs and evidence. Separate replays cover the [LandXML 1.2 schema](landxml-xsd.md), [100,000-arc haul workload](sparse-haul.md) and [browser rankings](browser-rankings.md). See the [Windows procedure](windows-replay.md) for the numerical studies. Representative performance and native qualification remain outside these synthetic controls. See the [deferred validation queue](https://github.com/Chain-Frost/alignment-checker/issues/14#issuecomment-8286868652).
