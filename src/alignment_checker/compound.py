"""Enumerate editable horizontal connectors through ordered, unstationed controls."""

from dataclasses import dataclass, field, replace
from enum import StrEnum, auto
from itertools import product
from math import atan2, hypot, prod, remainder, tau

from alignment_checker._validation import finite_number
from alignment_checker.assessment import Stop
from alignment_checker.contracts import EngineeringLocation, RevisionRef
from alignment_checker.geometry import Approach
from alignment_checker.horizontal import (
    HorizontalAlignment,
    HorizontalElement,
    HorizontalError,
    HorizontalErrorCode,
    HorizontalKind,
)
from alignment_checker.project import AlignmentDomain
from alignment_checker.routes import Waypoint
from alignment_checker.tieins import TieIn, TieInProblem, TieInStatus, scan_tie_ins


@dataclass(frozen=True, slots=True)
class CompoundProblem:
    """Ordered ground-frame controls and hard geometric limits.

    Parameters
    ----------
    run, frame : RevisionRef
        Recipe and engineering frame references from the same project.
    controls : tuple of TieIn
        Start, at least one mandatory interior control, and end, in traversal
        order. Each controls position in ground metres and forward heading in
        radians counterclockwise from east. Adjacent points must be distinct.
    position_tolerance_m, heading_tolerance_rad : float
        Absolute closure tolerances at every control and element join.
    max_abs_curvature_per_m : float
        Hard element curvature magnitude in reciprocal ground metres.

    Attributes
    ----------
    legs : tuple of TieInProblem
        Validated consecutive pairs, with the same frame and geometric limits.
    """

    run: RevisionRef
    frame: RevisionRef
    controls: tuple[TieIn, ...]
    position_tolerance_m: float
    heading_tolerance_rad: float
    max_abs_curvature_per_m: float
    legs: tuple[TieInProblem, ...] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        """Validate the ordered controls using the existing tie-in boundary."""
        if type(self.controls) is not tuple or len(self.controls) < 3:
            raise ValueError("Expected start, one or more interior controls, and end")
        legs = tuple(
            TieInProblem(
                self.run,
                self.frame,
                start,
                end,
                self.position_tolerance_m,
                self.heading_tolerance_rad,
                self.max_abs_curvature_per_m,
            )
            for start, end in zip(self.controls, self.controls[1:], strict=False)
        )
        object.__setattr__(self, "legs", legs)


class CompoundStatus(StrEnum):
    """Geometry outcome of one submitted tuple of leg choices."""

    VERIFIED = auto()
    LEG_REJECTED = auto()
    JOIN_REJECTED = auto()
    CONTROL_REJECTED = auto()
    CURVATURE_REJECTED = auto()
    NUMERICAL_FAILURE = auto()


@dataclass(frozen=True, slots=True)
class CompoundTrial:
    """Retain the tried choices, geometry, recovered locations and diagnostics.

    Indices are zero-based. All control locations, including the endpoints,
    refer to the trial's plan. A rejected plan may be present for inspection.
    """

    radii_m: tuple[float | None, ...]
    status: CompoundStatus
    plan: HorizontalAlignment | None = None
    control_locations: tuple[EngineeringLocation, ...] = ()
    failed_leg: int | None = None
    leg_status: TieInStatus | None = None
    failed_controls: tuple[int, ...] = ()
    diagnostic: str = ""


@dataclass(frozen=True, slots=True)
class CompoundScan:
    """Keep search termination separate from the geometry checks."""

    trials: tuple[CompoundTrial, ...]
    stop: Stop

    @property
    def verified(self) -> tuple[CompoundTrial, ...]:
        """Return geometrically verified trials in catalogue order."""
        return tuple(trial for trial in self.trials if trial.status is CompoundStatus.VERIFIED)


@dataclass(frozen=True, slots=True)
class _Leg:
    status: TieInStatus
    elements: tuple[HorizontalElement, ...] = ()
    diagnostic: str = ""


def _construct_leg(problem: TieInProblem, radius: float | None) -> _Leg:
    if radius is not None:
        (trial,) = scan_tie_ins(problem, (radius,), budget=1).trials
        return _Leg(trial.status, trial.plan.elements if trial.plan is not None else (), trial.diagnostic)
    start, end = problem.start, problem.end
    east, north = end.east_m - start.east_m, end.north_m - start.north_m
    heading = atan2(north, east)
    if any(
        abs(remainder(heading - control.heading_rad, tau)) > problem.heading_tolerance_rad for control in (start, end)
    ):
        return _Leg(TieInStatus.UNSUPPORTED_HEADINGS, diagnostic="Tangent chord disagrees with the required heading")
    element = HorizontalElement(
        "tangent", HorizontalKind.TANGENT, 0, hypot(east, north), start.east_m, start.north_m, heading
    )
    return _Leg(TieInStatus.VERIFIED, (element,))


