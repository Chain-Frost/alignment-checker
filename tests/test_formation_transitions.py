"""Check approved station-derived transitions and section-kernel integration."""

from dataclasses import replace

import pytest
from corridor_control import ASSET, FRAME, ROAD, model_for, ref, round_trip, section_at

from alignment_checker.contracts import RuleStatus
from alignment_checker.formation import HeightBand, HeightCondition, Side, StationSpan, TransitionKind
from alignment_checker.formation_transitions import TransitionRule, derive_formation_transitions
from alignment_checker.geometry import Approach
from alignment_checker.project import AlignmentDomain
from alignment_checker.sections import SectionModel, SideLeg, gross_area
from alignment_checker.transitions import assess_transition

DOMAIN = AlignmentDomain(ROAD, FRAME.ref, 100)
METHOD = ref("approved linear interpolation")
ENDPOINTS = ref("approved one-sided endpoints")


def _fixture() -> tuple[SectionModel, TransitionRule]:
    base = model_for()
    source = base.treatments[0]
    target = replace(source, ref=ref("wide treatment"), width_m=4)
    left, right = base.rules
    narrow = replace(left, stations=StationSpan(0, 50, False))
    wide = replace(left, ref=ref("wide left selector"), stations=StationSpan(50, 100, True), treatment=target.ref)
    model = replace(
        base,
        treatments=(source, target),
        rules=(narrow, wide, right),
        endpoint_policy=ENDPOINTS,
        linear_method=METHOD,
    )
    approval = TransitionRule(
        ref("left width approval"),
        ROAD,
        model.template.ref,
        model.rule_set,
        Side.LEFT,
        source.ref,
        target.ref,
        TransitionKind.CONTINUOUS,
        2,
        3,
        ENDPOINTS,
        METHOD,
    )
    return model, approval


def test_derives_continuous_asymmetric_width_change() -> None:
    """Derive a 5 m transition and assess area and extents at both limits and the midpoint."""
    record = round_trip()
    model, approval = _fixture()
    derived = derive_formation_transitions(record.geometry.plan.domain, model, ASSET, (approval,))
    reordered = derive_formation_transitions(DOMAIN, replace(model, rules=model.rules[::-1]), ASSET, (approval,))
    assert derived.transitions == reordered.transitions
    (binding,) = derived.transitions
    assert binding.side is Side.LEFT
    assert (binding.transition.start_m, binding.transition.end_m) == (48, 53)
    inputs = (
        section_at(record, 48, Approach.FROM_HIGHER_S),
        section_at(record, 50.5, Approach.FROM_HIGHER_S),
        section_at(record, 53, Approach.FROM_LOWER_S),
    )
    result = assess_transition(record.geometry, derived, binding, inputs, zones=(), max_candidates=2, max_sections=3)
    assert result.status is RuleStatus.PASS
    assert result.split_stations_m == (48, 53)
    for width, observation in zip((2, 3, 4), result.sections, strict=True):
        left, right = observation.result.sides
        assert left.breaklines[0].points[-1].u_m == pytest.approx(width, rel=0, abs=1e-9)
        assert right.breaklines[0].points[-1].u_m == pytest.approx(-2, rel=0, abs=1e-9)
        assert gross_area(observation.result, HeightCondition.FILL) == pytest.approx(width + 4, rel=0, abs=1e-9)
        assert binding.transition.ref in left.evidence.sources


def test_derives_abrupt_limits_from_directed_approval() -> None:
    """At one station, the two approaches retain their distinct endpoint treatments."""
    record = round_trip()
    model, approval = _fixture()
    abrupt = replace(approval, kind=TransitionKind.ABRUPT, before_m=0, after_m=0, method=None)
    derived = derive_formation_transitions(DOMAIN, model, ASSET, (abrupt,))
    (binding,) = derived.transitions
    inputs = tuple(
        replace(section_at(record, 50, approach), trace_ref=ref(approach.value))
        for approach in (Approach.FROM_LOWER_S, Approach.FROM_HIGHER_S)
    )
    result = assess_transition(record.geometry, derived, binding, inputs, zones=(), max_candidates=2, max_sections=2)
    assert result.status is RuleStatus.PASS
    assert result.split_stations_m == (50,)
    assert [obs.result.sides[0].breaklines[0].points[-1].u_m for obs in result.sections] == [2, 4]


