"""VER-04 independent nine-pair local hydraulic screening control."""

from collections.abc import Callable
from dataclasses import replace
from itertools import permutations

import pytest
import test_joint_local as fixture
from test_culvert_screen import OPTIONS as PIPES
from test_culvert_screen import SUB
from test_joint_local import _assess, _bind, _ref  # pyright: ignore[reportPrivateUsage]

from alignment_checker.assessment import Evidence, Interval, Stop
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.culvert_screen import CrossingLevels, DesignFlow, OptionAssessment
from alignment_checker.formation import AssetKind
from alignment_checker.geometry import Approach
from alignment_checker.hydraulic_search import (
    HydraulicInventory,
    HydraulicSearch,
    HydraulicSite,
    search_hydraulic_corridors,
)
from alignment_checker.local_plan import LocalPlanOption
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.waterways import CrossingKey

COSTS = {"900": 1000, "1200": 2000, "1500": 3000}


def _resolve(g: AlignmentGeometry) -> HydraulicInventory:
    (point,) = g.plan.inverse(
        3100,
        492,
        spatial_context=fixture.FRAME.ref,
        station_tolerance_m=fixture.METRES,
        distance_tolerance_m=fixture.METRES,
    )
    assert point.distance_m == pytest.approx(0, abs=fixture.METRES, rel=0)
    s = point.sample.location.s_m
    z = g.profile.evaluate(s, Approach.FROM_HIGHER_S).elevation_m
    key = CrossingKey(_ref("network"), g.profile.alignment, _ref("river"), 0)
    levels = CrossingLevels(
        key,
        g.profile.level_model,
        _ref("formation"),
        AssetKind.ROAD,
        "local Z",
        (("overflow_crest", z + 1), ("subgrade", z)),
    )
    rule = replace(SUB, ref=_ref("clearance"), limit=1.2)
    flow = DesignFlow(key, _ref("base"), _ref("event"), _ref("flow"), 1, _ref("boundary"), 9.9, "local Z", (rule,))
    options = tuple(replace(p, ref=_ref(p.ref.entity_id), crossing=key, generated_for=levels) for p in PIPES)
    site = HydraulicSite(s, levels, (flow,), options)
    return HydraulicInventory(fixture.SCOPE.basis, ((key, (flow,)),), (site,))


def _value(g: AlignmentGeometry, choices: tuple[OptionAssessment, ...]) -> Evidence:
    (choice,) = choices
    assert choice.status is RuleStatus.PASS
    row = _assess(g)
    fill, length = row.values
    amount = fill.low + COSTS[choice.option.ref.entity_id]
    checks = tuple(check for check in row.checks if check[0] == fixture.FOOTPRINT)
    return replace(row, checks=checks, values=(Interval(fill.objective, amount, amount), length))


def _search(
    options: tuple[LocalPlanOption, ...],
    resolve: Callable[[AlignmentGeometry], HydraulicInventory | None] = _resolve,
) -> HydraulicSearch:
    return search_hydraulic_corridors(
        fixture.PROBLEM,
        options,
        fixture.SCOPE,
        _bind,
        resolve,
        _value,
        plan_rule=fixture.PLAN,
        profile_rule=fixture.PROFILE,
        footprint_rule=fixture.FOOTPRINT,
        hydraulic_rule=fixture.CROSSING,
        plan_budget=3,
        profile_budget=9,
    )


def test_oracle() -> None:
    """Only lift 2 admits the 1200 mm pipe. The protected point eliminates R100."""
    expected: RevisionRef | None = None
    for order in permutations(fixture.OPTIONS):
        result = _search(order)
        assert result.search.stop is Stop.COMPLETE
        assert len(result.trials) == 9
        assert sum(t.status is RuleStatus.PASS for t in result.trials) == 3
        for attempt in result.search.attempts:
            assert attempt.profiles is not None
            rows = attempt.profiles.scan.evaluated
            assert len(rows) == 3
            assert all(r.status(fixture.SCOPE) is RuleStatus.FAIL for r in rows[:2])
            radius = attempt.plan.option.option_id
            assert rows[2].status(fixture.SCOPE) is (RuleStatus.FAIL if radius == "100" else RuleStatus.PASS)
            assert rows[2].values[0].low == pytest.approx(2512, abs=1e-9, rel=0)
            if radius == "120":
                expected = rows[2].candidate
        assert result.search.frontier == (expected,)


def test_unknown() -> None:
    """An unresolved occurrence inventory cannot release a candidate for pricing."""
    result = _search(fixture.OPTIONS, lambda _: None)
    assert not result.search.frontier
    assert len(result.trials) == 9
    assert all(t.status is RuleStatus.UNVERIFIED for t in result.trials)


