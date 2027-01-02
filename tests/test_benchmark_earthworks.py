"""Check first daylight and gross earthworks in the production 8 km replay."""

import json
from dataclasses import replace
from math import sin
from pathlib import Path
from typing import cast

import numpy as np
import pytest

from alignment_checker.contracts import EngineeringLocation, RevisionRef
from alignment_checker.geometry import ReferenceKind
from alignment_checker.horizontal import HorizontalAlignment, HorizontalElement, HorizontalKind
from alignment_checker.project import AlignmentDomain, DistanceBasis, ProjectSnapshot, SpatialContext
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.vertical import GradeLine, VerticalProfile
from examples.benchmark_earthworks import Array, measure
from examples.benchmark_geometry import Route, build_route

ARCHIVE = Path(__file__).parents[1] / "docs" / "research" / "archive" / "8km" / "original-options.json"


def _ref(name: str) -> RevisionRef:
    return RevisionRef("benchmark-control", name, "1")


def _route(level: float, *, length: float = 500.0, radius: float | None = None) -> Route:
    frame = SpatialContext(_ref("frame"), "local EN", "local Z", "m", "m", DistanceBasis.GROUND)
    domain = AlignmentDomain(_ref("road"), frame.ref, length)
    snapshot = ProjectSnapshot(_ref("project"), (frame,), (domain,))
    curvature = 0.0 if radius is None else 1.0 / radius
    kind = HorizontalKind.TANGENT if radius is None else HorizontalKind.ARC
    element = HorizontalElement("plan", kind, 0, length, 0, 0, 0, curvature, curvature)
    plan = HorizontalAlignment(domain, (element,), 0, 0)
    profile = VerticalProfile(
        domain.ref,
        frame.ref,
        length,
        frame.vertical_datum,
        _ref("levels"),
        ReferenceKind.SUBGRADE,
        "axis",
        (GradeLine("profile", 0, length, level, 0),),
    )
    stations = np.linspace(0, length, round(length / 10) + 1, dtype=np.float64)
    locations = tuple(EngineeringLocation(domain.ref, frame.ref, float(s)) for s in stations)
    x, y, heading = np.array(
        [(point.east_m, point.north_m, point.heading_rad) for point in plan.evaluate_many(locations)], dtype=np.float64
    ).T
    return Route(
        offset=0,
        geometry=AlignmentGeometry(snapshot, plan, profile),
        s=stations,
        x=x,
        y=y,
        heading=heading,
        z=np.full_like(stations, level),
        vip=np.asarray([level, level], dtype=np.float64),
        peak_pct=0,
        step_m=10,
        crossing_x=np.empty(0, dtype=np.float64),
        crossing_s=np.empty(0, dtype=np.float64),
        crossing_areas_km2=(),
        wet_half_width_m=0,
        min_floor_margin_m=0,
        min_actual_margin_m=0,
        min_k_m_per_pct=0,
        objective_m=0,
    )


def _flat(x: Array, _y: Array) -> Array:
    return np.zeros_like(x)


@pytest.mark.parametrize("level", [0.0, -2.31, 2.31, 4.0, -4.0])
def test_archive_flat_ground_solids(level: float) -> None:
    """Check five analytic volumes, including level formation and off-grid daylight."""
    result = measure(_route(level), surface=_flat)
    volume = 500 * (12 * abs(level) + 2.5 * level**2)
    width = 6 + 2.5 * abs(level)
    assert result.cut_m3 == pytest.approx(volume if level < 0 else 0, abs=1e-7, rel=0)
    assert result.fill_m3 == pytest.approx(volume if level > 0 else 0, abs=1e-7, rel=0)
    assert result.daylight_m == pytest.approx(width, abs=1e-10, rel=0)
    assert result.sampled_width_m == {0.0: 6.0, 2.31: 12.0, 4.0: 16.0}[abs(level)]
    assert result.footprint_area_m2 == pytest.approx(500 * 2 * width, abs=1e-8, rel=0)
    assert result.curvature_cut_m3 == result.cut_m3
    assert result.curvature_fill_m3 == result.fill_m3


