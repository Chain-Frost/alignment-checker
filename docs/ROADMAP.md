# Roadmap and parallel work fronts

M0: governance #1 and contracts #2. Keep implementation behind verified protection and agreed contracts.
M1: horizontal #4 and vertical #5; M2: interchange #6; M3: standards #3 and GIS #7; M4: earthworks #8; M5: waterways #9; M6: vertical optimisation #11; M7: horizontal #12; M8: integrated #13; M9: qualification #14; M10: asset extensions #16. Cost #10 and usability #15 support all stages.

| Front | Issues | Dependencies |
|---|---|---|
| Foundation | #1 #2 | none |
| Standards | #3 | #2 for implementation |
| Geometry | #4 #5 | #2 |
| Interchange | #6 | #2; #4 #5 for full round-trip |
| Spatial | #7 | #2 |
| Earthworks | #8 | #4 #5 #7 |
| Hydrology | #9 | #2 #7 |
| Cost | #10 | #2 |
| Optimisation | #11 #12 #13 | #3–#10 as applicable |
| Assurance | #14 | start controls now; qualify each front |
| UX | #15 | #2; integrate progressively |
| Other assets | #16 | shared engine qualification |

Parallelise research, analytic fixtures and interface proposals immediately; coordinate shared contract changes with #2. Each agent owns a bounded issue and branch. Integration owner reviews dependency order and resolves conflicts. No unapproved merge.

Acceptance targets (proposed, refine before implementation): exact analytic geometry within declared floating-point tolerance; zero hard-constraint violations in accepted alternatives; volume convergence under station refinement; complete crossing inventory on synthetic controls; editable 12d round-trip within pre-agreed tolerances; deterministic reruns with recorded inputs and seeds. Set representative runtime and memory targets after baseline measurements, not arbitrary promises.

## Architecture decision gate (M0)

#2 coordinates ARCH-A–L (#18–#29): see [decision/acceptance matrix](ARCHITECTURE_REGISTER.md). A, D, E, I and J can start independently; B/C follow A, F follows C, G follows D, H integrates A–G, K follows I, L starts controls early and reviews all final contracts. Research may proceed in parallel; implementation issue ownership is unchanged. Resolve blocking decisions before dependent implementation merges. Qualification witnesses are proposal-level until executed.

## Delivery gates and evidence

| Gate | Entry and exit evidence |
|---|---|
| A · #1 | Check final-head job names on a PR, then verify effective main rules and squash-only settings. A workflow file alone does not establish protection. |
| B · #2 | Resolve A–K handoffs and review L against all 20 witnesses. Record proposed and accepted decisions separately. |
| C · #2 | Exercise stable contracts on both supported systems and from an installed wheel. Keep implementation on draft branches pending A and the relevant accepted decisions. |
| D · #3–#10 | Start #3 with synthetic rule conflicts, #4/#5 with reversal and station equations, #7 with datum and seam controls. Feed these into #6 editable handover, #8 split-section solids, #9 repeated crossings and #10 recosting. Require one owner per physical quantity. |
| E · #11–#13 | Compare a fixed-plan solution with an exhaustive tiny case, then check search on a thin exclusion and locked interval. Replay non-dominated alternatives through independent final assessment including infeasible controls. |
| F · #14–#16 | Maintain discrepancy and native evidence separately. Run #15 from a clean installation including invalid and cancelled requests. Qualify rail and conveyor cases with their own approved criteria and specialist evidence. |

## Foundation checkpoint

Main ruleset 31041116 and the three required check names were verified under
#1. Recheck protection before any release. Packaging and typed identity
contracts entered the foundation through #34 and #31. See [decision control](ARCHITECTURE_REGISTER.md#decision-control)
for the reviewed A–L boundaries. Implementation issues #3–#16 contain their
first independent controls. Claims require the observation set recorded for
each scope. The foundation merge in #17 requires explicit authority and does not qualify a release.

## Gate D screening and comparison

Use [the corridor control](../tests/test_corridor.py) to reproduce the linked
#6, #8 and #9 example. Keep [native evidence](NATIVE_VALIDATION.md) under
#6/#8/#14 separate from portable results. The supplied graph and polygon
inventory in #9 support screening. Hydraulic design remains a separate task.
For #10 retain ownership, state and interval when pricing each volume.
Do not sum the placed-layer ledger into gross embankment, reuse one crossing
allowance for multiple occurrences, or treat an unresolved screen as free.

