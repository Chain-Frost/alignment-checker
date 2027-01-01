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
