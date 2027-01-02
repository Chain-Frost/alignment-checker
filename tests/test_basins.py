"""Synthetic D8 basin controls and the approved design-flow handoff."""

from dataclasses import replace

import pytest
from corridor_control import FRAME, ref
from shapely import Polygon

from alignment_checker.basins import InflowEdge, RoutingRaster, delineate_basins
from alignment_checker.design_flows import (
    FlowScope,
    RationalApproval,
    RationalInputs,
    Tailwater,
    catchment_design_flow,
    estimate_rational_peak,
)
from alignment_checker.formation import Coverage
from alignment_checker.spatial import FramedPolygon
from alignment_checker.terrain import Cell, RasterGrid
from alignment_checker.waterways import (
    AlignmentTrace,
    AreaSupport,
    ContactType,
    DrainageBasis,
    DrainageNode,
    DrainageReach,
)

BASIS = DrainageBasis(
    ref("derived drainage graph"),
    ref("stage"),
    ref("scenario"),
    ref("terrain"),
    ref("conditioning"),
    ref("routing method"),
    ref("planar area approval"),
    FramedPolygon(ref("stream coverage"), FRAME, Polygon(((-20, -200), (520, -200), (520, 100), (-20, 100)))),
)
GRID = RasterGrid(3, 5, (0, 0), (100, 0), (0, -50))
NODES = (
    DrainageNode("upper", (200, 0), (), ()),
    DrainageNode("site", (200, -50), (), ()),
    DrainageNode("lower", (200, -100), (), ()),
)
REACH = DrainageReach(ref("stream"), tuple(node.xy_m for node in NODES), ((0, "upper"), (1, "site"), (2, "lower")))
CELLS = {"upper": (0, 2), "site": (1, 2), "lower": (2, 2)}
TRACE = AlignmentTrace(ref("road"), FRAME, ((100, -50), (300, -50)), (0, 200))


def _directions() -> dict[Cell, Cell | None]:
    return {
        (0, 1): (0, 2),
        (0, 2): (1, 2),
        (0, 3): (0, 2),
        (0, 4): (0, 3),
        (1, 0): (0, 1),
        (1, 1): (1, 2),
        (1, 2): (2, 2),
        (1, 3): (1, 2),
        (1, 4): None,
        (2, 0): None,
        (2, 1): (2, 2),
        (2, 2): None,
        (2, 3): (2, 2),
    }


def _routing(open_edges: frozenset[InflowEdge] = frozenset()) -> RoutingRaster:
    directions = _directions()
    reviewed = frozenset(
        (source, (row, col))
        for row, col in directions
        for dr in (-1, 0, 1)
        for dc in (-1, 0, 1)
        if (source := (row + dr, col + dc)) not in directions
    )
    return RoutingRaster(
        ref("direction raster"), ref("routing approval"), BASIS, GRID, directions, reviewed - open_edges
    )


def _evidence(*, open_edges: frozenset[InflowEdge] = frozenset()) -> tuple[RationalApproval, float | None]:
    result = delineate_basins(_routing(open_edges), NODES, (REACH,), control_cells=CELLS)
    inventory = result.network.screen(TRACE)
    (site,) = inventory.occurrences
    assert site.contact is ContactType.TRANSVERSE
    assert site.contributing_area is not None
    scope = FlowScope(site.key, ref("boundary case"), ref("storm"), BASIS.stage, BASIS.scenario, FRAME.ref)
    inputs = RationalInputs(scope, ref("runoff"), ref("IDF"), ref("travel time"), 0.5, 90, 1200, 1200)
    evidence = RationalApproval(
        ref("estimate"), ref("method"), ref("applicable"), ref("approved"), site, inputs, 0, 40_000
    )
    if open_edges:
        with pytest.raises(ValueError, match="complete, resolved upstream area"):
            estimate_rational_peak(evidence, inventory=inventory)
        return evidence, None
    peak = estimate_rational_peak(evidence, inventory=inventory)
    tailwater = Tailwater(scope, ref("downstream level"), FRAME.vertical_datum, 9.9)
    flow = catchment_design_flow(evidence, tailwater, (), inventory=inventory)
    assert flow.discharge_m3_s == peak
    return evidence, peak


