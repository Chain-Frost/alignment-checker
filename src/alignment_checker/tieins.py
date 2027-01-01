"""Construct and independently check editable tangent-arc tie-ins."""

from dataclasses import dataclass, replace
from enum import StrEnum, auto
from math import copysign, cos, fsum, hypot, isfinite, pi, remainder, sin, tau

from alignment_checker._validation import finite_number
from alignment_checker.assessment import Stop
from alignment_checker.contracts import RevisionRef
from alignment_checker.geometry import Approach
from alignment_checker.horizontal import HorizontalAlignment, HorizontalElement, HorizontalKind, principal_heading
from alignment_checker.project import AlignmentDomain
from alignment_checker.routes import Waypoint


@dataclass(frozen=True, slots=True)
class TieIn:
    """Ground-frame point in metres and forward tangent in rad CCW from east."""

    east_m: float
    north_m: float
    heading_rad: float

    def __post_init__(self) -> None:
        """Validate representable coordinates and normalise heading."""
        for name in ("east_m", "north_m"):
            object.__setattr__(self, name, finite_number(getattr(self, name), name))
        object.__setattr__(self, "heading_rad", principal_heading(self.heading_rad))


@dataclass(frozen=True, slots=True)
class TieInProblem:
    """Pinned endpoint controls and hard limits for one circular fillet family.

    Use a new run revision when the input catalogue or policy changes.
    Interior waypoints use canonical stations measured from the fixed start.
    Position and heading tolerances apply at the endpoints and geometry joins.
    Interior waypoints carry their own positional and angular tolerances.
    """

    run: RevisionRef
    frame: RevisionRef
    start: TieIn
    end: TieIn
    position_tolerance_m: float
    heading_tolerance_rad: float
    max_abs_curvature_per_m: float
    interior: tuple[Waypoint, ...] = ()

    def __post_init__(self) -> None:
        """Validate exact scope, author-provided limits and control roles."""
        if (
            type(self.run) is not RevisionRef
            or type(self.frame) is not RevisionRef
            or self.run.project_id != self.frame.project_id
        ):
            raise ValueError("Expected same-project run and ground frame references")
        if type(self.start) is not TieIn or type(self.end) is not TieIn:
            raise TypeError("Expected typed endpoint tie-ins")
        dx, dy = self.end.east_m - self.start.east_m, self.end.north_m - self.start.north_m
        if not 0 < finite_number(hypot(dx, dy), "Endpoint separation"):
            raise ValueError("Tie-in endpoints must be distinct")
        if (
            finite_number(self.position_tolerance_m, "Position tolerance") < 0
            or not 0 <= finite_number(self.heading_tolerance_rad, "Heading tolerance") < pi
            or finite_number(self.max_abs_curvature_per_m, "Curvature limit") < 0
        ):
            raise ValueError("Invalid position, heading or curvature limit")
        if type(self.interior) is not tuple or any(
            type(item) is not Waypoint or item.station_m <= 0 for item in self.interior
        ):
            raise ValueError("Expected mandatory interior waypoints at positive canonical stations")


class TieInStatus(StrEnum):
    """Outcome of one attempted radius within this construction family."""

    VERIFIED = auto()
    UNSUPPORTED_HEADINGS = auto()
    NO_FORWARD_GEOMETRY = auto()
    NUMERICAL_FAILURE = auto()
    CLOSURE_REJECTED = auto()
    CURVATURE_REJECTED = auto()
    INTERIOR_REJECTED = auto()


@dataclass(frozen=True, slots=True)
class TieInTrial:
    """Retain attempted radius, editable geometry and rejected control indices."""

    radius_m: float
    status: TieInStatus
    plan: HorizontalAlignment | None = None
    failed_interior: tuple[int, ...] = ()
    diagnostic: str = ""


@dataclass(frozen=True, slots=True)
class TieInScan:
    """A bounded radius catalogue, with stop reason separate from geometry."""

    trials: tuple[TieInTrial, ...]
    stop: Stop

    @property
    def plans(self) -> tuple[HorizontalAlignment, ...]:
        """Return candidates that pass the endpoint, curvature and waypoint checks."""
        return tuple(
            trial.plan for trial in self.trials if trial.status is TieInStatus.VERIFIED and trial.plan is not None
        )


@dataclass(frozen=True, slots=True)
class _Intersection:
    turn_rad: float
    from_start_m: float
    to_end_m: float


def _intersection(problem: TieInProblem) -> _Intersection | None:
    start, end = problem.start, problem.end
    turn = remainder(end.heading_rad - start.heading_rad, tau)
    if min(abs(turn), pi - abs(turn)) <= problem.heading_tolerance_rad:
        return None
    east, north = end.east_m - start.east_m, end.north_m - start.north_m
    sine = sin(turn)
    from_start = fsum((east * sin(end.heading_rad), -north * cos(end.heading_rad))) / sine
    to_end = fsum((north * cos(start.heading_rad), -east * sin(start.heading_rad))) / sine
    return _Intersection(turn, from_start, to_end)


