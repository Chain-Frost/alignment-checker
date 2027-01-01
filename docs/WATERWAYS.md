# Portable waterway screening

Install the existing `gis` extra and import from `alignment_checker.waterways`.
This screen inventories supplied stream and floodplain evidence under
[ADR 0009](adr/0009-hydraulic-interfaces.md) and the
[coordinate and coverage policy](adr/0002-surface-contract.md).

## Inputs and provenance

| Input | Required evidence |
|---|---|
| `DrainageBasis` | Pin the graph, scenario, stage, terrain, conditioning, routing method and area basis by revision. The method revision identifies producer, version, routing parameters and resolution. The area-basis revision identifies the cell or polygon area method and the distortion allowance approved for screening. |
| `stream_coverage` | A `FramedPolygon` delimiting where the stream catalogue is complete at its declared fidelity, including gaps or holes. Coverage of the trace and completeness of each upstream catchment are independent. |
| `DrainageNode` | An exact XY routing control with known local `AreaSupport` records and the IDs of any unresolved incoming frontiers. A known area is expressed in square metres on the declared area basis. Supply globally unique IDs for disjoint contributions. Resolve duplicate observations to the same authoritative routing owner upstream of this kernel. |
| `DrainageReach` | Pinned simple XY polyline in flow direction. Include routing controls at both ends, at each connection, and at any interior locations where complete position-specific area is required. Control vertices must coincide exactly with the registered node coordinates. |
| `AlignmentTrace` | A pinned piecewise linear trace with finite XY coordinates and strictly increasing canonical ground station values in metres. Assign a derived geometry revision and document approximation accuracy when sampling a curved source. |
| `FloodplainIndex` | Pin the catalogue source, stage/event and area basis by catalogue revision and supply coverage separately from the mapped extents using `FramedPolygon`. Each extent carries a source revision. |
| Treatment footprint | Supply the actual selected-treatment `FramedPolygon`, including any holes or disjoint components. The same input contract is available to the formation footprint and spatial constraints fronts. |

Use one resolved metre-based spatial frame per assessment. The frame, including
its vertical datum and revision, must agree exactly across inputs. Coordinate
operations, datum transformations and source interpretation are upstream
responsibilities. The kernel uses XY only. Floodplain areas are planar square
frame metres. Provide an approved area basis before using them quantitatively.

## Stream inventory and catchments

Build a `DrainageNetwork` once per immutable `DrainageBasis` and reuse it for
candidate screening. Construction validates single-flow routing and caches
contributing area at each registered control. Mapped area input values are
summed exactly before conversion to binary64 at each output. The spatial index
contains all reach segments. Changing source geometry, routing, conditioning or
coverage requires an updated graph revision and network.

Supply the full upstream drainage evidence, including any known support outside
the alignment footprint. Represent gaps, unqualified conditioning links,
potential unresolved inflow and omitted upstream paths explicitly with frontier
IDs at their first affected control. These IDs propagate downstream. A documented
downstream outlet alone does not create an unresolved upstream frontier.

| Area result | Meaning |
|---|---|
| Complete | The query is at a registered routing control and every declared upstream input is closed. `total_area_m2` returns the mapped total on that evidence. |
| Partial | Some mapped area is available and an upstream frontier is unresolved or the hit falls between controls. For an interior hit, `known_area_m2` is to the preceding control, whose ID is retained. |
| Unknown | No mapped evidence is available upstream of an unresolved control or position. |

A total expresses completeness under the supplied routing and source
assumptions. The kernel makes no lower-bound claim about the physical basin.
Coordinates, inputs and positive evidence still require source verification.
Cycles, routing splits and repeated support ownership are rejected. The kernel
does not derive a flow graph from a DEM or interpolate area along a reach.

Call `network.screen(trace)` for a station-ordered crossing inventory. Station
values are interpolated once from the supplied trace stations and remain
independent of display stationing. Occurrence keys retain graph, trace and reach
revisions and the ordinal on that reach. Separate passes at the same XY remain
distinct. The geometry policy uses exact registered vertices with zero added
snapping tolerance. Snap or reconcile survey coordinates upstream under an
approved and revisioned policy.

At a shared control, an outgoing reach owns the point, or the lexically first
incoming reach owns a terminal contact. A single upstream/downstream pair may
establish a crossing across the reach boundary. At a confluence, the owning
reach's through path establishes its own contact type when present. Where there
is no unique through path, the inventory records an ambiguous contact. An overlap
has an alignment station interval and suppresses a duplicate point at its shared
control endpoints. Point contact at an endpoint or return on the same side is a
touch. The unsigned angle is the smaller angle between tangent lines, with skew
measured from perpendicular, both in radians. Exact ray ordering retains
transverse contacts even when near-parallel bearings would round to the same
angle. Bends without unique tangents,
touches, ambiguous contacts and overlaps carry no single angle.

The inventory coverage reports the completeness of the stream catalogue across
the supplied trace. A hole or uncovered segment preserves known hits and
prevents a complete inventory.

## Floodplain exposure

Call `index.screen(footprint)` for identified interactions with the supplied
treatment footprint. The result retains the catalogue, footprint and coverage
mask revisions. A positive area records plan-view exposure. Zero area records
identified boundary-only contact. Multiple mapped extents can overlap, so their
areas represent individual source evidence and must not be summed to infer net
exposed area. Coverage applies to the full footprint; missing catalogue support
prevents clearing any unobserved portion.

## Verification and limits

The analytic fixtures implement the repeated reach control in ADR 0009. At
canonical stations 4 and 12 m, the complete contributing areas are 375 and
350 m² respectively. Clipping one upstream branch preserves mapped areas of
250 and 225 m² with an unresolved frontier and no asserted totals. The fixtures
also check exact occurrence identity under segmentation refinement, distinct
traversals at the same XY, oblique angle, endpoint touch, ambiguous confluences,
collinear overlap, coverage holes and footprint exposure away from the trace.

Predeclared absolute comparison tolerances are 1e-9 m for fixture coordinates
and stations, 1e-9 m² for fixture areas, and 1e-12 rad for fixture angles. These
bounded synthetic geometries use a few binary64 geometric operations. Exact
categories, topology and identities are compared directly. The fixture
tolerances do not prescribe survey or project acceptance tolerances.

Area is a screening proxy. Discharge, flow velocity, modelled levels, hydraulic
clearance and structure sizing require separate approved models and evidence.
Representative delineation, operational resource benchmarks and native
12d/TUFLOW comparison remain separate qualification activities.
