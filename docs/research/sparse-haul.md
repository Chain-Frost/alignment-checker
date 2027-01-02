# Reconstructed fixed-stage sparse haul diagnostic

**RECONSTRUCTED** under [RES-04 in issue #84](https://github.com/Chain-Frost/alignment-checker/issues/84). The historical fixed-stage control specified one synthetic directed chain of 100,000 one-metre arcs, 100,001 nodes and one 20 dry t movement. Its open case reported 2,000 dry t·km, AUD 4,000 and zero account mass residual. Closing a middle arc gave HiGHS model infeasibility. The original worker runner and raw run receipt were unavailable in the inspected repository history and discussions. [Historical allocation guide](https://github.com/Chain-Frost/alignment-checker/blob/b718ebce5ebd04ef3ff99a0554dd7489422f0ef5/docs/ALLOCATION.md) · [PR #71](https://github.com/Chain-Frost/alignment-checker/pull/71) · [Issue #14 qualification update](https://github.com/Chain-Frost/alignment-checker/issues/14#issuecomment-8287736390)

The reconstruction uses the production `allocate_haul` API with one covered stage and one homogeneous material in the loose state. Excavation supplies 20 dry t at the first node and fill consumes 20 dry t at the last node. Internal nodes are junctions. The synthetic ground path and unrestricted capacities carry explicit fixture evidence, with no opening or closing stock. Every arc uses a flat AUD 2/(dry t·km), consistent with the published aggregate. The reconstruction specifies the terminal roles, synthetic evidence, per-arc rates, identifiers, and selection of the zero-based arc at floor(N/2) for the closure. Inputs use no random number generator.

## Reproduce

From the repository root in a Python 3.14 environment, run the [opt-in runner](../../examples/replay_sparse_haul.py) using the existing development extras.

```sh
python -m pip install -e ".[dev]"
python -m examples.replay_sparse_haul --full > sparse-haul-linux.json
python -m examples.replay_sparse_haul --arcs 12
python -m pytest tests/test_sparse_haul_replay.py tests/test_allocation.py
```

Both replay modes run an open and a blocked case. `--full` explicitly requests the historical size. `--arcs` selects a chain of 3 to 100,000 arcs, with a closure strictly between the endpoints. The runner writes one JSON receipt to stdout. It exits 0 when both cases pass, 1 for failed comparisons or missing evidence and 2 for invalid CLI arguments. The normal pytest run executes only small controls and checks that malformed or incomplete results fail. The receipt includes the runner SHA-256, source checkout commit and dirty state when available, production module hashes, platform, interpreter and dependency versions.

## Independent expectations and acceptance

For N arcs, the unique path has length N metres. Conservation forces 20 dry t through every arc, so the work is 20N/1,000 dry t·km and the cost is 2 × 20N/1,000 AUD. The production plan must preserve the fixture coverage evidence and contain one flow over all N actual arc identifiers in order. The flow must match both terminal accounts in stage, material identity and material state. The matching independent materials audit must pass, retain both expected accounts and report a residual of zero for each. The closed arc cuts the only path while both endpoint accounts still require the same movement. The closure case requires HiGHS status 2 and a termination message, with no plan, audit or objective returned.

Counts, ordered route identity, stage count, statuses and currency are exact checks. The open case compares dry tonnes, metres, dry tonne-kilometres and audited allocation cost with absolute tolerances of 1e−9 in their respective units. The recorded backend objective has a separate 1e−8 AUD allowance for accumulation. The historical unscaled solve reported a difference of about 3.1e−9 AUD. Numeric measurements record expected and observed values, absolute differences and allowances. Missing or nonfinite measurements fail. The allowances apply only to this synthetic control.

## Recorded Linux run

The [full receipt](sparse-haul-linux.json) records both 100,000-arc cases on Linux x86_64, CPython 3.14.11, NumPy 2.6.0 and SciPy 1.18.1. The open case returned one audited flow over all 100,000 arcs with 20 dry t moved, 100,000 m distance, 2,000 dry t·km work, AUD 4,000 audited cost and AUD 4,000 backend objective. Both terminal residuals were exactly zero. Closing `arc-50000` returned HiGHS status 2 for the 99,999 open-arc graph and produced no fixed plan.

| Case | Fixture construction | Allocation API call |
| --- | ---: | ---: |
| Open | 0.833 s | 4.186 s |
| Blocked | 0.799 s | 1.453 s |

Linux process peak RSS was 369,136 KiB (about 360 MiB). The allocation API intervals include model construction and solving, and the open interval also includes path recovery and the materials audit. The open call includes the first SciPy import. The RSS reading includes the full process and both sequential cases. These are observations from one run and carry no resource acceptance threshold. Windows can run the numerical replay, with the Linux RSS reading marked unsupported.

This diagnostic covers a single fixed-stage unique-path problem and a known closure. The [staged haul diagnostic](../STAGED_HAUL.md) exercises a different workload. The [Windows replay](https://github.com/Chain-Frost/alignment-checker/issues/14#issuecomment-8299189148) reproduced both Linux case records. Representative corridor performance, native validation and project qualification remain under [issue #14](https://github.com/Chain-Frost/alignment-checker/issues/14).
