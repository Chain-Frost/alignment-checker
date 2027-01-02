"""Analytic checks for cover, disjoint concrete prisms and gross trench excavation."""

from dataclasses import replace
from fractions import Fraction
from math import inf, nextafter, pi

import pytest
from corridor_control import ref
from test_culvert_catalogue import BOOK, BOX, PIPE
from test_culvert_geometry import POLICY, _geometry, _inventory  # pyright: ignore[reportPrivateUsage]
from test_survey_daylight import MESH

from alignment_checker.barrel_works import (
    BarrelEnvelope,
    CoverSurface,
    Headwall,
    LevelSegment,
    Trench,
    WorksGeometry,
    screen_barrel_works,
)
from alignment_checker.contracts import RuleStatus
from alignment_checker.criteria import Bound, Criterion, Severity, Source
from alignment_checker.culvert_catalogue import Installation, StockItem, generate_installations
from alignment_checker.culvert_geometry import CulvertGeometry

TWIN_BOX = replace(BOX, span_mm=1500, rise_mm=1000, count=2)
SINGLE_PIPE = replace(PIPE, span_mm=1000, rise_mm=1000)
RULE = Criterion(
    ref("cover requirement"),
    Source("synthetic authority", "works basis", "1", "1", "control", "approved"),
    "road",
    "barrel.cover",
    "m",
    Bound.MINIMUM,
    0.5,
    Severity.HARD,
)


def _case(item: StockItem = TWIN_BOX) -> tuple[CulvertGeometry, Installation, WorksGeometry]:
    inventory = _inventory(skew=0)
    (crossing,) = inventory.occurrences
    site = _geometry(MESH, crossing=crossing, inventory=inventory, skew=0, policy=POLICY, levels=())
    (installation,) = generate_installations(
        site.to_crossing_levels(),
        (item,),
        layout=ref("layout"),
        stage=site.stage,
        book=replace(BOOK, rates=tuple(replace(rate, stage=site.stage) for rate in BOOK.rates)),
        length_m=site.length_m,
        inlet_invert_m=site.inlet_invert_m,
        outlet_invert_m=site.outlet_invert_m,
    )
    wall = Headwall(4, 2, 0.5, 0.25)
    works = WorksGeometry(
        ref("structural geometry"),
        site.ref,
        installation.option.ref,
        item.ref,
        site.stage,
        site.frame,
        site.datum,
        BarrelEnvelope(0.125, 0.25 if item.count > 1 else 0),
        CoverSurface(ref("cover survey"), 1, 7, (LevelSegment(1, 4, 12, 11.4375), LevelSegment(4, 7, 12, 12))),
        wall,
        replace(wall, thickness_m=0.25),
        Trench(ref("existing survey"), 4, 0.25, (LevelSegment(0, 8, 8.625, 10.5),)),
    )
    return site, installation, works


def test_twin_box_analytic() -> None:
    """Include both outer walls, report the lower seam, and clip a triangular cut."""
    site, installation, works = _case()
    cost = installation.cost
    result = screen_barrel_works(site, installation, works, minimum_cover=RULE)
    assert (site.length_m, site.inlet_invert_m, site.outlet_invert_m) == (8, 9.875, 9.75)
    assert result.cover.minimum_m == Fraction(1, 2)
    assert result.cover.at_m == 4
    assert result.cover.margin_m == 0
    assert result.cover.status is RuleStatus.PASS
    assert result.envelope_width_m == Fraction(15, 4)
    assert result.barrel_concrete_m3 == 11
    assert result.inlet_wall_concrete_m3 == 2.5
    assert result.outlet_wall_concrete_m3 == 1.25
    assert result.gross_trench_m3 == 8
    assert not result.diagnostics
    assert cost is not None
    assert installation.cost == cost
    assert len(installation.pricing.plan.charges) == 2


