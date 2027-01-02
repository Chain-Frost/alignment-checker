"""Synthetic fixed-grade comparisons of reviewed floodways and sized culverts."""

from dataclasses import replace
from datetime import date
from decimal import Decimal
from math import inf, nextafter

import pytest
from corridor_control import FRAME, ROAD, STAGE, ref
from test_crossing_search import FLOW, STUDY, choice
from test_culvert_catalogue import rate

from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.crossing_search import CrossingStudy
from alignment_checker.crossing_selection import (
    BoundFloodwayReview,
    CrossingSelection,
    FloodwayCandidate,
    FloodwayReviewBasis,
    select_crossing,
)
from alignment_checker.floodway_parameters import (
    FloodwayDesign,
    FloodwayEvent,
    FloodwayParameters,
    FloodwayResult,
    FloodwayReview,
)
from alignment_checker.pricing import Charge, ChargeKey, FixedPlan, Ledger, MeasureUnit, ValueRange

DAY = date(2027, 1, 1)
CHOICE = choice(4)
SECOND = replace(FLOW, event=ref("second-event"), case=ref("second-case"), source=ref("second-flow"))
STUDY_TWO = replace(
    STUDY,
    cases=(STUDY.cases[0], replace(STUDY.cases[0], event=SECOND.event, case=SECOND.case)),
    flows=(FLOW, SECOND),
)
EVENTS = tuple(
    FloodwayEvent(
        flow.case,
        flow.discharge_m3_s,
        flow.tailwater_rl_m,
        (("depth_m", 0.25), ("velocity_m_s", 1.5)),
    )
    for flow in STUDY_TWO.flows
)
BASE = STUDY.scope.geometry
GEOMETRY = replace(
    BASE,
    profile=replace(
        BASE.profile, elements=(CHOICE.grade,), level_model=CHOICE.profile, reference_offsets=(CHOICE.road,)
    ),
)
SCOPE = ref("common-crossing-capex")
FLOODWAY = ref("low-level-crossing")
PIPE = ref("layout-4/item/P900")
BOX = ref("layout-4/item/B1200")


def _candidate() -> FloodwayCandidate:
    option = FloodwayParameters(
        FLOODWAY,
        ROAD,
        FRAME.vertical_datum,
        35,
        65,
        11.25,
        8,
        2,
        3,
        "concrete",
        0.015,
        STUDY.crown_rules[0][1].source,
        EVENTS,
    )
    design = FloodwayDesign(
        option,
        GEOMETRY,
        STUDY.scope.model.template.ref,
        STUDY.scope.terrain,
        STUDY.inventory.basis.scenario,
        STAGE.entity_id,
        ref("external-model"),
    )
    results = tuple(FloodwayResult(design, event.ref, ref(f"output-{i}"), 0.25, 1.5) for i, event in enumerate(EVENTS))
    basis = FloodwayReviewBasis(STUDY.scope, STUDY.crossing, STAGE, STUDY.crossfall)
    reviews = tuple(
        BoundFloodwayReview(FloodwayReview(ref(f"review-{i}"), result), basis) for i, result in enumerate(results)
    )
    charge = Charge(
        ChargeKey(FLOODWAY, STAGE, FLOODWAY, "floodway", Ledger.CAPEX, MeasureUnit.COUNT),
        ValueRange.exact(Decimal(1)),
        SCOPE,
        RuleStatus.PASS,
    )
    plan = FixedPlan(FLOODWAY, CHOICE.profile, SCOPE, (Ledger.CAPEX,), (charge,), (), ())
    return FloodwayCandidate(design, results, reviews, plan)


def _study(cost: int | ValueRange) -> CrossingStudy:
    floodway_rate = replace(rate("floodway", MeasureUnit.COUNT, 2100), stage=STAGE)
    if isinstance(cost, int):
        cost = ValueRange.exact(Decimal(cost))
    book = replace(STUDY_TWO.book, rates=(*STUDY_TWO.book.rates, replace(floodway_rate, value=cost)))
    return replace(STUDY_TWO, book=book)


def _run(candidate: FloodwayCandidate, cost: int | ValueRange = 2100) -> CrossingSelection:
    return select_crossing(_study(cost), CHOICE, EVENTS, (candidate,), DAY, cost_scope=SCOPE)


@pytest.mark.parametrize(("cost", "selected"), [(2100, FLOODWAY), (2400, BOX), (2300, None)])
def test_select_only_feasible_crossings(cost: int, selected: RevisionRef | None) -> None:
    """A cheaper pipe fails, while the box and floodway meet their case limits."""
    decision = _run(_candidate(), cost)
    pipe, box, floodway = decision.alternatives
    assert (pipe.ref, pipe.status, pipe.capex) == (PIPE, RuleStatus.FAIL, ValueRange.exact(Decimal(1900)))
    assert (box.ref, box.status, box.capex) == (BOX, RuleStatus.PASS, ValueRange.exact(Decimal(2300)))
    assert floodway.status is RuleStatus.PASS
    assert floodway.floodway is not None
    assert all(item.effective.margins == (0, 0) for report in floodway.floodway.reports for item in report.results)
    assert decision.complete
    assert decision.selected == selected
    assert decision.contenders == ((BOX, FLOODWAY) if selected is None else (selected,))


