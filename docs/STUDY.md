# Pinned profile study and agent interface

Use Python 3.14 with the plan and GIS extras. Build a `study.Study` with
a common assessment basis, sampled formation rule, profile limits, applicable
hard peak criterion, required event revisions, drainage graph, ordered
alternatives and a positive candidate budget. Each `Alternative` carries a
[work archive input](SCENARIO.md) and reviewed candidate peak intervals.
The runnable fixture is in `tests/test_study.py`.

The supported comparison changes only the profile on a fixed tangent.
Use unique scenario and level revisions. Keep project, plan, stationing,
asset, resolved treatment rules, sampling mesh, actual survey runs,
commercial basis, placement assignments and rates constant. Graph scenario
identifies the common study, while work scenario identifies an alternative.
Archive the reviewed graph, source identities, mapped levels and design inputs
together. Reissue model review and archive pins after any change. The engine
cannot authenticate an issuer or recover missing external hydraulic files.

## Persist and replay

```python
from hashlib import sha256
from pathlib import Path
from alignment_checker.scenario import encode_study

data = encode_study(study)
Path("study.json").write_bytes(data)
print(sha256(data).hexdigest())
```

Use a fresh output path. Retain the input digest separately in the approved
catalogue. Set ENGINE to the deployed 40-character lowercase commit and
PIN to that trusted digest. Invoke from a shell with byte-preserving
redirection, or use subprocess byte streams on Windows.

```sh
python -m alignment_checker study plan "$ENGINE" "$PIN" < study.json
python -m alignment_checker study run "$ENGINE" "$PIN" < study.json > result.json
python -m alignment_checker study verify "$ENGINE" "$PIN" "$RESULT_PIN" < study.json
```

Store result.json and its SHA-256 including the terminal newline. Pass the
stored digest as RESULT_PIN. Verification re-executes the calculation and
checks the deterministic output digest. Elapsed time is excluded. Check
the stored file against the same trusted digest before reading it. No file
path, network action or executable instruction is accepted in the request.
The input limit is 16 MiB. Use `study_io.study_report` for in-process calls.

## Interpret the response

Plan restores inputs and shows the budget, candidate inventory and declared
checks without assessing individual profiles. A run returns complete or
capped, every attempted identity, ordered rule statuses, objective ranges,
diagnostics and the eligible non-dominated frontier. A cap covers the
submitted prefix only. Missing evidence can leave an empty frontier without
proving all candidates failed. The CLI exits 2 with a structured error for
invalid requests or replay mismatches. Failed engineering checks are normal
results and must be inspected even on process success.

The two minimisation objectives are placement CAPEX in the rate-book currency
and gross fill in cubic metres. Decimal prices are rounded outwards when
forming binary intervals. The fixture rejects the cheaper AUD 900 option
on hydraulic clearance and retains the AUD 1,600 option. Feasibility here
covers sampled formation, profile limits and crossing clearance only.
Independently assess footprint, structures, supply, other standards and
intervening coverage before any project decision. No solver restart state,
native model or external geospatial source is embedded.

Each evaluated row includes diagnostic codes for non-passing checks and
unavailable quantities or price. Its `hydraulics` record retains network
coverage, trace exactness and every crossing/event outcome from the same
assessment. A null peak identifies missing event evidence. An unverified
check with a peak can reflect missing review, unresolved geometry or
an interval spanning the criterion. Use these records even when a price
is available. Verification covers the diagnostics too.
