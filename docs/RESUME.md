# Restartable profile scenario replay

Use the `plan` and `gis` extras with Python 3.14. Each scenario is an
immutable [export bundle](EXPORT.md) with an archived profile request.
Keep its manifest SHA-256 separately. The typed API restores the vertical
geometry, reference, scenario, snapshot and ordered station queries. It
verifies the other archived files without reconstructing their original
terrain, horizontal design, hydraulic model or solver state.

```python
from alignment_checker.resume import Archive, replay_profiles, restore_profile

# root and database are local Paths supplied by the caller.
archives = (Archive("case-a", digest_a), Archive("case-b", digest_b))
scenario = restore_profile(root, archives[0]).request
result = replay_profiles(root, archives, database, code_revision=engine_sha, cancelled=should_stop)
if not result.complete:
    result = replay_profiles(root, archives, database, code_revision=engine_sha, resume=True)
```

Supply the actual replay engine Git SHA and distinct scenario revisions
within one snapshot. Each run accepts 1 to 16 profiles under the existing
[request and report limits](PROFILE_IO.md). All source bundles are read
and verified again on restart. Use the ordinary profile plan operation
for side-effect-free validation.

The run reserves a fresh local SQLite path. A connection holds the
exclusive SQLite lock across commits. Each complete profile is committed
with its ordinal and updated count after checking the archived output
digest. Cancellation is cooperative between profiles. The current attempt
is marked interrupted on re-entry after the previous owner has released
the lock. A changed request order, engine revision, runtime identity,
missing row or mismatching report blocks reuse. The final completion flag
and attempt transition share one commit. Completed runs reject restart.
The database stores exact report bytes in samples ordered by ordinal.

Use a trusted local directory and a new filename for each run. A database
that failed before the initial commit requires a new run. Recovery is
limited to previously committed boundaries. No stale-lock timeout,
distributed ownership, remote execution or silent replacement is supported.
A digest detects accidental change and requires an independently trusted
source. Qualification on project storage and power-loss testing remain
under [#14](https://github.com/Chain-Frost/alignment-checker/issues/14).
