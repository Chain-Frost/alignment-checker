"""Controls on approved routed areas after moving the crossing or divide."""

from dataclasses import replace

import pytest
from corridor_control import ref
from test_basins import CELLS, NODES, REACH, TRACE, _routing  # pyright: ignore[reportPrivateUsage]

from alignment_checker.drainage_update import DrainageInputs, rescreen_drainage
from alignment_checker.waterways import AlignmentTrace

BASE = DrainageInputs(TRACE, _routing(), NODES, (REACH,), tuple(CELLS.items()))


def moved(y: float) -> DrainageInputs:
    """Use a parallel 200 m reach."""
    return replace(BASE, trace=AlignmentTrace(ref("shifted"), TRACE.frame, ((100, y), (300, y)), (0, 200)))


def test_move() -> None:
    """Never transfer a design case to an earlier ordinal at another outlet."""
    same = rescreen_drainage(BASE, BASE)
    assert not same.changes
    assert not same.reassess
    a = rescreen_drainage(BASE, moved(-25))
    assert not a.areas_complete
    assert a.retired == (same.current.occurrences[0].key,)
    assert a.unresolved == a.reassess
    assert len(a.changes) == 1
    old = a.previous.occurrences[0].contributing_area
    new = a.current.occurrences[0].contributing_area
    assert old is not None
    assert new is not None
    assert old.total_area_m2 == 40000
    assert new.known_area_m2 == 25000
    assert new.total_area_m2 is None
    clear = rescreen_drainage(BASE, moved(20))
    assert clear.areas_complete
    assert not clear.current.occurrences
    assert not clear.changes[0].after
    assert rescreen_drainage(moved(20), BASE).reassess == a.retired


def test_reroute() -> None:
    """A changed upstream direction affects even a stationary crossing."""
    old = BASE.routing
    updated = replace(
        old,
        ref=ref("new raster"),
        approval=ref("fresh"),
        basis=replace(old.basis, ref=ref("new graph")),
        directions={**old.directions, (0, 4): None},
    )
    u = rescreen_drainage(BASE, replace(BASE, routing=updated))
    area = u.current.occurrences[0].contributing_area
    assert area is not None
    assert area.total_area_m2 == 35000
    assert len(u.basins.upstream_cells("site")) == 7
    assert u.areas_complete
    assert len(u.reassess) == 1
    for field, reason in (("ref", "raster"), ("approval", "approval"), ("basis", "graph")):
        with pytest.raises(ValueError, match=reason):
            rescreen_drainage(BASE, replace(BASE, routing=replace(updated, **{field: getattr(old, field)})))
    with pytest.raises(ValueError, match="trace"):
        rescreen_drainage(BASE, replace(BASE, trace=replace(moved(-10).trace, ref=TRACE.ref)))
    bad = replace(BASE, controls=(*BASE.controls, BASE.controls[0]))
    with pytest.raises(ValueError, match="distinct"):
        rescreen_drainage(bad, bad)


def test_repeated() -> None:
    """Keep all hits on a reach when an edit creates an additional contact."""
    trace = AlignmentTrace(
        ref("return"), TRACE.frame, ((100, -50), (300, -50), (300, -80), (100, -80)), (0, 200, 230, 430)
    )
    update = rescreen_drainage(BASE, replace(BASE, trace=trace))
    assert len(update.changes[0].after) == 2
    assert len(update.reassess) == 2
    assert len(update.unresolved) == 1


def test_changed_basis() -> None:
    """Identical flow directions cannot carry old approval to a new terrain."""
    old = BASE.routing
    basis = replace(old.basis, ref=ref("new graph"), terrain=ref("survey"), conditioning=ref("reconditioned"))
    routing = replace(old, basis=basis)
    with pytest.raises(ValueError, match="raster"):
        rescreen_drainage(BASE, replace(BASE, routing=routing))
    routing = replace(routing, ref=ref("reissued"))
    with pytest.raises(ValueError, match="approval"):
        rescreen_drainage(BASE, replace(BASE, routing=routing))
    revised = rescreen_drainage(BASE, replace(BASE, routing=replace(routing, approval=ref("review"))))
    assert revised.areas_complete
    assert len(revised.reassess) == 1
