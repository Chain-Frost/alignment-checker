"""Independent physical signs and case-completeness controls."""

from dataclasses import replace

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
)
from alignment_checker.contracts import EngineeringLocation, RevisionRef, RuleStatus
from alignment_checker.geometry import AlignmentSample, Approach, ReferenceKind, SampleQuery
from alignment_checker.project import AlignmentDomain, DistanceBasis, ProjectSnapshot, SpatialContext
from alignment_checker.specialist import linear_cant_change, review_transfer


def _ref(key: str) -> RevisionRef:
    return RevisionRef("works", key, "v")


FRAME = SpatialContext(_ref("frame"), "local", "datum", "m", "m", DistanceBasis.GROUND)
PROJECT = ProjectSnapshot(
    _ref("project"), (FRAME,), tuple(AlignmentDomain(_ref(key), FRAME.ref, 50) for key in ("rail", "a", "b"))
)


def _sample(axis: str, end: bool) -> AlignmentSample:
    q = SampleQuery(
        EngineeringLocation(_ref(axis), FRAME.ref, 50 if end else 0),
        _ref(axis + "-model"),
        ReferenceKind.RAILHEAD if axis == "rail" else ReferenceKind.BELT_CARRY,
        "axis",
        "datum",
        Approach.FROM_LOWER_S if end else Approach.FROM_HIGHER_S,
    )
    return AlignmentSample(q, "horizontal", "vertical", 3 if end else 0, 4 if end else 0, 10 if end else 8, 0, 0, 0)


def test_ramp() -> None:
    """A signed change of 100 mm over 50 m at 20 m/s yields 40 mm/s."""
    a, b = _sample("rail", False), _sample("rail", True)
    low = RailCant(_ref("ramp"), a.query, _ref("left"), _ref("right"), 0, -0.75, 1.5, -0.02)
    high = replace(low, pivot=b.query, left_minus_right_m=0.08)
    for traversal, sign in ((Traversal.FORWARD, 1), (Traversal.REVERSE, -1)):
        result = linear_cant_change(PROJECT, low, high, a, b, traversal=traversal, horizontal_speed_m_s=20)
        assert result is not None
        assert (result.change_m, result.gradient_m_per_m, result.rate_m_s) == pytest.approx(
            (sign * 0.1, sign * 0.002, sign * 0.04), abs=1e-12, rel=0
        )
    assert linear_cant_change(PROJECT, low, high, a, None, traversal=Traversal.FORWARD, horizontal_speed_m_s=0) is None
    with pytest.raises(ValueError, match="matching"):
        linear_cant_change(
            PROJECT,
            low,
            replace(high, left_rail=_ref("other")),
            a,
            b,
            traversal=Traversal.REVERSE,
            horizontal_speed_m_s=20,
        )


def test_displacement() -> None:
    """A directed 3-4-5 plan vector and 2 m drop require both operating cases."""
    a, b = _sample("a", True), _sample("b", False)
    start = FlightTerminal(_ref("first"), _ref("exit"), a.query, Traversal.FORWARD)
    end = FlightTerminal(_ref("second"), _ref("entry"), b.query, Traversal.FORWARD)
    t = ConveyorTransfer(_ref("transfer"), start, end)
    active = TransferActivation(t.ref, _ref("stage"), _ref("access"), True, True, True, True, True)
    required = tuple(ConveyorCase(_ref(load.value), load) for load in BeltLoad)
    rows = tuple(
        MechanicalCheck(subject, t.ref, active.stage, c, _ref("analysis"), RuleStatus.PASS)
        for subject in (start.flight, end.flight, t.ref)
        for c in required
    )
    result = review_transfer(PROJECT, t, active, a, b, required, rows)
    assert result.status is RuleStatus.PASS
    d = result.displacement
    assert d is not None
    assert (d.east_m, d.north_m, d.horizontal_m, d.drop_m) == (-3, -4, 5, 2)
    assert review_transfer(PROJECT, t, active, a, None, required, rows).status is RuleStatus.UNVERIFIED
    assert review_transfer(PROJECT, t, active, a, b, required, rows[:-1]).status is RuleStatus.UNVERIFIED
    assert (
        review_transfer(PROJECT, t, replace(active, movement_open=False), None, b, required, ()).status
        is RuleStatus.FAIL
    )
    with pytest.raises(ValueError, match="loaded"):
        review_transfer(PROJECT, t, active, a, b, required[:1], rows)
    with pytest.raises(ValueError, match="Conflicting"):
        review_transfer(
            PROJECT,
            t,
            active,
            a,
            b,
            required,
            (*rows, replace(rows[0], case=replace(required[0], load=required[1].load))),
        )
    with pytest.raises(ValueError, match="Terminal"):
        review_transfer(PROJECT, t, active, b, a, required, rows)
