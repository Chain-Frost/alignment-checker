# Architecture considerations and acceptance register

Architecture baseline under #2. See [decision control](#decision-control) for scope and evidence. **Now** means settle the irreversible contract before dependent code; deferred capability need not be built now. See [ADR framework](adr/README.md), [commercial feature register](COMMERCIAL_FEATURES.md) and [formation](FORMATION.md).

| ID | Concern | Owner | Timing | Contract to investigate | Acceptance witness (proposed) |
|---|---|---|---|---|---|
| ARC-01 | Geometry and reference levels | ARCH-A (#18) | Now | Exact elements, station equations, local frame, offsets, cant/crossfall; distinguish finished surface, subgrade, rail head, track formation, belt and structural levels. Stable element IDs; distinguish ground/plan/3D distances. | Station equation and reversed alignment retain identity; explicit reference-level conversion and terminal bearing/grade. |
| ARC-02 | Multi-alignment networks | ARCH-B (#19) | Now contract; later coupled solve | Directed project graph, parallel/branch alignments, tie-ins, shared infrastructure ownership, crossing/clearance relationships. | Two tracks and branch share a quantity once; independent IDs and locked ties survive geometry revision. |
| ARC-03 | Conditional formation | ARCH-C (#20) | Now | Versioned components and templates, independent sides, cut/fill height bands, spatial zones and transitions per FORMATION.md. | Mixed cut/fill, overlapping zones, thresholds, no daylight and transition tests; provenance and actual footprint. |
| ARC-04 | Terrain and subsurface | ARCH-D (#21) | Now | Queryable surfaces: raster/TIN, breaklines, survey, strata, groundwater, flood and staged surfaces; distinguish observations from interpretations. | NoData and extrapolation remain unverified; tile seam and stratified synthetic profile. |
| ARC-05 | CRS and vertical datum | ARCH-D (#21); ARCH-A (#18) | Now | Explicit horizontal/vertical datum, local grids, grid-ground transformation, scale and distance basis; no implicit transform; support multi-zone corridor strategy. | Known transform and inverse control; incompatible datum fails; distinguish chainage and slope distance. |
| ARC-06 | Structures and formation discontinuities | ARCH-C (#20) | Now contract; later detailed structures | Segment construction type ownership, optional bridge/tunnel/wall/viaduct/elevated alternative, transition and clearance, quantities displaced by structure. | Replace embankment with bridge: displaced volumes removed, clearance/footprint recomputed, costs not doubled. |
| ARC-07 | Engineering constraints and departures | ARCH-E (#22) | Now | Typed rule IDs, applicability, hard/soft, geometric, spatial, sequential, relational, cumulative, explicit approved departures, conflict/unknown status. | Conflicting hard rules and missing input cannot pass; departure is traceable; explain infeasibility. |
| ARC-08 | Materials and mass haul | ARCH-F (#23) | Now contract; later solve | Material identity/state, suitability and conversion, source/sink capacity, haul graph, barriers and temporary access. | Balance each material state, track surplus/deficit, respect blocked routes and pit capacity. |
| ARC-09 | Capital and operational objectives | ARCH-F (#23) | Now | Separate quantities from versioned rates, cost basis, CAPEX/OPEX/carbon/risk, time horizons and uncertainty; avoid double-counting. | Recost unchanged quantities; explicit unit conversions, ownership and sensitivity. |
| ARC-10 | Hydrological/hydraulic interfaces | ARCH-G (#24) | Now | Drainage graph, crossings, flood levels and flow paths, upstream coverage, external model manifests and feedback; no discharge from area alone. | Synthetic branching catchment, repeated crossing and incomplete upstream extent; invalid hydraulic result cannot pass. |
| ARC-11 | Solver independence | ARCH-H (#25) | Now | Pure assessor independent of optimiser; candidate/problem/result contract, discrete and continuous variables, feasibility, objective bounds, convergence and seed. | Compare small known optimum and infeasible problem; independently recheck candidate, no global claim without proof. |
| ARC-12 | Multi-resolution performance | ARCH-H (#25); ARCH-D (#21) | Now contract; benchmark later | Tiled data, spatial indexing, adaptive sampling, caching and parallel candidate evaluation; preserve boundary continuity and mass haul; final resolution independent check. | Thin exclusion missed by coarse search detected at final resolution; partition seam and rerun; measure time/memory on declared inputs. |
| ARC-13 | Scenarios and uncertainty | ARCH-I (#26) | Now | Immutable shared inputs, versioned scenario overrides, admissible case combinations, sensitivities and reproducibility. | Scenario rate change invalidates costs only; incompatible operating cases rejected; compare same basis. |
| ARC-14 | Interchange adapters | ARCH-J (#27) | Now | Independent versioned format mappings, unsupported/loss report; editable native geometry and authorised snippet mapping separate from portable schema. | Supported analytic round-trip; explicit unsupported constructs; native version and comparison before compatibility claim. |
| ARC-15 | Storage and provenance | ARCH-I (#26) | Now | Versioned manifest, stable IDs, source hashes, dependency graph/cache invalidation, portable paths, transactional run outputs and migrations. | Reproduce run across OS within declared tolerance; input mutation invalidates dependent result; interrupted run not final. |
| ARC-16 | Human control and partial optimisation | ARCH-B (#19); ARCH-H (#25); ARCH-E (#22) | Now | Variable masks; world-, entity- or station-anchored locks; assess only, fixed plan/vertical/local/formation/structure modes; explicit allowed transition scope. | Locked geometry remains invariant; local change does not drift outside scope; revalidate dependent annotations. |
| ARC-17 | Asset-specific policies | ARCH-A (#18); ARCH-C (#20); ARCH-E (#22); ARCH-J (#27) | Now contract; later specialist detail | Road, rail, conveyor profiles; cant/speed/clearance, belt flight graph, transfers, belt travel, coupled mechanical radius/operating constraints and external evaluator feedback. | Two-flight synthetic conveyor with cases and transfer, missing mechanical evidence unverified; no road default silently applied. |
| ARC-18 | Construction staging | ARCH-B (#19); ARCH-F (#23); ARCH-I (#26) | Now identity; later simulation | Stage-specific surfaces, temporary access/works and haul barriers, time-aware shared quantities; separate permanent and temporary work. | Stage change alters haul connectivity and quantities without rewriting baseline; no double-count. |
| ARC-19 | Agent/workflow interfaces | ARCH-K (#28) | Now | Typed CLI/API schemas, bounded structured results, dry run, resumable/cancellable runs, resource limits and isolated external adapters. | Clean install and deterministic structured result; dry run no side effect; cancellation and restart traceable. |
| ARC-20 | Qualification | ARCH-L (#29) | Now | Analytic, independent numerical, representative and native gates; evidentiary levels, versioned tolerance and discrepancy register. | Test each ARC witness; report unverified and discrepancies separately; native external claims require actual execution. |

## Cross-cutting architecture gates

- Every evaluator declares applicability, method, units, coverage, fidelity, status (pass/fail/unverified/not applicable; solver infeasible/nonconverged separately), provenance and uncertainty. Unknown must never become pass. Contract IDs independent of display chainage; version migrations explicit.
- Dependency direction: project/geometry/environment/criteria → formation/structures and assessment → material, hydraulics and costing → solver and orchestration; the assessor never imports the optimiser. Economic/solver models may request reassessment through explicit interfaces only. Keep optional native licensed tools outside core portable CI.
- Keep authoritative data immutable; cache keys include input hashes, schema/evaluator version, scenario, method, CRS/datum and resolution. Candidate evaluation must not overwrite source data. Report approximations and enforce independent precise recheck, including full footprint.
- Scope now: reserve contracts rather than implement CAD UI, full structural / mechanical / rail operations design, BIM authoring, clouds/GPUs or comprehensive scheduling. Prefer straightforward typed Python and SciPy/established libraries; justify added dependencies with evidence.

## Investigation work packages

These are design-only child issues of #2; implementation remains in #3–#16. Dependencies indicate decision sequencing, not a prohibition on parallel research or fixtures.

| Package | Issue | Decision dependencies | Existing implementation consumers | Required investigation output |
|---|---|---|---|---|
| ARCH-A: Geometry, stationing and reference levels | #18 | none; coordinate D | #4, #5, #6, #16 | Typed element and local frame model; station equations, reversed alignment, 2D/3D/grid-ground distances; reference surface/railhead/belt elevation mappings; cant and crossfall. Witness station discontinuity, reversal and tie-in bearing/grade. |
| ARCH-B: Multi-alignment project and network model | #19 | A; coordinate C,I | #8, #10, #13, #16 | Stable identities, directed links, shared infrastructure ownership, tie-ins, junctions and locked subgraphs. Witness two parallel tracks and branch sharing a footprint without double-counting. |
| ARCH-C: Formation templates and structural segments | #20 | A; coordinate B,D,E | #6, #8, #12, #16 | Versioned declarative snippet components; independent cut/fill sides, height/spatial zones, conflict precedence and transitions; bridge/tunnel/wall/embankment segment ownership and replaced quantities, clearance and footprint. Witness mixed section and structure substitution. |
| ARCH-D: Terrain, geology and coordinate systems | #21 | none; coordinate A | #7, #8, #9 | Surface/query contract including DTM/TIN, breaklines, subsurface uncertainty, groundwater and staged surfaces; horizontal/vertical CRS, local/grid-ground transforms, coverage, resolution/accuracy. Witness transformed coordinates, NoData and tile seams. |
| ARCH-E: Engineering constraints and standards | #22 | none; coordinate A,C | #3, #11, #12, #16 | Typed rule registry: conditional, relational, sequential, cumulative, hard/soft and departures; status and precedence, lock semantics and infeasibility explanations. Witness conflict, missing input and departure. |
| ARCH-F: Materials, mass haul and costing | #23 | C; coordinate B,I | #8, #10, #11, #13 | Material states and conversion, compatibility, borrow/disposal capacity, haul graph/barriers, quantity ownership and rates, CAPEX/OPEX/carbon/risk and staging. Witness mass balance and no double counting; recost without regenerating geometry. |
| ARCH-G: Hydrological and hydraulic interfaces | #24 | D; coordinate C,E | #9, #11, #13 | Crossing inventory, drainage connectivity, upstream coverage, longitudinal drainage and flow-path change; external model input/result schema with versioning, uncertainty and feedback. Witness repeated crossing and incomplete basin; no area-to-discharge conflation. |
| ARCH-H: Optimisation and multi-resolution computation | #25 | A–G; coordinate I | #11, #12, #13 | Separate assessor from solver; decision-variable masks, feasibility, discrete/continuous tradeoffs, bounds, cancellation, caching, adaptive stations, reproducible seeds and resource budgets. Witness exhaustive small optimum, infeasible case and independent full-resolution recheck. |
| ARCH-I: Scenarios, storage and provenance | #26 | none; coordinate B,F,H | #10, #13, #15 | Versioned project schema, immutable input IDs/hashes, shared datasets, scenario diffs, dependency invalidation, audit manifest, portable paths and migration strategy. Witness recost invalidation and replay across Windows/Linux. |
| ARCH-J: Interchange and commercial benchmark programme | #27 | none; coordinate A,C,D | #6, #7, #14, #16 | Capability/format matrix, native editable alignment and snippet feasibility, explicit loss reporting, vendor version and source register; minimise adapter dependency. Witness supported round-trip fixture and unsupported field, native checks deferred until available. |
| ARCH-K: AI interfaces and workflow execution | #28 | I; coordinate H | #15 | Bounded structured CLI/API, schema discovery, dry run, structured errors, resumable job state, cancellation, safe output paths and no implicit network or destructive side effects. Witness clean install and deterministic structured report. |
| ARCH-L: Engineering verification strategy | #29 | A–K for final review; controls can start now | #14, #1 | Predeclare tolerance rationale, analytic and independent numerical controls, external vendor comparison and native acceptance; trace each ARC to evidence and test owner. Witness failed/unknown status and discrepancy classification; no claims beyond evidence. |

#2 owns shared contract integration. Claim each issue, record ADR ID/branch and affected files, and obtain review from dependent fronts. ARCH-L tracks all witnesses and reviews qualification readiness; it may start analytically while decisions are pending. Do not duplicate implementation tasks or merge until authorised.

## Decision control

The coordinator accepts the following internal boundaries under #2. Each
reviewed ADR retains its alternatives, counterexamples and implementation
owners. Exact future schemas, local fixture tolerances and performance budgets
remain proposals. Changes to project criteria, native profiles and irreversible
commitments require separate approval.

| Investigation | Review | Accepted direction |
|---|---|---|
| [A · #18](adr/0001-stationing.md) | [#30](https://github.com/Chain-Frost/alignment-checker/pull/30) | Canonical horizontal engineering metres, branch-qualified display labels and separate physical reference levels. |
| [B · #19](adr/0014-network-and-ownership.md) | [#33](https://github.com/Chain-Frost/alignment-checker/pull/33) | Directed stage-aware connectivity and a single physical owner for each shared work item. |
| [C · #20](adr/0008-conditional-formation.md) | [#36](https://github.com/Chain-Frost/alignment-checker/pull/36) | Declarative asymmetric treatments, explicit precedence and transitions, with structure replacement by scope. |
| [D · #21](adr/0002-surface-contract.md) | [#32](https://github.com/Chain-Frost/alignment-checker/pull/32) | Explicit frame operations and coverage-aware surface evidence. Separate grid, ground and slope distances. |
| [E · #22](adr/0003-rule-contract.md) | [#35](https://github.com/Chain-Frost/alignment-checker/pull/35) | Scoped declarative criteria with separate original and effective outcomes. An effective hard failure or unresolved required evidence blocks eligibility. |
| [F · #23](adr/0011-materials-haul-and-cost.md) | [#38](https://github.com/Chain-Frost/alignment-checker/pull/38) | Conserve dry solids by state and event, check intermediate inventory and separate quantities from valuation. |
| [G · #24](adr/0009-hydraulic-interfaces.md) | [#37](https://github.com/Chain-Frost/alignment-checker/pull/37) | Keep crossing occurrences distinct. Bind hydraulic evidence to event, revision, datum and coverage. |
| [H · #25](adr/0012-independent-assessor.md) | [#42](https://github.com/Chain-Frost/alignment-checker/pull/42) | Separate classical search from deterministic final assessment and proof of search completeness. |
| [I · #26](adr/0004-project-manifest.md) | [#40](https://github.com/Chain-Frost/alignment-checker/pull/40) | Immutable revision references, explicit scenario edits, dependency-aware replay and atomic result visibility. |
| [J · #27](adr/0005-interchange.md) | [#41](https://github.com/Chain-Frost/alignment-checker/pull/41) | Version-specific exchange with explicit losses and a separate native edit gate. |
| [K · #28](adr/0010-workflows.md) | [#39](https://github.com/Chain-Frost/alignment-checker/pull/39) | Bounded workflow requests, explicit side effects, checkpoint validation and distinct execution status. |
| [L · #29](adr/0006-verification-controls.md) | [#43](https://github.com/Chain-Frost/alignment-checker/pull/43) | Predeclare required observations per claim and preserve unresolved discrepancies and evidence gaps. |

[ADR 0013](adr/0013-shared-contracts.md) defines the shared Python identity,
location and rule status types. ADR 0012 supersedes research note 0007.
Use the [verification matrix](adr/0006-verification-controls.md) to trace each
ARC to an implementation issue and the evidence still required. A reviewed
example does not establish a qualified calculation.

## Implementation evidence for multi-site screening

The [integrated drainage control](INTEGRATED_DRAINAGE.md) exercises the
existing G, H and L decisions for hydraulically independent crossings.
The [gross compound quantities](COMPOUND_QUANTITIES.md) and [bank and compacted
volumes](STRIPPING.md) illustrate C and F ownership. These controls leave
the ADR statuses unchanged. Track qualification separately under #14.

## Implementation evidence for section refinement

The [6 km replay](SECTION_REFINEMENT_CONTROL.md) checks A, D, G, H and L
through preserved ties, re-screened crossings, survey support and independent
volume controls. [Geological intersection](GEOLOGY.md) and [strip ownership](TRENCH_BALANCE.md)
exercise C and F within their declared surface limits. No ADR status changes.

### Implementation evidence under existing decisions

[VER-03](CORRIDOR_REPLAY.md) links OPT-04/05 (#13), FORM-01 (#3),
TERR-02 (#129), HYD-12 (#105) and EW-07 (#8). Keep verification independent
of candidate generation. Survey limits, formation approval, objective
enclosures and hydraulic case applicability remain project inputs.
The synthetic control adds no design standard or native approval.

### VER-04 integration evidence (#2, #14)

[Approved transitions](FORMATION_TRANSITIONS.md), [shared haul](SHARED_HAUL.md),
[crossing selection](CROSSING_SELECTION.md) and [joint optimisation, refinement
and cost controls](HYDRAULIC_SEARCH.md) implement bounded cases under the
existing decisions. No ADR status changes. Reconfirm the vertical datum and
reissue affected scope, quantities, approvals and hydraulic evidence after
geometry, formation or survey changes. Withhold ranking until comparable
coverage is established. A declared inventory cannot prove its own completeness.

Run `python -m pytest -q tests/test_formation_capital.py` for the synthetic
100 m widening. The platform area is 48 × 4 + 5 × 5 + 47 × 6 = 499 m².
At 1 m fill height the two triangular batters add 200 m³ to give 699 m³
gross fill. The 0.25 m layer gives 124.75 m³. With separate synthetic
rates of 6 and 10 AUD/m³ these two items total AUD 5,441.50. This example
prices gross formation and layer placement separately. Project takeoffs
must explicitly reconcile any displaced material and rate inclusions.

### VER-05 construction and crossing replay (#8, #13, #14, #105)

[Layer reconciliation](LAYER_BALANCE.md) identifies actual displacement.
[Shared schedules](SHARED_SCHEDULE.md) carry separate dry solids through
ordered stages. [Construction pricing](CONSTRUCTION_SCALE.md) checks the
audited movements against exclusive volumes before
[network selection](COUPLED_CROSSINGS.md) compares installed alternatives
under whole-configuration events. The current ADR statuses stand.

Run `python -m pytest -q tests/test_construction_replay.py`. The synthetic
east takeoff includes 2 m³ of installed base inside 5 m³ gross fill. The
remaining soil is 3 m³. At 2 dry t/m³, stock carries 6 t of soil and 4 t of
base between stages. The independent cost is 3 × 6 + 2 × 10 + 10 × (1 + 2)
= AUD 68 for placement and haul. West has ten times the volume and reaches
the shared 100 t capacity exactly. These are integer controls with zero
permitted mass or variable cost discrepancy. East has AUD 200 additional
road work. The upstream small culvert with downstream relief at AUD 1,800
therefore costs AUD 2,068 east versus AUD 2,480 west. Without placement
and haul the same crossing choice favours west. A cheaper small-culvert
and floodway pairing fails the blocked-event property check on both routes.
The test independently verifies all eight combinations. Other work items
are outside this synthetic estimate.

The event readings are supplied test evidence. There is no inference of
hydraulic independence or claim of native modelling. Reissue the takeoff,
haul evidence, charge inventory and coupled results for changed inputs.
This example holds formation fixed within each route. Options changing
the earthworks must be measured separately. Representative cost, survey
and model qualification remains under #14 and #129.
