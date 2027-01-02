"""Independent mass, station-distance and pricing controls for the 8 km study."""

from dataclasses import replace
from math import fsum, nan

import numpy as np
import pytest
from shapely import Polygon

from alignment_checker.contracts import RuleStatus
from alignment_checker.waterways import ContactType
from examples.benchmark_geometry import Route, build_route
from examples.benchmark_spatial import Spatial, screen
from examples.refine_8km_cost import price
from examples.refine_8km_profile import materialise
from examples.refine_8km_sections import Sweep

_MASS_TOL_M3 = 2.4e-7  # Half a 2^-20 dry t quantum at 2 dry t/m³.
_TONNE_KM_TOL = 1e-10


@pytest.fixture(scope="module")
def direct() -> tuple[Route, Spatial]:
    """Check the archive's one-crossing geometry, rejected by heritage."""
    route = build_route(0, exact_floors=True)
    return route, screen(route, 15, route.step_m)


def _panels(route: Route, cut: dict[int, float], fill: dict[int, float]) -> Sweep:
    cut_m3 = np.zeros(len(route.s) - 1)
    fill_m3 = np.zeros_like(cut_m3)
    for index, volume in cut.items():
        cut_m3[index] = volume
    for index, volume in fill.items():
        fill_m3[index] = volume
    return Sweep(
        plan_ref=route.geometry.plan.domain.ref,
        level_model=route.geometry.profile.level_model,
        s_m=route.s,
        left_m=np.full_like(route.s, 15),
        right_m=np.full_like(route.s, 15),
        panel_cut_m3=cut_m3,
        panel_fill_m3=fill_m3,
        cut_m3=fsum(cut_m3),
        fill_m3=fsum(fill_m3),
        footprint=Polygon(((0, -15), (8000, -15), (8000, 15), (0, 15))),
        reserve_m=-5,
        centreline_reserve_m=-5,
        heritage_status=RuleStatus.FAIL,
        eligible=False,
    )


def test_price_depends_on_panel_distribution_on_rejected_route(direct: tuple[Route, Spatial]) -> None:
    """Conserve matched material and charge for the independent bin-centre distance."""
    route, spatial = direct
    assert spatial.heritage_status is RuleStatus.FAIL
    near = price(route, _panels(route, {49: 10.25}, {0: 10.25}), spatial)
    away = price(route, _panels(route, {49: 10.25}, {50: 10.25}), spatial)
    assert away.haul_bins == 16
    assert near.haul_cents == 0
    assert away.haul_dry_t_km == 10.25  # 20.5 dry t over 500 m.
    assert away.haul_cents == 2050
    assert away.reuse_m3 == 10.25
    assert away.borrow_m3 == away.spoil_m3 == 0
    assert away.alignment_cents == 1_760_000_000
    assert away.earth_cents == 36_900
    assert away.crossing_count == 1
    assert away.crossing_area_km2 == 20
    assert away.drainage_cents == 75_000_000
    assert away.wet_m == pytest.approx(220, abs=1e-8, rel=0)
    assert away.total_cents(1000) == 1_857_038_950
    assert away.total_cents(4000) - away.total_cents(1000) == 66_000_000


@pytest.mark.parametrize("is_borrow", [True, False], ids=["borrow", "spoil"])
def test_net_imbalance_uses_explicit_opposite_end_spurs(direct: tuple[Route, Spatial], is_borrow: bool) -> None:
    """Supply or dispose the exact net mass at the appropriate external terminal."""
    route, spatial = direct
    bin_index = 0 if is_borrow else 799
    cut_volume, fill_volume = (1.25, 4.5) if is_borrow else (4.5, 1.25)
    result = price(route, _panels(route, {bin_index: cut_volume}, {bin_index: fill_volume}), spatial)
    assert result.reuse_m3 == 1.25
    assert (result.borrow_m3, result.spoil_m3) == ((3.25, 0) if is_borrow else (0, 3.25))
    # The 2 km spur reaches the end of the route. The bin centre adds 250 m.
    assert result.haul_dry_t_km == pytest.approx(6.5 * 2.25, abs=_TONNE_KM_TOL, rel=0)
    assert result.haul_cents == 2925


