"""Check finite road choices against independent coupled readings and CAPEX arithmetic."""

from collections.abc import Callable
from dataclasses import replace
from datetime import date
from decimal import Decimal
from math import inf, nextafter

import pytest

from alignment_checker.assessment import Stop
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.coupled_crossings import (
    AlignmentAlternative,
    CapitalEvidence,
    ConfigurationEvidence,
    CoupledConfiguration,
    CoupledEvent,
    CoupledObservation,
    CoupledReview,
    CoupledScope,
    CoupledSelection,
    CrossingCatalogue,
    CrossingOption,
    select_coupled_crossings,
)
from alignment_checker.criteria import Bound, Criterion, Departure, DesignBasis, Observation, Scope, Severity, Source
from alignment_checker.formation import Coverage
from alignment_checker.pricing import (
    CarbonBasis,
    Charge,
    ChargeKey,
    FinancialBasis,
    FixedPlan,
    HardCheck,
    Ledger,
    MeasureUnit,
    Rate,
    RateBook,
    Rounding,
    RoundingPolicy,
    ValueRange,
)
from alignment_checker.waterways import CrossingKey


def _ref(name: str) -> RevisionRef:
    return RevisionRef("coupled fixture", name, "1")


_DATE = date(2027, 1, 1)
_STAGE = _ref("operation")
_RATE_BOOK = _ref("rates")
_APPROVAL = _ref("approval")
_METRIC = "property.afflux"
_LIMIT = 0.25
_REVIEW = Source("fixture", "synthetic case", "1", "model", "paired peak RLs", "approval")
_RULE = Criterion(_ref("afflux"), _REVIEW, "road", _METRIC, "m", Bound.MAXIMUM, _LIMIT, Severity.HARD)
_EVENT = CoupledEvent(
    _ref("flood"),
    _ref("base flood"),
    _ref("base boundaries"),
    _ref("coupled model basis"),
    DesignBasis(_ref("limits"), (_RULE,)),
)
_BLOCKED = replace(_EVENT, case=_ref("blocked flood"), boundary=_ref("blocked boundaries"))
_SCOPE = CoupledScope(
    _ref("study"), _ref("scenario"), _STAGE, _RATE_BOOK, _ref("capex scope"), (_ref("footprint"),), (_EVENT, _BLOCKED)
)
_ROUND = RoundingPolicy(2, Rounding.HALF_EVEN)
_BOOK = RateBook(
    _RATE_BOOK,
    FinancialBasis("AUD", _DATE, "real", "fixture", _ROUND),
    CarbonBasis(_ref("carbon"), "fixture", "fixture", _ROUND),
    (
        Rate(
            Ledger.CAPEX,
            _STAGE,
            "installed",
            MeasureUnit.M,
            None,
            None,
            ValueRange.exact(Decimal(100)),
            ("installed work",),
            _APPROVAL,
        ),
    ),
)


def _alternative(name: str) -> AlignmentAlternative:
    road = _ref(name)
    graph = _ref("river network")
    keys = tuple(CrossingKey(graph, road, _ref(site), 0) for site in ("upstream", "downstream"))
    inventory = (
        CrossingCatalogue(
            keys[0],
            (
                CrossingOption(_ref(f"{name} small"), (_ref(f"{name} small culvert"),)),
                CrossingOption(_ref(f"{name} large"), (_ref(f"{name} large culvert"),)),
            ),
        ),
        CrossingCatalogue(
            keys[1],
            (
                CrossingOption(_ref(f"{name} floodway"), floodway=_ref(f"{name} floodway")),
                CrossingOption(
                    _ref(f"{name} relief"), (_ref(f"{name} downstream culvert"),), _ref(f"{name} relief floodway")
                ),
            ),
        ),
    )
    return AlignmentAlternative(
        _ref(f"{name} alternative"),
        road,
        _ref(f"{name} profile"),
        _ref("terrain"),
        _ref(f"{name} formation"),
        "local Z",
        _ref(f"{name} occurrences"),
        keys,
        inventory,
    )


