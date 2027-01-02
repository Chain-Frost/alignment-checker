"""Independent flat prism, piecewise ground, gaps and station budget checks."""

from dataclasses import replace

import numpy as np
import pytest
from corridor_control import ref, round_trip
from test_terrain_formation import _plan, _surface  # pyright: ignore[reportPrivateUsage]

from alignment_checker.quantity_refinement import refine_quantities
from alignment_checker.review import Terrain
from alignment_checker.terrain import RasterTile


def test_prism() -> None:
    """The 30 m uniform reach needs just its midpoint to confirm 180 m³ of fill."""
    ground = Terrain(_surface("plane", 1, 10))
    geometry = round_trip().geometry
    check = refine_quantities(geometry, ground, _plan(), tolerance_m3=1e-9, max_stations=3, max_spacing_m=30)
    assert check.stations_m == (30, 45, 60)
    assert check.result is not None
    assert check.result.volumes is not None
    gross = sum(v.volume_m3 for v in check.result.volumes if not v.key.layer)
    assert gross == pytest.approx(180, abs=1e-9, rel=0)
    limited = refine_quantities(geometry, ground, _plan(), tolerance_m3=1e-9, max_stations=3, max_spacing_m=10)
    assert limited.result is None
    assert limited.issue == "Station budget exhausted"


def test_interior_change() -> None:
    """A hidden transverse ridge changes volume and missing survey blocks publication."""
    surface = _surface("ridge", 1, 10)
    levels = np.full((21, 101), 10.0)
    levels[:, 45] = 10.5
    valid = np.ones_like(levels, dtype=bool)

    def check() -> None:
        tile = RasterTile(ref("tile"), 0, 0, levels, valid)
        terrain = Terrain(replace(surface, tiles=(tile,)))
        result = refine_quantities(
            round_trip().geometry, terrain, _plan(), tolerance_m3=1, max_stations=3, max_spacing_m=30
        )
        assert result.result is None
        if valid.all():
            assert result.history[0].change_m3 == pytest.approx(52.5, abs=1e-9, rel=0)
            assert result.issue == "Station budget exhausted"
        else:
            assert result.issue
            assert not result.history

    check()
    valid[:, 45] = False
    check()


def test_triangle() -> None:
    """A bilinear raster ridge splits once before the panel changes fall below 1 m³ each."""
    levels = np.full((21, 101), 10.0)
    levels[:, 30:61] += 0.5 - np.abs(np.arange(-15, 16)) / 30
    tile = RasterTile(ref("ridge-tile"), 0, 0, levels, np.ones_like(levels, dtype=bool))
    terrain = Terrain(replace(_surface("ridge", 1, 10), tiles=(tile,)))
    result = refine_quantities(
        round_trip().geometry, terrain, _plan(), tolerance_m3=2, max_stations=5, max_spacing_m=30
    )
    assert result.stations_m == (30, 37.5, 45, 52.5, 60)
    assert [p.accepted for p in result.history] == [False, True, True]
    assert result.result is not None
    assert result.result.volumes is not None
    gross = sum(v.volume_m3 for v in result.result.volumes if not v.key.layer)
    assert gross == pytest.approx(125.625, abs=1e-9, rel=0)