def test_branching_nested_basins_and_rational_peak() -> None:
    """Count every disjoint contribution once and pass the exact approved site area to hydrology."""
    result = delineate_basins(_routing(), NODES, (REACH,), control_cells=CELLS)
    assert result.upstream_cells("upper") == ((0, 1), (0, 2), (0, 3), (0, 4), (1, 0))
    assert result.upstream_cells("site") == ((0, 1), (0, 2), (0, 3), (0, 4), (1, 0), (1, 1), (1, 2), (1, 3))
    assert len(result.upstream_cells("lower")) == 11
    assert result.cell_owners[(1, 0)] == "upper"
    assert result.cell_owners[(1, 1)] == "site"
    assert (1, 4) not in result.cell_owners
    assert tuple(len(node.supports) for node in result.network.nodes) == (5, 3, 3)
    assert tuple(result.network.area_at_control(node.node_id).total_area_m2 for node in NODES) == (
        25_000,
        40_000,
        55_000,
    )
    _, discharge = _evidence()
    assert discharge == 0.5


def test_unresolved_nodata_and_exterior_inflow_reach_downstream() -> None:
    """Retain mapped areas and propagate each unresolved source once."""
    edges = frozenset({((0, 0), (0, 1)), ((0, 0), (1, 1)), ((-1, 2), (0, 2))})
    evidence, discharge = _evidence(open_edges=edges)
    area = evidence.occurrence.contributing_area
    assert area is not None
    assert area.coverage is Coverage.PARTIAL
    assert area.known_area_m2 == 40_000
    assert area.total_area_m2 is None
    assert area.frontier_ids == ("raster-inflow/-1/2", "raster-inflow/0/0")
    assert discharge is None
    result = delineate_basins(
        _routing(),
        (replace(NODES[0], frontier_ids=("upstream survey gap",)), *NODES[1:]),
        (REACH,),
        control_cells=CELLS,
    )
    assert result.network.area_at_control("lower").frontier_ids == ("upstream survey gap",)


def test_affine_cell_area_uses_absolute_determinant() -> None:
    """Measure rotated, skew and reversed grid cells in square frame metres."""
    grid = RasterGrid(3, 5, (1000, -900), (80, 30), (-20, -70))
    nodes = tuple(replace(node, xy_m=(1160 - 20 * row, -840 - 70 * row)) for row, node in enumerate(NODES))
    reach = replace(REACH, vertices=tuple(node.xy_m for node in nodes))
    result = delineate_basins(replace(_routing(), grid=grid), nodes, (reach,), control_cells=CELLS)
    assert result.network.area_at_control("site").total_area_m2 == 40_000


def test_invalid_grid_ownership_and_unproven_graph() -> None:
    """Reject conflicts without producing a potentially misleading inventory."""
    with pytest.raises(ValueError, match="double counting"):
        delineate_basins(
            _routing(),
            (replace(NODES[0], supports=(AreaSupport("old area", 1),)), *NODES[1:]),
            (REACH,),
            control_cells=CELLS,
        )
    with pytest.raises(ValueError, match="observed raster cell centre"):
        delineate_basins(_routing(), NODES, (REACH,), control_cells={**CELLS, "site": (1, 3)})
    with pytest.raises(ValueError, match="catalogue routing"):
        delineate_basins(_routing(), NODES, (), control_cells=CELLS)
    routes = _directions()
    routes[(0, 2)] = (0, 1)
    with pytest.raises(ValueError, match="Cyclic"):
        delineate_basins(replace(_routing(), directions=routes), NODES, (REACH,), control_cells=CELLS)
    routes[(0, 2)] = (0, 4)
    with pytest.raises(ValueError, match="adjacent"):
        replace(_routing(), directions=routes)
    with pytest.raises(ValueError, match="unknown neighbour"):
        replace(_routing(), closed_inflow=frozenset({((1, 1), (1, 2))}))


def test_downstream_clipping_does_not_create_inflow_on_a_reviewed_boundary() -> None:
    """Preserve a closed upstream basin with a documented downstream exit."""
    routes = _directions()
    routes[(2, 2)] = (3, 2)
    result = delineate_basins(replace(_routing(), directions=routes), NODES, (REACH,), control_cells=CELLS)
    assert result.network.area_at_control("lower").total_area_m2 == 55_000
