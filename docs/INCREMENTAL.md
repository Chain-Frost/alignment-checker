# Reassess earthworks after a section survey

`alignment_checker.incremental.recalculate` evaluates an ordered earthworks
partition on the first run. Pass that result as `previous` when a revised
survey or section design arrives. The function evaluates changed reaches
with the same formation and volume kernels used for an independent full run.
It carries forward assessments when the complete resolved inputs match.

## Supply the current terrain and reach partition

Use canonical horizontal ground metres, the resolved alignment and its
assigned spatial context. Split reaches at terrain, plan, profile, treatment
and ownership changes. Give each reach a distinct physical owner and use
separate trace and envelope identities. At shared endpoints sample the side
facing into each reach. Resolve transverse terrain support independently for
each side and retain any gaps. In particular, resolve the inward assignment
at a terrain seam before constructing the endpoint section. The review
centreline comparison and its `Terrain.at` endpoint convention are intended
for point review.

For every `ReachInput`, supply the current formation model, `SectionInput`
records, zone coverage, owner, envelope, candidate limit and area tolerance.
Use new revisions for changed input and output evidence. Set `source_revisions`
to any additional inputs used to resolve the reach, such as a local survey
coverage or sampling-method revision. `terrain_sources(assignment, start, end)`
returns the regional and intersecting patch revisions, with both sides of
seam contacts included conservatively. This helper records revision bindings.
The supplied sections determine actual terrain coverage and quantities.

```python
from dataclasses import replace

from alignment_checker.incremental import Consumer, recalculate, terrain_sources

# geometry and before_reaches come from the project resolver.
# survey_reach contains newly resolved SectionInput records on the current survey.
# This example uses three stable adjacent ownership intervals.
west, centre, east = before_reaches
consumers = (
    Consumer("crossings", (centre.owner,)),
    Consumer("downstream waterway", ("crossings",)),
    Consumer("mass haul", (west.owner, centre.owner, east.owner)),
    Consumer("ranking", ("downstream waterway", "mass haul")),
)
before = recalculate(geometry, before_reaches, start_m=0, end_m=3000, consumers=consumers)
survey_reach = replace(
    survey_reach,
    source_revisions=terrain_sources(survey_assignment, 1000, 2000),
)
current_reaches = (west, survey_reach, east)
after = recalculate(geometry, current_reaches, start_m=0, end_m=3000, previous=before, consumers=consumers)
print(after.recomputed, after.reused, after.affected)
```

The example assumes the revised survey changes the centre reach only. If
source bindings change on a neighbouring seam, resolve those reach inputs
and supply their current revisions too. Adding, removing or relocating a
patch can require a revised partition. Pass the full current reach sequence
for the required extent, including any new or replacement reach owners.

## Read the results and follow dependencies

`assessments` contains complete section diagnostics and any available reach
quantities in current partition order. `volumes` reports total cubic metres
by item, state and placement basis once every reach is resolved. An
unverified reach withholds corridor totals. A mixture of regional and surveyed
reaches is supported across disjoint intervals. Gross embankment and placed
layers retain distinct quantity keys. Section sampling and coverage still
require their normal independent engineering checks.

The reusable state is an in-memory result for trusted callers in the same
process. After a plan or profile edit, retain the IDs and full element
definitions outside the edit and keep the same owner reference for each
unchanged reach. Supply the complete current partition, including any new
boundaries and current one-sided section samples. Reuse requires exact
equality of the plan and profile elements covering the reach, along with
its resolved model, zones, terrain, other source revisions, section inputs
and numerical controls.

Alignment, level-model and snapshot revisions may advance within the same
entities. The current requests, sample queries and evidence carry those
revisions, and the returned traces and envelopes carry the current output
identities. Changed frame or domain metadata, level reference metadata
or unrelated snapshot catalogue entries cause a full reassessment.
To verify selectively reassessed results, omit `previous` and compare
`assessments` and `volumes` with the full run.

`affected` reports downstream work to run in dependency order. Declare each
consumer with all reach owners, external revisions and upstream consumer
names it can depend on, including off-site effects. An empty input tuple
marks a project-wide consumer that is affected by any reach or external input
change in the call. New or revised consumer definitions also trigger
reassessment of their dependants. Removed reach owners, changed terrain
source bindings, geometry revisions and changed trace and envelope evidence
seed the graph automatically. For an external-only change, such as revised
drainage information, use `changed_inputs` to seed consumers of its revision.
The caller supplies and executes the corresponding engineering checks before
adopting the change.

## Verify

Run `python -m pytest -q tests/test_incremental.py tests/test_geometry_delta.py`. The synthetic survey control
changes the ground under one of three 10 m reaches. It verifies the exact
selective/full parity, actual reach kernel call counts, 145 m³ gross fill and
30 m³ placed layers to an absolute tolerance of 1e-9 m³. The other controls
check missing coverage, conservative revision invalidation, replacement
ownership and transitive dependency propagation. Local plan and profile edits
verify exact full-run assessment and quantity parity, kernel call counts,
current evidence pins, one-sided seam reuse and conservative fallback.
