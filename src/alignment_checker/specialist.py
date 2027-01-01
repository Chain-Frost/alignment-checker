"""Prepare rail and conveyor geometry for case-specific specialist assessment."""

from dataclasses import dataclass, replace
from math import hypot

from alignment_checker._validation import finite_number
from alignment_checker.assets import (
    BeltLoad,
    ConveyorCase,
    ConveyorScreen,
    ConveyorTransfer,
    MechanicalCheck,
    RailCant,
    TransferActivation,
    Traversal,
    resolve_rail_cant,
    screen_transfer,
)
from alignment_checker.contracts import RuleStatus
from alignment_checker.geometry import AlignmentSample, Approach
from alignment_checker.project import DistanceBasis, ProjectSnapshot


@dataclass(frozen=True, slots=True)
class CantChange:
    """Signed physical left-minus-right change along the requested traversal."""

    start: RailCant
    end: RailCant
    traversal: Traversal
    horizontal_speed_m_s: float
    change_m: float
    gradient_m_per_m: float
    rate_m_s: float


def linear_cant_change(
    project: ProjectSnapshot,
    lower: RailCant,
    upper: RailCant,
    low_sample: AlignmentSample | None,
    high_sample: AlignmentSample | None,
    *,
    traversal: Traversal,
    horizontal_speed_m_s: float,
) -> CantChange | None:
    """Compute cant change for a declared linear ramp at constant plan speed.

    Parameters
    ----------
    project, lower, upper
        Ground-distance project and two inward models from one ramp
        revision in increasing canonical station order.
    low_sample, high_sample
        Resolved pivot observations or missing evidence.
    traversal, horizontal_speed_m_s
        Travel direction and nonnegative horizontal speed in m/s.
        The physical rail identities remain canonical in both directions.

    Returns
    -------
    CantChange or None
        Signed gradient and rate or missing geometry. The caller verifies
        the linear ramp assumption and supplies operating criteria.
    """
    speed = finite_number(horizontal_speed_m_s, "horizontal speed")
    if speed < 0:
        raise ValueError("Expected nonnegative horizontal speed")
    a, b = lower.pivot, upper.pivot
    distance = b.location.s_m - a.location.s_m
    expected = replace(a, location=replace(a.location, s_m=b.location.s_m), approach=Approach.FROM_LOWER_S)
    if (
        distance <= 0
        or a.approach is not Approach.FROM_HIGHER_S
        or expected != b
        or replace(lower, pivot=b, left_minus_right_m=upper.left_minus_right_m) != upper
    ):
        raise ValueError("Require matching inward ramp sections and unchanged rail identities")
    if project.resolve(a.location)[1].distance_basis is not DistanceBasis.GROUND:
        raise ValueError("Require ground distances")
    sections = (
        resolve_rail_cant(project, lower, low_sample, traversal=traversal),
        resolve_rail_cant(project, upper, high_sample, traversal=traversal),
    )
    if any(s.status is not RuleStatus.PASS for s in sections):
        return None
    start, end = (lower, upper) if traversal is Traversal.FORWARD else (upper, lower)
    delta = finite_number(end.left_minus_right_m - start.left_minus_right_m, "cant change")
    gradient = finite_number(delta / distance, "cant gradient")
    rate = finite_number(gradient * speed, "cant rate")
    if (delta and not gradient) or (gradient and speed and not rate):
        return None
    return CantChange(start, end, traversal, speed, delta, gradient, rate)


@dataclass(frozen=True, slots=True)
class TransferDisplacement:
    """Carry-belt displacement from ingress to egress. Drop is positive down."""

    ingress: AlignmentSample
    egress: AlignmentSample
    east_m: float
    north_m: float
    horizontal_m: float
    drop_m: float


@dataclass(frozen=True, slots=True)
class TransferReview:
    """Keep the directed geometry and every requested specialist response."""

    movement: ConveyorTransfer
    activation: TransferActivation
    displacement: TransferDisplacement | None
    cases: tuple[ConveyorScreen, ...]

    @property
    def status(self) -> RuleStatus:
        """Require geometry and passing evidence across the entire case set."""
        states = {case.status for case in self.cases}
        if RuleStatus.FAIL in states or self.activation.status is RuleStatus.FAIL:
            return RuleStatus.FAIL
        if self.displacement is None or states != {RuleStatus.PASS}:
            return RuleStatus.UNVERIFIED
        return RuleStatus.PASS


def review_transfer(
    project: ProjectSnapshot,
    movement: ConveyorTransfer,
    activation: TransferActivation,
    ingress: AlignmentSample | None,
    egress: AlignmentSample | None,
    required: tuple[ConveyorCase, ...],
    evidence: tuple[MechanicalCheck, ...],
) -> TransferReview:
    """Resolve the transfer vector and screen complete loaded and empty cases.

    Require distinct case revisions including both load states. The caller
    supplies any additional operating cases and their specialist evidence.
    A positive drop is a measurement only. No minimum drop is inferred.
    """
    if (
        type(required) is not tuple
        or any(type(c) is not ConveyorCase for c in required)
        or {c.load for c in required} != set(BeltLoad)
        or len({c.ref for c in required}) != len(required)
    ):
        raise ValueError("Expected distinct case revisions covering loaded and empty states")
    for sample, terminal in ((ingress, movement.ingress), (egress, movement.egress)):
        if sample is not None and (type(sample) is not AlignmentSample or sample.query != terminal.query):
            raise ValueError("Terminal sample differs from the directed movement")
    if project.resolve(movement.ingress.query.location)[1].distance_basis is not DistanceBasis.GROUND:
        raise ValueError("Require ground distances")
    cases = tuple(screen_transfer(project, movement, activation, c, evidence) for c in required)
    loads = {c.ref: c.load for c in required}
    if any(
        row.transfer == movement.ref
        and row.stage == activation.stage
        and row.case.ref in loads
        and loads[row.case.ref] is not row.case.load
        for row in evidence
    ):
        raise ValueError("Conflicting operating load for the same case revision")
    displacement = None
    if ingress is not None and egress is not None:
        east = egress.east_m - ingress.east_m
        north = egress.north_m - ingress.north_m
        displacement = TransferDisplacement(
            ingress,
            egress,
            east,
            north,
            finite_number(hypot(east, north), "plan distance"),
            finite_number(ingress.elevation_m - egress.elevation_m, "drop"),
        )
    return TransferReview(movement, activation, displacement, cases)
