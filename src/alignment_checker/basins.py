"""Delineate crossing catchments from a reviewed single-flow routing raster."""

from collections import defaultdict, deque
from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction
from itertools import pairwise
from types import MappingProxyType

from alignment_checker.contracts import RevisionRef
from alignment_checker.terrain import XY, Cell, RasterGrid
from alignment_checker.waterways import AreaSupport, DrainageBasis, DrainageNetwork, DrainageNode, DrainageReach

type InflowEdge = tuple[Cell, Cell]

_NEIGHBOURS = tuple((dr, dc) for dr in (-1, 0, 1) for dc in (-1, 0, 1) if (dr, dc) != (0, 0))


def _check_cell(cell: Cell) -> None:
    if type(cell) is not tuple or len(cell) != 2 or any(type(index) is not int for index in cell):
        raise TypeError("Expected a cell as two built-in integer indices (row, column)")


def _adjacent(source: Cell, target: Cell) -> bool:
    return max(abs(source[0] - target[0]), abs(source[1] - target[1])) == 1


@dataclass(frozen=True, slots=True)
class RoutingRaster:
    """Approved D8 directions and assessed boundary links in the basis frame.

    Each known cell maps to one neighbouring destination or to None for a
    documented terminal. Omitted cells are NoData. Adjacent destinations can
    fall outside the raster. Each closed inflow edge identifies an unknown
    source and known target where review ruled out inflow. The approval pins
    this source, grid, boundary evidence and drainage basis.
    """

    ref: RevisionRef
    approval: RevisionRef
    basis: DrainageBasis
    grid: RasterGrid
    directions: Mapping[Cell, Cell | None]
    closed_inflow: frozenset[InflowEdge]

    def __post_init__(self) -> None:
        """Validate project provenance and freeze the reviewed directions."""
        if type(self.basis) is not DrainageBasis or type(self.grid) is not RasterGrid:
            raise TypeError("Expected a drainage basis and raster grid")
        for ref in (self.ref, self.approval):
            if type(ref) is not RevisionRef or ref.project_id != self.basis.ref.project_id:
                raise ValueError("Raster routing and approval must pin revisions in the drainage project")
        directions = dict(self.directions)
        if not directions:
            raise ValueError("Expected at least one observed routing cell")
        for source, target in directions.items():
            _check_cell(source)
            if not (0 <= source[0] < self.grid.rows and 0 <= source[1] < self.grid.columns):
                raise ValueError("Observed routing cell is outside the raster grid")
            if target is not None:
                _check_cell(target)
                if not _adjacent(source, target):
                    raise ValueError("A D8 direction must identify an adjacent destination")
        if type(self.closed_inflow) is not frozenset:
            raise TypeError("Expected a frozenset of reviewed closed inflow edges")
        for edge in self.closed_inflow:
            if type(edge) is not tuple or len(edge) != 2:
                raise TypeError("Expected a reviewed edge as an ordered pair of cells")
            source, target = edge
            _check_cell(source)
            _check_cell(target)
            if source in directions or target not in directions or not _adjacent(source, target):
                raise ValueError("A closed inflow edge must run from an unknown neighbour to an observed cell")
        object.__setattr__(self, "directions", MappingProxyType(directions))


@dataclass(frozen=True, slots=True)
class BasinDelineation:
    """Reviewed raster, derived network and first downstream control of each routed cell."""

    routing: RoutingRaster
    network: DrainageNetwork
    control_cells: Mapping[str, Cell]
    cell_owners: Mapping[Cell, str]

    def upstream_cells(self, control: str) -> tuple[Cell, ...]:
        """Return mapped contributory cells in row-major order, including the outlet."""
        directions = self.routing.directions
        cells = [self.control_cells[control]]
        for row, col in cells:
            for dr, dc in _NEIGHBOURS:
                neighbour = row + dr, col + dc
                if directions.get(neighbour) == (row, col):
                    cells.append(neighbour)
        return tuple(sorted(cells))


def _cell_centre(grid: RasterGrid, cell: Cell) -> XY:
    row, col = cell
    x, y = (
        float(Fraction(origin) + col * Fraction(column_step) + row * Fraction(row_step))
        for origin, column_step, row_step in zip(grid.origin_m, grid.column_step_m, grid.row_step_m, strict=True)
    )
    return x, y


