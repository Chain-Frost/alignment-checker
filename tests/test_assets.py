"""Analytic asset controls using explicit references and case-scoped evidence."""

from dataclasses import replace
from datetime import date
from math import atan, pi

import pytest

from alignment_checker.assets import (
    BeltLoad,
    ConveyorCase,
    ConveyorTransfer,
    FlightTerminal,
    MechanicalCheck,
    RailCant,
    TransferActivation,
    Traversal,
    resolve_rail_cant,
    screen_transfer,
)
from alignment_checker.contracts import EngineeringLocation, RevisionRef, RuleStatus
from alignment_checker.criteria import Bound, Criterion, DesignBasis, Scope, Severity, Source
from alignment_checker.formation import AssetKind
from alignment_checker.geometry import AlignmentSample, Approach, ReferenceKind, SampleQuery
from alignment_checker.project import AlignmentDomain, DistanceBasis, ProjectSnapshot, SpatialContext


def _ref(entity: str, version: str = "1") -> RevisionRef:
    return RevisionRef("asset-control", entity, version)


FRAME = SpatialContext(_ref("frame"), "local EN", "local Z", "m", "m", DistanceBasis.GROUND)
TRACK, FLIGHT_A, FLIGHT_B = (_ref("track-axis"), _ref("a-axis"), _ref("b-axis"))
PROJECT = ProjectSnapshot(
    _ref("snapshot"), (FRAME,), tuple(AlignmentDomain(ref, FRAME.ref, 100) for ref in (TRACK, FLIGHT_A, FLIGHT_B))
)


def _query(domain: RevisionRef, s: float, kind: ReferenceKind, side: Approach) -> SampleQuery:
    return SampleQuery(
        EngineeringLocation(domain, FRAME.ref, s), _ref(f"{domain.entity_id}-model"), kind, "axis", "local Z", side
    )


def test_pivoted_railhead_world_identity_and_reversal() -> None:
    """A shifted pivot yields two levels and invariant world rail positions."""
    pivot = _query(TRACK, 40, ReferenceKind.RAILHEAD, Approach.FROM_HIGHER_S)
    cant = RailCant(_ref("rail-model"), pivot, _ref("left"), _ref("right"), 0.25, -0.75, 1.5, 0.15)
    observation = AlignmentSample(pivot, "plan", "profile", 40, 0, 10, 0, 0, 0)
    forward = resolve_rail_cant(PROJECT, cant, observation, traversal=Traversal.FORWARD)
    reverse = resolve_rail_cant(PROJECT, cant, observation, traversal=Traversal.REVERSE)
    for outcome, sign in ((forward, 1), (reverse, -1)):
        assert outcome.status is RuleStatus.PASS
        assert outcome.section is not None
        left, right = outcome.section.rails
        assert (left.rail, right.rail) == (cant.left_rail, cant.right_rail)
        assert outcome.section.model.pivot.location == pivot.location
        assert (left.east_m, left.north_m, left.elevation_m) == pytest.approx((40, 0.75, 10.05), abs=1e-9, rel=0)
        assert (right.east_m, right.north_m, right.elevation_m) == pytest.approx((40, -0.75, 9.90), abs=1e-9, rel=0)
        assert outcome.section.crossfall_dz_du == pytest.approx(sign * 0.1, abs=1e-12, rel=0)
        assert outcome.section.roll_rad == pytest.approx(sign * atan(0.1), abs=1e-12, rel=0)
        assert (left.traversal_u_m, right.traversal_u_m) == (sign * 0.75, -sign * 0.75)

    no_pivot = resolve_rail_cant(PROJECT, cant, None, traversal=Traversal.FORWARD)
    assert no_pivot.status is RuleStatus.UNVERIFIED
    assert no_pivot.section is None
    stale = replace(observation, query=replace(pivot, level_model=_ref("track-axis-model", "0")))
    with pytest.raises(ValueError, match="pinned rail pivot"):
        resolve_rail_cant(PROJECT, cant, stale, traversal=Traversal.FORWARD)
    with pytest.raises(ValueError, match="horizontal rail span"):
        replace(cant, horizontal_span_m=0)
    with pytest.raises(ValueError, match="rail pivot"):
        replace(cant, pivot=replace(pivot, kind=ReferenceKind.FINISHED_SURFACE))
    with pytest.raises(ValueError, match="distinct"):
        replace(cant, left_rail=replace(cant.right_rail, revision_id="2"))
    with pytest.raises(ValueError, match="datum"):
        resolve_rail_cant(
            PROJECT, replace(cant, pivot=replace(pivot, vertical_datum="unmapped")), None, traversal=Traversal.FORWARD
        )


