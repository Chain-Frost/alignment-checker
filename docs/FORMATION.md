# Formation templates and treatments

Required for road, rail and conveyor screening. Model a versioned declarative library of reusable components (similar in purpose to 12d snippets), assembled into named templates. Internal schema must be independent of 12d; investigate authorised native snippet import and report unsupported constructs explicitly. No arbitrary code execution from imported templates.

## Components and selection
Support offsets/elevations, widths, crossfalls, layers, shoulders, drains, cut/fill batters, benches, retaining structures, berms and daylighting. Evaluate left and right independently, including mixed cut/fill on one section and multiple terrain intersections. Support different treatments for cut/fill height bands, geology, soil, floodplain, environmental or other spatial zones, asset type and chainage ranges. Parameters are project-approved, not universal defaults.

Define explicit priority and applicability, boundary inclusivity, conflict detection and missing-rule status. Resolve geographical rules using declared spatial scope (centreline, side, component or footprint as applicable); avoid silently selecting centreline-only treatment. Handle overlapping zones and footprint-dependent selection with bounded iteration and explicit nonconvergence. Define deterministic transitions between sections, abrupt changes only when explicitly allowed. Sample at rule boundaries and geometry breakpoints; do not interpolate through incompatible treatments.

## Evaluation and integration
Inputs: alignment station, local frame, design elevation, terrain profile, project template library, zone context and criteria. Outputs: tagged section vertices and material polygons, cut/fill areas, daylight locations, treatment IDs, status, provenance and footprint. Support superelevation/crossfall and asymmetric terrain. Earthworks integrates sections and surfaces, separating material quantities and bulking/shrinkage. Optimisation must evaluate actual selected treatment costs and footprints, recheck hard exclusions, and account for discontinuous objective changes at thresholds.

## Qualification
Analytic controls for symmetric/asymmetric sections, mixed cut/fill, bench and height thresholds, exact zone boundaries, overlaps, missing rules, no daylight, multiple intersections, transitions and material area conservation. Test station refinement and footprint exclusion. Compare against representative 12d sections and quantities with predeclared tolerances. Native snippet import is not claimed until actual format and application round-trip are verified. Provide a portable declarative template format regardless of native feasibility.