_ALTERNATIVES = (_alternative("west"), _alternative("east"))


def _name(config: CoupledConfiguration) -> tuple[str, str, str]:
    upper, lower = config.options
    route = config.alternative.alignment.entity_id
    return route, upper.ref.entity_id.removeprefix(f"{route} "), lower.ref.entity_id.removeprefix(f"{route} ")


def _evidence(config: CoupledConfiguration) -> ConfigurationEvidence:
    route, upstream, downstream = _name(config)
    ref = _ref(f"{route} {upstream} {downstream} audited")
    scope = config.scope
    reviewed: list[CoupledReview] = []
    for event in scope.events:
        # Base flood passes. Blocking the downstream floodway raises the
        # property peak for the small upstream culvert on either alignment.
        afflux = 0.125
        if event.case == _BLOCKED.case:
            if upstream == "small" and downstream == "floodway":
                afflux = nextafter(_LIMIT, inf)
            elif downstream == "relief":
                afflux = _LIMIT
        result = _ref(f"{ref.entity_id} {event.case.entity_id} result")
        local = Scope(config.alternative.ref, scope.scenario, scope.stage.entity_id, event.case.entity_id, "road")
        model = CoupledObservation(
            config,
            event,
            _ref(f"{ref.entity_id} model"),
            result,
            Coverage.COMPLETE,
            True,
            True,
            (Observation(result, local, _METRIC, "m", afflux, afflux),),
        )
        reviewed.append(CoupledReview(model, _APPROVAL, model))

    # 10/14 m of upper works + 5/8 m of lower works. East needs 2 m of
    # additional road work. The west large + floodway footprint is excluded.
    lengths = (10 if upstream == "small" else 14, 5 if downstream == "floodway" else 8, 2 if route == "east" else 0)
    charges = tuple(
        Charge(
            ChargeKey(ref, scope.stage, _ref(name), "installed", Ledger.CAPEX, MeasureUnit.M),
            ValueRange.exact(Decimal(length)),
            _APPROVAL,
            RuleStatus.PASS,
        )
        for name, length in zip(("upper works", "lower works", "changed roads"), lengths, strict=True)
    )
    status = RuleStatus.FAIL if (route, upstream, downstream) == ("west", "large", "floodway") else RuleStatus.PASS
    checks = (HardCheck(ref, scope.hard_rules[0], status, _APPROVAL),)
    plan = FixedPlan(ref, scope.scenario, scope.cost_scope, (Ledger.CAPEX,), charges, scope.hard_rules, checks)
    return ConfigurationEvidence(
        config,
        ref,
        checks,
        tuple(reviewed),
        CapitalEvidence(config, _ref("charge inventory"), tuple(c.key for c in charges), plan),
    )


def _select(
    assess: Callable[[CoupledConfiguration], ConfigurationEvidence | None] = _evidence,
    *,
    budget: int = 8,
    alternatives: tuple[AlignmentAlternative, ...] = _ALTERNATIVES,
) -> CoupledSelection:
    return select_coupled_crossings(_SCOPE, alternatives, assess, _BOOK, _DATE, budget=budget)


@pytest.mark.parametrize("alternatives", [_ALTERNATIVES, _ALTERNATIVES[::-1]])
def test_whole_configuration_oracle(alternatives: tuple[AlignmentAlternative, ...]) -> None:
    """Select west small plus relief after checking both events for all assignments."""
    result = _select(alternatives=alternatives)
    assert result.stop is Stop.COMPLETE
    assert result.total_configurations == 8
    assert result.selected is not None
    assert _name(result.selected) == ("west", "small", "relief")
    assert result.contenders == (result.selected,)
    assert not result.all_failed
    assert {
        _name(row.configuration): (row.capex.central, row.status) for row in result.trials if row.capex is not None
    } == {
        ("west", "small", "floodway"): (Decimal(1500), RuleStatus.FAIL),
        ("west", "small", "relief"): (Decimal(1800), RuleStatus.PASS),
        ("west", "large", "floodway"): (Decimal(1900), RuleStatus.FAIL),
        ("west", "large", "relief"): (Decimal(2200), RuleStatus.PASS),
        ("east", "small", "floodway"): (Decimal(1700), RuleStatus.FAIL),
        ("east", "small", "relief"): (Decimal(2000), RuleStatus.PASS),
        ("east", "large", "floodway"): (Decimal(2100), RuleStatus.PASS),
        ("east", "large", "relief"): (Decimal(2400), RuleStatus.PASS),
    }
    selected = next(row for row in result.trials if row.configuration == result.selected)
    _, blocked = selected.events
    assert blocked.report is not None
    assert blocked.report.results[0].effective.margins == (0, 0)


