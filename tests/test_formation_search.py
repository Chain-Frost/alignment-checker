"""Synthetic two-sided fill on a uniform 100 m road."""

from dataclasses import replace

import pytest
from corridor_control import model_for, ref
from test_corridor_criteria import BASE, policy

from alignment_checker.assessment import Evidence, Interval, Objective, Scope
from alignment_checker.conditions import Condition
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.formation_search import select_formations
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.sections import SideLeg
from alignment_checker.terrain_formation import FormationPlan

GATE = policy(Condition(min_height_m=1))
COST = Objective("cost", "AUD")
LAND = ref("land")
SCOPE = Scope(ref("comparison"), (GATE.rule, LAND), (COST,))
MODEL = model_for()
FLAT = replace(
    MODEL,
    rule_set=ref("flat-rules"),
    treatments=(replace(MODEL.treatments[0], legs=(SideLeg("batter", 6, -2, True),)),),
)
OPTIONS = ((ref("steep"), MODEL), (ref("flat"), FLAT))


def test_select() -> None:
    """A 2H:1V batter is excluded before pricing, 3H:1V meets the inclusive bound."""

    def assess(key: RevisionRef, g: AlignmentGeometry, p: FormationPlan) -> Evidence:
        assert g == BASE
        assert p.model == FLAT
        return Evidence(key, SCOPE.basis, ((LAND, RuleStatus.PASS),), (Interval(COST, 20, 20),))

    result = select_formations(BASE, GATE, SCOPE, OPTIONS, assess, footprint_rule=LAND)
    assert result.selected == (ref("flat"),)
    assert result.trials[0].check.status is RuleStatus.FAIL
    assert not select_formations(
        BASE, GATE, SCOPE, OPTIONS, lambda k, g, p: replace(assess(k, g, p), checks=()), footprint_rule=LAND
    ).selected
    with pytest.raises(ValueError, match="candidate"):
        select_formations(
            BASE,
            GATE,
            SCOPE,
            OPTIONS,
            lambda k, g, p: replace(assess(k, g, p), candidate=ref("steep")),
            footprint_rule=LAND,
        )
    with pytest.raises(ValueError, match="context"):
        select_formations(
            BASE,
            GATE,
            SCOPE,
            ((ref("switch"), replace(FLAT, assessment_policy=ref("other"))),),
            assess,
            footprint_rule=LAND,
        )
