# ADR 0004 — Project manifests and scenarios

- Status: Accepted for the internal boundary below. Detailed schemas and fixture tolerances remain proposed.
- Date / owner / reviewers: 2027-01-01 / ARCH-I (#26)
- Scope: ARC-13, ARC-15 and ARC-18. Consumers: #10, #13 and #15.
- Coordinate ARCH-B (#19), ARCH-F (#23), ARCH-H (#25) and ARCH-K (#28). Related proposals: [geometry](0001-stationing.md), [spatial context](0002-surface-contract.md), [verification](0006-verification-controls.md) and ADR 0013 in #31.

## Context and decision boundary

A reproducible assessment must resolve each input, interpretation, operating case and construction stage from a fixed project snapshot. A cost-only scenario must reuse valid quantities, even while the run manifest records its distinct scenario revision. Keep project, entity, revision, content and run identities separate. Settle the exchange and invalidation contract before the first persisted result. Defer distributed coordination, a catalogue UI and an interchange format for third-party scenario files.

## Evidence and limitations

[Quantm Scenarios](https://quantmhelp.trimble.com/Quantm-Projects/Scenarios), in commercial register Q05, documents shared files for duplicated scenarios and locking submitted scenarios. This supports the shared-input and immutable-run requirements. It provides no evidence about Quantm storage internals or our cache behaviour. [RFC 8259](https://www.rfc-editor.org/rfc/rfc8259) supplies the JSON format and [JSON Schema Draft 2020-12](https://json-schema.org/draft/2020-12/) is a candidate for structural validation. Sources accessed 2027-01-01. Fixtures below are synthetic. Windows/Linux and power-loss behaviour require implementation tests on the claimed filesystems.

## Alternatives

| Option | Correctness and reproducibility | Operational cost |
|---|---|---|
| Versioned JSON manifests, shared immutable inputs and separate run directories | Explicit identity and dependencies with independently inspectable run evidence. Requires validating references and a deterministic encoding contract. | Streaming reads, incremental lookup and no service dependency initially. |
| Transactional database with object/blob storage | Transactions and concurrent queries suit a multi-user service. Export must preserve independently verifiable input references and full provenance. | Database schema migrations, service or embedded-store operations, and a separate interchange contract. |
| Duplicate each scenario directory | Easy first inspection. File copies can diverge silently and directory identity cannot support reliable selective reuse. | Copies large rasters for small changes and complicates comparisons. |
| Defer and run directly from mutable paths | Useful for disposable exploration. Changes between preparation and replay make the run evidence ambiguous. | Low initial cost with a migration before results can be audited. |

## Decision and rationale

Use versioned JSON envelopes and immutable revision records. Keep large artefacts at declared locations and verify their expected digests. Separate project storage from run storage. Resolve logical references and typed scenario edits before executing stages. Persist the resolved run inputs even if an output was recovered from cache. Depend on Python 3.14; the storage decision adds no runtime service or solver dependency.

## Contracts and invariants

Proposed Python field types follow. JSON carries equivalent records and arrays. The envelope declares its schema version. A resolved snapshot is immutable. IDs are opaque nonblank, trimmed, case-sensitive strings. All entity revision references are scoped to one project and follow the association checks proposed in ADR 0013.

| Record | Required fields and semantics |
|---|---|
| `RevisionRef` | `project_id: str`, `entity_id: str`, `revision_id: str`. A project binds each pair of entity ID and revision ID to one immutable revision. |
| `ArtifactRef` | `ref: RevisionRef`, `role: ArtifactRole`, `locator: ProjectRelativePath \| ExternalLocalPath`, `sha256: str`, `byte_count: int`, `format_id: str`. Lowercase 64-digit hex of the exact bytes; nonnegative byte count. A multi-file input lists every required member individually in a revision record. |
| `ProjectSnapshot` | `ref: RevisionRef`, `artifacts: tuple[ArtifactRef, ...]`, `spatial_contexts: tuple[RevisionRef, ...]`, `stages: tuple[RevisionRef, ...]`. Unique references, closed revision bindings, explicit alignment/station-range-to-frame associations and stage membership. Preserve permanent and temporary quantity ownership. |
| `ScenarioRevision` | `ref: RevisionRef`, `baseline: RevisionRef`, `edits: tuple[ScenarioEdit, ...]`, `operating_cases: tuple[RevisionRef, ...]`. Store scenarios as separate immutable records so adding a scenario does not revise its baseline. A v1 scenario applies to one baseline snapshot and resolves directly against it. Typed edits address a declared slot such as `replace_rate_table` or `replace_terrain`, with expected old and requested new revisions. Duplicate slot edits, stale preconditions and incompatible case combinations fail as a unit. |
| `StageRecipe` | `stage_kind: str`, `evaluator_version: str`, `dependency_keys: tuple[StageKey, ...]`, `inputs: tuple[SemanticInput, ...]`, `method_options: MethodOptions`, `fidelity: str`, `execution_profile: RevisionRef`. Each semantic input carries its role, immutable revision and content identity where applicable. Include CRS, vertical datum, transform revision, units, resolution and seed whenever that stage reads them. |
| `RunManifest` | `run_id: str`, `snapshot: RevisionRef`, `scenario: RevisionRef`, `recipe_keys: tuple[StageKey, ...]`, `outputs: tuple[ArtifactRef, ...]`, `evidence: RunEvidence`. Record exact resolved inputs, algorithms, declared tolerances, interpreter and dependency versions, platform, seed and completion evidence. Paths and timestamps are audit data. |

- Project-relative paths use slash-separated relative components interpreted against the explicitly supplied project root. Reject empty components, traversal, case-insensitive aliases on portable input paths, and nonportable names. Each component starts with an ASCII alphanumeric followed by ASCII alphanumerics, dots, hyphens or underscores. Reject trailing dots and Windows device names, including device names with extensions. Require the resolved physical input to remain within that root. An absolute local input path requires an explicit external locator and an authorised replacement mapping on another host. UNC and other network locations remain outside v1 qualification. The mapping changes only location; size and digest must still match. No executable configuration, arbitrary URL access or dependence on process cwd.
- Detect source changes while materialising the run's private input set. Stage reads use verified immutable materialisations. Opening a path twice and trusting only the first verified byte stream is insufficient. Missing or changed evidence yields `INPUT_MISSING` or `CONTENT_MISMATCH` and prevents acceptance. Foreign references, undeclared units, unresolved frame associations and stale edits fail with structured errors before dependent execution.
- The stage graph is acyclic. Keys hash a versioned deterministic encoding of the declared recipe in semantic input order with role names, consumed references and upstream keys. Mapping order, path spelling, elapsed time, run ID and unrelated scenario edits cannot affect a stage key. Reject duplicate JSON members and nonfinite numbers. Reserve a versioned canonicalisation profile, using validated integers and canonical strings for exact decimal quantities or options in key payloads. Qualify that profile with byte-for-byte golden examples before persistence. Never infer cross-OS cache compatibility from engineering agreement; include platform in the execution profile until sufficient equivalence is demonstrated.
- Publish a run into a new run-specific directory. Flush and close referenced outputs before the atomic publication of a complete manifest in the same filesystem. Validate allowed outcome and every output on read. Readers ignore staging and incomplete manifests. Protect publication against concurrent writers via an exclusive run owner as specified under ARCH-K. Atomic visibility and crash durability are separate acceptance properties; verify recovery on supported local filesystems before claiming power-loss durability.
- Structural validation and migrations belong in the input layer; kernels receive resolved values with evidence. Unknown major schemas, unknown decision-bearing fields and invalid data fail closed. Convert only supported versions with explicit migration code and record source and output digest and tool version in a new revision. Preserve old inputs and results; do not silently reuse stage keys after a semantic or encoding change. #29 owns evidence grades; completion and acceptance remain distinct.

## Worked examples and acceptance

Use a synthetic immutable baseline `P/100` with alignment `A/1`, terrain `T/1`, production stage `S/1` and rate table `R/1`. The independently supplied quantity is exactly 100 m³, with currency AUD and exact decimal unit rates. A scenario changes only `R/1` at 10 AUD/m³ to `R/2` at 12 AUD/m³. Costs are 1,000 and 1,200 AUD. Geometry and quantity keys are equal across these runs, while costing keys differ. A changed terrain revision changes terrain-dependent section, quantity and costing keys while leaving the geometry key equal. Replacing staging data for temporary access also invalidates a consuming haul recipe, while an unconsumed cost-only edit cannot affect haul capacity.

Counterexamples: modify bytes at a still-identical terrain path; detect the digest mismatch before assessment. Submit two edits for the same slot or an edit whose expected base revision disagrees; reject the scenario without applying either edit. Supply an alignment and spatial context with identical textual entity/revision pairs from distinct projects or an unassigned frame in the same snapshot; reject location resolution. Interrupt after output staging and before manifest visibility; a reader must find no accepted result. Concurrent publications using one run ID have one owner; the other receives a conflict and cannot overwrite its output.

Compare integer quantities, exact decimal costs, keys, owner counts and status codes exactly in this synthetic case. Replay the same inputs in an isolated Python 3.14 wheel install on Windows and Linux. Verify equal values and status outcomes; record the two environment profiles without comparing wall times or physical paths. Later floating-point witnesses need evaluator-specific absolute and relative tolerances approved before execution. Run malformed-envelope, migration and interruption controls on both platforms. Native 12d/TUFLOW compatibility requires separately authorised fixtures and actual execution.

## Consequences and follow-up

Resolve a snapshot and topologically validate dependencies in O(V + E) graph operations plus streamed byte verification. Aggregate hashing and storage cost scales with materialised input bytes; benchmark cold and warm replay on one multi-tile model after baseline hardware, data and resource budgets are declared under #29. Revisit the store if measured index size, multi-writer coordination or authorised remote access requires it. Network filesystems, object stores and distributed workers require separately qualified semantics. Coordinate quantity/stage ownership with #19/#23, precise evaluator dependencies with #25, and checkpoint/publish failures with #28. #10 consumes quantities/rate provenance, #13 consumes snapshots and dependency keys, and #15 consumes portable resolution and audit reports.

## Review

The #2 integration coordinator accepts this internal direction on 2027-01-01
following [technical review of ARCH-I](https://github.com/Chain-Frost/alignment-checker/pull/40).

Immutable revision references, explicit scenario edits, dependency-aware replay and atomic result visibility.