@pytest.mark.parametrize(
    ("defect", "expected"),
    [
        ("missing case", "MISSING_EVENT"),
        ("old boundary", "STALE_EVENT_BINDING"),
        ("isolated layout", "STALE_EVENT_BINDING"),
        ("amended result", "STALE_EVENT_REVIEW"),
        ("partial domain", "INCOMPLETE_OR_UNSUITABLE_MODEL"),
        ("uncertain peak", "UNRESOLVED_EVENT_CRITERIA"),
        ("missing costs", "MISSING_CAPEX"),
        ("price inventory", "INCOMPLETE_OR_INCOMPARABLE_CAPEX_SCOPE"),
        ("old capex basis", "STALE_CAPEX_BINDING"),
    ],
)
def test_unresolved_competitor_withholds_selection(defect: str, expected: str) -> None:
    """Withhold selection when a potentially competitive row remains unresolved."""

    def amend(config: CoupledConfiguration) -> ConfigurationEvidence:
        evidence = _evidence(config)
        if _name(config) != ("west", "small", "relief"):
            return evidence
        base, blocked = evidence.events
        if defect == "missing case":
            return replace(evidence, events=(base,))
        if defect == "missing costs":
            return replace(evidence, capital=None)
        if defect in ("price inventory", "old capex basis"):
            assert evidence.capital is not None
            capex = evidence.capital
            capex = (
                replace(capex, charges=capex.charges[:-1])
                if defect == "price inventory"
                else replace(capex, plan=replace(capex.plan, scope_evidence=_ref("superseded cost scope")))
            )
            return replace(evidence, capital=capex)
        obs = blocked.current
        if defect == "old boundary":
            obs = replace(obs, event=replace(obs.event, boundary=_ref("old boundary")))
        elif defect == "isolated layout":
            obs = replace(obs, configuration=replace(config, options=config.options[:1]))
        elif defect == "partial domain":
            obs = replace(obs, coverage=Coverage.PARTIAL)
        else:
            (measurement,) = obs.observations
            obs = replace(obs, observations=(replace(measurement, high=nextafter(_LIMIT, inf)),))
        current = replace(blocked, current=obs, approved=blocked.approved if defect == "amended result" else obs)
        return replace(evidence, events=(base, current))

    result = _select(amend)
    row = result.trials[1]
    assert expected in row.issues
    assert row.status is RuleStatus.UNVERIFIED
    assert result.selected is None
    assert result.contenders


def test_budget_caps_without_relabeling_feasibility() -> None:
    """A verified incumbent from a prefix cannot close the search."""
    attempted: list[tuple[str, str, str]] = []

    def record(config: CoupledConfiguration) -> ConfigurationEvidence:
        attempted.append(_name(config))
        return _evidence(config)

    result = _select(record, budget=2)
    assert attempted == [("west", "small", "floodway"), ("west", "small", "relief")]
    assert result.stop is Stop.CAPPED
    assert len(result.trials) == 2 < result.total_configurations
    assert result.selected is None
    assert not result.all_failed
    assert result.contenders == (result.trials[1].configuration,)


