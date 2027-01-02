"""Verify D8 to discharge, common road, construction envelope and reranking."""

from dataclasses import replace
from fractions import Fraction as F

import pytest
from corridor_control import FRAME, ROAD, ref
from test_barrel_works import RULE
from test_corridor_benchmark import NETWORK, SITES
from test_crossing_search import APPROVAL, BOUNDARY, INPUTS, SUB

from alignment_checker.barrel_works import BarrelEnvelope, CoverSurface, Headwall, LevelSegment, Trench, WorksGeometry
from alignment_checker.basins import RoutingRaster, delineate_basins
from alignment_checker.corridor_crossings import Independence, Site, search_corridor
from alignment_checker.covered_corridor import CoveredCorridor, CoverRequirement, assess_cover
from alignment_checker.crossing_search import CrossingTrial
from alignment_checker.design_flows import Tailwater, catchment_design_flow
from alignment_checker.terrain import Cell, RasterGrid
from alignment_checker.waterways import AlignmentTrace, CrossingInventory


def inputs() -> tuple[CrossingInventory, Independence]:
    """Route 320 complete 250 m² cells to each road crossing."""
    grid = RasterGrid(321, 2, (25, 1595), (50, 0), (0, -5))
    directions: dict[Cell, Cell | None] = {
        (r, c): (r + 1, c) if r < 320 else None for r in range(321) for c in range(2)
    }
    closed = frozenset(
        (source, (r, c))
        for r, c in directions
        for i in (-1, 0, 1)
        for j in (-1, 0, 1)
        if (source := (r + i, c + j)) not in directions
    )
    basis = replace(NETWORK.basis, ref=ref("grid network"))
    raster = RoutingRaster(ref("d8"), ref("boundary review"), basis, grid, directions, closed)
    nodes = tuple(replace(n, supports=()) for n in NETWORK.nodes)
    network = delineate_basins(
        raster,
        nodes,
        NETWORK.reaches,
        control_cells={f"{x}-{i}": (318 + i, j) for j, x in enumerate((25, 75)) for i in range(3)},
    ).network
    inventory = network.screen(AlignmentTrace(ROAD, FRAME, ((0, 0), (100, 0)), (0, 100)))
    sites: list[Site] = []
    for i, (site, c) in enumerate(zip(SITES, inventory.occurrences, strict=True)):
        assert c.contributing_area is not None
        assert c.contributing_area.total_area_m2 == 80000
        scope = replace(BOUNDARY, crossing=c.key)
        approval = replace(
            APPROVAL,
            source=ref(f"flow-{i}"),
            approval=ref(f"approval-{i}"),
            occurrence=c,
            inputs=replace(INPUTS, scope=scope),
        )
        flow = catchment_design_flow(
            approval, Tailwater(scope, ref("tailwater"), FRAME.vertical_datum, 9.9), (SUB,), inventory=inventory
        )
        assert flow.discharge_m3_s == 1.25
        sites.append(
            replace(
                site, study=replace(site.study, ref=ref(f"routed-{i}"), inventory=inventory, crossing=c, flows=(flow,))
            )
        )
    return inventory, Independence(ref("review"), ref("routed"), tuple(sites))


def evidence(t: CrossingTrial) -> WorksGeometry:
    """Use a flat platform over the middle four metres of each barrel."""
    geo = t.geometry
    length = geo.length_m
    a, b = length / 2 - 2, length / 2 + 2
    z = t.choice.grade.z_start_m
    wall = Headwall(2, 1.5, 0.25, 0.25)
    key = t.installation.option.ref
    return WorksGeometry(
        ref(key.entity_id + "/geometry"),
        geo.ref,
        key,
        t.installation.item.ref,
        geo.stage,
        geo.frame,
        geo.datum,
        BarrelEnvelope(0.125, 0),
        CoverSurface(t.choice.profile, a, b, (LevelSegment(a, b, z, z),)),
        wall,
        wall,
        Trench(ref("ground"), 2, 0.25, (LevelSegment(0, length, 10, 10),)),
    )


def test_rerank() -> None:
    """The first adequately covered pipe pair is absent from the earlier frontier."""
    inv, approval = inputs()
    pre = search_corridor(approval.sites, inventory=inv, ref=approval.corridor, independence=approval, max_trials=20)
    works = tuple(evidence(t) for s in pre.sites for t in s.trials)

    def check(rows: tuple[WorksGeometry, ...]) -> CoveredCorridor:
        return assess_cover(
            ref=ref("checked"),
            inventory=inv,
            approval=approval,
            requirements=tuple(CoverRequirement(c.key, RULE) for c in inv.occurrences),
            works=rows,
            max_trials=20,
        )

    result = check(works)
    assert result.complete
    assert len(result.frontier) == 1
    assert set(result.frontier).isdisjoint(pre.frontier)
    winner = next(t for t in pre.trials if t.evidence.candidate in result.frontier)
    assert winner.evidence.values[0].low == 4050
    assert winner.evidence.values[1].low == 1000
    assert all(t.installation.item.shape == "pipe" for t in winner.sites)
    for report in result.works:
        assert report.geometry.trench is not None
        length = F(report.geometry.trench.existing_surface[0].end_m)
        assert report.gross_trench_m3 == length * F(7, 8)
        assert not report.diagnostics
    partial = check(works[10:])
    assert not partial.complete
    assert not partial.frontier
    with pytest.raises(ValueError, match="Repeated"):
        check((*works, works[0]))
    with pytest.raises(ValueError, match="Unused"):
        check((*works[1:], replace(works[0], option=ref("foreign"))))


def test_requirements() -> None:
    """Reject a stale rule definition before any site evidence is supplied."""
    inventory, approval = inputs()
    requirements = tuple(CoverRequirement(c.key, RULE) for c in inventory.occurrences)
    for rules, reason in (
        (requirements[::-1], "ordered"),
        ((requirements[0], replace(requirements[1], criterion=replace(RULE, limit=0.75))), "Conflicting"),
        (tuple(replace(r, criterion=replace(RULE, limit=-1)) for r in requirements), "minimum"),
    ):
        with pytest.raises(ValueError, match=reason):
            assess_cover(
                ref=ref("checked"), inventory=inventory, approval=approval, requirements=rules, works=(), max_trials=20
            )
