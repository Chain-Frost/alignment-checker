# Research evidence index

Research consolidation is tracked in [#84](https://github.com/Chain-Frost/alignment-checker/issues/84)
and draft [PR #85](https://github.com/Chain-Frost/alignment-checker/pull/85), targeting
`foundation/governance`. This snapshot was prepared on 2027-01-02 against foundation
commit `1e3aa42132b6e50e368fc6de22bbe5e60ac0f2b6`. Consult the live PR for integration
and CI status. Foundation [PR #17](https://github.com/Chain-Frost/alignment-checker/pull/17)
remains draft and can include implementation beyond this snapshot. The accepted architecture is indexed under
[#2](https://github.com/Chain-Frost/alignment-checker/issues/2).

## Start here

| Package | Permanent assets | Evidence and limits |
|---|---|---|
| RES-01: index and provenance | This index; per-source dates, archive manifest, runner fingerprints and reuse inventory | The benchmark receipt records its checkout commit and dirty status. The historical receipt records the archived source hashes. Both identify the executed runner by hash. |
| RES-02: commercial findings | [Detailed vendor review](commercial.md), [20-feature register](../COMMERCIAL_FEATURES.md) | Fresh consolidation of official documentation and product claims. Earlier detailed investigator reports were unavailable. No commercial software was operated. |
| RES-03: original numerical study | [Recovered 8 km demonstration](historical-demo.md), [immutable archive](archive/8km/manifest.json), [Linux receipt](historical-8km-linux.json) | Original HTML, two embedded scripts and 15 original result records recovered unchanged. Linux Python 3.14 replay matched all 15 complete records exactly and passed both original scripts. |
| RES-04: executable controls | [Benchmark definitions](benchmarks.md), [runner](../../examples/research_benchmarks.py), [Linux receipt](benchmark-results-linux.json) | Ten reconstructed numerical/performance controls with independent expectations, seeds, counts and tolerances. Historical scripts were unavailable; additional reconstruction choices are declared. |
| RES-05: academic evidence | [Literature register](literature.md) | Primary papers with method, reading scope, applicability and limits. No paper establishes qualification of this implementation. |
| RES-06: standards | [Standards register](standards.md) | Edition and applicability inventory, plus an unapproved criteria-record example. Project adoption, clauses, limits and departures require an engineering decision. Licensed tables are not reproduced. |
| RES-07: ecosystem reuse | [Reuse decisions](reuse.md), [28-API inventory across 11 repositories](reuse-inventory.json) | Exact commits, source hashes, signatures, requirements and test paths inspected. External packages were not installed or executed in this audit. |
| RES-08: traceability and review | [Feature and ARC mapping](traceability.md), review and validation records in [#84](https://github.com/Chain-Frost/alignment-checker/issues/84) / [#85](https://github.com/Chain-Frost/alignment-checker/pull/85) | Each commercial feature and ARC concern has implementation consumers, portable evidence and an explicit remaining gate. Independent review covers evidence and replay failure paths. |

The [source index](sources.md) links the detailed registers. The
[ADR framework](../adr/README.md), [architecture register](../ARCHITECTURE_REGISTER.md)
and [engineering assurance policy](../ENGINEERING_ASSURANCE.md) remain authoritative
for decisions and acceptance. The newer [4 km staged corridor control](../CORRIDOR_CONTROL.md)
is a separate synthetic production-kernel example; it does not replace the original
8 km study.

## Reproduce the saved numerical evidence

Use a Python 3.14 environment from the PR checkout:

```sh
python -m pip install -e ".[dev]"
python -m pytest tests/test_historical_archive.py tests/test_research_benchmarks.py
python -m examples.research_benchmarks > research-benchmarks.json
python -m examples.replay_historical_8km --output research-replay-8km --full
```

The replay output directory must be new. Complete studies are opt-in; normal CI
runs source-integrity, failure-reporting and reduced-control tests on Windows and
Linux. Windows CI is not a full Windows replay of these two studies. Record the
checkout commit, dependency versions, runner digest and any discrepancy when
repeating a result. Timings are observations of one environment, not performance
acceptance limits. Never overwrite the archived expected records to make a replay pass.

## Remaining evidence and responsibility

| Remaining item | Existing owner and acceptance |
|---|---|
| Earlier detailed vendor investigation notes | #84: recover if available; retain this fresh, cited review as such. Do not relabel it as the original notes. |
| Original numerical sweep scripts, XSD validation assets and sparse 100,000-arc workload | #84: recover permitted originals or explicitly reconstruct with independent expectations. The ten current controls do not claim these additional historical workloads. |
| Full Windows numerical study replay and the historical 75 browser/Python comparisons | #14: record actual interpreter/build, inputs, commands, runner hash, results and discrepancies. The archived browser claim remains historical until rerun. |
| Native editable 12d/snippet and other commercial comparisons | #14 with #6/#16: use authorised installations and named versions; preserve loss reports and reviewer evidence. No access is currently assumed. |
| Austroads/authority edition pairing and project criteria adoption | #3: resolve the supplement inconsistencies in [standards.md](standards.md); supply approved edition, clause, limit, applicability and departure records. |
| Ryan package integration | Existing consumers #3/#6/#7/#9/#13/#15: implement only the required adapter, recheck APIs, and qualify dependencies and failures on Python 3.14 Windows/Linux. Source inspection is not adapter acceptance. |
| Foundation integration | Coordinator under #84/#2: review final-head CI and resolve conflicts with concurrent work. Keep #17 draft and do not merge to main. |

## Evidence handling rules

Distinguish original recovered material, a new reconstruction, portable synthetic
verification, vendor documentation and native execution. Preserve permitted source
bytes and machine-readable expectations with SHA-256 digests; label source access
scope and uncertainty. Store licensed standards and confidential project datasets
outside the public repository. The historical code is research evidence, not a
second production implementation. Its assumptions do not become project rules.

Python 3.14 only, Windows primary/Linux support, Sustainable Use License 1.0,
conditional zoned formations and squash-only governance continue to apply.