def test_fractional_panels_reconcile_on_binary_mass_grid(direct: tuple[Route, Spatial]) -> None:
    """Retain the original construction quantities and bound grid error on each total."""
    route, spatial = direct
    sweep = _panels(route, {0: 0.1, 500: 4.2, 750: 0.167}, {30: 2.1, 600: 0.6})
    result = price(route, sweep, spatial)
    assert result.cut_m3 == sweep.cut_m3
    assert result.fill_m3 == sweep.fill_m3
    assert result.borrow_m3 == 0
    assert result.reuse_m3 + result.spoil_m3 == pytest.approx(sweep.cut_m3, abs=_MASS_TOL_M3, rel=0)
    assert result.reuse_m3 + result.borrow_m3 == pytest.approx(sweep.fill_m3, abs=_MASS_TOL_M3, rel=0)


def test_chain_minimum_when_flow_reverses(direct: tuple[Route, Spatial]) -> None:
    """Measure independent minimum haul where successive chain links reverse direction."""
    route, spatial = direct
    result = price(route, _panels(route, {0: 5, 100: 3}, {50: 6.25, 150: 1.75}), spatial)
    # Balance eastward is 10 t across the first link, -2.5 t across the
    # second and 3.5 t across the third. Each link spans 0.5 km.
    assert result.haul_dry_t_km == 8.0
    assert result.haul_cents == 1600
    assert result.reuse_m3 == 8.0
    assert result.borrow_m3 == result.spoil_m3 == 0


def test_two_measured_crossings_supply_installation_allowances() -> None:
    """Charge each observed crossing and use the shorter final bin's centre."""
    route = build_route(350, exact_floors=True)
    spatial = screen(route, 15, route.step_m)
    result = price(route, _panels(route, {len(route.s) - 2: 1}, {}), spatial)
    assert result.crossing_count == 2
    assert result.crossing_area_km2 == 20
    assert result.drainage_cents == 100_000_000
    assert result.haul_bins == 17
    assert result.haul_dry_t_km == pytest.approx(2 * (2 + (route.s[-1] - 8000) / 2000), abs=_TONNE_KM_TOL, rel=0)


def test_price_rejects_missing_or_inconsistent_evidence(direct: tuple[Route, Spatial]) -> None:
    """Reject broken station or quantity bindings and incomplete crossing measurements."""
    route, spatial = direct
    sweep = _panels(route, {0: 10}, {50: 10})
    stale_plan = replace(sweep.plan_ref, revision_id="stale")
    with pytest.raises(ValueError, match="Earthwork revisions"):
        price(route, replace(sweep, plan_ref=stale_plan), spatial)
    with pytest.raises(ValueError, match="Earthwork stations"):
        price(route, replace(sweep, s_m=sweep.s_m + 1), spatial)
    with pytest.raises(ValueError, match="station panel"):
        price(route, replace(sweep, panel_fill_m3=sweep.panel_fill_m3[:-1]), spatial)
    with pytest.raises(ValueError, match="nonnegative"):
        price(route, replace(sweep, panel_cut_m3=-sweep.panel_cut_m3), spatial)
    with pytest.raises(ValueError, match="reconcile"):
        price(route, replace(sweep, cut_m3=3), spatial)
    for altered in (
        replace(spatial, areas_km2=(nan,)),
        replace(spatial, areas_km2=(19,)),
        replace(spatial, crossing_xy_m=((5050, 1),)),
        replace(spatial, crossing_xy_m=((5051, 0),)),
        replace(spatial, crossing_stations_m=(0,)),
        replace(spatial, crossing_contacts=(ContactType.TRANSVERSE,)),
        replace(spatial, wet_m=spatial.wet_m - 1),
    ):
        with pytest.raises(ValueError, match="crossing and exposure"):
            price(route, sweep, altered)
    with pytest.raises(ValueError, match="nonnegative integer wet rate"):
        price(route, sweep, spatial).total_cents(-1)


def test_price_rejects_sweep_from_another_profile_on_same_mesh(direct: tuple[Route, Spatial]) -> None:
    """Require the profile revision even when the plan and station mesh still agree."""
    route, spatial = direct
    levels = list(map(float, route.vip))
    levels[1] += 0.1
    other = materialise(route, tuple(levels))
    assert np.array_equal(other.s, route.s)
    assert other.geometry.plan.domain.ref == route.geometry.plan.domain.ref
    assert not np.array_equal(other.z, route.z)
    sweep = _panels(route, {0: 10}, {50: 10})
    with pytest.raises(ValueError, match="Earthwork revisions"):
        price(other, sweep, spatial)
    assert price(other, _panels(other, {0: 10}, {50: 10}), spatial).haul_cents == 2000