## Finite search baselines

[The costed control](../tests/test_costed_search.py) connects #8, #10,
#11 and #13 on synthetic ground. #12 orders supplied refined alternatives
and rechecks actual controls. Use [bounded sweeps](SWEEP.md) only where
the intervening edge model has been established independently. Station
traces alone do not establish affine behaviour.

Keep continuous proposal generation, complete hydraulic and structure
dependencies, directed allocation optimisation, representative convergence,
resource profiling and proof of catalogue completeness separate from the
finite baselines. Defer all local software qualification to
[the open checklist](https://github.com/Chain-Frost/alignment-checker/issues/14#issuecomment-8286868652).

## Bounded classical proposals

The finite baselines remain independent controls for the
[horizontal](ROUTE_OPT.md), [vertical](VERTICAL_OPT.md) and
[fixed-stage haul](ALLOCATION.md) searches. The [joint example](JOINT.md)
preserves proposal and assessment limits separately. Automated free-form
network search, representative convergence, multiple interacting material
states and stages, and durable [workflow execution](PROFILE_IO.md)
remain outside these first implementations.

## Integrated screening controls

[Editable intersections](PVI.md) feed the fixed-plan search.
[Competitive footprint refinement](REFINEMENT.md) retains unresolved
outcomes and requires a fixed treatment and objective basis.
[Staged haul](STAGED_HAUL.md) covers one material and state under explicit
dispatch ordering. See the [4 km benchmark](CORRIDOR_CONTROL.md) for
mesh convergence and a numerically sensitive balance. [Evidence export](EXPORT.md)
preserves a bounded result set. General multi-material conversion, durable
job resumption and representative project validation remain open.

The [crossing and footprint benchmark](CATCHMENT_CORRIDOR.md) links #8, #9, #11 and #13 under #14 using synthetic peaks and a placement-only objective. Representative qualification remains open.

The [6 km joint control](JOINT_CORRIDOR.md) verifies a finite 108-pair search under #13 and #14, including land, water and supply constraints.

The [long corridor control](SCALE_CORRIDOR.md) under #14 measures end-area bias and finite search completeness. Representative terrain and native comparisons remain open.

## Road crossing screening

[Design flows](DESIGN_FLOWS.md), [geometry](CULVERT_GEOMETRY.md),
[stock and costs](CULVERT_CATALOGUE.md) and [event checks](CROSSING_CASES.md)
feed the [finite road grade comparison](CROSSING_SEARCH.md).
[Reviewed catchment routing](BASINS.md) supplies upstream evidence.
[Multiple independent streams](CORRIDOR_CROSSINGS.md) can share a tangent
road with a common grade and one bulk charge. [External cover](BARREL_WORKS.md)
can change the preferred grade when [all options are reassessed](INTEGRATED_DRAINAGE.md).
Resolve coupled backwater, changing drainage divides, independent grade
segments and representative cover and blockage evidence under #105, #13 and #14.

The [compound quantity model](COMPOUND_QUANTITIES.md) measures a separate
station–offset domain with compatible width transitions. [Material classification](STRIPPING.md)
requires an approved prism partition. [Geological surfaces](GEOLOGY.md)
and [trench reconciliation](TRENCH_BALANCE.md) extend #8 to variable layers
and exclusive fully buried strips. Partially exposed works and variable
batter slopes need further controls.

## Local design refinement

The [6 km control](SECTION_REFINEMENT_CONTROL.md) combines #11 and #12
with survey precedence and refreshed drainage under #13 and #105.
Carry the independent profile windows into the full hydraulic comparison
only with fresh formation levels and scoped construction evidence.
Representative and desktop comparisons remain under #14 and #129.

### Candidate reassessment and partial pricing

Replay the [two-crossing road](CORRIDOR_REPLAY.md) under #14 before extending
#13 to wider formation inventories and shared haul capacities. Require new
survey and drainage evidence after geometry edits. Track desktop comparisons
under #129 and #14.