def test_pipe_and_threshold() -> None:
    """Annular area counts once and the inclusive cover threshold has no tolerance."""
    site, installation, works = _case(SINGLE_PIPE)
    result = screen_barrel_works(site, installation, works, minimum_cover=replace(RULE, limit=nextafter(0.5, inf)))
    assert result.cover.status is RuleStatus.FAIL
    assert result.cover.margin_m == Fraction(0.5) - Fraction(nextafter(0.5, inf))
    assert result.envelope_width_m == Fraction(5, 4)
    assert result.barrel_concrete_m3 == pytest.approx(1.125 * pi, rel=0, abs=1e-12)
    assert result.inlet_wall_concrete_m3 == pytest.approx(4 - pi / 8, rel=0, abs=1e-12)
    unapproved = replace(RULE, source=replace(RULE.source, approval=None))
    assert (
        screen_barrel_works(site, installation, works, minimum_cover=unapproved).cover.status is RuleStatus.UNVERIFIED
    )


def test_incomplete_evidence() -> None:
    """Withhold affected outputs while preserving independent known quantities."""
    site, installation, works = _case()
    assert works.cover is not None
    assert works.trench is not None
    partial = replace(
        works,
        cover=replace(works.cover, segments=(works.cover.segments[0], LevelSegment(5, 7, 12, 12))),
        inlet_wall=None,
        trench=replace(works.trench, existing_surface=(LevelSegment(0, 6, 10, 11),)),
    )
    result = screen_barrel_works(site, installation, partial, minimum_cover=RULE)
    assert result.cover.status is RuleStatus.UNVERIFIED
    assert result.cover.minimum_m is None
    assert result.inlet_wall_concrete_m3 is None
    assert result.outlet_wall_concrete_m3 == 1.25
    assert result.gross_trench_m3 is None
    assert result.diagnostics == ("INCOMPLETE_COVER_SURFACE", "MISSING_INLET_HEADWALL", "INCOMPLETE_TRENCH_SURFACE")
    no_envelope = screen_barrel_works(site, installation, replace(works, envelope=None), minimum_cover=RULE)
    assert no_envelope.cover.status is RuleStatus.UNVERIFIED
    assert no_envelope.barrel_concrete_m3 is None
    assert no_envelope.diagnostics == ("MISSING_EXTERNAL_ENVELOPE",)


def test_binding_and_malformed_geometry() -> None:
    """Reject foreign, stale, overlapping and physically incompatible geometry."""
    site, installation, works = _case()
    assert works.cover is not None
    assert works.trench is not None
    assert works.inlet_wall is not None
    for invalid in (
        replace(works, stage=ref("different stage")),
        replace(works, stock=ref("different stock")),
        replace(works, frame=ref("different frame")),
        replace(works, datum="different datum"),
    ):
        with pytest.raises(ValueError, match="bind"):
            screen_barrel_works(site, installation, invalid)
    with pytest.raises(ValueError, match="Hydraulic barrel"):
        screen_barrel_works(replace(site, length_m=9), installation, works)
    with pytest.raises(ValueError, match="Headwall"):
        screen_barrel_works(site, installation, replace(works, inlet_wall=replace(works.inlet_wall, width_m=3)))
    with pytest.raises(ValueError, match="Trench"):
        screen_barrel_works(site, installation, replace(works, trench=replace(works.trench, below_invert_m=0)))
    overlap = replace(works.cover, segments=(works.cover.segments[0], LevelSegment(3, 7, 12, 12)))
    with pytest.raises(ValueError, match="without overlap"):
        screen_barrel_works(site, installation, replace(works, cover=overlap))
    with pytest.raises(ValueError, match="finite"):
        screen_barrel_works(site, installation, replace(works, envelope=BarrelEnvelope(inf, 0)))

    plan = installation.pricing.plan
    new_stage = ref("unmatched installation stage")
    charges = tuple(replace(charge, key=replace(charge.key, stage=new_stage)) for charge in plan.charges)
    pricing = replace(installation.pricing, plan=replace(plan, charges=charges))
    with pytest.raises(ValueError, match="stage does not match"):
        screen_barrel_works(site, replace(installation, pricing=pricing), works)
