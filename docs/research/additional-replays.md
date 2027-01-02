# Reproduction of published geometry and haul experiments

These four experiments recover calculations previously scattered across
[#12](https://github.com/Chain-Frost/alignment-checker/issues/12),
[#13](https://github.com/Chain-Frost/alignment-checker/issues/13) and
[#14](https://github.com/Chain-Frost/alignment-checker/issues/14).
The published recipes and repository fixtures survive. The test harness
is newly written. No licensed application or representative input is used.

The Linux receipt's `research_base` is the parent of the change that added
the harness. Use [the recorded harness and fixtures at 157c21c](https://github.com/Chain-Frost/alignment-checker/tree/157c21c2a35a687e3eb83ed127f7fb59f5eac55d/tests)
to reproduce those observations with Python 3.14.

```sh
python -m pytest -qs tests/research_replay.py
```

This explicitly selected file stays outside routine test discovery. Each
successful experiment prints a JSON record prefixed with `RESEARCH`. Require
all four tests and records. Compare identities, classifications and counts
exactly. Check quantities against the analytic limits below. Keep any changed
result together with its environment and the exact source revision.

[Linux observations](additional-replays-linux.json) · [Experiments](../../tests/research_replay.py) ·
[Joint fixture](../../tests/test_joint.py) · [Staged fixture](../../tests/test_staged_haul.py).

## Why a stable cost was misleading

The [original joint search](https://github.com/Chain-Frost/alignment-checker/issues/13#issuecomment-8287723885)
tested 16 plans over a 100 m chord with a 2 m strip and an exclusion between
eastings 49 and 51 m. The route budget counts plans. Each permits six vertical
proposal evaluations and two assessed alternatives. Each run preserves the
shorter run's assessments. A numerical area-gap budget of 2 m² and up to
16 panels per strip gives these counts.

| Plans | Pass | Fail | Unresolved | Least eligible AUD |
|---:|---:|---:|---:|---:|
| 1 | 0 | 2 | 0 | none |
| 4 | 0 | 6 | 2 | none |
| 8 | 2 | 6 | 8 | 500.26623644 |
| 12 | 10 | 6 | 8 | 500.26623644 |
| 16 | 18 | 6 | 8 | 500.26623644 |

The two assessed levels in this replay were 11.0 and 11.00000003125 m. The
upper seed 11.25 m was not the second shortlisted level. An initial check
using the seed as the assessed level failed. The harness now reads the
actual assessed geometry for each candidate before applying the independent
cost formula. The original absolute allowance of 1e-9 AUD is unchanged.

Reassess just the eight unresolved alternatives at 0.02 m² and up to 128
panels. Retain all earlier resolved results. Six pass and two fail, giving
24 passes and eight failures. The winning offset changes from −1.1171875 m
to −1.1015625 m, at level 11 m and AUD 500.2588420631431. The difference
is less than one cent. It demonstrates the effect of incomplete assessment,
without establishing economic significance or an engineering clearance.

| Signed plan offset (m) | Independent inside-edge clearance (mm) | Both levels after refinement |
|---:|---:|---|
| −1.09375 | −7.1261 | fail |
| −1.1015625 | +0.6801 | pass |
| −1.10546875 | +4.5832 | pass |
| −1.109375 | +8.4864 | pass |

For absolute detour d in metres, the two-arc geometry has radius
R = (2500 + d²)/(4d) and total length L = 8R atan(d/50). Use L = 100 when
d = 0. The inner circular edge at the exclusion ends gives signed clearance
d − 1.1 − 1/(R − 1 + √((R − 1)² − 1)). At level z the rectangular fill
demand is 4L(z − 10) dry tonnes. The first 300 t cost AUD 1/t and the rest
AUD 2/t. Check every evaluated monetary value, the exact frontier, and both
sets of classifications. This complete reassessment differs from the
[competitive pruning test](../REFINEMENT.md), which can leave a dominated
candidate unresolved.

## Three additional controls

| Source and experiment | Independent check | Observed on Linux |
|---|---|---|
| [Signed turns at large coordinates](https://github.com/Chain-Frost/alignment-checker/issues/12#issuecomment-8288513452) | Seed 12, 512 forward constructions with alternating turn signs. Use signed centre displacement for end coordinates, then sum both tangent lengths and radius times absolute turn. Require one plan and error below 1e-7 m. | All 512 matched. Maximum length discrepancy 3.95857568946667e-9 m. Coordinates simulate projected magnitudes without testing a CRS transformation. |
| [Staged prices](https://github.com/Chain-Frost/alignment-checker/issues/13#issuecomment-8288362692) | Seed 13, 160 inventories of three rows of six integer charges in [0,16]. Require audited plans and compare each objective to independent exhaustive integer dispatch and receipt enumeration within 1e-6 AUD. | All 160 matched exactly. One material state, dispatch before receipt. No claim about arbitrary fractional instances. |
| [Stage-qualified chain](../STAGED_HAUL.md) | Four stages of 25,000 arcs, 25,002 distinct nodes. Each moves 20 dry t for 50 km at 2 AUD/(dry t·km). Verify stock closure, path distances, 1e-8 dry t residual and 1e-6 AUD allowances. Block zero-based arc 62,500 in stage three. | AUD 8,000, closing stock 20, 0, 20, 0 dry t. The blocked case returned solver infeasibility with no plan, cost or audit. |

The [single-stage 100,000-arc study](sparse-haul.md) uses different distances,
nodes, economics and movement count. Both are retained. A solver status on
real data requires independent examination of inputs and balance. For example,
the mirrored profile in the staged prices source had about 5.17e-10 dry t
difference despite nominal symmetry. Never use an audit tolerance to silently
alter externally supplied quantities.