def test_failure_dominates_missing_prices() -> None:
    """Establish finite-set infeasibility independently of valuation."""

    def all_fail(config: CoupledConfiguration) -> ConfigurationEvidence:
        evidence = _evidence(config)
        (check,) = evidence.checks
        return replace(evidence, checks=(replace(check, status=RuleStatus.FAIL),), capital=None)

    result = _select(all_fail)
    assert result.all_failed
    assert result.selected is None
    assert not result.contenders
    assert not _select(all_fail, budget=7).all_failed


def test_touching_capex_intervals_remain_contenders() -> None:
    """Keep both verified options when the winning high equals a competitor's low."""

    def uncertain(config: CoupledConfiguration) -> ConfigurationEvidence:
        evidence = _evidence(config)
        if _name(config) != ("west", "small", "relief"):
            return evidence
        assert evidence.capital is not None
        plan = evidence.capital.plan
        first, *rest = plan.charges
        charge = replace(first, quantity=ValueRange(Decimal(10), Decimal(10), Decimal(12)))
        return replace(evidence, capital=replace(evidence.capital, plan=replace(plan, charges=(charge, *rest))))

    result = _select(uncertain)
    assert tuple(_name(row) for row in result.contenders) == (("west", "small", "relief"), ("east", "small", "relief"))
    assert result.selected is None


def test_missing_crossing_rejects_inventory_before_evaluation() -> None:
    """Independent occurrence inventory detects an omitted downstream site."""
    west, east = _ALTERNATIVES
    with pytest.raises(ValueError, match="Missing, extra or repeated crossing occurrence"):
        _select(alternatives=(replace(west, catalogues=west.catalogues[:1]), east))


def test_profile_change_invalidates_stored_configuration_evidence() -> None:
    """A revised profile cannot inherit the earlier model, gate and price records."""
    old = _select().trials[1]
    west, east = _ALTERNATIVES
    revised = replace(west, profile=replace(west.profile, revision_id="2"))

    def stale(config: CoupledConfiguration) -> ConfigurationEvidence | None:
        return old.evidence if _name(config) == ("west", "small", "relief") else _evidence(config)

    result = _select(stale, alternatives=(revised, east))
    assert result.trials[1].issues == ("STALE_CONFIGURATION_EVIDENCE",)
    assert result.trials[1].status is RuleStatus.UNVERIFIED
    assert result.selected is None


@pytest.mark.parametrize("permitted", [True, False])
def test_construction_cost_stages_use_the_independent_inventory(*, permitted: bool) -> None:
    """Admit scoped construction charges without changing the hydraulic stage."""
    construction = _ref("construction")
    scope = replace(_SCOPE, capital_stages=(construction, _STAGE) if permitted else ())
    (rate,) = _BOOK.rates
    book = replace(_BOOK, rates=(rate, replace(rate, stage=construction)))

    def assess(config: CoupledConfiguration) -> ConfigurationEvidence:
        evidence = _evidence(config)
        assert evidence.capital is not None
        capital = evidence.capital
        first, *rest = capital.plan.charges
        updated = replace(first, key=replace(first.key, stage=construction))
        charges = (updated, *rest)
        plan = replace(capital.plan, charges=charges)
        return replace(evidence, capital=replace(capital, plan=plan, charges=tuple(c.key for c in charges)))

    result = select_coupled_crossings(scope, _ALTERNATIVES, assess, book, _DATE, budget=8)
    row = result.trials[1]
    if permitted:
        assert row.capex == ValueRange.exact(Decimal(1800))
        assert result.selected == row.configuration
        assert all(event.status is RuleStatus.PASS for event in row.events)
    else:
        assert row.issues == ("STALE_CAPEX_BINDING",)
        assert row.status is RuleStatus.UNVERIFIED
        assert result.selected is None


def test_repeated_capital_stage_revisions_are_invalid() -> None:
    """Keep one approved revision per charge-stage identity."""
    scope = replace(_SCOPE, capital_stages=(_STAGE, replace(_STAGE, revision_id="2")))
    with pytest.raises(ValueError, match="distinct revision identities"):
        select_coupled_crossings(scope, _ALTERNATIVES, _evidence, _BOOK, _DATE, budget=8)


