# Pinned profile study and agent interface

Use Python 3.14 with the plan and GIS extras. Build a `study.Study` with
a common assessment basis, sampled formation rule, profile limits, applicable
hard peak criterion, required event revisions, drainage graph, ordered
alternatives and a positive candidate budget. Each `Alternative` carries a
[work archive input](SCENARIO.md) and reviewed candidate peak intervals.
The runnable fixture is in `tests/test_study.py`.

The supported comparison changes only the profile on one fixed plan.
Use unique scenario and level revisions. Keep project, plan, stationing,
asset, resolved treatment rules, sampling mesh, actual survey runs,
commercial basis, placement assignments and rates constant. Graph scenario
identifies the common study, while work scenario identifies an alternative.
Archive the reviewed graph, source identities, mapped levels and design inputs
together. Reissue model review and archive pins after any change. The engine
cannot authenticate an issuer or recover missing external hydraulic files.

## Choose the hydraulic method

| Study input | Required peak record | Archive |
| --- | --- | --- |
| One tangent and no subdivision depth | `PeakLevel` | `alignment-checker/study/1` |
| One common plan of tangents, arcs or clothoids and explicit `subdivision_depth` | `ArcPeakLevel` | `alignment-checker/study/2` |

Version 1 archives and successful reports retain their existing byte format.
Version 2 carries the selected depth from 0 through 24. The compound evaluator
also limits search to 128 boxes per element and stream segment and bounds local
curvature times element length by one radian. Keep the candidate budget
separate from this numerical budget. Both are explicit numerical controls.
Whole-plan coverage, an unambiguous contact bracket and reviewed peak evidence
for every required event are needed for a hydraulic pass. Exhausted subdivision,
uncertain joins, stream vertices, tangencies and indeterminate contact identities
can leave a candidate unverified. A proved failure still excludes the candidate.
The hydraulic method evaluates centreline clearance. Work inputs must supply
approach-specific sections and split bands at each plan or profile element
boundary, as well as at terrain, treatment and ownership changes.

To prepare version 2 evidence, use `compound_water.screen_compound_peak_levels`
with the candidate geometry, common network, asset, formation template,
criterion, events and selected depth. Pass an empty evidence tuple to inventory
contacts. For each reviewed contact and event, submit an `ArcPeakLevel` that
contains the reviewed `PeakLevel`, the returned contact and the returned scope.
The scope pins the full geometry, drainage catalogue and subdivision depth.
Use absolute elevations in metres in the project vertical datum. Acquire fresh
review when any bound input changes. A stale scope or contact causes an
assessment input conflict. An omitted or unreviewed peak leaves its check
unverified. The archive includes each evidence record and its scope within the
same 16 MiB size limit.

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
coverage and every crossing/event outcome from the same
assessment. Version 2 reports include `hydraulic_subdivision_depth` and
`hydraulics.contacts` with each contact type, ordinal and canonical start and
end locations. Version 1 reports include the straight-trace exactness flag.
A null peak identifies missing event evidence. An unverified
check with a peak can reflect missing review, unresolved geometry or
an interval spanning the criterion. Use these records even when a price
is available. Verification covers the diagnostics too.


The version 2 fixture in `tests/test_compound_study.py` compares two constant
profiles on a 40 m tangent followed by a 60 m radius-128 m arc. The two
stream crossings are at 35 m and `40 + 128·asin(30/128)` m. The synthetic
clearance requirement is 1 m above a reviewed 10 m level, so the 10.5 m
option fails and the 11 m option passes. The sampled placement and gross fill
are AUD 900 and 250 m³, and AUD 1,600 and 600 m³ respectively. The control
uses a 1e-8 m numerical tolerance around the analytic crossing and checks
the returned bracket width against the selected depth. Status, prices and
replay bytes are checked exactly. External hydraulic model and representative
native 12d validation remain tracked under
[#14](https://github.com/Chain-Frost/alignment-checker/issues/14).
