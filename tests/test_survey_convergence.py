"""Analytic seam comparison on a plane beneath a constant patch."""

from dataclasses import replace

import pytest
from shapely import Polygon
from test_terrain_hierarchy import COARSE, FINE, ref, run

from alignment_checker.contracts import RuleStatus
from alignment_checker.survey_convergence import compare_surveys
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
