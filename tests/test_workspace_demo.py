"""Qualify a staged 60 km synthetic workspace against an analytic section control."""

from itertools import pairwise
from math import fsum
from pathlib import Path

import pytest

from alignment_checker.contracts import RuleStatus
from alignment_checker.review import Window
from alignment_checker.sections import SectionIssue
from alignment_checker.workspace import ProjectWorkspace, Stage
from alignment_checker.workspace_demo import demo

_VOLUME_TOLERANCE_M3 = 1e-7


def _totals(stage: Stage) -> tuple[float, float]:
    volumes = stage.result.volumes
    assert volumes is not None
    assert len(volumes) == 2
    by_layer = {volume.key.layer: volume.volume_m3 for volume in volumes}
    return by_layer[False], by_layer[True]


def _expected_fill(*, lowered: bool) -> float:
    def area(s: int) -> float:
        distance = abs(s - 25_500)
        level = 105.0
        if lowered:
            level = 102 + distance**2 / 375_000 if distance <= 750 else 105 - (1500 - distance) ** 2 / 375_000
        ground = 101 - distance / 1500
        depth = level - ground
        # Platform rectangle and two triangular batters at 2H:1V and 3H:1V.
        return 7 * depth + 2.5 * depth**2

    areas = tuple(area(s) for s in range(24_000, 27_001, 250))
    return 57_000 * 97.5 + fsum(125 * (a + b) for a, b in pairwise(areas))


def test_local_survey_and_grade_match_full_corridor_reruns(tmp_path: Path) -> None:
    """Match independent full runs, confirm local reuse and retain selected NoData."""
    path = tmp_path / "road.sqlite"
    control = demo(path)
    baseline, survey, design, missing = control.baseline, control.survey, control.design, control.missing
    assert baseline.geometry.profile.plan_length_m == 60_000
    assert len(baseline.result.recomputed) == 61
    for stage in (survey, design, missing):
        assert len(stage.result.recomputed) == 4
        assert len(stage.result.reused) == 57
        assert stage.result.affected.index("mass haul") < stage.result.affected.index("ranking")

    assert survey.geometry == baseline.geometry
    assert design.terrain == survey.terrain
    assert survey.review is not None
    assert design.review is not None
    assert missing.review is not None
    assert survey.review.at(25_500).ground_change_m == 1
    assert survey.review.at(25_500).design_change_m == 0
    assert design.review.at(25_500).ground_change_m == 0
    assert design.review.at(25_500).design_change_m == -3
    assert missing.review.at(25_500).option.ground_m is None
    assert missing.review.at(25_500).delta_m is None

    layer_volume = 60_000 * 7 * 0.25
    assert _totals(baseline) == pytest.approx((60_000 * 97.5, layer_volume), abs=_VOLUME_TOLERANCE_M3, rel=0)
    assert _totals(survey) == pytest.approx(
        (_expected_fill(lowered=False), layer_volume), abs=_VOLUME_TOLERANCE_M3, rel=0
    )
    assert _totals(design) == pytest.approx(
        (_expected_fill(lowered=True), layer_volume), abs=_VOLUME_TOLERANCE_M3, rel=0
    )

    assert missing.result.volumes is None
    unresolved = tuple(
        evaluation
        for assessment in missing.result.assessments
        for evaluation in assessment.evaluations
        if evaluation.result.status is RuleStatus.UNVERIFIED
    )
    assert len(unresolved) == 2
    assert all(evaluation.result.request.location.s_m == 25_500 for evaluation in unresolved)
    assert all(any(diagnostic.issue is SectionIssue.TERRAIN_GAP for diagnostic in e.diagnostics) for e in unresolved)

    at_seam = tuple(
        evaluation.result.request.terrain
        for assessment in survey.result.assessments
        for evaluation in assessment.evaluations
        if evaluation.result.request.location.s_m == 24_000
    )
    assert at_seam == (baseline.terrain.regional.source.ref, survey.terrain.patches[0].surface.source.ref)

    workspace = ProjectWorkspace(path)
    reopened = workspace.read()
    assert reopened.revision == design.revision
    assert reopened.result.assessments == design.result.assessments
    assert reopened.result.volumes == design.result.volumes
    with pytest.raises(ValueError, match="Unresolved formation"):
        workspace.update(
            "invalid-survey",
            base_revision=reopened.revision,
            window=Window(24_000, 27_000),
            terrain=missing.terrain,
            author="Survey lead",
            reason="Attempt to adopt the incomplete survey",
        )
    assert workspace.book.history() == ("regional", "survey", "grade")
