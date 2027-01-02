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
output and diagnostics as a run artefact for 30 days. Use the PR head,
base and actual tested commit from the checkout record. Retain verified
results and discrepancies under [#14](https://github.com/Chain-Frost/alignment-checker/issues/14)
before the artefact expires. A passing standard CI job alone cannot establish
the results of these full runs.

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

The workflow collects all eight synthetic Windows XML documents and their
digests for offline comparison. The capture does not validate or certify
XML. Validate them against the exact external [LandXML schema](landxml-xsd.md).
For a Windows-only difference compare the actual bytes with the archived
control and preserve the observed diagnostic even if the document is
schema-valid. A successful capture cannot override a historical mismatch.

No native engineering application or representative project is used.
