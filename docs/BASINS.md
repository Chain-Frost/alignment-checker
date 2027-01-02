# Delineate crossing catchments from approved raster directions

Install the existing `gis` extra and use `alignment_checker.basins`. This
workflow adds upstream cell areas to a supplied stream catalogue under
[ADR 0009](adr/0009-hydraulic-interfaces.md). With the existing `culverts`
extra, the [design-flow adapter](DESIGN_FLOWS.md) can consume the derived
crossing inventory alongside separate event and approval evidence.

## Prepare the routing inputs

| Input | Required evidence |
| --- | --- |
| `RasterGrid` | Pixel-centre origin, row/column vectors in frame metres and dimensions. Use the exact project frame and approved planar area basis. |
| `RoutingRaster.directions` | Approved conditioned D8 destinations. Supply each known cell as `(row, column)` with an adjacent destination. Use `None` for a documented terminal and omit cells with unknown direction. A route can exit to an adjacent cell outside the grid. |
| `RoutingRaster.closed_inflow` | Reviewed `(unknown_source_cell, known_target_cell)` edges where flow into the observed cell has been ruled out. Each otherwise open adjacency to missing or outside data is an unresolved frontier. A recorded downstream exit alone cannot establish the absence of incoming flow at that boundary. |
| `RoutingRaster.ref` and `approval` | Resolve the immutable direction raster and its approval. The approval must cover the actual grid, frame, conditioning, direction encoding, terminal semantics, input footprint and boundary closure evidence. |
| `DrainageBasis` | Use a new graph revision that pins the routing raster, catalogue, control correspondence and approval. The frame, terrain, stage, scenario, conditioning, method, area basis and stream coverage are the existing graph inputs. A change to any dependency requires a new derived graph revision. |
| Catalogue nodes, reaches and `control_cells` | Supply area-free nodes and the independently resolved cell for each one. XY must equal the lattice centre rounded once from the affine parameters. The directed path between successive registered stream controls must be present in the raster. Existing unresolved frontier IDs are retained. |

The direction data require upstream source QA. This includes any DEM conditioning,
resolution checks, location reconciliation and physical support across NoData.
The kernel measures full planar grid cells with area
`abs(column_x * row_y - column_y * row_x)` in square frame metres. The
approved area basis must establish the suitability of that measure. Regional
distortion, partial cell weights, disconnected survey tiles and alternative
routing models require separate evidence.

## Delineate and screen

```python
from alignment_checker.basins import RoutingRaster, delineate_basins

routing = RoutingRaster(direction_ref, routing_approval, basis, grid, directions, closed_inflow)
basins = delineate_basins(routing, nodes, reaches, control_cells=control_cells)
cells = basins.upstream_cells("site")
area = basins.network.area_at_control("site")
inventory = basins.network.screen(trace)
```

Each mapped cell belongs to its first downstream control, including a control's
own cell. A downstream basin includes upstream basins through the existing
network accumulation. Use `basins.cell_owners` for the disjoint local partition
and `upstream_cells` for complete or partial mapped cell membership at a control.
Nested contributing totals overlap. Repeated alignment crossings of one reach
retain their own occurrence keys. Use the network's actual position and coverage
checks for each occurrence.

A source cell with no observed path to any control contributes no mapped area.
Unknown inflow can still enter the basin from unreviewed boundary edges. These
edges identify the unknown source cell as `raster-inflow/<row>/<column>`, with
the same ID across adjoining cells. An open frontier propagates downstream and
gives partial mapped area without a total. Missing evidence on the path
between required controls makes the graph correspondence unresolved and causes
delineation to raise. Preserve the failed input in the project case inventory.

Pass the independently screened inventory and the project's exact approved
`RationalApproval` and `RationalInputs` to `estimate_rational_peak`. Supply
runoff coefficient, rainfall, time of concentration and applicability evidence
from the project records. For a `DesignFlow`, also supply independent tailwater
and applicable criteria through `catchment_design_flow`. The stream catalogue
coverage and each upstream catchment's coverage are evaluated separately.

## Reproduce the controls

Run `python -m pytest tests/test_basins.py` with the development extras. The
fixture uses 100 m by 50 m cells on a synthetic 3 × 5 grid. The upper control
owns five cells, the crossing adds three and the lower control adds three.
The nested areas are 25,000, 40,000 and 55,000 m². The approved synthetic
crossing inputs use `C = 0.5`, `i = 90 mm/h` and a 1,200 s duration equal to
the concentration time. The resulting peak is 0.5 m³/s. Leaving one internal
NoData source and one exterior inflow source open retains the mapped 40,000 m²
and prevents estimation. The affine-grid variant has the same cell area
with rotated, skew vectors. The fixture's integer cell areas and binary64
0.5 m³/s peak admit exact comparison.

This scope assumes an existing stream catalogue and explicit control-to-cell
correspondence. Terrain conditioning, stream extraction, snapping, split flow,
hydrograph generation and native model comparison are separate work. The
implementation holds observed cells and derived supports in memory. Operational
runtime, memory and representative delineation comparisons remain to be
qualified under [#14](https://github.com/Chain-Frost/alignment-checker/issues/14).
