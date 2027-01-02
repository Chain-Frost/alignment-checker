"""Verify side and station filtering on resolved synthetic geometry."""

from dataclasses import replace
from datetime import date

import pytest
from test_batter_register import EVIDENCE, SCOPE, _rule, _section  # pyright: ignore[reportPrivateUsage]
from test_sections import _TEMPLATE  # pyright: ignore[reportPrivateUsage]

from alignment_checker.conditional_register import CriteriaConfig
from alignment_checker.conditions import Condition, Context
from alignment_checker.criteria import Bound, DesignBasis
from alignment_checker.criteria_section import assess_batter_side
from alignment_checker.register import ProfileObservations


def test_side_evidence() -> None:
    """The opposite side's passing cut cannot fill a missing right cut observation."""
    section = _section()
    rule = _rule("batter.cut.minimum", Bound.MINIMUM, 1)
    config = CriteriaConfig(
        DesignBasis(_TEMPLATE.criteria, (rule,)), ((rule.ref, Condition(min_chainage_m=1, max_chainage_m=2)),)
    )
    context = Context(side="left")
    for local, expected in ((context, True), (replace(context, side="right"), False)):
        result = assess_batter_side(
            config,
            SCOPE,
            date(2027, 1, 1),
            local,
            section,
            _TEMPLATE,
            evidence=EVIDENCE,
            required_metrics=(rule.metric,),
        )
        assert result.eligible is expected
        if expected:
            observation = result.report.results[0].observation
            assert observation is not None
            cached = ProfileObservations(section.request.reference_level, config.basis.ref, (observation,))
            with pytest.raises(ValueError, match="cannot supply batters"):
                assess_batter_side(
                    config,
                    SCOPE,
                    date(2027, 1, 1),
                    replace(context, side="right"),
                    section,
                    _TEMPLATE,
                    evidence=EVIDENCE,
                    required_metrics=(rule.metric,),
                    additional=cached,
                )
    with pytest.raises(ValueError, match="station"):
        assess_batter_side(
            config,
            SCOPE,
            date(2027, 1, 1),
            replace(context, chainage_m=2),
            section,
            _TEMPLATE,
            evidence=EVIDENCE,
            required_metrics=(rule.metric,),
        )


def test_wrong_earthwork_cannot_drop_stricter_cut_limit() -> None:
    """Resolve the required orientation and reject contradictory caller classifications."""
    rule = _rule("batter.cut.minimum", Bound.MINIMUM, 1)
    strict = replace(rule, ref=replace(rule.ref, entity_id="strict"), limit=2)
    config = CriteriaConfig(
        DesignBasis(_TEMPLATE.criteria, (rule, strict)), ((strict.ref, Condition(earthwork="cut")),)
    )
    section = _section()
    result = assess_batter_side(
        config,
        SCOPE,
        date(2027, 1, 1),
        Context(side="left"),
        section,
        _TEMPLATE,
        evidence=EVIDENCE,
        required_metrics=(rule.metric,),
    )
    assert not result.eligible
    assert result.report.results[1].effective.margins == (-1, -1)
    with pytest.raises(ValueError, match="orientation"):
        assess_batter_side(
            config,
            SCOPE,
            date(2027, 1, 1),
            Context(side="left", earthwork="fill"),
            section,
            _TEMPLATE,
            evidence=EVIDENCE,
            required_metrics=(rule.metric,),
        )
