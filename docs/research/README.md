# Research evidence index

The original consolidation was tracked in [#84](https://github.com/Chain-Frost/alignment-checker/issues/84)
and [PR #85](https://github.com/Chain-Frost/alignment-checker/pull/85), merged into
`foundation/governance` as [ef96cec](https://github.com/Chain-Frost/alignment-checker/commit/ef96cec92680a342f94e362fcf3b1b0a4ea3d1f7). That snapshot was prepared on 2027-01-02 against foundation
commit `1e3aa42132b6e50e368fc6de22bbe5e60ac0f2b6`. Consult the live PR for integration
and CI status. Foundation [PR #17](https://github.com/Chain-Frost/alignment-checker/pull/17)
tracks the wider implementation beyond this snapshot. The accepted architecture is indexed under
[#2](https://github.com/Chain-Frost/alignment-checker/issues/2).

## What survived from the original investigation

Read [the original findings and pilot decisions](original-findings.md) first.
The full early report, the [first commercial register](../COMMERCIAL_FEATURES.md)
and the architecture register survive. The guide also covers less visible findings
on alternative generators, export versions, drainage, commercial trials, the
5–15 km pilot and a second independent project. It distinguishes historical
advice from approved project constraints.

## Results from the follow-up investigation

| Engineering question | Reproduction and finding |
|---|---|
| Can the production kernels reproduce and improve on the synthetic 8 km study? | [Production comparison](engine-8km.md) reconstructs every route, checks the two meshes, re-prices each alternative and examines intermediate offsets. |
| Does the original 8 km preference survive cost uncertainty? | [Full sensitivity study](decision-study.md) covers 696,681 slider settings. The baseline winner and the minimum worst-regret route differ at 50 m. |
| What can be compared before vendor trials? | [Seven portable controls](comparison-controls.md) exercise the proposed commercial cases and identify what each licensed trial must establish. |
| Which road and drainage documents are relevant? | [Authority cross-check](authority-crosswalk.md) reconciles subject identities and records the remaining adoption decision. Includes a worked Ryan Culverts sensitivity with the foundation adapter. |
| Can the original budget, stock and tie-in studies be repeated? | [Additional experiments](additional-replays.md) cover all original route budgets, the changed incumbent, 160 price inventories, a four-stage 100,000-arc chain and 512 signed tie-ins. |
| What does a Windows XML difference mean? | [LandXML capture procedure](landxml-xsd.md) separates historical identity from validation. [Replay evidence](https://github.com/Chain-Frost/alignment-checker/issues/14) retains platform results. |

## Start here

| Package | Permanent assets | Evidence and limits |
|---|---|---|
| RES-01: index and provenance | This index; per-source dates, archive manifest, runner fingerprints and reuse inventory | The original archive, preserved registers, later reviews and reconstructed experiments are identified separately. Study receipts include environment and runner fingerprints. |
| RES-02: commercial findings | [Detailed vendor review](commercial.md), [20-feature register](../COMMERCIAL_FEATURES.md) | Original 20-feature findings retained. A later source review and the original report complement them. Separate investigator working notes could not be located. No vendor product was operated. |
| RES-03: original numerical study | [Recovered 8 km demonstration](historical-demo.md), [immutable archive](archive/8km/manifest.json), [Linux receipt](historical-8km-linux.json) | Original HTML, two embedded scripts and 15 original result records recovered unchanged. Linux Python 3.14 replay matched all 15 complete records exactly and passed both original scripts. |
| RES-04: executable controls | [Benchmark definitions](benchmarks.md), [runner](../../examples/research_benchmarks.py), [Linux receipt](benchmark-results-linux.json) | Ten reconstructed numerical/performance controls with independent expectations, seeds, counts and tolerances. Historical scripts were unavailable; additional reconstruction choices are declared. |
| RES-05: academic evidence | [Literature register](literature.md) | Primary papers with method, reading scope, applicability and limits. No paper establishes qualification of this implementation. |
| RES-06: standards | [Standards register](standards.md) | Edition and applicability inventory, plus an unapproved criteria-record example. Project adoption, clauses, limits and departures require an engineering decision. Licensed tables are not reproduced. |
| RES-07: ecosystem reuse | [Reuse decisions](reuse.md), [28-API inventory across 11 repositories](reuse-inventory.json) | Exact commits, source hashes, signatures, requirements and test paths inspected. External packages were not installed or executed in this audit. |
| RES-08: traceability and review | [Feature and ARC mapping](traceability.md), review and validation records in [#84](https://github.com/Chain-Frost/alignment-checker/issues/84) / [#85](https://github.com/Chain-Frost/alignment-checker/pull/85) | Each commercial feature and ARC concern has implementation consumers, portable evidence and an explicit remaining gate. Independent review covers evidence and replay failure paths. |
| RES-09–10 | [Geometry and profile reconstruction](../../examples/benchmark_geometry.py) | Editable plan and fresh vertical solutions with independent controls and archive reconciliation. |
| RES-11–12 | [Section sweep](../../examples/benchmark_earthworks.py) and [spatial inventories](../../examples/benchmark_spatial.py) | Daylight, gross volumes, curvature, sampled footprints, drainage, floodplain and exclusions. |
| RES-13–14 | [Valuation and finite search](../../examples/benchmark_decisions.py) | Production ledger and route ordering checked against exact prices and complete finite inventories. |
| RES-15 | [Results and limitations](engine-8km.md), [runner](../../examples/benchmark_8km.py), [Linux evidence](engine-8km-linux.json) and [Windows evidence](engine-8km-windows.json) | Repeatable controls for the historical options, analytic crossing floors and additional routes. |
| RES-16–19 | [Joint plan and profile study](refine-8km.md), [runner](../../examples/refine_8km.py) and [Linux reference](refine-8km-linux.json) | Sampled batter footprints, editable profiles, drainage and measured haul. Compare adaptive refinement with all 510 pairs. |

The [source index](sources.md) links the detailed registers. The
[ADR framework](../adr/README.md), [architecture register](../ARCHITECTURE_REGISTER.md)
and [engineering assurance policy](../ENGINEERING_ASSURANCE.md) remain authoritative
for decisions and acceptance. The newer [4 km staged corridor control](../CORRIDOR_CONTROL.md)
is a separate synthetic production-kernel example; it does not replace the original
8 km study.

## Additional recovered controls

| Study | Stored evidence | Scope |
|---|---|---|
| [Browser rankings](browser-rankings.md) | [Linux browser and Python matrix](browser-rankings-linux.json) | All 75 rows and five summaries agreed. The new matrix uses the four archived presets and one additional case. The original harness and its exact matrix were unavailable. |
| [Sparse haul](sparse-haul.md) | [Linux open and blocked cases](sparse-haul-linux.json) | A separately reconstructed 100,000-arc path achieved the expected AUD 4,000 and zero terminal residuals. Closing the middle arc gave the expected infeasible outcome. |
| [LandXML 1.2](landxml-xsd.md) | [Linux generation](landxml-xsd-v4-linux.json) and [Windows capture](landxml-xsd-v4-windows-capture.json) | The publisher's exact historical schema was hash-verified outside the repository. All five positive controls matched the archived Linux outputs. Three deliberate violations were rejected. Editable 12d behaviour remains unverified. |

## Reproduce the saved numerical evidence

Use a Python 3.14 environment from the PR checkout:

```sh
python -m pip install -e ".[dev]"
python -m pytest tests/test_historical_archive.py tests/test_research_benchmarks.py
python -m examples.research_benchmarks > research-benchmarks.json
python -m pytest -qs tests/research_replay.py
python -m examples.research_sensitivity
python -m examples.replay_sparse_haul --full > sparse-haul.json
python -m examples.replay_historical_8km --output research-replay-8km --full
```

The replay output directory must be new. Use the linked guides for the optional
Chromium and offline XSD commands. Normal CI runs source-integrity,
failure-reporting and reduced-control tests on Windows and Linux.
For full numerical studies, see [the opt-in Windows procedure](windows-replay.md).
Record the
checkout commit, dependency versions, runner digest and any discrepancy when
repeating a result. Timings are observations of one environment, not performance
acceptance limits. Never overwrite the archived expected records to make a replay pass.

## Limits and adoption decisions

| Remaining item | Existing owner and acceptance |
|---|---|
| Earlier working notes and harnesses | #84 has preserved the recoverable outputs and documented the missing originals. Add new discoveries with provenance. Keep the separate reconstructed procedures identified as such. |
| Platform qualification | [Windows results for research `157c21c` on foundation `eecbc82`](https://github.com/Chain-Frost/alignment-checker/issues/14#issuecomment-8299189148) cover the numerical and browser replays. All eight XML schema outcomes matched expectations. Only four of five positive digests matched the archive. The arc discrepancy remains open. |
| Native editable 12d/snippet and other commercial comparisons | #14 with #6/#16: use authorised installations and named versions; preserve loss reports and reviewer evidence. No access is currently assumed. |
| Project criteria adoption | [Public-source comparison](authority-crosswalk.md) completed. #3 is the implemented criteria contract. Project approval must identify the applicable editions, clauses, limits and departures. |
| Ryan integration | [Optional crossing adapter exercise](authority-crosswalk.md#worked-check-of-the-existing-optional-ryan-adapter) completed on a pinned foundation checkout. Retain the [source inventory](reuse.md) for other cases. Any new adapter requires a consumer-specific decision. |
| Foundation integration | See [#85](https://github.com/Chain-Frost/alignment-checker/pull/85) for the reviewed revisions and checks. The original integration covered the research snapshot only. |

## Evidence handling rules

Distinguish original recovered material, a new reconstruction, portable synthetic
verification, vendor documentation and native execution. Preserve permitted source
bytes and machine-readable expectations with SHA-256 digests; label source access
scope and uncertainty. Store licensed standards and confidential project datasets
outside the public repository. The historical code is research evidence, not a
second production implementation. Its assumptions do not become project rules.

Python 3.14 only, Windows primary/Linux support, Sustainable Use License 1.0,
conditional zoned formations and squash-only governance continue to apply.
