"""Analytic seam comparison on a plane beneath a constant patch."""

from dataclasses import replace

import pytest
from test_terrain_hierarchy import COARSE, FINE, ref, run

from alignment_checker.contracts import RuleStatus
from alignment_checker.survey_convergence import compare_surveys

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