def _make_plan(
    problem: TieInProblem,
    radius: float,
    turn: float,
    lead: float,
    tail: float,
) -> HorizontalAlignment:
    start, end = problem.start, problem.end
    pt = problem.position_tolerance_m
    elements: list[HorizontalElement] = []
    arc_east, arc_north = start.east_m, start.north_m
    if lead > 0:
        elements.append(
            HorizontalElement("incoming", HorizontalKind.TANGENT, 0, lead, arc_east, arc_north, start.heading_rad)
        )
        arc_east += lead * cos(start.heading_rad)
        arc_north += lead * sin(start.heading_rad)
    curvature = copysign(1 / radius, turn)
    arc_start = elements[-1].end_s_m if elements else 0.0
    elements.append(
        HorizontalElement(
            "tie-arc",
            HorizontalKind.ARC,
            arc_start,
            radius * abs(turn),
            arc_east,
            arc_north,
            start.heading_rad,
            curvature,
            curvature,
        )
    )
    arc_end = elements[-1].end_s_m
    outgoing_end = arc_end + tail
    if tail > 0 and outgoing_end == arc_end and tail > pt:
        raise ValueError("Outgoing tangent is underresolved at its canonical station")
    if outgoing_end > arc_end:
        # Anchor the downstream tangent from the required endpoint. The
        # horizontal evaluator must independently close the arc-to-tangent join.
        elements.append(
            HorizontalElement(
                "outgoing",
                HorizontalKind.TANGENT,
                arc_end,
                tail,
                end.east_m - tail * cos(end.heading_rad),
                end.north_m - tail * sin(end.heading_rad),
                end.heading_rad,
            )
        )
    ref = replace(problem.run, entity_id=f"{problem.run.entity_id}/tie-in/{radius.hex()}")
    return HorizontalAlignment(
        AlignmentDomain(ref, problem.frame, elements[-1].end_s_m),
        tuple(elements),
        pt,
        problem.heading_tolerance_rad,
    )


def _trial(problem: TieInProblem, radius: float, intersection: _Intersection) -> TieInTrial:
    turn = intersection.turn_rad
    angle = abs(turn)
    sine, cosine = sin(angle), cos(angle)
    tan_half = sine / (1 + cosine) if angle <= pi / 2 else (1 - cosine) / sine
    setback = radius * tan_half
    lead, tail = intersection.from_start_m - setback, intersection.to_end_m - setback
    if not all(map(isfinite, (lead, tail))):
        return TieInTrial(radius, TieInStatus.NUMERICAL_FAILURE, diagnostic="Unrepresentable tangent distances")
    if min(lead, tail) < -problem.position_tolerance_m:
        return TieInTrial(radius, TieInStatus.NO_FORWARD_GEOMETRY)
    plan: HorizontalAlignment | None = None
    try:
        plan = _make_plan(problem, radius, turn, lead, tail)
        start, end = problem.start, problem.end
        pt, ht = problem.position_tolerance_m, problem.heading_tolerance_rad
        endpoints = (
            Waypoint(0, Approach.FROM_HIGHER_S, start.east_m, start.north_m, start.heading_rad, pt, ht),
            Waypoint(plan.domain.length_m, Approach.FROM_LOWER_S, end.east_m, end.north_m, end.heading_rad, pt, ht),
        )
        if not all(control.matches(plan) for control in endpoints):
            return TieInTrial(radius, TieInStatus.CLOSURE_REJECTED, plan)
        if any(
            max(abs(element.start_curvature_per_m), abs(element.end_curvature_per_m)) > problem.max_abs_curvature_per_m
            for element in plan.elements
        ):
            return TieInTrial(radius, TieInStatus.CURVATURE_REJECTED, plan)
        failed = tuple(
            index
            for index, control in enumerate(problem.interior)
            if control.station_m >= plan.domain.length_m or not control.matches(plan)
        )
        if failed:
            return TieInTrial(radius, TieInStatus.INTERIOR_REJECTED, plan, failed)
        return TieInTrial(radius, TieInStatus.VERIFIED, plan)
    except (ValueError, OverflowError) as error:
        return TieInTrial(radius, TieInStatus.NUMERICAL_FAILURE, plan, diagnostic=str(error))


def scan_tie_ins(problem: TieInProblem, radii_m: tuple[float, ...], *, budget: int) -> TieInScan:
    """Try a caller-supplied finite catalogue of principal circular tie-ins.

    Parameters
    ----------
    problem : TieInProblem
        Endpoints, local engineering frame, numerical tolerances and hard
        curvature and interior waypoint limits.
    radii_m : tuple of float
        Distinct positive radii in ground metres, in evaluation order.
    budget : int
        Positive number of attempts, counting rejected candidates.

    Returns
    -------
    TieInScan
        Tried radii, editable plans when constructible, and separate
        budget status. A verified plan passes the supplied geometry controls.
        Clearance and formation evidence require independent assessment.
    """
    if type(problem) is not TieInProblem or type(budget) is not int or budget < 1:
        raise ValueError("Expected a tie-in problem and a positive trial budget")
    if type(radii_m) is not tuple or not radii_m:
        raise ValueError("Expected a nonempty immutable radius catalogue")
    radii = tuple(finite_number(radius, "Radius") for radius in radii_m)
    if min(radii) <= 0 or len(set(radii)) != len(radii):
        raise ValueError("Expected distinct positive radii")
    attempted = radii[:budget]
    stop = Stop.CAPPED if len(attempted) < len(radii) else Stop.COMPLETE
    try:
        intersection = _intersection(problem)
    except (OverflowError, ZeroDivisionError, ValueError) as error:
        return TieInScan(
            tuple(TieInTrial(radius, TieInStatus.NUMERICAL_FAILURE, diagnostic=str(error)) for radius in attempted),
            stop,
        )
    if intersection is None:
        return TieInScan(tuple(TieInTrial(radius, TieInStatus.UNSUPPORTED_HEADINGS) for radius in attempted), stop)
    return TieInScan(tuple(_trial(problem, radius, intersection) for radius in attempted), stop)
