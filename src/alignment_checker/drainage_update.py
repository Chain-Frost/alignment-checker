"""Rebuild the complete drainage inventory after alignment or routing changes."""

from dataclasses import dataclass

from alignment_checker.basins import BasinDelineation, RoutingRaster, delineate_basins
from alignment_checker.formation import Coverage
from alignment_checker.terrain import Cell
from alignment_checker.waterways import (
    AlignmentTrace,
    ContactType,
    CrossingInventory,
    CrossingKey,
    CrossingOccurrence,
    DrainageNode,
    DrainageReach,
)


@dataclass(frozen=True, slots=True)
class DrainageInputs:
    """One trace and its independently reviewed drainage data."""

    trace: AlignmentTrace
    routing: RoutingRaster
    nodes: tuple[DrainageNode, ...]
    reaches: tuple[DrainageReach, ...]
    controls: tuple[tuple[str, Cell], ...]

    def delineate(self) -> BasinDelineation:
        """Check the ordered control entries before constructing the accumulation graph."""
        if type(self.controls) is not tuple or len(dict(self.controls)) != len(self.controls):
            raise ValueError("Require distinct control assignments")
        return delineate_basins(self.routing, self.nodes, self.reaches, control_cells=dict(self.controls))


@dataclass(frozen=True, slots=True)
class ReachChange:
    """Retain all old and current contacts without matching repeated crossing ordinals."""

    reach_id: str
    before: tuple[CrossingOccurrence, ...]
    after: tuple[CrossingOccurrence, ...]


@dataclass(frozen=True, slots=True)
class DrainageUpdate:
    """Evidence for two screens, including outstanding crossing-specific work."""

    previous: CrossingInventory
    current: CrossingInventory
    basins: BasinDelineation
    changes: tuple[ReachChange, ...]
    retired: tuple[CrossingKey, ...]
    reassess: tuple[CrossingKey, ...]
    unresolved: tuple[CrossingKey, ...]

    @property
    def areas_complete(self) -> bool:
        """Report current upstream evidence only. Flow and hydraulic checks remain separate."""
        return self.current.coverage is Coverage.COMPLETE and not self.unresolved


def _groups(inventory: CrossingInventory) -> dict[str, list[CrossingOccurrence]]:
    groups: dict[str, list[CrossingOccurrence]] = {}
    for c in inventory.occurrences:
        groups.setdefault(c.key.reach.entity_id, []).append(c)
    return groups


def rescreen_drainage(previous: DrainageInputs, current: DrainageInputs) -> DrainageUpdate:
    """Recompute every contact and its mapped upstream area for the revised road.

    Parameters
    ----------
    previous, current
        Reviewed trace and graph inputs. Use a new trace revision after any
        alignment edit and a fresh graph revision for changed basin inputs.

    Returns
    -------
    DrainageUpdate
        Full replacement inventory and old and new occurrence keys for
        invalidating case evidence. No hydraulic results are copied.
    """
    a, b = previous.trace, current.trace
    if a.frame != b.frame:
        raise ValueError("Compare in one common frame")
    if a.ref == b.ref and a != b:
        raise ValueError("A changed trace requires a new revision")
    old, new = previous.routing, current.routing
    if old.ref == new.ref and (old.basis, old.grid, old.directions, old.closed_inflow) != (
        new.basis,
        new.grid,
        new.directions,
        new.closed_inflow,
    ):
        raise ValueError("A changed direction raster requires a new revision")
    if old.approval == new.approval and old.ref != new.ref:
        raise ValueError("Changed routing requires fresh approval")
    if old.basis.ref == new.basis.ref and (old, previous.nodes, previous.reaches, previous.controls) != (
        new,
        current.nodes,
        current.reaches,
        current.controls,
    ):
        raise ValueError("Changed drainage inputs require a new graph revision")
    known = {r.ref: r for r in previous.reaches}
    if any(r.ref in known and r != known[r.ref] for r in current.reaches):
        raise ValueError("Changed stream geometry requires a new reach revision")
    initial = previous.delineate()
    basins = initial if old.basis.ref == new.basis.ref else current.delineate()
    before = initial.network.screen(a)
    after = basins.network.screen(b)
    first, last = _groups(before), _groups(after)
    changes = tuple(
        ReachChange(k, tuple(first.get(k, ())), tuple(last.get(k, ())))
        for k in sorted(first.keys() | last.keys())
        if first.get(k) != last.get(k)
    )
    unresolved = tuple(
        c.key
        for c in after.occurrences
        if c.contact is not ContactType.TRANSVERSE
        or c.contributing_area is None
        or not c.contributing_area.position_resolved
        or c.contributing_area.total_area_m2 is None
    )
    changed = (a.ref, old.basis.ref) != (b.ref, new.basis.ref)
    return DrainageUpdate(
        before,
        after,
        basins,
        changes,
        tuple(c.key for c in before.occurrences) if changed else (),
        tuple(c.key for c in after.occurrences) if changed else (),
        unresolved,
    )