def test_rejects_missing_ambiguous_and_out_of_scope_approvals() -> None:
    """Directed approvals neither imply the reverse direction nor move between revisions."""
    model, approval = _fixture()
    reverse = replace(approval, source=approval.target, target=approval.source)
    with pytest.raises(ValueError, match="Missing approved left transition"):
        derive_formation_transitions(DOMAIN, model, ASSET, (reverse,))
    with pytest.raises(ValueError, match="unique revision and directed pair"):
        derive_formation_transitions(DOMAIN, model, ASSET, (approval, replace(approval, ref=ref("duplicate"))))
    with pytest.raises(ValueError, match="resolved alignment and formation scope"):
        derive_formation_transitions(DOMAIN, model, ASSET, (replace(approval, template=ref("old template")),))
    with pytest.raises(ValueError, match="endpoint policy or method"):
        derive_formation_transitions(DOMAIN, model, ASSET, (replace(approval, method=ref("old method")),))


def test_rejects_selector_gaps_and_conflicts() -> None:
    """A hole or incompatible tie remains unresolved even inside an approved window."""
    model, approval = _fixture()
    left, wide, right = model.rules
    for start, match in ((51, "Missing left selector coverage"), (49, "Conflicting left selectors")):
        modified = replace(model, rules=(left, replace(wide, stations=StationSpan(start, 100, True)), right))
        with pytest.raises(ValueError, match=match):
            derive_formation_transitions(DOMAIN, modified, ASSET, (approval,))
    with pytest.raises(ValueError, match="Missing left selector coverage at station 100"):
        open_ended = replace(wide, stations=replace(wide.stations, includes_end=False))
        derive_formation_transitions(DOMAIN, replace(model, rules=(left, open_ended, right)), ASSET, (approval,))
    different_height = replace(wide, height_band=HeightBand(1, None))
    with pytest.raises(ValueError, match="one unzoned height predicate"):
        derive_formation_transitions(DOMAIN, replace(model, rules=(left, different_height, right)), ASSET, (approval,))


def test_uses_priority_and_rejects_touching_windows() -> None:
    """A declared priority island yields two directed seams with distinct windows."""
    model, approval = _fixture()
    first, wide, right = model.rules
    baseline = replace(first, stations=StationSpan(0, 100, True))
    island = replace(wide, stations=StationSpan(50, 55, False), priority=2)
    modified = replace(model, rules=(baseline, island, right))
    reverse = replace(
        approval, ref=ref("left return approval"), source=approval.target, target=approval.source, before_m=1
    )
    derived = derive_formation_transitions(DOMAIN, modified, ASSET, (approval, reverse))
    assert [(item.transition.start_m, item.transition.end_m) for item in derived.transitions] == [(48, 53), (54, 58)]
    with pytest.raises(ValueError, match="overlap or touch"):
        derive_formation_transitions(DOMAIN, modified, ASSET, (approval, replace(reverse, before_m=2)))
    with pytest.raises(ValueError, match="exceeds its adjacent treatment runs"):
        derive_formation_transitions(DOMAIN, modified, ASSET, (replace(approval, after_m=6), reverse))


def test_rejects_collapsed_and_incompatible_continuous_windows() -> None:
    """A small distance cannot collapse to the seam or change supported component topology."""
    model, approval = _fixture()
    with pytest.raises(ValueError, match="window collapses"):
        derive_formation_transitions(DOMAIN, model, ASSET, (replace(approval, before_m=1e-20),))
    source, target = model.treatments
    changed = replace(target, legs=(SideLeg("batter", 1, -0.5, False), *target.legs))
    with pytest.raises(ValueError, match="Incompatible left treatments"):
        derive_formation_transitions(DOMAIN, replace(model, treatments=(source, changed)), ASSET, (approval,))
