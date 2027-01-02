"""Analytic raster controls for independent longitudinal criteria refinement."""

from dataclasses import replace
from math import nextafter

import numpy as np
import pytest
from corridor_control import ref, round_trip
from test_terrain_formation import _plan, _surface  # pyright: ignore[reportPrivateUsage]

from alignment_checker.adaptive_criteria import AdaptiveCriteria, probe_height, refine_criteria
from alignment_checker.formation import HeightBand
from alignment_checker.incremental import ReachInput
from alignment_checker.review import Patch, Terrain
from alignment_checker.terrain import RasterTile
from alignment_checker.terrain_formation import resolve_reaches
from alignment_checker.vertical import GradeLine

GEOMETRY = round_trip().geometry
PLAN = replace(_plan(), start_m=0, end_m=100)
CONTROLS = AdaptiveCriteria(max_station_spacing_m=50, interpolation_tolerance_m=1e-10, max_stations=128, max_depth=8)


def _stations(reaches: tuple[ReachInput, ...]) -> tuple[tuple[float, ...], ...]:
    return tuple(tuple(section.request.location.s_m for section in reach.sections) for reach in reaches)


def _depression(centre: float) -> Terrain:
    """Supply a raster with a piecewise-linear 1 m depression along the whole section."""
    surface = _surface("depression", 1, 10)
    shape = surface.tiles[0].shape
    stations = np.arange(shape[1], dtype=np.float64)
    profile = np.interp(stations, [0, centre, 100], [10.0, 9.0, 10.0])
    tile = RasterTile(ref("depression-tile"), 0, 0, np.broadcast_to(profile, shape), np.ones(shape, dtype=np.bool_))
    return Terrain(replace(surface, tiles=(tile,)))


def test_midpoint_actual_height_triggers_band_refinement() -> None:
    """Retention and subdivision expose a stricter fill band hidden by equal endpoints."""
    terrain = _depression(50)
    initial = resolve_reaches(GEOMETRY, terrain, PLAN)
    probe = PLAN.model.probes[0]
    assert tuple(probe_height(item, probe) for item in initial[0].sections) == (-1.0, -1.0)

    # The band alone triggers subdivision even with an interpolation tolerance that permits the depression.
    controls = replace(CONTROLS, interpolation_tolerance_m=2)
    refined = refine_criteria(GEOMETRY, terrain, PLAN, initial, {1.5}, controls)
    assert _stations(refined) == ((0, 25, 50, 75, 100),)
    assert tuple(probe_height(item, probe) for item in refined[0].sections) == (-1, -1.5, -2, -1.5, -1)

    model = replace(PLAN.model, rules=tuple(replace(rule, height_band=HeightBand(0, 1.5)) for rule in PLAN.model.rules))
    plan = replace(PLAN, model=model)
    assert _stations(
        refine_criteria(GEOMETRY, terrain, plan, resolve_reaches(GEOMETRY, terrain, plan), set(), controls)
    ) == ((0, 25, 50, 75, 100),)


def test_spacing_and_interpolation_drive_off_centre_sampling() -> None:
    """Unconditional midpoint checks and tolerance reach a quarter-station depression."""
    terrain = _depression(25.0)
    initial = resolve_reaches(GEOMETRY, terrain, PLAN)
    refined = refine_criteria(GEOMETRY, terrain, PLAN, initial, set(), CONTROLS)
    assert _stations(refined) == ((0, 12.5, 25, 37.5, 50, 75, 100),)
    assert probe_height(refined[0].sections[2], PLAN.model.probes[0]) == -2
    flat = Terrain(_surface("flat", 2, 10))
    initial_flat = resolve_reaches(GEOMETRY, flat, PLAN)
    controls = replace(CONTROLS, max_station_spacing_m=25)
    assert _stations(refine_criteria(GEOMETRY, flat, PLAN, initial_flat, set(), controls)) == ((0, 25, 50, 75, 100),)


