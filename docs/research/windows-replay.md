# Full numerical studies on Windows

The [opt-in workflow](../../.github/workflows/research-replay.yml) runs the
three full numerical studies in a separate Windows Python 3.14 job. Normal
CI retains its existing reduced tests and mandatory checks. The research job
has read-only repository access and runs for same-repository PRs only.

To request a run, put the literal marker `[run-windows-research]` in the PR
description before opening, reopening or pushing a new revision. Editing
the description by itself does not start a job. Remove the marker after
collecting evidence to avoid repeating full studies on unrelated pushes.

The job stores a checkout record, console receipts, full historical study
output and diagnostics as a run artefact for 30 days. In `checkout.json`,
`commit` and `tree` identify the checkout. Its first and second parents
identify the tested `base` and `head`. The `event_*` fields preserve the
trigger metadata separately because the reported base can lag the tested
merge. Earlier records used the event base and head, so verify their
parents from the recorded merge commit. Retain verified
results and discrepancies under [#14](https://github.com/Chain-Frost/alignment-checker/issues/14)
before the artefact expires. A passing standard CI job alone cannot establish
the results of these full runs.

After checkout verification, a failed study leaves the job failed while the
other independent checks continue to collect evidence. The [Windows record
for research `157c21c` and foundation `eecbc82`](https://github.com/Chain-Frost/alignment-checker/issues/14#issuecomment-8299189148)
includes the original XML bytes and offline checks. All eight schema outcomes
matched expectations. The arc export failed strict historical byte identity.

## Direct reproduction

Use a clean checkout and a Python 3.14 development environment. Run from the
repository root and select a fresh result location. The directory created
below is separate from the source tree.

```powershell
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$results = New-Item -ItemType Directory -Path (Join-Path $env:TEMP ([guid]::NewGuid().ToString()))
git rev-parse HEAD
python -m pip install -e ".[dev]"
python -m examples.replay_historical_8km --full --output (Join-Path $results.FullName 'historical')
python -m examples.research_benchmarks > (Join-Path $results.FullName 'controls.json')
python -m examples.replay_sparse_haul --full > (Join-Path $results.FullName 'haul.json')
```

Use PowerShell 7.4 or later for the native error and output handling in this
example. Review all receipts, including failures and missing observations.

| Study | Required result |
|---|---|
| [Original 8 km study](historical-demo.md) | Both scripts succeed, 15 complete result records match the archive, and both equality and independent checks pass. If binary or library differences change results, retain the observed output and identify the changed fields before considering any numerical comparison policy. |
| [Ten reconstructed controls](benchmarks.md) | All full counts and metrics must pass their declared tests. Compare raw worst-case discrepancies independently of wall time. The Linux process-memory diagnostic is unavailable on Windows. |
| [Sparse haul](sparse-haul.md) | Check the full 100,000-arc open and closed variants, route identity, material state, account residuals, work, cost and solver status. |

## Additional opt-in checks

The same optional workflow also runs the [four longer controls](additional-replays.md)
and the [archived browser comparison](browser-rankings.md) in installed Windows
Chrome. To reproduce them separately use `python -m pytest -qs tests/research_replay.py`
and the PowerShell command in the browser guide. Keep both full receipts
and the browser case digest. Seven commercial reference cases and the
archive slider grid are fast enough for routine tests.

The workflow collects all eight synthetic Windows XML documents in the
`landxml` directory of the artefact. Preserve the associated `checkout.json`.
Use [the capture command](landxml-xsd.md#verify-a-captured-run) with the exact
external schema. Omitting `--controls-dir` would regenerate local examples.
For a Windows-only difference compare the actual bytes with the archived
control and preserve the observed diagnostic even if the document is
schema-valid. A successful capture cannot override a historical mismatch.

No native engineering application or representative project is used.