def test_same_criterion_revision_cannot_carry_conflicting_limits() -> None:
    """Require consistent approved evidence across cases sharing a rule."""
    inconsistent = replace(_BLOCKED, criteria=replace(_BLOCKED.criteria, rules=(replace(_RULE, limit=0.5),)))
    scope = replace(_SCOPE, events=(_EVENT, inconsistent))
    with pytest.raises(ValueError, match="Conflicting criterion definitions"):
        select_coupled_crossings(scope, _ALTERNATIVES, _evidence, _BOOK, _DATE, budget=8)


def test_same_installed_structure_cannot_belong_to_two_crossings() -> None:
    """Reject a simultaneous assignment that reuses one physical culvert."""
    west, east = _ALTERNATIVES
    upstream, downstream = west.catalogues
    floodway, relief = downstream.options
    revised = replace(downstream, options=(floodway, replace(relief, culverts=upstream.options[0].culverts)))
    with pytest.raises(ValueError, match="assigned to multiple crossings"):
        _select(alternatives=(replace(west, catalogues=(upstream, revised)), east))


def test_rebound_model_output_cannot_reuse_result_revision() -> None:
    """Reject independently approved outputs that conflict at one revision."""

    def reused(config: CoupledConfiguration) -> ConfigurationEvidence:
        evidence = _evidence(config)
        base, blocked = evidence.events
        rerun = blocked.current
        (obs,) = rerun.observations
        rerun = replace(rerun, result=base.current.result, observations=(replace(obs, evidence=base.current.result),))
        return replace(evidence, events=(base, replace(blocked, current=rerun, approved=rerun)))

    with pytest.raises(ValueError, match="Conflicting coupled model outputs"):
        _select(reused)


def test_rebound_audit_cannot_reuse_configuration_evidence_revision() -> None:
    """Reject configuration audit IDs that alias two physically different assignments."""

    def reused(config: CoupledConfiguration) -> ConfigurationEvidence:
        evidence = _evidence(config)
        ref = _ref("inappropriately shared audit")
        assert evidence.capital is not None
        checks = tuple(replace(check, plan=ref) for check in evidence.checks)
        plan = replace(evidence.capital.plan, revision=ref, hard_checks=checks)
        return replace(evidence, ref=ref, checks=checks, capital=replace(evidence.capital, plan=plan))

    with pytest.raises(ValueError, match="evidence revision is assigned to multiple configurations"):
        _select(reused)


def _departure_event(event: CoupledEvent, basis: RevisionRef) -> CoupledEvent:
    local = Scope(_ALTERNATIVES[0].ref, _SCOPE.scenario, _STAGE.entity_id, event.case.entity_id, "road")
    departure = Departure(
        _ref("test departure"),
        _RULE.ref,
        local,
        _RULE.source.authority,
        "approval",
        "synthetic departure",
        _DATE,
        _DATE,
        0.5,
    )
    return replace(event, criteria=replace(event.criteria, ref=basis, departures=(departure,)))


def test_same_design_basis_revision_cannot_change_departures() -> None:
    """A substituted approval cannot change ranking under an unchanged basis ID."""
    amended = _departure_event(_BLOCKED, _EVENT.criteria.ref)
    scope = replace(_SCOPE, events=(_EVENT, amended))
    with pytest.raises(ValueError, match="Conflicting design basis definitions"):
        select_coupled_crossings(scope, _ALTERNATIVES, _evidence, _BOOK, _DATE, budget=8)


def test_same_departure_revision_cannot_change_applicable_case() -> None:
    """Preserve scoped departure identity across distinct rule inventories."""
    base = _departure_event(_EVENT, _EVENT.criteria.ref)
    amended = _departure_event(_BLOCKED, _ref("blocked criteria"))
    scope = replace(_SCOPE, events=(base, amended))
    with pytest.raises(ValueError, match="Conflicting departure definitions"):
        select_coupled_crossings(scope, _ALTERNATIVES, _evidence, _BOOK, _DATE, budget=8)
