"""Analytic GIS-01 controls on declared synthetic coordinates and sources."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from math import inf, nextafter, pi, sqrt

import numpy as np
import pytest
from shapely import Polygon

from alignment_checker.contracts import RevisionRef
from alignment_checker.project import DistanceBasis, SpatialContext
from alignment_checker.spatial import FramedPolygon
from alignment_checker.terrain import (
    OperationControl,
    RasterGrid,
    RasterQuery,
    RasterSource,
    RasterSurface,
    RasterTile,
    SimilarityOperation,
    SurfaceReason,
    SurfaceStatus,
)

ABS_M = 1e-9  # ADR 0002 small synthetic coordinates and elevations.
FRAME = SpatialContext(RevisionRef("P", "frame", "1"), "synthetic EN", "local Z", "m", "m", DistanceBasis.GROUND)
SOURCE = RasterSource(
    RevisionRef("P", "terrain", "1"), "terrain", "baseline", "existing", "analytic plane", "synthetic"
)
GRID = RasterGrid(2, 2, (1, 3), (2, 0), (0, 2))
LEFT = RasterTile(RevisionRef("P", "left", "1"), 0, 0, np.array([[21.0], [27.0]]), np.ones((2, 1), dtype=np.bool_))
RIGHT = RasterTile(RevisionRef("P", "right", "1"), 0, 1, np.array([[25.0], [31.0]]), np.ones((2, 1), dtype=np.bool_))
WHOLE = RasterTile(
    RevisionRef("P", "whole", "1"),
    0,
    0,
    np.array([[21.0, 25.0], [27.0, 31.0]]),
    np.ones((2, 2), dtype=np.bool_),
)


def _query(x: float, y: float) -> RasterQuery:
    return RasterQuery(SOURCE.ref, FRAME, (x, y), "baseline", "existing")


def test_plane_seam_matches_independent_controls_in_any_tile_order() -> None:
    """Cross the global seam using both local columns in serial and parallel."""
    cases = tuple(_query(x, 4) for x in (1.75, 2, 2.25))
    for tiles in ((LEFT, RIGHT), (RIGHT, LEFT), (WHOLE,)):
        surface = RasterSurface(SOURCE, FRAME, GRID, tiles)
        with ThreadPoolExecutor(2) as executor:
            parallel = tuple(executor.map(surface.sample, cases))
        serial = tuple(map(surface.sample, cases))
        assert parallel == serial
        assert tuple(result.status for result in serial) == (SurfaceStatus.VALUE,) * 3
        assert tuple(result.elevation_m for result in serial) == pytest.approx((25.5, 26, 26.5), abs=ABS_M, rel=0)
        assert all(result.support == ((0, 0), (0, 1), (1, 0), (1, 1)) for result in serial)
        assert all(result.resolution_m == 2 for result in serial)


def test_mask_missing_halo_conflict_and_zero_weight_edges() -> None:
    """Preserve unavailable evidence only where the cell has positive support."""
    masked = RasterTile(
        RevisionRef("P", "masked-right", "1"), 0, 1, np.array([[25.0], [np.nan]]), np.array([[True], [False]])
    )
    bad_halo = RasterTile(RevisionRef("P", "halo", "1"), 1, 1, np.array([[32.0]]), np.ones((1, 1), dtype=np.bool_))
    for tiles, expected in (
        ((LEFT, masked), SurfaceReason.NODATA_SUPPORT),
        ((LEFT,), SurfaceReason.NODATA_SUPPORT),
        ((LEFT, RIGHT, bad_halo), SurfaceReason.CONFLICTING_SEAM),
        ((masked, LEFT, RIGHT), SurfaceReason.CONFLICTING_SEAM),
        ((RIGHT, LEFT, masked), SurfaceReason.CONFLICTING_SEAM),
    ):
        surface = RasterSurface(SOURCE, FRAME, GRID, tiles)
        centre = surface.sample(_query(2, 4))
        assert centre.status is SurfaceStatus.UNKNOWN
        assert centre.elevation_m is None
        assert centre.reason is expected
        edge = surface.sample(_query(1, 4))
        assert edge.status is SurfaceStatus.VALUE
        assert edge.elevation_m == pytest.approx(24, abs=ABS_M, rel=0)
        assert edge.support == ((0, 0), (1, 0))
        corner = surface.sample(_query(1, 5))
        assert corner.elevation_m == pytest.approx(27, abs=ABS_M, rel=0)
        assert corner.support == ((1, 0),)
        assert surface.sample(_query(0.99, 4)).reason is SurfaceReason.OUTSIDE_COVERAGE


def test_grid_rotation_resolution_and_stage_scope() -> None:
    """Check an invertible rotated affine lattice independently of square axes."""
    grid = RasterGrid(2, 2, (5, 1), (0, 2), (-4, 0))
    tile = RasterTile(WHOLE.ref, 0, 0, np.array([[23.0, 29.0], [15.0, 21.0]]), np.ones((2, 2), dtype=np.bool_))
    surface = RasterSurface(SOURCE, FRAME, grid, (tile,))
    query = replace(_query(2, 2), maximum_resolution_m=4)
    result = surface.sample(query)
    assert result.elevation_m == pytest.approx(20, abs=ABS_M, rel=0)
    assert result.resolution_m == 4
    assert surface.sample(replace(query, maximum_resolution_m=3.9)).reason is SurfaceReason.INSUFFICIENT_RESOLUTION
    assert surface.sample(replace(query, stage="later")).reason is SurfaceReason.MISSING_STAGE
    assert surface.sample(replace(query, scenario="alternate")).reason is SurfaceReason.MISSING_STAGE
    with pytest.raises(ValueError, match="different surface"):
        surface.sample(replace(query, surface=RevisionRef("P", "terrain", "older")))


def test_immutable_tile_and_grid_ingestion() -> None:
    """Reject bad masks, valid nonfinite data, singular and unresolved grids."""
    with pytest.raises(ValueError, match="singular"):
        RasterGrid(2, 2, (0, 0), (1, 1), (2, 2))
    with pytest.raises(ValueError, match="not resolved"):
        RasterGrid(2, 5, (1e16, 0), (1.5, 0), (0, 1))
    values = np.array([[21.0]])
    valid = np.array([[True]])
    tile = RasterTile(LEFT.ref, 0, 0, values, valid)
    values[0, 0] = np.inf
    with pytest.raises(ValueError, match="finite"):
        RasterTile(LEFT.ref, 0, 0, values, valid)
    valid[0, 0] = False
    assert tile.shape == (1, 1)
    assert RasterSurface(SOURCE, FRAME, GRID, (tile,)).sample(_query(1, 3)).elevation_m == 21


def test_absolute_forward_inverse_and_explicit_vertical_shift() -> None:
    """Test against fixed absolute coordinates, plus grid and slope lengths."""
    grid_frame = SpatialContext(RevisionRef("P", "grid", "1"), "synthetic grid", "grid Z", "m", "m", DistanceBasis.GRID)
    control = OperationControl((1000, 100, 25), (399.98, 2000.2, 55))
    op = SimilarityOperation(
        RevisionRef("P", "survey-operation", "1"),
        FRAME,
        grid_frame,
        (500, 1000),
        1.0002,
        pi / 2,
        30,
        (0, 0, 1100, 200),
        (control,),
        "absolute synthetic survey control",
        ABS_M,
    )
    assert op.forward(control.source_xyz_m) == pytest.approx(control.target_xyz_m, abs=ABS_M, rel=0)
    assert op.inverse(control.target_xyz_m) == pytest.approx(control.source_xyz_m, abs=ABS_M, rel=0)
    assert op.forward_xy((1000, 0))[1] - op.forward_xy((0, 0))[1] == pytest.approx(1000.2, abs=ABS_M, rel=0)
    assert sqrt(1000**2 + 75**2) == pytest.approx(1002.808556006579, abs=ABS_M, rel=0)
    raster = RasterSurface(
        SOURCE,
        grid_frame,
        RasterGrid(2, 2, (398.98, 1999.2), (2, 0), (0, 2)),
        (RasterTile(LEFT.ref, 0, 0, np.full((2, 2), 55.0), np.ones((2, 2), dtype=np.bool_)),),
    )
    query = _query(1000, 100)
    result = raster.sample(query, op)
    assert result.elevation_m == pytest.approx(25, abs=ABS_M, rel=0)
    assert result.operation == op.ref
    assert result.resolution_m == pytest.approx(2 / 1.0002, abs=ABS_M, rel=0)
    assert raster.sample(query).status is SurfaceStatus.UNSUPPORTED
    assert raster.sample(query).reason is SurfaceReason.INCOMPATIBLE_FRAME
    assert raster.sample(_query(1200, 100), op).reason is SurfaceReason.TRANSFORM_OUTSIDE_DOMAIN
    with pytest.raises(ValueError, match="absolute control"):
        replace(op, vertical_shift_m=0)
    with pytest.raises(ValueError, match="coordinate epochs"):
        replace(op, target=replace(grid_frame, coordinate_epoch=2027))
    with pytest.raises(ValueError, match="contradictory metadata"):
        raster.sample(replace(query, frame=replace(grid_frame, vertical_datum="different Z")))


def test_covered_corners_do_not_establish_footprint_coverage() -> None:
    """The gap blocks an area check even when the footprint vertices have values."""
    grid = RasterGrid(3, 11, (0, 0), (1, 0), (0, 1))
    values = np.zeros((3, 11))
    valid = np.ones((3, 11), dtype=np.bool_)
    valid[1, 5] = False
    footprint = FramedPolygon(RevisionRef("P", "footprint", "1"), FRAME, Polygon(((0, 0), (10, 0), (10, 2), (0, 2))))
    ref = RevisionRef("P", "tile", "1")
    for split in (4, 5, 6):
        tiles = (
            RasterTile(ref, 0, 0, values[:, :split], valid[:, :split]),
            RasterTile(RIGHT.ref, 0, split, values[:, split:], valid[:, split:]),
        )
        for order in (tiles, tuple(reversed(tiles))):
            surface = RasterSurface(SOURCE, FRAME, grid, order)
            assert surface.sample(_query(0, 0)).status is SurfaceStatus.VALUE
            assert surface.sample(_query(10, 2)).status is SurfaceStatus.VALUE
            evidence = surface.check_footprint(footprint, scenario="baseline", stage="existing")
            assert not evidence.covered
            assert evidence.reasons == (SurfaceReason.NODATA_SUPPORT,)
    all_valid = RasterTile(ref, 0, 0, values, np.ones((3, 11), dtype=np.bool_))
    surface = RasterSurface(SOURCE, FRAME, grid, (all_valid,))
    assert surface.check_footprint(footprint, scenario="baseline", stage="existing").covered
    assert not surface.check_footprint(
        footprint, scenario="baseline", stage="existing", maximum_resolution_m=0.75
    ).covered
    outside = replace(footprint, geometry=Polygon(((-1, 0), (10, 0), (10, 2), (-1, 2))))
    assert surface.check_footprint(outside, scenario="baseline", stage="existing").reasons == (
        SurfaceReason.OUTSIDE_COVERAGE,
    )


def test_point_just_past_grid_line_requires_masked_cell() -> None:
    """Rounded fractional indexes must preserve nonzero support on either side."""
    grid = RasterGrid(1, 3, (0, 0), (3, 0), (0, 1))
    tile = RasterTile(LEFT.ref, 0, 0, np.array([[10.0, 11.0, 12.0]]), np.array([[True, True, False]]))
    surface = RasterSurface(SOURCE, FRAME, grid, (tile,))
    assert surface.sample(_query(3, 0)).support == ((0, 1),)
    after = surface.sample(_query(nextafter(3, inf), 0))
    assert after.status is SurfaceStatus.UNKNOWN
    assert after.reason is SurfaceReason.NODATA_SUPPORT
    assert after.support == ((0, 1), (0, 2))
    before = surface.sample(_query(nextafter(3, 0), 0))
    assert before.status is SurfaceStatus.VALUE
    assert before.support == ((0, 0), (0, 1))


def test_footprint_vertex_near_grid_line_does_not_hide_an_unsupported_sliver() -> None:
    """A footprint that rounds onto an adjacent grid line stays unverified."""
    grid = RasterGrid(2, 3, (0, 0), (3, 0), (0, 1))
    tile = RasterTile(LEFT.ref, 0, 0, np.zeros((2, 3)), np.array([[True, True, False], [True, True, False]]))
    surface = RasterSurface(SOURCE, FRAME, grid, (tile,))
    right = nextafter(3, inf)
    footprint = FramedPolygon(RevisionRef("P", "sliver", "1"), FRAME, Polygon(((0, 0), (right, 0), (right, 1), (0, 1))))
    result = surface.check_footprint(footprint, scenario="baseline", stage="existing")
    assert not result.covered
    assert result.reasons in ((SurfaceReason.NODATA_SUPPORT,), (SurfaceReason.NUMERICAL_RANGE,))


def test_explicit_transform_preserves_support_near_grid_line() -> None:
    """A large translation must not round an inexact stencil onto a cell centre."""
    grid_frame = replace(FRAME, ref=RevisionRef("P", "translated-grid", "1"))
    operation = SimilarityOperation(
        RevisionRef("P", "translation", "1"),
        FRAME,
        grid_frame,
        (500, 1000),
        1,
        0,
        0,
        (0, 0, 6, 1),
        (OperationControl((0, 0, 0), (500, 1000, 0)),),
        "known synthetic translation",
        ABS_M,
    )
    grid = RasterGrid(1, 3, (500, 1000), (3, 0), (0, 1))
    tile = RasterTile(LEFT.ref, 0, 0, np.array([[10.0, 11.0, 12.0]]), np.array([[True, True, False]]))
    surface = RasterSurface(SOURCE, grid_frame, grid, (tile,))
    result = surface.sample(_query(nextafter(3, inf), 0), operation)
    assert result.status is SurfaceStatus.UNKNOWN
    assert result.reason is SurfaceReason.NODATA_SUPPORT
    assert result.support == ((0, 1), (0, 2))