@pytest.mark.parametrize("unresolvable", ["position", "elevation"])
def test_underresolved_railheads_fail_closed(unresolvable: str) -> None:
    """Preserve unresolved outcomes when the frame erases rail separation."""
    pivot = _query(TRACK, 40, ReferenceKind.RAILHEAD, Approach.FROM_HIGHER_S)
    cant = RailCant(_ref("rail-model"), pivot, _ref("left"), _ref("right"), 0, -0.75, 1.5, 0.15)
    sample = AlignmentSample(pivot, "plan", "profile", 40, 0, 10, 0, 0, 0)
    if unresolvable == "position":
        sample = replace(sample, east_m=1e16, heading_rad=pi / 2)
    else:
        sample = replace(sample, elevation_m=1e16)
    result = resolve_rail_cant(PROJECT, cant, sample, traversal=Traversal.FORWARD)
    assert result.status is RuleStatus.UNVERIFIED
    assert result.section is None


def test_unwrapped_pivot_heading() -> None:
    """Range reduction uses the full precision of the trigonometric library."""
    pivot = _query(TRACK, 40, ReferenceKind.RAILHEAD, Approach.FROM_HIGHER_S)
    cant = RailCant(_ref("rail-model"), pivot, _ref("left"), _ref("right"), 0, -0.75, 1.5, 0.15)
    sample = AlignmentSample(pivot, "plan", "profile", 40, 0, 10, 1e20, 0, 0)
    result = resolve_rail_cant(PROJECT, cant, sample, traversal=Traversal.FORWARD)
    assert result.section is not None
    left, right = result.section.rails
    # Independent high-precision cosine and sine at 10**20 radians.
    east = 0.6452512852657808 * 0.75
    north = 0.7639704044417283 * 0.75
    assert (left.east_m, left.north_m) == pytest.approx((40 + east, north), abs=1e-9, rel=0)
    assert (right.east_m, right.north_m) == pytest.approx((40 - east, -north), abs=1e-9, rel=0)


def _conveyor() -> tuple[ConveyorTransfer, TransferActivation, ConveyorCase, ConveyorCase]:
    # The exit from flight A and the entrance into reverse-directed B
    # are at their respective higher canonical endpoints.
    a = FlightTerminal(
        _ref("flight-a"),
        _ref("a-exit"),
        _query(FLIGHT_A, 100, ReferenceKind.BELT_CARRY, Approach.FROM_LOWER_S),
        Traversal.FORWARD,
    )
    b = FlightTerminal(
        _ref("flight-b"),
        _ref("b-enter"),
        _query(FLIGHT_B, 100, ReferenceKind.BELT_CARRY, Approach.FROM_LOWER_S),
        Traversal.REVERSE,
    )
    transfer = ConveyorTransfer(_ref("a-to-b"), a, b)
    active = TransferActivation(transfer.ref, _ref("stage"), _ref("stage-availability"), True, True, True, True, True)
    return transfer, active, ConveyorCase(_ref("empty"), BeltLoad.EMPTY), ConveyorCase(_ref("loaded"), BeltLoad.LOADED)


def _checks(
    transfer: ConveyorTransfer,
    stage: RevisionRef,
    case: ConveyorCase,
) -> tuple[MechanicalCheck, ...]:
    return tuple(
        MechanicalCheck(
            subject,
            transfer.ref,
            stage,
            case,
            _ref(f"report-{subject.entity_id}-{case.ref.entity_id}"),
            RuleStatus.PASS,
        )
        for subject in (transfer.ingress.flight, transfer.ref, transfer.egress.flight)
    )


