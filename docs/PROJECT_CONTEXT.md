# ChatGPT project context

Alignment Checker (Chain-Frost/alignment-checker) is a Python-first engineering feasibility and alignment optimisation project for large-scale roads, rail and conveyors. It complements 12d detailed design and TUFLOW/hydrology workflows; it is not a replacement for detailed engineering certification. Generate diverse corridors, apply exact horizontal/vertical geometry, assess mandatory tie-ins and exclusions using full construction footprints, compute earthworks, identify waterway crossings and upstream catchments, and compare cost/risk/environmental/operational objectives. Export editable 12d alignments and GIS/reporting outputs.

Use project-specific approved standards registers (Austroads, authority/client supplements, ARR and asset-specific rail/conveyor requirements). Record edition, clause, applicability, units, assumptions and departures. Catchment area is only a preliminary proxy. Never invent limits or claim unverified compliance.

Follow repository AGENTS.md and engineering/development policies. Use modern typed Python 3.14 only; defer 3.15 until separately qualified, NumPy/SciPy, established GIS libraries and selective Ryan ecosystem reuse. Require robust validation, analytic controls, reproducibility, independent review and native 12d acceptance where relevant. Windows primary, Linux secondary; Ruff, strict Pyright, pytest, NumPy docstrings, calendar versioning. Work issue-led on separate branches, coordinate parallel agents, batch changes and squash merge only when authorised and validated. Protect main. No confidential data or licensed standards in public GitHub.

Start with geometry, existing alignment assessment and editable interchange; then quantities, waterways, vertical and horizontal optimisation, Pareto screening and multi-asset qualification. Consult live GitHub issues and PRs before work; do not assume past status remains current. Report assigned scope, evidence, limitations, dependencies and next actions.

Formation templates are mandatory: reusable snippet-like components, independent left/right cut/fill, height-dependent treatments, geographic zones, transitions, material layers and actual footprint feedback. Investigate 12d snippet import without assuming compatibility. Licence: Sustainable Use License 1.0 matching Ryan Tools.


Architecture investigations ARC-01–20 / ARCH-A–L are indexed in docs/ARCHITECTURE_REGISTER.md (issues #18–#29 under #2). Use ADR framework and cited commercial feature register. Preserve independent deterministic assessment, multi-alignment identity, external specialist evaluators, scenario provenance and explicit fidelity/status; defer detailed specialist/CAD functionality until required.

For coordination see #2 and the foundation record in #17. Use the [delivery gates](ROADMAP.md)
and [shared contract decision](adr/0013-shared-contracts.md).
Follow the [merge-first workflow](DEVELOPMENT.md#merge-first-workflow). Workstream PRs target their integration branch. Integration and standalone PRs target `main` after #17 merges. Until then use `foundation/governance`. Consult [decision control](ARCHITECTURE_REGISTER.md#decision-control) before extending contracts.
Check #1 for enforcement evidence before integrating implementation.

Research consolidation is recorded in #84 and PR #85. Begin with the
[research index](research/README.md), [feature/ARC traceability](research/traceability.md),
[detailed commercial findings](research/commercial.md), [standards](research/standards.md)
and [Ryan reuse assessment](research/reuse.md). The original 8 km study is recovered
with immutable inputs and a complete Linux Python 3.14 replay. Ten separate
numerical/performance controls are explicitly reconstructed from historical
records. Preserve these evidence classes, runner hashes and stated limitations.
Use the [original feasibility findings and pilot](research/original-findings.md)
to recover design intent, including the separate assessment of channel crossings
and floodplain exposure. Browser, sparse haul and LandXML schema studies have
distinct replay receipts. Check #14 for platform and native qualification and
#3 for project criteria adoption.
Check the [sensitivity study](research/decision-study.md), [commercial
controls](research/comparison-controls.md), [authority reference comparison](research/authority-crosswalk.md)
and [extended numerical evidence](research/additional-replays.md) before
repeating a study. Research examples have no project approval.

For a reproducible cross-discipline starting point, run the
[staged corridor control](CORRIDOR_CONTROL.md). Preserve unresolved
footprint checks and exact input revisions. Keep sampled envelope exports
separate from continuous clearance evidence. Track outstanding local
validation on [#14](https://github.com/Chain-Frost/alignment-checker/issues/14).

The [crossing and footprint benchmark](CATCHMENT_CORRIDOR.md) links #8, #9, #11 and #13 under #14 using synthetic peaks and a placement-only objective. Representative qualification remains open.

The [6 km joint control](JOINT_CORRIDOR.md) verifies a finite 108-pair search under #13 and #14, including land, water and supply constraints.

The [long corridor control](SCALE_CORRIDOR.md) under #14 measures end-area bias and finite search completeness. Representative terrain and native comparisons remain open.

For a complete synthetic routed-area to grade comparison, start with
[the crossing search](CROSSING_SEARCH.md). Keep the independently
resolved crossing inventory, required event matrix and approved flow
evidence with the project. Missing model review, quantity or rate
coverage cannot establish a complete optimum. [Curved earthworks](CURVED_QUANTITIES.md)
uses a station-offset survey model and separate treatment seams.

For multiple streams, reproduce [the external cover example](INTEGRATED_DRAINAGE.md).
Pin the complete grade and installation product with the independence approval.
Reassess all combinations when adding constraints. The [compound model](COMPOUND_QUANTITIES.md)
and [stripping balance](STRIPPING.md) have separate input domains. Neither
automatically changes the tangent search quantities or its installed rates.

For section edits, use the [6 km refinement control](SECTION_REFINEMENT_CONTROL.md).
Preserve world-space ties and rebind downstream stations. Rebuild drainage
and recheck full survey support. Keep the vertical search windows, survey
priority masks and quantities charged to a trench explicitly separate.

The [two-crossing control](CORRIDOR_REPLAY.md) connects project criteria,
revised culverts and audited geological haul. Its partial AUD comparison
excludes unmeasured items. Preserve verified bounds and all hard failures
when extending the candidate catalogue.
