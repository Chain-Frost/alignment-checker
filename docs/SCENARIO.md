# Replay an engineering reach

Use the plan and GIS extras. A `scenario.ReachScenario` contains the
scenario revision, engine commit, editable alignment and station equations,
project snapshot and frame, resolved section model, transverse terrain runs,
requests and sampling evidence, ownership and envelope revisions, search cap
and area tolerance. Assign a new revision after design or survey changes.

```python
from hashlib import sha256
from alignment_checker.scenario import encode_scenario, replay_scenario

payload = encode_scenario(case)
digest = sha256(payload).hexdigest()
# Store the bytes in the immutable input store and the digest separately.
# On another run use the trusted catalogue digest and deployed code revision.
restored, result = replay_scenario(payload, expected_sha256=digest, engine=engine_sha)
```

The runner must independently establish the engine SHA, approved sources
and runtime environment. A digest detects changes and does not authenticate
the issuer. Keep these inputs together with the result manifest. The
[profile checkpoint runner](RESUME.md) still replays only profile reports.

Both schemas accept at most 16 MiB of canonical JSON per case. Only constructor
fields reachable from the typed input schema are reconstructed. Derived
indexes are regenerated. The evaluator checks samples against the restored
plan and profile before section selection and quantity integration. The
record holds no prior pass flag. Preserve unresolved diagnostics and require
fresh clearance and coverage checks before ranking.

The reach schema covers one homogeneous unzoned partition per case. It excludes
external zone polygons, rate books, hydraulic files and solver state. Preserve
the engine revision for replay. No automatic migration between schema or
engine versions is provided. In the 100 m synthetic control the level case
gives 600 m³. The parabolic crest gives an end-area estimate of 825 m³ at
50 m spacing. That estimate is specific to the sampled mesh.

## Multi-partition work archive

For a full formation placement assessment use `WorkScenario` with the
same encoder and the separate `replay_work` entry point. Its
`alignment-checker/formation-work/1` schema stores the resolved editable
alignment, complete ordered work bands, terrain and approach evidence,
model, zone polygons and survey coverage, placement schedule and dated
rate book. Use one stage and owner. Supply every zone referenced by the
model exactly once. Keep the [partition rules](RECOST.md) and independent
swept-clearance checks in force.

The archive uses hexadecimal WKB for ground-frame polygons, ISO calendar
dates and decimal strings for monetary inputs. Restore only from the trusted
project catalogue with a separate digest and engine SHA. The runner rebuilds
the sections and quantities before applying the rates. Missing commercial
coverage leaves the quote incomplete. Even a complete placement amount
requires separate feasibility checks before ranking.

The two-band control in `tests/test_work_scenario.py` restores a 100 m
platform on flat terrain. A zone selecting a wider left treatment raises
the synthetic total from AUD 1,600 to AUD 3,000. The archive excludes
hydraulic models, external source rasters, haul schedules and solver state.

### Shared zone boundaries

Splitting the work bands alone cannot assign one-sided applicability.
An inclusive polygon ending at station 40 m contains the boundary point
from both approaches. A wide treatment selected solely by that predicate
can leave the departing band internally inconsistent and raise
`ValueError` during integration. No quote is available in this case.

The synthetic boundary control first specifies station ranges for the
wide and narrow treatments. Without an explicit transition the unresolved
limit still withholds the quote. With the additional project-defined abrupt
transition, source and target, and matching endpoint policy, the restored
case prices 40 m at AUD 30/m and 60 m at AUD 16/m, or AUD 2,160. Derive
these bindings from reviewed design inputs. Never shift the zone by an
arbitrary distance to force a selection.
