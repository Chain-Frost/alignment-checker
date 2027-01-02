"""Synthetic controls for independent sectional batter measurements."""

from dataclasses import replace
from datetime import date

import pytest
from test_sections import _CUT, _FILL, _LEFT, _RIGHT, _TEMPLATE, _case, _model  # pyright: ignore[reportPrivateUsage]

from alignment_checker.batter_register import (
    BATTER_RATIO_UNIT,
    assess_batter_register,
    measure_batters,
    profile_batter_observations,
)
from alignment_checker.contracts import EngineeringLocation, RevisionRef, RuleStatus
from alignment_checker.criteria import Bound, Criterion, DesignBasis, Scope, Severity, Source
from alignment_checker.formation import HeightCondition, SectionPoint, SectionResult, Side
from alignment_checker.register import ProjectRegister
from alignment_checker.sections import SideLeg

REF = _TEMPLATE.ref
EVIDENCE = RevisionRef(REF.project_id, "observed batter geometry", "1")
SCOPE = Scope(
    _case().request.location.alignment,
    RevisionRef(REF.project_id, "case study", "1"),
    "stage",
    "case",
    "road",
)
SOURCE = Source("fixture authority", "fixture inventory", "1", "test", "synthetic H:V", "fixture approval")


def _section(*, first_rise: float = 2) -> SectionResult:
    left = replace(
        _CUT,
        legs=(
            SideLeg("batter", 2, first_rise, True),
            SideLeg("bench", 1, 0, True),
            SideLeg("batter", 8, 4, True),
        ),
    )
    case = _case((((-8, -1), (-2, -1), (2, 3), (14, 3)),))
    return case.evaluate(_model(_LEFT, _RIGHT, treatments=(left, _FILL))).result


def _rule(metric: str, bound: Bound, limit: float, severity: Severity = Severity.HARD) -> Criterion:
    return Criterion(
        RevisionRef(REF.project_id, metric, "1"), SOURCE, "road", metric, BATTER_RATIO_UNIT, bound, limit, severity
    )


def test_resolved_cut_and_fill_extrema_exclude_bench_and_clip_at_daylight() -> None:
    """Recover two cut orientations and one fill orientation with exact fixture endpoints."""
    section = _section()
    measurements = measure_batters(section, _TEMPLATE)
    assert section.status is RuleStatus.PASS
    assert measurements.issues == ()
    assert measurements.section.request.location == EngineeringLocation(
        section.request.location.alignment, section.request.location.spatial_context, 1
    )
    assert measurements.range_hv(HeightCondition.CUT) == (1, 2)
    assert measurements.range_hv(HeightCondition.FILL) == (1, 1)
    assert tuple((segment.side, segment.start, segment.end) for segment in measurements.segments) == (
        (Side.LEFT, SectionPoint(2, 0), SectionPoint(4, 2)),
        (Side.LEFT, SectionPoint(5, 2), SectionPoint(7, 3)),
        (Side.RIGHT, SectionPoint(-2, 0), SectionPoint(-3, -1)),
    )


def test_known_cut_extremum_violates_hard_limit_and_equality_passes() -> None:
    """Treat measured extrema as scalars and preserve inclusive hard boundaries."""
    section = _section()
    metric = "batter.cut.minimum"
    maximum = _rule("batter.cut.maximum", Bound.MAXIMUM, 2)
    preference = _rule("batter.fill.maximum", Bound.MAXIMUM, 0.5, Severity.SOFT)
    for minimum, status in ((1, RuleStatus.PASS), (1.5, RuleStatus.FAIL)):
        rules = (_rule(metric, Bound.MINIMUM, minimum), maximum, preference)
        register = ProjectRegister(
            DesignBasis(_TEMPLATE.criteria, rules), SCOPE, date(2027, 1, 1), ((preference.ref, 4),)
        )
        batch = profile_batter_observations(register, section, _TEMPLATE, evidence=EVIDENCE)
        assert batch.level_model == section.request.reference_level
        assert batch.observations[0].evidence == EVIDENCE
        result = assess_batter_register(register, section, _TEMPLATE, evidence=EVIDENCE)
        assert tuple(item.effective.status for item in result.report.results) == (
            status,
            RuleStatus.PASS,
            RuleStatus.FAIL,
        )
        assert result.eligible is (status is RuleStatus.PASS)
        assert result.penalty == (2 if minimum == 1 else None)
        observation = result.report.results[0].observation
        assert observation is not None
        assert observation.evidence == EVIDENCE
        assert observation.low == observation.high == 1


def test_unresolved_or_horizontal_batter_cannot_satisfy_hard_rule() -> None:
    """Preserve incomplete and unsupported ratios without assigning defaults."""
    horizontal = _section(first_rise=0)
    partial = _case((((-2, -1), (2, 2), (8, 2)),)).evaluate(_model(_LEFT, _RIGHT)).result
    register = ProjectRegister(
        DesignBasis(_TEMPLATE.criteria, (_rule("batter.cut.minimum", Bound.MINIMUM, 1),)), SCOPE, date(2027, 1, 1)
    )
    for section, reason in ((horizontal, "unrepresentable_batter_ratio"), (partial, "incomplete_section")):
        measurements = measure_batters(section, _TEMPLATE)
        assert reason in {issue.reason for issue in measurements.issues}
        assert measurements.observations(register, EVIDENCE).observations == ()
        assessed = assess_batter_register(register, section, _TEMPLATE, evidence=EVIDENCE)
        assert assessed.report.results[0].effective.status is RuleStatus.UNVERIFIED
        assert not assessed.eligible


def test_reject_foreign_template_revision_and_wrong_operating_case() -> None:
    """Keep geometry and observations pinned to their exact project context."""
    section = _section()
    with pytest.raises(ValueError, match="exact applicable section template"):
        measure_batters(section, replace(_TEMPLATE, ref=replace(REF, revision_id="2")))
    register = ProjectRegister(
        DesignBasis(_TEMPLATE.criteria, (_rule("batter.cut.minimum", Bound.MINIMUM, 1),)), SCOPE, date(2027, 1, 1)
    )
    with pytest.raises(ValueError, match="operating case"):
        measure_batters(section, _TEMPLATE).observations(
            replace(register, scope=replace(SCOPE, case="other")), EVIDENCE
        )
    mismatched = replace(SCOPE, subject=replace(SCOPE.subject, revision_id="2"))
    with pytest.raises(ValueError, match="alignment"):
        measure_batters(section, _TEMPLATE).observations(replace(register, scope=mismatched), EVIDENCE)


def test_validate_applicable_hard_extrema_policy() -> None:
    """Reject an upper bound configured on the minimum batter metric."""
    rule = _rule("batter.cut.minimum", Bound.MAXIMUM, 2)
    with pytest.raises(ValueError, match="bound direction"):
        ProjectRegister(DesignBasis(_TEMPLATE.criteria, (rule,)), SCOPE, date(2027, 1, 1))
    other = replace(_TEMPLATE.criteria, revision_id="other")
    register = ProjectRegister(DesignBasis(other, (replace(rule, direction=Bound.MINIMUM),)), SCOPE, date(2027, 1, 1))
    with pytest.raises(ValueError, match="criteria revision"):
        assess_batter_register(register, _section(), _TEMPLATE, evidence=EVIDENCE)
