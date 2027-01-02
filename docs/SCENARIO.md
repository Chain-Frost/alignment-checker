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

Version 1 accepts at most 16 MiB of canonical JSON per case. Only constructor
fields reachable from the typed input schema are reconstructed. Derived
indexes are regenerated. The evaluator checks samples against the restored
plan and profile before section selection and quantity integration. The
record holds no prior pass flag. Preserve unresolved diagnostics and require
fresh clearance and coverage checks before ranking.

This format covers one homogeneous unzoned partition per case. It excludes
external zone polygons, rate books, hydraulic files and solver state. Preserve
the engine revision for replay. No automatic migration between schema or
engine versions is provided. In the 100 m synthetic control the level case
gives 600 m³. The parabolic crest gives an end-area estimate of 825 m³ at
50 m spacing. That estimate is specific to the sampled mesh.
