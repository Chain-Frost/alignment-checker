# ADR 0013 — Portable assessment boundary

Accepted for internal foundation use · 2027-01-01 · #2 · ARC-01, 05, 07, 15, 19, 20

## Decision

The smallest useful join between #4, #5, #7, #3 and downstream consumers is a
revision-bound engineering location and a common vocabulary for rule outcomes.
Use frozen, slotted records in `alignment_checker.contracts` and a string enum.
Python 3.14 standard library only. No registry, automatic conversion or runtime
plugin discovery. The package root stays free of optional imports.

- `RevisionRef(project_id: str, entity_id: str, revision_id: str)` identifies a manifest entry at
  one immutable revision. Require nonblank, trimmed, case-sensitive opaque IDs.
  IDs do not establish existence, authority, content hashes or currency.
- `EngineeringLocation(alignment: RevisionRef, spatial_context: RevisionRef, s_m: float)`
  uses finite, nonnegative horizontal engineering metres from canonical origin.
  Accept built-in int or float, exclude bool, reject integers that cannot be
  represented exactly as finite floats. Require both references to name the same project at construction.
  Resolve both against the same immutable project snapshot. Reject a missing
  revision or a frame not assigned to that alignment at the requested position.
  #4 resolves alignment length, orientation and frame membership against #26
  before use. #21 owns the referenced frame definition with CRS, vertical datum,
  epoch where relevant, distance basis and explicit transform. No bare grid
  distance, displayed station or guessed vertical reference at the boundary.
- `RuleStatus` wire values are `pass`, `fail`, `unverified`, `not_applicable`.
  Parse exact tokens. Invalid types raise TypeError on records, invalid values
  raise ValueError. Unresolved required evidence yields UNVERIFIED in the
  evaluator. NOT_APPLICABLE requires affirmative scope evidence. A solver exit,
  a missing rule or an empty result set cannot establish feasibility. Keep
  failures and missing evidence visible together. #22 owns the evidence record,
  departures and aggregation. Never use enum truthiness to decide acceptance.

## Consumers and alternatives

A plain (station, value) pair loses identity when chainage jumps or geometry
changes (D01, D03 in the commercial register). A vendor object graph binds
portable assessment to a particular installation. A full project schema now
would freeze unresolved geology and treatment interfaces. Defer it to #26.
Pass explicit callables from orchestration to optional adapters, e.g.
`evaluate(candidate, project_snapshot) -> tuple[RuleResult, ...]` where #22
owns RuleResult. Kernels import contracts only, never orchestration, a solver
or native clients. External failures remain diagnostics and missing required
evidence. Version serialized envelopes separately and reject unknown schemas.
No released wire format to migrate. Revisit vectorised batches after measuring
peak memory and throughput on representative corridors. Reuse references per
alignment and frame, with constant fields per location.

## Independent controls

An alignment in project P and a frame in Q fail construction even if both
entities have revision '1'. In P, a frame B supplied for an alignment assigned
only frame A fails snapshot resolution. Neither test requires a fuzzy match.
For ADR 0001's tangent, at s=60 m the display reads 110 m. Store 60 and
both revisions. Changing the frame revision makes a distinct location even
with identical numbers. Reject NaN, infinity, -1 m, True, an untyped reference
and blank IDs. A 101 m location is structurally valid but outside this 100 m
alignment and must fail at resolution. Test exact token round trips and reject
'optimal'. These are discrete validation and identity checks with no tolerance.
No calculation, terrain qualification, policy approval or native claim follows.
#29 reviews controls. Maintainer acceptance is separate from prototype testing.

## Review and scope

Under #2 the coordinator accepts the three reversible Python types above for
internal development. [Independent review](https://github.com/Chain-Frost/alignment-checker/pull/31#issuecomment-8284070021)
confirmed project scoping after correction. [Assurance review](https://github.com/Chain-Frost/alignment-checker/pull/31#pullrequestreview-6584221745)
confirmed the separation of rule outcomes from operational status.
This decision establishes no external compatibility promise, project limits,
qualified transform or approved design criterion.
