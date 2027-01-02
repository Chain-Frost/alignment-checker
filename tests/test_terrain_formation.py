"""Analytic controls for resolving formation reaches directly from terrain."""

from dataclasses import replace

import numpy as np
import pytest
from corridor_control import ASSET, FRAME, model_for, ref, round_trip

from alignment_checker import terrain_formation
from alignment_checker.contracts import RuleStatus
from alignment_checker.formation import HeightCondition, StationSpan
from alignment_checker.geometry import Approach
from alignment_checker.horizontal import HorizontalElement, HorizontalKind
from alignment_checker.incremental import Consumer, recalculate
from alignment_checker.review import Patch, Terrain
from alignment_checker.terrain import RasterGrid, RasterQuery, RasterSource, RasterSurface, RasterTile, SurfaceSample
from alignment_checker.terrain_formation import FormationPlan, resolve_reaches
from alignment_checker.vertical import GradeLine

VOLUME_TOLERANCE_M3 = 1e-9


def _surface(name: str, spacing: int, level: float, *, missing_offset_m: int | None = None) -> RasterSurface:
    shape = (20 // spacing + 1, 100 // spacing + 1)
    grid = RasterGrid(*shape, (0, -10), (spacing, 0), (0, spacing))
    mask = np.ones(shape, dtype=np.bool_)
    if missing_offset_m is not None:
        mask[(missing_offset_m + 10) // spacing, :] = False
    source = RasterSource(ref(name), "existing ground", "baseline", "preconstruction", "analytic plane", "synthetic")
    tile = RasterTile(ref(f"{name}-tile"), 0, 0, np.full(shape, level, dtype=np.float64), mask)
    return RasterSurface(source, FRAME, grid, (tile,))


def _plan() -> FormationPlan:
    return FormationPlan(
        model=model_for(),
        asset=ASSET,
        zone_context=ref("zones"),
        owner_namespace=ref("earthworks"),
        sampling_method=ref("raster-sampling"),
        start_m=30,
        end_m=60,
        sample_stations_m=(),
        offsets_m=(-8, -4, 4, 8),
        crossfall=0,
        max_candidates=4,
        area_tolerance_m2=1e-12,
    )


def test_automatic_boundaries_and_one_sided_assignments() -> None:
    """Resolve adjacent patches and independent geometric and treatment partitions."""
    geometry = round_trip().geometry
    horizontal = (
        HorizontalElement("start", HorizontalKind.TANGENT, 0, 42, 0, 0, 0),
        HorizontalElement("end", HorizontalKind.TANGENT, 42, 58, 42, 0, 0),
    )
    vertical = (GradeLine("start", 0, 47, 11, 0), GradeLine("end", 47, 100, 11, 0))
    geometry = replace(
        geometry, plan=replace(geometry.plan, elements=horizontal), profile=replace(geometry.profile, elements=vertical)
    )
    plan = _plan()
    rules = tuple(
        rule
        for base in plan.model.rules
        for rule in (
            replace(base, stations=StationSpan(0, 52, False)),
            replace(base, ref=ref(f"{base.side.value}-after"), stations=StationSpan(52, 100, True)),
        )
    )
    plan = replace(plan, model=replace(plan.model, rules=rules), sample_stations_m=(34, 43, 50, 52, 56))
    regional = _surface("regional", 4, 10)
    first = _surface("first", 2, 10.5)
    second = _surface("second", 1, 10.75)
    terrain = Terrain(regional, (Patch(39, 45, first), Patch(45, 55, second)))
    reaches = resolve_reaches(geometry, terrain, plan)
    assert tuple(tuple(s.request.location.s_m for s in r.sections) for r in reaches) == (
        (30, 34, 39),
        (39, 42),
        (42, 43, 45),
        (45, 47),
        (47, 50, 52),
        (52, 55),
        (55, 56, 60),
    )
    references = (regional, first, first, second, second, second, regional)
    for reach, expected in zip(reaches, references, strict=True):
        assert all(section.request.terrain == expected.source.ref for section in reach.sections)
        assert reach.sections[0].terrain.sample.query.approach is Approach.FROM_HIGHER_S
        assert reach.sections[-1].terrain.sample.query.approach is Approach.FROM_LOWER_S
    assert reaches[2].sections[-1].terrain.elevation(0) == 10.5
    assert reaches[3].sections[0].terrain.elevation(0) == 10.75
    assert resolve_reaches(geometry, terrain, replace(plan, offsets_m=(-8, -4, 0, 4, 8))) == reaches
    assert reaches[1].sections[-1].terrain.sample.plan_element_id == "start"
    assert reaches[2].sections[0].terrain.sample.plan_element_id == "end"
    assert reaches[3].sections[-1].terrain.sample.profile_element_id == "start"
    assert reaches[4].sections[0].terrain.sample.profile_element_id == "end"
    result = recalculate(geometry, reaches, start_m=plan.start_m, end_m=plan.end_m)
    assert result.volumes is not None
    fill = tuple(volume for volume in result.volumes if volume.key.condition is HeightCondition.FILL)
    # 14 m, 6 m and 10 m prisms, with areas h(4 + 2h) for h = 1, 0.5 and 0.25 m.
    assert {volume.key.layer: volume.volume_m3 for volume in fill} == pytest.approx(
        {False: 110.25, True: 30}, abs=VOLUME_TOLERANCE_M3, rel=0
    )


def test_local_reassessment_preserves_owner_and_untouched_traces() -> None:
    """A revision in a fixed ownership strip only changes that strip and its consumers."""
    geometry = round_trip().geometry
    plan = replace(_plan(), split_stations_m=(40, 50))
    regional = Terrain(_surface("regional", 4, 10))
    initial = resolve_reaches(geometry, regional, plan)
    dependencies = (Consumer("survey reach", (initial[1].owner,)), Consumer("adjacent reach", (initial[0].owner,)))
    baseline = recalculate(geometry, initial, start_m=30, end_m=60, consumers=dependencies)
    adopted = regional.refine(Patch(40, 50, _surface("survey", 1, 10.5)))
    revised = resolve_reaches(geometry, adopted, plan)
    assert revised == resolve_reaches(geometry, adopted, plan)
    assert tuple(reach.owner for reach in revised) == tuple(reach.owner for reach in initial)
    assert initial[0] == revised[0]
    assert initial[2] == revised[2]
    assert revised[1].sections[0].trace_ref.entity_id == initial[1].sections[0].trace_ref.entity_id
    assert revised[1].sections[0].trace_ref != initial[1].sections[0].trace_ref
    assert revised[1].envelope != initial[1].envelope

    selective = recalculate(geometry, revised, start_m=30, end_m=60, previous=baseline, consumers=dependencies)
    full = recalculate(geometry, revised, start_m=30, end_m=60, consumers=dependencies)
    assert selective.assessments == full.assessments
    assert selective.volumes == full.volumes
    assert selective.recomputed == (revised[1].owner,)
    assert selective.reused == (revised[0].owner, revised[2].owner)
    assert selective.removed == ()
    assert selective.affected == ("survey reach",)

    missing = resolve_reaches(
        geometry, adopted.refine(Patch(40, 50, _surface("missing", 1, 10.5, missing_offset_m=1))), plan
    )
    assert all(section.terrain.elevation(1) is None for section in missing[1].sections)
    assert all(section.terrain.elevation(0) == 10.5 for section in missing[1].sections)
    assert all(section.terrain.elevation(4) == 10.5 for section in missing[1].sections)
    failed = recalculate(geometry, missing, start_m=30, end_m=60, previous=selective, consumers=dependencies)
    assert failed.recomputed == (revised[1].owner,)
    assert failed.volumes is None
    assert all(evaluation.result.status is RuleStatus.UNVERIFIED for evaluation in failed.assessments[1].evaluations)


def test_plan_validation_and_raster_resolution_limit() -> None:
    """Reject incompatible context and propagate an explicit resolution limit as missing evidence."""
    plan = _plan()
    with pytest.raises(ValueError, match="increasing"):
        replace(plan, sample_stations_m=(45, 44))
    with pytest.raises(ValueError, match="within the plan"):
        replace(plan, split_stations_m=(29,))
    with pytest.raises(ValueError, match="centreline"):
        replace(plan, offsets_m=(0, 4, 8))

    geometry = round_trip().geometry
    surface = _surface("regional", 4, 10)
    with pytest.raises(ValueError, match="resolved alignment frame"):
        resolve_reaches(geometry, Terrain(replace(surface, frame=replace(FRAME, vertical_datum="other"))), plan)
    with pytest.raises(ValueError, match="within the alignment"):
        resolve_reaches(geometry, Terrain(surface), replace(plan, end_m=101))
    survey = _surface("survey", 1, 10.5)
    with pytest.raises(ValueError, match="Terrain patches must lie within the alignment"):
        resolve_reaches(geometry, Terrain(surface, (Patch(99, 101, survey),)), plan)
    assert resolve_reaches(geometry, Terrain(surface, (Patch(65, 70, survey),)), plan) == resolve_reaches(
        geometry, Terrain(surface), plan
    )
    conflicting = Terrain(surface, (Patch(40, 50, survey), Patch(65, 70, _surface("survey", 1, 11))))
    with pytest.raises(ValueError, match="Conflicting terrain revision cells"):
        resolve_reaches(geometry, conflicting, plan)
    reaches = resolve_reaches(geometry, Terrain(surface), replace(plan, maximum_resolution_m=3))
    assert all(section.terrain.runs == () for section in reaches[0].sections)


def test_workspace_reuses_only_identical_surface_and_placement(monkeypatch: pytest.MonkeyPatch) -> None:
    """The fixed-plan cache skips unchanged sampling and reproduces an uncached rebuild."""
    geometry = round_trip().geometry
    plan = replace(_plan(), split_stations_m=(40, 50))
    regional = _surface("regional", 4, 10)
    terrain = Terrain(regional)
    previous = recalculate(geometry, resolve_reaches(geometry, terrain, plan), start_m=30, end_m=60)
    survey = _surface("survey", 1, 10.5)
    revised_terrain = terrain.refine(Patch(40, 50, survey))
    revised = resolve_reaches(geometry, revised_terrain, plan)

    calls: list[RasterSurface] = []
    original = RasterSurface.sample

    def tracked(surface: RasterSurface, query: RasterQuery) -> SurfaceSample:
        calls.append(surface)
        return original(surface, query)

    monkeypatch.setattr(RasterSurface, "sample", tracked)
    resolve_cached = terrain_formation._resolve_reaches  # pyright: ignore[reportPrivateUsage]
    cached = resolve_cached(geometry, revised_terrain, plan, previous, terrain)
    assert cached == revised
    assert calls == [survey] * 10  # Both surveyed endpoints, five prescribed offsets including zero.

    calls.clear()
    raised = replace(geometry, profile=replace(geometry.profile, elements=(GradeLine("level", 0, 100, 12, 0),)))
    new_design = resolve_cached(raised, terrain, plan, previous, terrain)
    assert calls == []
    assert new_design == resolve_reaches(raised, terrain, plan)

    calls.clear()
    moved = replace(geometry, plan=replace(geometry.plan, elements=(replace(geometry.plan.elements[0], north_m=1),)))
    resolve_cached(moved, terrain, plan, previous, terrain)
    assert calls == [regional] * 30

    calls.clear()
    copied = replace(regional)
    assert resolve_cached(geometry, Terrain(copied), plan, previous, terrain) == resolve_reaches(
        geometry, terrain, plan
    )
    assert calls == [copied] * 30 + [regional] * 30
