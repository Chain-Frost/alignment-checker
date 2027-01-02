"""Analytic seam comparison on a plane beneath a constant patch."""

from dataclasses import replace

import numpy as np
import pytest
from shapely import Polygon
from test_terrain_hierarchy import COARSE, FINE, ref, run

from alignment_checker.contracts import RuleStatus
from alignment_checker.survey_convergence import compare_surveys
from alignment_checker.terrain import RasterTile, SurfaceReason
from alignment_checker.terrain_hierarchy import TerrainAssignment

BASE = replace(run(COARSE), ref=ref("before"))
PATCH = run(FINE, COARSE)
POINTS = ((2.0, 4.0),)


def test_seams() -> None:
    """The largest discrepancy is 40 - 22 at a seam end, away from the control."""
    result = compare_surveys(BASE, PATCH, POINTS, spacing_m=1, seam_limit_m=18, change_limit_m=18)
    assert result.status is RuleStatus.PASS
    assert len(result.differences) == 7
    first = result.differences[0]
    assert first.xy_m == (1.5, 3)
    assert first.seam_m == first.change_m == 18
    assert [x.elevation_m for x in first.current] == [40, 22]
    assert (
        compare_surveys(BASE, PATCH, POINTS, spacing_m=1, seam_limit_m=17, change_limit_m=18).status is RuleStatus.FAIL
    )
    assert (
        compare_surveys(PATCH, BASE, POINTS, spacing_m=1, seam_limit_m=0, change_limit_m=17).status is RuleStatus.FAIL
    )


def test_gaps() -> None:
    """Incomplete area support cannot pass at a single covered checkpoint."""
    assert (
        compare_surveys(BASE, run(FINE), POINTS, spacing_m=1, seam_limit_m=0, change_limit_m=18).status
        is RuleStatus.UNVERIFIED
    )
    with pytest.raises(ValueError, match="context"):
        compare_surveys(BASE, BASE, POINTS, spacing_m=1, seam_limit_m=0, change_limit_m=0)
    with pytest.raises(ValueError, match="controls"):
        compare_surveys(BASE, PATCH, (), spacing_m=1, seam_limit_m=0, change_limit_m=0)


@pytest.mark.parametrize("spacing", [0.4, 0.33])
def test_oblique(spacing: float) -> None:
    """Rounding a generated point off the shared line must retain both inward surfaces."""
    triangle = Polygon(((1, 3), (3, 3), (3, 4.25)))
    patch = replace(FINE, mask=replace(FINE.mask, geometry=triangle))
    result = compare_surveys(BASE, run(patch, COARSE), POINTS, spacing_m=spacing, seam_limit_m=19, change_limit_m=19)
    assert result.status is RuleStatus.PASS
    assert all(len(row.current) == 2 for row in result.differences if row.xy_m != POINTS[0])


def test_shared_oblique() -> None:
    """Different seam lengths must not discard sources on their common portion."""

    def triangle(x: float, y: float) -> TerrainAssignment:
        return run(replace(FINE, mask=replace(FINE.mask, geometry=Polygon(((1, 3), (x, 3), (x, y))))), COARSE)

    prior = replace(triangle(3, 4.25), ref=ref("before"))
    changed = triangle(2.5, 3.9375)
    result = compare_surveys(prior, changed, POINTS, spacing_m=0.4, seam_limit_m=19, change_limit_m=19)
    assert result.status is RuleStatus.PASS
    shared = [r for r in result.differences if 1 < r.xy_m[0] < 2.5 and r.xy_m != POINTS[0]]
    assert shared
    assert all(len(r.previous) == len(r.current) == 2 for r in shared)


@pytest.mark.parametrize(("limit", "status"), [(5, RuleStatus.FAIL), (14, RuleStatus.UNVERIFIED)])
def test_known_seam_spread_with_nodata_at_three_source_contact(limit: float, status: RuleStatus) -> None:
    """A known 14 m spread can fail an inclusive limit despite a third missing level."""
    southwest = replace(
        COARSE, mask=replace(COARSE.mask, ref=ref("southwest"), geometry=Polygon(((1, 3), (2, 3), (2, 4), (1, 4))))
    )
    northeast = replace(
        FINE, mask=replace(FINE.mask, ref=ref("northeast"), geometry=Polygon(((2, 4), (3, 4), (3, 5), (2, 5))))
    )
    tile = RasterTile(ref("nodata tile"), 0, 0, np.full((3, 3), 40.0), np.zeros((3, 3), dtype=bool))
    remainder = replace(
        FINE,
        surface=replace(FINE.surface, source=replace(FINE.surface.source, ref=ref("nodata survey")), tiles=(tile,)),
        mask=COARSE.mask,
    )
    current = run(southwest, northeast, remainder)
    assert not current.covered
    result = compare_surveys(BASE, current, POINTS, spacing_m=0.5, seam_limit_m=limit, change_limit_m=100)
    assert result.status is status
    (junction,) = (row for row in result.differences if row.xy_m == POINTS[0])
    assert junction.seam_m == 14
    assert [sample.elevation_m for sample in junction.current] == [26, 40, None]
    assert junction.current[-1].reason is SurfaceReason.NODATA_SUPPORT


def test_oblique_with_unrelated_gap() -> None:
    """NoData elsewhere cannot change which sources are incident on a covered seam."""
    first = replace(FINE, mask=replace(FINE.mask, geometry=Polygon(((1, 3), (3, 3), (3, 4.25)))))
    shorter = replace(
        FINE, mask=replace(FINE.mask, ref=ref("short"), geometry=Polygon(((1, 3), (2.5, 3), (2.5, 3.9375))))
    )
    tile = RasterTile(ref("gap"), 0, 0, np.full((3, 3), 40.0), np.zeros((3, 3), dtype=bool))
    missing = replace(
        FINE,
        surface=replace(FINE.surface, source=replace(FINE.surface.source, ref=ref("other")), tiles=(tile,)),
        mask=replace(
            FINE.mask, ref=ref("hole"), geometry=Polygon(((1.25, 4.5), (1.5, 4.5), (1.5, 4.75), (1.25, 4.75)))
        ),
    )
    prior = replace(run(first, COARSE), ref=ref("prior"))
    result = compare_surveys(
        prior, run(shorter, missing, COARSE), POINTS, spacing_m=0.4, seam_limit_m=19, change_limit_m=19
    )
    assert result.status is RuleStatus.UNVERIFIED
    shared = [r for r in result.differences if r.xy_m[0] < 2.5 and r.xy_m[1] < 4]
    assert shared
    assert all(len(r.previous) == len(r.current) == 2 for r in shared)
