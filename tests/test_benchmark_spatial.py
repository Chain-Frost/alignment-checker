"""Independent spatial controls for the synthetic 8 km benchmark."""

import json
from dataclasses import replace
from math import inf, nan
from typing import TypedDict, cast

import numpy as np
import pytest

from alignment_checker.contracts import RuleStatus
from alignment_checker.waterways import ContactType
from examples.benchmark_geometry import build_route
from examples.benchmark_spatial import screen
from examples.replay_historical_8km import ARCHIVE

# Bounded projected XY calculations and analytic controls use absolute tolerances.
_METRE_ABS = 1e-8
_AREA_ABS = 1e-7
_ARCHIVED_STATION_ABS = 0.05 + _METRE_ABS


class _ArchivedCrossing(TypedDict):
    x: float
    area: float
    ch: float


class _ArchivedRoute(TypedDict):
    offset: int
    wet: float
    crossings: list[_ArchivedCrossing]


@pytest.mark.parametrize(
    ("offset", "crossing_x", "areas", "contacts", "wet_m", "floodplain_m2", "reserve_m", "status", "overlap_m2"),
    [
        (-350, (5050.0,), (20.0,), (ContactType.TRANSVERSE,), 514.0, 18504.0, 87.0, RuleStatus.PASS, 0.0),
        (0, (5050.0,), (20.0,), (ContactType.AMBIGUOUS,), 220.0, 6231.6, -23.0, RuleStatus.FAIL, 28800.0),
        (
            250,
            (4930.0, 5170.0),
            (8.0, 12.0),
            (ContactType.TRANSVERSE,) * 2,
            220.0,
            7920.0,
            -13.0,
            RuleStatus.FAIL,
            6400.0,
        ),
        (350, (4882.0, 5218.0), (8.0, 12.0), (ContactType.TRANSVERSE,) * 2, 220.0, 7920.0, 87.0, RuleStatus.PASS, 0.0),
    ],
)
def test_spatial_analytic_controls(
    offset: int,
    crossing_x: tuple[float, ...],
    areas: tuple[float, ...],
    contacts: tuple[ContactType, ...],
    wet_m: float,
    floodplain_m2: float,
    reserve_m: float,
    status: RuleStatus,
    overlap_m2: float,
) -> None:
    """Check the fixed 18 m envelope against hand-computed polygon intersections."""
    result = screen(build_route(offset), 13.0, 10.0)
    assert result.crossing_xy_m == tuple((x, float(offset)) for x in crossing_x)
    assert result.areas_km2 == areas
    assert result.crossing_contacts == contacts
    assert result.wet_m == pytest.approx(wet_m, rel=0, abs=_METRE_ABS)
    assert result.floodplain_area_m2 == pytest.approx(floodplain_m2, rel=0, abs=_AREA_ABS)
    assert result.reserve_m == pytest.approx(reserve_m, rel=0, abs=_METRE_ABS)
    assert result.geometric_reserve_m == pytest.approx(reserve_m + 5.0, rel=0, abs=_METRE_ABS)
    assert result.reserve_difference_m == pytest.approx(5.0, rel=0, abs=_METRE_ABS)
    assert result.heritage_status is status
    assert result.heritage_overlap_m2 == pytest.approx(overlap_m2, rel=0, abs=_AREA_ABS)


def test_crossings_and_wet_length_match_all_archived_alternatives() -> None:
    """Compare independent production screening against the historical result bytes."""
    archived = cast(list[_ArchivedRoute], json.loads((ARCHIVE / "original-options.json").read_text(encoding="utf-8")))
    assert len(archived) == 15
    for row in archived:
        result = screen(build_route(row["offset"]), 13.0, 10.0)
        assert result.wet_m == pytest.approx(row["wet"], rel=0, abs=_METRE_ABS)
        assert tuple(x for x, _ in result.crossing_xy_m) == pytest.approx(
            tuple(hit["x"] for hit in row["crossings"]), rel=0, abs=_METRE_ABS
        )
        assert result.areas_km2 == tuple(hit["area"] for hit in row["crossings"])
        assert result.crossing_stations_m == pytest.approx(
            tuple(hit["ch"] for hit in row["crossings"]), rel=0, abs=_ARCHIVED_STATION_ABS
        )


@pytest.mark.parametrize(("offset", "wet_m", "areas"), [(-313, 482.92, (20.0,)), (313, 220.0, (8.0, 12.0))])
def test_refined_offsets_and_mesh(offset: int, wet_m: float, areas: tuple[float, ...]) -> None:
    """Screen off-archive ordinates and preserve exact crossing counts when refining."""
    coarse = screen(build_route(offset), 13.0, 10.0)
    fine = screen(build_route(offset, 5.0), 13.0, 5.0)
    assert fine.wet_m == pytest.approx(wet_m, rel=0, abs=_METRE_ABS)
    assert fine.areas_km2 == areas
    assert fine.crossing_stations_m == pytest.approx(coarse.crossing_stations_m, rel=0, abs=_METRE_ABS)
    assert fine.geometric_reserve_m == pytest.approx(coarse.geometric_reserve_m, rel=0, abs=_METRE_ABS)
    assert fine.reserve_m - coarse.reserve_m == pytest.approx(2.5, rel=0, abs=_METRE_ABS)


def test_reject_stale_trace() -> None:
    """Require trace and declared step to belong to the measured route."""
    route = build_route(350)
    with pytest.raises(ValueError, match="production plan"):
        screen(replace(route, x=route.x + 2.0), 13.0, 10.0)
    with pytest.raises(ValueError, match="declared maximum station step"):
        screen(route, 13.0, 11.0)


def test_heritage_boundary_contact() -> None:
    """A zero-area boundary contact fails the declared exclusion policy."""
    result = screen(build_route(251), 6.0, 10.0)
    assert result.geometric_reserve_m == pytest.approx(0.0, rel=0, abs=_METRE_ABS)
    assert result.heritage_status is RuleStatus.FAIL
    assert result.heritage_overlap_m2 == 0.0


@pytest.mark.parametrize(("width", "step"), [(0.0, 10.0), (nan, 10.0), (13.0, inf), (13.0, -10.0)])
def test_reject_invalid_screen_sizes(width: float, step: float) -> None:
    """Reject unrepresentable or nonpositive sampling inputs."""
    with pytest.raises(ValueError, match="finite and positive"):
        screen(build_route(0), width, step)


def test_reject_inadequate_spatial_evidence() -> None:
    """Require a supported ordinate, valid sampling mesh and covered envelope."""
    route = build_route(350)
    with pytest.raises(ValueError, match="integer absolute offset"):
        screen(replace(route, offset=249), 13.0, 10.0)
    with pytest.raises(ValueError, match="declared maximum station step"):
        screen(route, 13.0, 9.0)
    with pytest.raises(ValueError, match="complete canonical station domain"):
        screen(replace(route, s=route.s[:-1], x=route.x[:-1], y=route.y[:-1]), 13.0, 10.0)
    with pytest.raises(ValueError, match="offset tangent"):
        screen(replace(route, y=np.add(route.y, 0.001)), 13.0, 10.0)
    with pytest.raises(ValueError, match="Incomplete spatial catalogue coverage"):
        screen(route, 1000.0, 10.0)
