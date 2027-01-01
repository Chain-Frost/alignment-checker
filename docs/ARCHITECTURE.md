# Proposed architecture

Use a src-layout package (proposed import alignment_checker). Final contracts are owned by #2. Prefer small cohesive modules over speculative abstraction.

| Boundary | Responsibility |
|---|---|
| geometry | Exact horizontal/vertical elements, stationing, continuity |
| project | Typed project configuration, units, CRS/datum and criteria |
| terrain | Raster/TIN access, interpolation and coverage |
| constraints | Exclusions, tie-ins, full construction footprint |
| formation | Declarative reusable components, conditional templates, zoned treatment selection, transitions and section evaluation |
| earthworks | Integrate evaluated sections, surfaces, material quantities and footprints |
| waterways | Stream network, catchments, crossing inventory |
| costing | Rates, quantities, uncertainty and objectives |
| optimisation | Candidate generation, vertical solve, horizontal refinement, Pareto selection |
| interchange | 12dXML, LandXML, GIS and external model adapters |
| reporting | Structured results, manifests and plans/profiles |

Dependency direction: pure geometry and project contracts → assessment kernels → optimisation/workflows → CLI/reporting. External packages enter via narrow adapters; reuse Ryan Core/Spatial/Hydrology/Crossings/TUFLOW only after checking public APIs. Do not depend on all Ryan Tools by default.

Precompute terrain derivatives, spatial indexes and hydrological accumulation. Coarse corridor search precedes exact geometry and footprint evaluation. Keep search approximation separate from final assessment. Use cached immutable inputs, explicit seeds and deterministic tie-breaking. Benchmark before compiled acceleration.

Road, rail and conveyor share geometry and spatial kernels but have separate approved engineering policies. Native 12d export must retain editable elements, not merely sampled polylines. TUFLOW and other hydraulic engines are optional external assessment stages.

Formation is a separate deterministic kernel; see [formation contracts](FORMATION.md). Optimisation consumes evaluated sections and their actual footprints, not fixed buffers. Native 12d snippet import is an optional adapter, not the internal data model.

## Design investigation programme

See [ARC-01–20 and ARCH-A–L](ARCHITECTURE_REGISTER.md), [ADR workflow](adr/README.md) and [commercial feature evidence](COMMERCIAL_FEATURES.md). These are proposals to resolve before locking shared interfaces, not a commitment to implement every feature immediately. Separate network identity, environment and reference levels, formation and mutually exclusive structure segments, materials/haul, scenario/provenance and external evaluators. Assessment must work without a solver. Do not require proprietary native tools for portable compute or CI.

## Integration boundary under #2

[ADR 0013](adr/0013-shared-contracts.md) proposes revision references, canonical
locations and rule outcomes. Geometry resolves an alignment revision and its
station map. A spatial context reference resolves to ARCH-D frame and operation
records. A surface value still needs adequate coverage and accuracy for the
specific rule. A display chainage is never a quantity key.

For a candidate, resolve the immutable project snapshot and scenario first.
Split at geometry, treatment, stage and structural boundaries. Select treatments
on each side and check their actual footprint, including feedback from spatial
rules. Reject unresolved selection cycles as unverified. Assign each quantity
to one physical owner per stage, retaining shared network links. Remove displaced
formation before accounting for structure approaches and separate temporary
work. Pass provenance with quantities to haul and cost. Hydraulics consumes the
same geometry and footprint, and returns case-specific evidence. A changed
treatment invalidates affected downstream results.

Solvers submit immutable candidates to that same assessment boundary. Recheck
locks, spatial coverage, required cases and all hard rules independently at the
declared final fidelity before ranking. Preserve failed and unresolved evidence
even for a numerically converged candidate. External jobs and file writes belong
to orchestration. No core dependency on a solver, CAD runtime or model launcher.

### Time, valuation and evidence

Distinguish installed inventory at a point in time from a construction event.
A shared 40 m³ bench present in two snapshots is one 40 m³ placement. Never
sum snapshots as events. Track removal separately. Check intermediate storage
capacity in event order or with proven bounds. An exact closing mass alone
cannot prove feasibility.

Attribute each reused result to the new run, retaining its original physical
input revisions and dependency key. A rate-only change reprices the same
assessed haul plan without remeasurement. Rerun any allocation or ranking
that consumed the changed rates. Store a rule outcome for each required scope
and case. Fixture execution, workflow completion, solver termination and rule
outcomes are separate. A time limit during final assessment leaves unfinished
checks unverified even when a diagnostic report publishes successfully.