def test_mixed_cut_fill() -> None:
    """Preserve opposing side treatments on the sloped analytic terrain."""
    result = measure(_route(0), surface=lambda _x, y: 0.1 * y)
    assert result.cut_m3 == pytest.approx(1200, abs=1e-8, rel=0)
    assert result.fill_m3 == pytest.approx(1200, abs=1e-8, rel=0)
    assert result.left_daylight_m == pytest.approx(8, abs=1e-10, rel=0)
    assert result.right_daylight_m == pytest.approx(8, abs=1e-10, rel=0)
    assert result.footprint_area_m2 == pytest.approx(8000, abs=1e-8, rel=0)


def test_curved_solids() -> None:
    """Check opposite curvature corrections and the arc-chord footprint."""
    radius = 100.0
    length = 50.0

    def ground_in_arc_frame(x: Array, y: Array) -> Array:
        offset = radius - np.hypot(x, y - radius)
        # Exact piecewise-linear transverse terrain on the 0.5 m sample grid.
        return 0.1 * np.rint(2 * offset) / 2

    result = measure(_route(0, length=length, radius=radius), surface=ground_in_arc_frame)
    assert result.cut_m3 == pytest.approx(length * 2.4, abs=1e-9, rel=0)
    assert result.fill_m3 == pytest.approx(length * 2.4, abs=1e-9, rel=0)
    # Each platform triangle has area 1.8 m² and centroid 4 m outward.
    # Each batter triangle has area 0.6 m² and centroid 6 + 2/3 m outward.
    first_moment = 1.8 * 4 + 0.6 * (6 + 2 / 3)
    assert result.curvature_cut_m3 == pytest.approx(length * (2.4 - first_moment / radius), abs=1e-9, rel=0)
    assert result.curvature_fill_m3 == pytest.approx(length * (2.4 + first_moment / radius), abs=1e-9, rel=0)
    sector = ((radius + 8) ** 2 - (radius - 8) ** 2) * sin(10 / radius) / 2
    assert result.footprint_area_m2 == pytest.approx((length / 10) * sector, abs=1e-8, rel=0)


def test_first_daylight_before_later_crossings() -> None:
    """Clip to the first hit on each side of a terrain rise with three crossings."""

    def ground(_x: Array, y: Array) -> Array:
        return np.interp(np.abs(y), [0, 6, 7, 9, 12, 65], [-1, -1, 0, -3, 0, 0])

    result = measure(_route(0, length=10), surface=ground)
    # The 1 m fill depth at the platform edge initially falls at 1.4 m/m.
    width = 6 + 1 / 1.4
    assert result.daylight_m == pytest.approx(width, abs=1e-10, rel=0)
    assert result.sampled_width_m == 7
    assert result.fill_m3 == pytest.approx(10 * (12 + 1 / 1.4), abs=1e-9, rel=0)
    assert result.cut_m3 == 0


def test_earthworks_rejects_missing_daylight_and_invalid_inputs() -> None:
    """Reject missing intersections, nonfinite terrain, invalid mesh and stale samples."""
    route = _route(0, length=10)
    with pytest.raises(ValueError, match="no_daylight"):
        measure(route, surface=lambda x, _y: np.full_like(x, 100))
    with pytest.raises(ValueError, match="finite"):
        measure(route, surface=lambda x, _y: np.full_like(x, np.nan))
    with pytest.raises(ValueError, match="divide"):
        measure(route, spacing_m=0.4, surface=_flat)
    with pytest.raises(ValueError, match="strictly"):
        measure(replace(route, s=np.asarray([0.0, 0.0, 10.0])), surface=_flat)
    with pytest.raises(ValueError, match="resolved geometry"):
        measure(replace(route, x=route.x + 1), surface=_flat)


def test_archived_curved_route() -> None:
    """Reproduce S350 stated volumes within the original one cubic metre rounding."""
    rows = cast("list[dict[str, int]]", json.loads(ARCHIVE.read_text(encoding="utf-8")))
    archived = next(row for row in rows if row["offset"] == -350)
    result = measure(build_route(-350))
    assert abs(result.cut_m3 - archived["cut"]) <= 0.5
    assert abs(result.fill_m3 - archived["fill"]) <= 0.5
    assert result.daylight_m <= result.sampled_width_m <= result.daylight_m + 0.5
    assert result.curvature_cut_m3 != result.cut_m3
    assert result.curvature_fill_m3 != result.fill_m3