def test_boundary_sample_does_not_hide_adjacent_height_band() -> None:
    """The first midpoint is the excluded upper bound of a narrow fill band."""
    terrain = Terrain(_surface("flat", 2, 10))
    ramp = replace(GEOMETRY, profile=replace(GEOMETRY.profile, elements=(GradeLine("ramp", 0, 100, 11, 0.02),)))
    initial = resolve_reaches(ramp, terrain, PLAN)
    refined = refine_criteria(ramp, terrain, PLAN, initial, {1.2, 2}, CONTROLS)
    assert _stations(refined) == ((0, 25, 50, 75, 100),)
    assert tuple(probe_height(item, PLAN.model.probes[0]) for item in refined[0].sections) == (-1, -1.5, -2, -2.5, -3)


def test_preserves_prior_stations_and_one_sided_survey_seams() -> None:
    """Existing revisioned section evidence survives refinement without a split change."""
    terrain = Terrain(_surface("regional", 2, 10), (Patch(40, 60, _surface("survey", 1, 9.75)),))
    plan = replace(PLAN, split_stations_m=(20,))
    initial = resolve_reaches(GEOMETRY, terrain, replace(plan, sample_stations_m=(45, 85)))
    refined = refine_criteria(GEOMETRY, terrain, plan, initial, set(), CONTROLS)
    assert _stations(refined) == ((0, 10, 20), (20, 30, 40), (40, 42.5, 45, 52.5, 60), (60, 72.5, 85, 92.5, 100))
    for before, after in zip(initial, refined, strict=True):
        assert before.owner == after.owner
        assert before.envelope != after.envelope
        assert all(section in after.sections for section in before.sections)
        assert all(section.terrain.ref == before.sections[0].terrain.ref for section in after.sections)


def test_coverage_loss_exhausts_depth_with_equal_valid_endpoints() -> None:
    """An interior raster gap with constant valid levels fails closed."""
    surface = _surface("gap", 1, 10)
    shape = surface.tiles[0].shape
    valid = np.ones(shape, dtype=np.bool_)
    # Invalidate along the left outer section without affecting the axis probe.
    valid[-3, 50] = False
    tile = RasterTile(ref("gap-tile"), 0, 0, np.full(shape, 10.0), valid)
    terrain = Terrain(replace(surface, tiles=(tile,)))
    initial = resolve_reaches(GEOMETRY, terrain, PLAN)
    assert all(section.terrain.elevation(8) == 10 for section in initial[0].sections)
    with pytest.raises(ValueError, match="depth budget exhausted"):
        refine_criteria(GEOMETRY, terrain, PLAN, initial, set(), CONTROLS)


def test_budget_and_machine_precision_fail_closed() -> None:
    """Limits on total chainages, bisections and finite station representation apply."""
    terrain = Terrain(_surface("flat", 2, 10))
    initial = resolve_reaches(GEOMETRY, terrain, PLAN)
    with pytest.raises(ValueError, match="station budget exhausted by original stations"):
        refine_criteria(GEOMETRY, terrain, PLAN, initial, set(), replace(CONTROLS, max_stations=1))
    with pytest.raises(ValueError, match=r"station budget exhausted at 50.0 m"):
        refine_criteria(GEOMETRY, terrain, PLAN, initial, set(), replace(CONTROLS, max_stations=2))
    with pytest.raises(ValueError, match="depth budget exhausted"):
        refine_criteria(
            GEOMETRY, terrain, PLAN, initial, set(), replace(CONTROLS, max_depth=0, max_station_spacing_m=25)
        )
    adjacent = replace(PLAN, start_m=50, end_m=nextafter(50, 51))
    with pytest.raises(ValueError, match="No representable adaptive midpoint"):
        refine_criteria(GEOMETRY, terrain, adjacent, resolve_reaches(GEOMETRY, terrain, adjacent), set(), CONTROLS)


@pytest.mark.parametrize(
    "changes",
    [
        {"max_station_spacing_m": 0},
        {"max_station_spacing_m": float("inf")},
        {"interpolation_tolerance_m": -1},
        {"interpolation_tolerance_m": float("nan")},
        {"max_stations": 0},
        {"max_stations": True},
        {"max_depth": -1},
    ],
)
def test_invalid_controls(changes: dict[str, float]) -> None:
    """Reject out-of-range project controls."""
    with pytest.raises(ValueError, match=r"spacing|tolerance|finite|max_stations|max_depth"):
        replace(CONTROLS, **changes)