def _assemble(
    problem: CompoundProblem, radii: tuple[float | None, ...], legs: list[_Leg]
) -> tuple[HorizontalAlignment, tuple[EngineeringLocation, ...]]:
    elements: list[HorizontalElement] = []
    stations = [0.0]
    for index, leg in enumerate(legs):
        for element in leg.elements:
            start = elements[-1].end_s_m if elements else 0.0
            elements.append(replace(element, start_s_m=start, element_id=f"leg-{index}/{element.element_id}"))
        stations.append(elements[-1].end_s_m)
    recipe = "/".join("straight" if radius is None else radius.hex() for radius in radii)
    ref = replace(problem.run, entity_id=f"{problem.run.entity_id}/compound/{recipe}")
    plan = HorizontalAlignment(
        AlignmentDomain(ref, problem.frame, stations[-1]),
        tuple(elements),
        problem.position_tolerance_m,
        problem.heading_tolerance_rad,
    )
    return plan, tuple(EngineeringLocation(ref, problem.frame, station) for station in stations)


def _failed_controls(
    problem: CompoundProblem, plan: HorizontalAlignment, locations: tuple[EngineeringLocation, ...]
) -> tuple[int, ...]:
    failed: list[int] = []
    for index, (control, location) in enumerate(zip(problem.controls, locations, strict=True)):
        approaches: list[Approach] = []
        if index > 0:
            approaches.append(Approach.FROM_LOWER_S)
        if index < len(problem.controls) - 1:
            approaches.append(Approach.FROM_HIGHER_S)
        if not all(
            Waypoint(
                location.s_m,
                approach,
                control.east_m,
                control.north_m,
                control.heading_rad,
                problem.position_tolerance_m,
                problem.heading_tolerance_rad,
            ).matches(plan)
            for approach in approaches
        ):
            failed.append(index)
    return tuple(failed)


def _trial(
    problem: CompoundProblem, radii: tuple[float | None, ...], cache: dict[tuple[int, float | None], _Leg]
) -> CompoundTrial:
    legs: list[_Leg] = []
    for index, (leg_problem, radius) in enumerate(zip(problem.legs, radii, strict=True)):
        key = index, radius
        if key not in cache:
            try:
                cache[key] = _construct_leg(leg_problem, radius)
            except (ValueError, OverflowError) as error:
                cache[key] = _Leg(TieInStatus.NUMERICAL_FAILURE, diagnostic=str(error))
        leg = cache[key]
        if leg.status is not TieInStatus.VERIFIED:
            return CompoundTrial(
                radii,
                CompoundStatus.LEG_REJECTED,
                failed_leg=index,
                leg_status=leg.status,
                diagnostic=leg.diagnostic,
            )
        legs.append(leg)

    plan: HorizontalAlignment | None = None
    locations: tuple[EngineeringLocation, ...] = ()
    try:
        plan, locations = _assemble(problem, radii, legs)
        failed = _failed_controls(problem, plan, locations)
        if failed:
            return CompoundTrial(radii, CompoundStatus.CONTROL_REJECTED, plan, locations, failed_controls=failed)
        if any(
            max(abs(element.start_curvature_per_m), abs(element.end_curvature_per_m)) > problem.max_abs_curvature_per_m
            for element in plan.elements
        ):
            return CompoundTrial(radii, CompoundStatus.CURVATURE_REJECTED, plan, locations)
        return CompoundTrial(radii, CompoundStatus.VERIFIED, plan, locations)
    except (ValueError, OverflowError) as error:
        discontinuities = (HorizontalErrorCode.POSITION_DISCONTINUITY, HorizontalErrorCode.HEADING_DISCONTINUITY)
        status = CompoundStatus.NUMERICAL_FAILURE
        if isinstance(error, HorizontalError) and error.code in discontinuities:
            status = CompoundStatus.JOIN_REJECTED
        return CompoundTrial(radii, status, plan, locations, diagnostic=str(error))


def scan_compound(
    problem: CompoundProblem, leg_options_m: tuple[tuple[float | None, ...], ...], *, budget: int
) -> CompoundScan:
    """Build and check a deterministic prefix of a finite connector catalogue.

    Parameters
    ----------
    problem : CompoundProblem
        Mandatory controls, ground frame, and caller-supplied geometric limits.
    leg_options_m : tuple of tuples
        One nonempty tuple per consecutive pair of controls. A positive finite
        radius selects a principal circular fillet. An explicit None selects
        a straight chord. Choices must be unique within each leg.
    budget : int
        Positive maximum number of attempted combinations, including failures.

    Returns
    -------
    CompoundScan
        In caller catalogue order, with the rightmost leg varying fastest.
        Each verified trial includes an editable plan and its recovered
        canonical control locations.
    """
    if type(problem) is not CompoundProblem or type(budget) is not int or budget < 1:
        raise ValueError("Expected a compound problem and a positive trial budget")
    if type(leg_options_m) is not tuple or len(leg_options_m) != len(problem.legs):
        raise ValueError("Expected one immutable option catalogue per leg")
    options: list[tuple[float | None, ...]] = []
    for choices in leg_options_m:
        if type(choices) is not tuple or not choices:
            raise ValueError("Expected a nonempty immutable option tuple")
        radii = tuple(finite_number(value, "Radius") if value is not None else None for value in choices)
        if any(radius is not None and radius <= 0 for radius in radii) or len(set(radii)) != len(radii):
            raise ValueError("Expected distinct positive radii and at most one straight option per leg")
        options.append(radii)
    total = prod(len(choices) for choices in options)
    cache: dict[tuple[int, float | None], _Leg] = {}
    trials = tuple(_trial(problem, radii, cache) for _, radii in zip(range(budget), product(*options), strict=False))
    return CompoundScan(trials, Stop.COMPLETE if len(trials) == total else Stop.CAPPED)
