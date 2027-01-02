# ADR 0010 — Structured workflow execution

- Status: Accepted for the internal boundary below. Detailed schemas and fixture tolerances remain proposed.
- Date / owner / reviewers: 2027-01-01 / ARCH-K (#28)
- Scope: ARC-19; implementation consumer #15. Depends on [ARCH-I](0004-project-manifest.md), coordinates with ARCH-H (#25), and uses [verification controls](0006-verification-controls.md).

## Context and decision boundary

A human or agent should be able to plan, run, cancel and inspect an assessment from a clean installation without a CAD runtime. Freeze the boundaries between command validation, resolved snapshots, run state and engineering evidence. Leave UI, distributed workers, remote credentials and third-party launcher policies for later decisions.

## Evidence and limitations

[JSON Schema Draft 2020-12](https://json-schema.org/draft/2020-12/) supports versioned schema discovery and structural checks. Domain rules such as snapshot membership still need typed application validation. Quantm Q05 documents submitted-scenario locking and the commercial register identifies external modelling handoffs (see [commercial evidence](../COMMERCIAL_FEATURES.md)). Those examples motivate fixed inputs and explicit specialist boundaries. Vendor documentation does not establish a compatible job API or cancellation behaviour. Evidence accessed 2027-01-01. Controls below use synthetic inputs and require qualification on supported local filesystems.

## Alternatives

| Option | Correctness and reproducibility | Complexity and cost |
|---|---|---|
| Typed local workflow API with a thin CLI and persisted local state | One validation boundary for humans and agents. Exact inputs and stage ownership survive process restart. | Standard local process model; gives up distributed scheduling at v1. |
| CLI-only shell commands and logs | Convenient manually. Text parsing and process lifetime do not provide a stable programmatic or resumable contract. | Lowest initial wiring; downstream wrappers duplicate validation and recovery. |
| Service/API with a distributed queue | Can support remote jobs but must solve durable ownership, data transfer, credentials and cancellations across workers. | Requires deployment, storage and access policy before ordinary use. |
| Defer public orchestration and call kernels directly | Suitable for experiments with one process. Audit trail and non-destructive retry remain caller responsibilities. | Fastest to start, expensive to retrofit after clients depend on internal functions. |

## Decision and rationale

Keep orchestration local with a narrow typed API and a thin Python CLI. The CLI alone chooses process exits and console streams. Kernels receive resolved immutable inputs, declared resource boundaries and an explicit stage cancellation signal. They do not write project files, spawn tools or call networks. External applications run only in explicitly enabled adapters under separately approved policies. Deterministic engineering claims come from assessor records, including rule outcomes, while workflow state reports what the process completed.

## Contracts and invariants

Proposed types and command vocabulary below. The envelope declares a schema version. Inline numeric quantities appear only in versioned domain records carrying their declared units and reference level. Workflow time limits in seconds and byte limits in bytes are positive integers within configured maxima. Schema discovery is packaged and available without project resolution.

| Interface | Request / response |
|---|---|
| `schema --operation OP` | `Operation` from a fixed registry; emit the supported input/output schema and version without running an operation or resolving remote schema references. |
| `plan` or `run --dry-run` | `RunRequest(operation: Operation, snapshot: RevisionRef, scenario: RevisionRef, output: OutputTarget, limits: Limits, external_policy: ExternalPolicy)` → `RunPlan`. Include ordered stage IDs, input digest or explicitly unresolved evidence, and requested writes/adapter capabilities. May read authorised local inputs. Makes no writes, locks, network calls, native launches or solver invocations. |
| `run` | Same request → `RunReport` for an exclusively owned new `run_id`. On success publish a complete manifest using ARCH-I. Valid internal engineering failures or unverified outcomes remain report evidence. |
| `status`, `cancel`, `resume` | `RunSelector(output_root_alias: str, run_id: str)` → current `RunReport`. Resume also receives the original typed request, verifies the recorded stage keys and checkpoint bytes, and holds an exclusive run-owner lock during revalidation and execution. |
| `RunReport` | `schema_version: int`, `state: RunState`, `run_id: str \| None`, `stages: tuple[StageSummary, ...]`, `diagnostics: tuple[Diagnostic, ...]`, `manifest_ref: RelativePath \| None`, `truncated: bool`. Diagnostics carry a stable `code`, optional `stage_id` and `field_path`, and a redacted message. |

- Command state is `planned`, `running`, `cancel_requested`, `cancelled`, `failed`, `interrupted` or `completed`. `completed` means the authoritative manifest is visible and validates. It does not substitute for applicable engineering rule outcomes. The CLI emits one bounded UTF-8 JSON report to stdout, and progress/diagnostics to stderr only when requested. Proposed exit classes are 0 for successful command delivery, 2 for invalid request/schema, 3 for input or execution failure, 4 for cancelled execution, and 5 for a run ownership or snapshot conflict. A successful status or cancel request can report a non-success state.
- Set positive ceilings for input and output bytes, wall time, stage count, concurrency and inline diagnostics. Validate nonnegative accumulated counts and enforce hard bounds at each applicable read, queue or write boundary. Reserve a bounded machine-readable error envelope even when output budget is exceeded. Reports expose truncation explicitly, retain counts and direct callers to already-authorised detailed artefacts. Neither raw traces nor private host paths are machine output by default.
- Select an explicitly authorised local output root. Use application-generated run directory names and relative artefact names; reject rooted paths, drive/UNC or alternate-stream spellings, traversal, reserved names, case-fold collisions and symlink/reparse redirection. Use a private application-owned run area and exclusive creation for outputs. Validate physical containment against the authorised root. A preflight check cannot defend a user-writable tree against concurrent changes; v1 requires trusted directory ancestry and refuses shared writable roots where containment or ownership cannot be established. Never overwrite completed runs or original inputs.
- Persist checkpoint identity and digest after each complete stage and before advertising reuse. Abandoned staging is not a checkpoint. On resume, a missing or changed snapshot, environment, configuration, checkpoint, or incompatible solver profile cannot be replayed as the original run. Reuse only verified stage boundaries. Interrupted and cancelled runs may resume by explicit request. Failed runs may resume only for diagnostics classified as retryable. Record a new attempt in the same run history and restart any incomplete stage from its last verified predecessor. A completed manifest blocks resumption and overwrite. Ownership must be released on process death by a qualified platform lock; absence of a heartbeat alone does not authorise taking over a live run.
- Carry cancellation at stage boundaries and inside bounded work units. Record `cancel_requested` before acknowledging it. Serialise cancellation acceptance and final manifest publication through a per-run state transition lock: when cancellation wins, ensure no completed manifest is published; when publication wins, report `completed` and do not retract it. On restart, check the manifest to reconcile a crash after publication and before status update. External adapters need their own termination and orphan handling evidence.
- Treat schema, workflow status, solver status and engineering evidence as distinct versioned records. Kernels depend on typed inputs and a small cancellation interface. Orchestration depends on kernels and storage; the schema/CLI surface stays above orchestration. Round-trip supported versions explicitly. Unknown decision-bearing fields and unknown schema versions yield `INVALID_REQUEST` or `UNSUPPORTED_SCHEMA`; do not guess a downgrade.

## Worked examples and acceptance

Install the future built wheel in a clean Python 3.14 environment outside the checkout, with no vendor runtime. Use the ARCH-I synthetic fixture with 100 m³ of quantity and rate 12 AUD/m³. A dry run reports a three-stage plan with ordered IDs `geometry`, `quantity`, `cost`; it produces no changes in the supplied project and output roots and calls no external adapter. An actual run with a fixed test run ID and exact decimals reports `completed`, a validated manifest link and 1,200 AUD in its cost evidence. Replay the same inputs on Windows and Linux. Compare stable field values and ordered IDs exactly; compare neither wall time nor host-specific locator strings. The asserted cost is independently obtained by multiplying exact synthetic quantities and rates. When required native evidence is absent, preserve the applicable `unverified` rule outcome even if the workflow completes.

Counterexamples:

1. Propose `../outside.json`, a drive-qualified target, or an existing symlink/junction that escapes the authorised output root. Check structured path validation failure and inspect an outside-root sentinel for unchanged content.
2. Inject an interruption after one committed checkpoint and midway through the next output. `status` reports interruption only after ownership is recoverable. Resume reuses the first checkpoint and re-executes the next stage. A modified checkpoint causes a structured conflict and no completed manifest. Inject a crash just after manifest visibility and verify that reconciliation reports completion rather than repeats publication.
3. At a barrier before publication, submit cancellation and schedule it to win the lock. Verify an acknowledged cancellation, no committed manifest and cleanup or separation of staging data. Exercise the inverse order and verify the original manifest survives and status remains completed.
4. Supply an unknown schema, exceed a deliberately small output limit or request an adapter without explicit approval. Verify bounded machine-readable failure and no unauthorised writes or external execution. Attempt simultaneous ownership from two processes and verify exactly one retains the writer role.

Status, sentinel content, counts, order and the synthetic cost use exact comparison. Test timeouts with deterministic barriers or a controlled clock rather than asserting millisecond scheduling jitter. Measure cancellation latency and peak memory/output with declared limits, OS and fixture sizes before promising interactive or batch performance. Any native timeout and termination claim requires actual 12d/TUFLOW runs in an authorised environment.

## Consequences and follow-up

#15 owns the CLI/API implementation, help and I/O profiles. Coordinate state and recipe versions with #26, bounded evaluation and safe cancellation points with #25, and fault injection and native evidence with #29. Keep durable job services, remote storage, user-facing agent integrations and arbitrary plugin discovery deferred. Revisit when measured project size or multi-user demand exceeds the local design. Python 3.14 Windows and Linux are the initial qualification targets.

## Review

The #2 integration coordinator accepts this internal direction on 2027-01-01
following [technical review of ARCH-K](https://github.com/Chain-Frost/alignment-checker/pull/39).

Bounded workflow requests, explicit side effects, checkpoint validation and distinct execution status.