def test_preserve_uncertain_prices_and_selection_order() -> None:
    """Keep both contenders when the lowest central estimate is inconclusive."""
    price = ValueRange(Decimal(2200), Decimal(2250), Decimal(2400))
    study = _study(price)
    result = select_crossing(study, CHOICE, EVENTS, (_candidate(),), DAY, cost_scope=SCOPE)
    reversed_study = replace(study, items=study.items[::-1])
    reversed_result = select_crossing(reversed_study, CHOICE, EVENTS, (_candidate(),), DAY, cost_scope=SCOPE)
    for decision in (result, reversed_result):
        assert decision.complete
        assert decision.selected is None
        assert set(decision.contenders) == {BOX, FLOODWAY}


def test_missing_or_stale_evidence_keeps_selection_open() -> None:
    """Incomplete prices, omitted event outputs and outdated approvals withhold selection."""
    candidate = _candidate()
    breach = replace(candidate.results[0], depth_m=nextafter(0.25, inf))
    changed = (breach, candidate.results[1])
    for unknown in (
        replace(candidate, results=candidate.results[:1]),
        replace(candidate, results=changed),
        replace(candidate, cost_plan=None),
    ):
        result = _run(unknown)
        assert result.alternatives[-1].status is RuleStatus.UNVERIFIED
        assert result.contenders == (BOX,)
        assert not result.complete
        assert result.selected is None
    bound = replace(candidate.reviews[0], review=FloodwayReview(ref("new-review"), breach))
    approved_breach = replace(candidate, results=(breach,), reviews=(bound,))
    result = _run(approved_breach)
    assert result.alternatives[-1].status is RuleStatus.FAIL
    assert result.selected == BOX


def test_refuse_stale_configurations() -> None:
    """Reject incomplete case policy and evidence bound to old grade, model or cost scope."""
    candidate = _candidate()
    plan = candidate.cost_plan
    assert plan is not None
    with pytest.raises(ValueError, match="boundary conditions"):
        select_crossing(_study(2100), CHOICE, EVENTS[:1], (candidate,), DAY, cost_scope=SCOPE)
    changed = replace(EVENTS[1], tailwater_rl_m=9.5)
    with pytest.raises(ValueError, match="boundary conditions"):
        select_crossing(_study(2100), CHOICE, (EVENTS[0], changed), (candidate,), DAY, cost_scope=SCOPE)
    changed = replace(EVENTS[1], maxima=(("depth_m", 0.25),))
    design = replace(candidate.design, option=replace(candidate.design.option, events=(EVENTS[0], changed)))
    with pytest.raises(ValueError, match="case and limits"):
        _run(replace(candidate, design=design))
    with pytest.raises(ValueError, match="candidate profile"):
        select_crossing(_study(2100), choice(5), EVENTS, (candidate,), DAY, cost_scope=SCOPE)
    with pytest.raises(ValueError, match="stale floodway evidence"):
        _run(replace(candidate, design=replace(candidate.design, model=ref("updated-model"))))
    with pytest.raises(ValueError, match="CAPEX plan"):
        _run(replace(candidate, cost_plan=replace(plan, scope_evidence=ref("old-cost-scope"))))


def test_unsupported_culvert_layout_keeps_all_stock_rows() -> None:
    """Preserve the unsupported geometry for each product without choosing the floodway."""
    study = _study(2100)
    empty = replace(study, mesh=replace(study.mesh, faces=()))
    result = select_crossing(empty, CHOICE, EVENTS, (_candidate(),), DAY, cost_scope=SCOPE)
    assert tuple(row.ref for row in result.alternatives) == (PIPE, BOX, FLOODWAY)
    assert all(row.status is RuleStatus.UNVERIFIED and row.issues for row in result.alternatives[:2])
    assert result.contenders == (FLOODWAY,)
    assert result.selected is None


def test_review_requires_current_formation_crossfall_and_stage_revision() -> None:
    """An unchanged template and stage ID cannot carry obsolete model review."""
    study = _study(2100)
    candidate = _candidate()
    model = replace(study.scope.model, rule_set=ref("updated-formation-rules"))
    stage = replace(STAGE, revision_id="2")
    stage_model = replace(
        study.scope.model, stage=stage, rules=tuple(replace(rule, stage=stage) for rule in study.scope.model.rules)
    )
    updated_stage = replace(
        study,
        scope=replace(study.scope, model=stage_model),
        inventory=replace(study.inventory, basis=replace(study.inventory.basis, stage=stage)),
        book=replace(study.book, rates=tuple(replace(rate, stage=stage) for rate in study.book.rates)),
    )
    for changed in (
        replace(study, scope=replace(study.scope, model=model)),
        replace(study, crossfall=0.015625),
        updated_stage,
    ):
        result = select_crossing(changed, CHOICE, EVENTS, (replace(candidate, cost_plan=None),), DAY, cost_scope=SCOPE)
        floodway = result.alternatives[-1]
        assert floodway.floodway is not None
        assert floodway.floodway.status is RuleStatus.UNVERIFIED
        assert "STALE_FLOODWAY_REVIEW_BASIS" in floodway.issues
        assert result.selected is None