@pytest.mark.parametrize("defect", ["level", "event", "site", "basis", "flow", "boundary", "rules"])
def test_stale_inventory(defect: str) -> None:
    """Reject lost events, duplicate occurrences and stale physical levels."""

    def stale(g: AlignmentGeometry) -> HydraulicInventory:
        original = _resolve(g)
        (site,) = original.sites
        if defect == "basis":
            return replace(original, basis=_ref("old-basis"))
        if defect == "site":
            return replace(original, sites=(site, site))
        if defect == "event":
            return replace(original, sites=(replace(site, flows=()),))
        if defect in ("flow", "boundary", "rules"):
            (flow,) = site.flows
            changed = {
                "flow": replace(flow, discharge_m3_s=0.5),
                "boundary": replace(flow, tailwater_source=_ref("obsolete")),
                "rules": replace(flow, requirements=(replace(flow.requirements[0], limit=0),)),
            }
            return replace(original, sites=(replace(site, flows=(changed[defect],)),))
        levels = replace(site.levels, levels_m=(("subgrade", 999),))
        return replace(original, sites=(replace(site, levels=levels),))

    with pytest.raises(ValueError, match=r"subgrade|event inventory|duplicate|comparison basis"):
        _search(fixture.OPTIONS, stale)


@pytest.mark.parametrize("defect", ["missing", "previous-profile", "previous-formation"])
def test_candidate_option_binding(defect: str) -> None:
    """An otherwise valid catalogue cannot include an option from an unverified design."""

    def stale(g: AlignmentGeometry) -> HydraulicInventory:
        inventory = _resolve(g)
        (site,) = inventory.sites
        levels = site.levels
        binding = {
            "missing": None,
            "previous-profile": replace(levels, profile=_ref("old-profile")),
            "previous-formation": replace(levels, formation=_ref("old-formation")),
        }[defect]
        first, second, third = site.options
        options = (first, replace(second, generated_for=binding), third)
        return replace(inventory, sites=(replace(site, options=options),))

    with pytest.raises(ValueError, match="crossing levels"):
        _search(fixture.OPTIONS, stale)


def test_conflicting_rule_revision_across_candidates() -> None:
    """Matching site and manifest edits cannot redefine a pinned clearance mid-search."""

    def changed(g: AlignmentGeometry) -> HydraulicInventory:
        inventory = _resolve(g)
        (site,) = inventory.sites
        (flow,) = site.flows
        (rule,) = flow.requirements
        if g.profile.alignment.entity_id.endswith("/120"):
            flows = (replace(flow, requirements=(replace(rule, limit=0),)),)
            return replace(inventory, required=((flow.crossing, flows),), sites=(replace(site, flows=flows),))
        return inventory

    with pytest.raises(ValueError, match="Conflicting hydraulic criterion"):
        _search(fixture.OPTIONS, changed)


@pytest.mark.parametrize("change", ["rule", "flow", "tailwater"])
def test_same_plan_keeps_approved_manifest(change: str) -> None:
    """A lift cannot quietly change both copies of the approved design case."""

    def drift(g: AlignmentGeometry) -> HydraulicInventory:
        inventory = _resolve(g)
        (site,) = inventory.sites
        (flow,) = site.flows
        (rule,) = flow.requirements
        extra = replace(rule, ref=_ref("other-clearance"), limit=0)
        flow = replace(flow, requirements=(rule, extra))
        if dict(site.levels.levels_m)["subgrade"] == 11:
            flow = {
                "rule": replace(flow, requirements=(extra,)),
                "flow": replace(flow, discharge_m3_s=0.5),
                "tailwater": replace(flow, tailwater_rl_m=9.8),
            }[change]
        return replace(inventory, required=((flow.crossing, (flow,)),), sites=(replace(site, flows=(flow,)),))

    with pytest.raises(ValueError, match="manifest changed"):
        _search(fixture.OPTIONS, drift)


@pytest.mark.parametrize("outer", [True, False])
def test_mutable_manifest(outer: bool) -> None:
    """A resolver cannot mutate an earlier manifest through an aliased list."""

    def mutable(g: AlignmentGeometry) -> HydraulicInventory:
        inventory = _resolve(g)
        (pair,) = inventory.required
        return replace(inventory, required=[pair] if outer else (list(pair),))

    with pytest.raises(ValueError, match="immutable hydraulic manifest"):
        _search(fixture.OPTIONS, mutable)