def _cell_area(grid: RasterGrid) -> float:
    a, c = map(Fraction, grid.column_step_m)
    b, d = map(Fraction, grid.row_step_m)
    try:
        area = float(abs(a * d - b * c))
    except OverflowError as exc:
        raise ValueError("Grid cell area exceeds the finite floating-point range") from exc
    if area == 0:
        raise ValueError("Grid cell area is below the positive floating-point range")
    return area


def delineate_basins(
    routing: RoutingRaster,
    nodes: tuple[DrainageNode, ...],
    reaches: tuple[DrainageReach, ...],
    *,
    control_cells: Mapping[str, Cell],
) -> BasinDelineation:
    """Add disjoint grid-cell supports to a pinned stream catalogue.

    Parameters
    ----------
    routing : RoutingRaster
        Reviewed raster, including the new graph basis. Grid cell area is the
        absolute affine determinant in square frame metres.
    nodes, reaches : tuple
        Stream geometry and controls. Controls may carry pre-existing frontier
        IDs. Each control must occupy a distinct observed cell centre. Supply
        area-free nodes to avoid double counting with other mapping sources.
    control_cells : Mapping[str, Cell]
        Independently resolved control-to-cell correspondence. Raster and
        stream must agree on the next control downstream of every control.

    Returns
    -------
    BasinDelineation
        Derived network suitable for independent crossing screening. Open
        inflow edges propagate through the network as unresolved frontiers.

    Raises
    ------
    ValueError
        If cells, coordinates, routing topology or area ownership conflict.
    """
    if type(routing) is not RoutingRaster or type(nodes) is not tuple or type(reaches) is not tuple:
        raise TypeError("Expected an immutable routing raster, nodes and reaches")
    bindings = dict(control_cells)
    ids = {node.node_id for node in nodes}
    if not ids or len(ids) != len(nodes) or ids != bindings.keys():
        raise ValueError("Every distinct drainage control must have one cell binding")
    by_cell: dict[Cell, str] = {}
    positions: set[XY] = set()
    directions = routing.directions
    for node in nodes:
        if node.supports:
            raise ValueError("Remove existing area supports before delineation to avoid double counting")
        cell = bindings[node.node_id]
        _check_cell(cell)
        if cell not in directions or node.xy_m != _cell_centre(routing.grid, cell):
            raise ValueError("Every control must match its observed raster cell centre exactly")
        if cell in by_cell or node.xy_m in positions:
            raise ValueError("Each raster control must have a distinct cell and XY location")
        by_cell[cell] = node.node_id
        positions.add(node.xy_m)

    expected: dict[str, str] = {}
    for reach in reaches:
        for (_, upstream), (_, downstream) in pairwise(reach.controls):
            if upstream in expected or upstream not in ids or downstream not in ids:
                raise ValueError("Expected single-flow reaches with registered controls")
            expected[upstream] = downstream

    queue: deque[Cell] = deque(cell for cell, target in directions.items() if target not in directions)
    owners: dict[Cell, str] = {}
    visited = 0
    while queue:
        cell = queue.popleft()
        visited += 1
        target = directions[cell]
        next_control = owners.get(target) if target is not None else None
        owner = by_cell.get(cell)
        if owner is not None:
            if next_control != expected.get(owner):
                raise ValueError(f"Raster directions do not establish the catalogue routing at control {owner}")
        elif next_control is not None:
            owner = next_control
        if owner is not None:
            owners[cell] = owner
        row, col = cell
        for dr, dc in _NEIGHBOURS:
            neighbour = row + dr, col + dc
            if directions.get(neighbour) == cell:
                queue.append(neighbour)
    if visited != len(directions):
        raise ValueError("Cyclic raster routing is unsupported")

    cell_area = _cell_area(routing.grid)
    supports: dict[str, list[AreaSupport]] = defaultdict(list)
    frontiers = {node.node_id: set(node.frontier_ids) for node in nodes}
    for cell in sorted(owners):
        row, col = cell
        owner = owners[cell]
        supports[owner].append(AreaSupport(f"raster-cell/{row}/{col}", cell_area))
        for dr, dc in _NEIGHBOURS:
            source = row + dr, col + dc
            if source not in directions and (source, cell) not in routing.closed_inflow:
                frontiers[owner].add(f"raster-inflow/{source[0]}/{source[1]}")
    updated = tuple(
        DrainageNode(node.node_id, node.xy_m, tuple(supports[node.node_id]), tuple(sorted(frontiers[node.node_id])))
        for node in nodes
    )
    network = DrainageNetwork(routing.basis, updated, reaches)
    return BasinDelineation(routing, network, MappingProxyType(bindings), MappingProxyType(owners))
