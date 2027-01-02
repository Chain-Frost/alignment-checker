"""Spatial hierarchy controls on a stepped two-resolution surface."""

from dataclasses import replace

import numpy as np
import pytest
from shapely import Polygon
from test_terrain import FRAME, GRID, SOURCE, WHOLE

from alignment_checker.contracts import RevisionRef
from alignment_checker.spatial import FramedPolygon
from alignment_checker.terrain import RasterGrid, RasterSurface, RasterTile, SurfaceReason
from alignment_checker.terrain_hierarchy import SurveyLayer, TerrainAssignment, assign_terrain


def ref(name: str) -> RevisionRef:
    """Create a fixture revision."""
    return RevisionRef("P", name, "1")


ROAD = FramedPolygon(ref("road"), FRAME, Polygon(((1, 3), (3, 3), (3, 5), (1, 5))))
COARSE = SurveyLayer(RasterSurface(SOURCE, FRAME, GRID, (WHOLE,)), ROAD)
TILE = RasterTile(ref("tile"), 0, 0, np.full((3, 3), 40.0), np.ones((3, 3), dtype=bool))
FINE = SurveyLayer(
    RasterSurface(replace(SOURCE, ref=ref("survey")), FRAME, RasterGrid(3, 3, (1, 3), (1, 0), (0, 1)), (TILE,)),
    FramedPolygon(ref("patch"), FRAME, Polygon(((1.5, 3), (2.5, 3), (2.5, 5), (1.5, 5)))),
)


def run(*layers: SurveyLayer, limit: float | None = None) -> TerrainAssignment:
    """Resolve the full four square metres."""
    return assign_terrain(
        ref("assignment"), ROAD, layers, scenario="baseline", stage="existing", maximum_resolution_m=limit
    )


def test_partition() -> None:
    """Keep both inward levels at seams, never average them."""
    a = run(FINE, COARSE)
    assert a.covered
    assert [p.region.geometry.area for p in a.areas] == [2, 2]
    assert [s.elevation_m for s in a.samples((1.5, 4))] == [40, 25]
    assert a.samples((2, 4))[0].elevation_m == 40
    assert run(COARSE, FINE).samples((2, 4))[0].elevation_m == 26
    assert not run(FINE, COARSE, limit=1).covered
    assert not run(FINE).covered
    assert run(FINE).samples((1, 3)) == ()
    with pytest.raises(ValueError, match="Outside"):
        a.samples((0, 0))


def test_no_fallback() -> None:
    """A detailed survey gap blocks the footprint despite a regional source."""
    tile = RasterTile(ref("broken"), 0, 0, np.full((3, 3), 40.0), np.zeros((3, 3), dtype=bool))
    fine = replace(FINE, surface=replace(FINE.surface, tiles=(tile,)))
    a = run(fine, COARSE)
    assert not a.covered
    assert a.samples((2, 4))[0].reason is SurfaceReason.NODATA_SUPPORT
    with pytest.raises(ValueError, match="distinct"):
        run(FINE, FINE)
    with pytest.raises(ValueError, match="frames"):
        run(replace(FINE, mask=replace(FINE.mask, frame=replace(FRAME, vertical_datum="unknown"))), COARSE)
    with pytest.raises(ValueError, match="mask"):
        run(replace(FINE, mask=replace(FINE.mask, ref=ROAD.ref)), COARSE)


def test_oblique() -> None:
    """Retain both regions even when overlay rounding prevents exact reconstruction."""
    footprint = FramedPolygon(ref("oblique"), FRAME, Polygon(((1.1, 3.2), (2.9, 3.4), (2.7, 4.9), (1.3, 4.7))))
    a = assign_terrain(ref("tilted"), footprint, (FINE, COARSE), scenario="baseline", stage="existing")
    assert len(a.areas) == 2
    assert not a.missing
    left, right = (p.region.geometry for p in a.areas)
    merged = left.union(right)  # pyright: ignore[reportUnknownMemberType]
    assert a.partition_verified == merged.equals(footprint.geometry)
    assert a.covered == a.partition_verified