def test_transfer_uses_only_matching_operating_evidence() -> None:
    """A successful empty case cannot answer a missing loaded transfer check."""
    transfer, active, empty, loaded = _conveyor()
    a, movement, b = _checks(transfer, active.stage, loaded)
    evidence = (*_checks(transfer, active.stage, empty), a, b)
    with pytest.raises(ValueError, match="distinct"):
        replace(transfer, ingress=replace(transfer.ingress, flight=FLIGHT_A))
    empty_result = screen_transfer(PROJECT, transfer, active, empty, evidence)
    assert empty_result.status is RuleStatus.PASS
    loaded_result = screen_transfer(PROJECT, transfer, active, loaded, evidence)
    assert loaded_result.checks == ((a.subject, a), (movement.subject, None), (b.subject, b))
    assert loaded_result.status is RuleStatus.UNVERIFIED
    stale = replace(movement, stage=replace(active.stage, revision_id="0"))
    assert screen_transfer(PROJECT, transfer, active, loaded, (*evidence, stale)).status is RuleStatus.UNVERIFIED
    wrong_load = replace(movement, case=replace(loaded, load=BeltLoad.EMPTY))
    assert screen_transfer(PROJECT, transfer, active, loaded, (*evidence, wrong_load)).status is RuleStatus.UNVERIFIED
    assert screen_transfer(PROJECT, transfer, active, loaded, (*evidence, movement)).status is RuleStatus.PASS
    failure = replace(movement, status=RuleStatus.FAIL)
    assert screen_transfer(PROJECT, transfer, active, loaded, (*evidence, failure)).status is RuleStatus.FAIL
    with pytest.raises(ValueError, match="duplicate"):
        screen_transfer(PROJECT, transfer, active, loaded, (*evidence, movement, movement))


@pytest.mark.parametrize("gate", ["ingress_link_open", "egress_port_open", "movement_open", "egress_link_open"])
def test_stage_activation_preserves_directed_movement(gate: str) -> None:
    """A known closure persists even if other stage evidence is unresolved."""
    transfer, active, empty, _ = _conveyor()
    closed_stage = replace(active, stage=_ref("construction-closure"), **{gate: False})
    checks = _checks(transfer, active.stage, empty)
    assert screen_transfer(PROJECT, transfer, active, empty, checks).status is RuleStatus.PASS
    closed = screen_transfer(PROJECT, transfer, closed_stage, empty, checks)
    assert closed.status is RuleStatus.FAIL
    assert closed.transfer == transfer
    assert all(item is None for _, item in closed.checks)
    assert (
        screen_transfer(PROJECT, transfer, replace(active, **{gate: None}), empty, checks).status
        is RuleStatus.UNVERIFIED
    )
    with pytest.raises(ValueError, match="directed flight endpoint"):
        screen_transfer(
            PROJECT, replace(transfer, ingress=transfer.egress, egress=transfer.ingress), active, empty, checks
        )
    with pytest.raises(ValueError, match="different transfer"):
        screen_transfer(PROJECT, replace(transfer, ref=_ref("b-to-a")), active, empty, checks)


@pytest.mark.parametrize("asset", [AssetKind.RAIL, AssetKind.CONVEYOR])
def test_road_criteria_stay_inapplicable(asset: AssetKind) -> None:
    """A road criterion cannot supply a rail or conveyor finding."""
    source = Source("fixture", "synthetic", "1", "section", "synthetic limit", "approved fixture")
    road = Criterion(_ref("road-rule"), source, AssetKind.ROAD.value, "grade", "1", Bound.MAXIMUM, 0.05, Severity.HARD)
    basis = DesignBasis(_ref("basis"), (road,))
    scope = Scope(_ref("work"), _ref("scenario"), "stage", "operation", asset.value)
    report = basis.assess(scope, date(2027, 1, 1), ())
    assert report.results[0].effective.status is RuleStatus.NOT_APPLICABLE
