"""Generate editable horizontal alternatives within a fixed world-space reach."""

from dataclasses import dataclass, replace
from enum import StrEnum, auto
from math import atan2, hypot

from alignment_checker._validation import finite_number, validate_identifier
from alignment_checker.assessment import Stop
from alignment_checker.compound import CompoundProblem, CompoundStatus, scan_compound
from alignment_checker.contracts import EngineeringLocation, RevisionRef
from alignment_checker.geometry import Approach
from alignment_checker.horizontal import HorizontalAlignment, HorizontalElement, HorizontalKind, PlanSample
from alignment_checker.project import AlignmentDomain
from alignment_checker.routes import Waypoint
from alignment_checker.tieins import TieIn, TieInProblem, scan_tie_ins


@dataclass(frozen=True, slots=True)
class LocalPlanProblem:
    """Pin the parent plan, editable range and hard limits for a search.

    Parameters
    ----------
    parent : HorizontalAlignment
        Source geometry and ground frame. Its absolute position and heading
        tolerances also apply to candidate ties and joins.
    run : RevisionRef
        Same-project recipe identity. Change this revision when inputs change.
    start_s_m, end_s_m : float
        Strictly ordered parent canonical bounds in metres. Endpoints and
        element interiors are supported.
    max_abs_curvature_per_m : float
        Maximum curvature magnitude of the replacement in reciprocal metres.
    max_abs_chainage_shift_m : float
        Maximum absolute change in metres at the end tie and every retained
        downstream element boundary. Zero requires unchanged boundary stations.
    waypoints : tuple of Waypoint
        Optional mandatory position and tangent checks at candidate canonical
        stations, with explicitly supplied one-sided approaches.
    """

    parent: HorizontalAlignment
    run: RevisionRef
    start_s_m: float
    end_s_m: float
    max_abs_curvature_per_m: float
    max_abs_chainage_shift_m: float
    waypoints: tuple[Waypoint, ...] = ()

    def __post_init__(self) -> None:
        """Validate finite bounds, explicit limits and the recipe project."""
        if type(self.parent) is not HorizontalAlignment or type(self.run) is not RevisionRef:
            raise TypeError("Expected an editable parent and a recipe revision")
        if self.run.project_id != self.parent.domain.ref.project_id:
            raise ValueError("Parent and recipe must share a project")
        for name in ("start_s_m", "end_s_m", "max_abs_curvature_per_m", "max_abs_chainage_shift_m"):
            object.__setattr__(self, name, finite_number(getattr(self, name), name))
        if not 0 <= self.start_s_m < self.end_s_m <= self.parent.domain.length_m:
            raise ValueError("Expected a positive window within parent chainage")
        if min(self.max_abs_curvature_per_m, self.max_abs_chainage_shift_m) < 0:
            raise ValueError("Curvature and chainage shift limits must be nonnegative")
        if type(self.waypoints) is not tuple or any(type(waypoint) is not Waypoint for waypoint in self.waypoints):
            raise TypeError("Expected an immutable waypoint tuple")


@dataclass(frozen=True, slots=True)
class LocalPlanOption:
    """One named assignment of a straight or circular connector per leg.

    `interior` gives ordered, unstationed ground positions and forward headings
    between the fixed end ties. Each leg uses a positive radius in metres or
    an explicit None for a straight chord. A single leg requires no interior
    controls. Options are attempted in caller order.
    """

    option_id: str
    radii_m: tuple[float | None, ...]
    interior: tuple[TieIn, ...] = ()

    def __post_init__(self) -> None:
        """Validate immutable controls and one valid choice per leg."""
        validate_identifier(self.option_id)
        if type(self.interior) is not tuple or any(type(control) is not TieIn for control in self.interior):
            raise TypeError("Expected an immutable interior tie tuple")
        if type(self.radii_m) is not tuple or len(self.radii_m) != len(self.interior) + 1:
            raise ValueError("Expected exactly one radius or straight choice per leg")
        radii = tuple(finite_number(radius, "Radius") if radius is not None else None for radius in self.radii_m)
        if any(radius is not None and radius <= 0 for radius in radii):
            raise ValueError("Radii must be positive")
        object.__setattr__(self, "radii_m", radii)


class LocalPlanStatus(StrEnum):
    """Geometry outcome for one attempted alternative."""

    VERIFIED = auto()
    CONNECTOR_REJECTED = auto()
    CHAINAGE_SHIFT_REJECTED = auto()
    TIE_REJECTED = auto()
    WAYPOINT_REJECTED = auto()
    SPLICE_REJECTED = auto()


@dataclass(frozen=True, slots=True)
class LocalPlanTrial:
    """Record a tried option and any assembled geometry for inspection.

    The downstream shift is revised minus original end tie station in metres.
    The candidate inherits the parent frame and has a distinct plan identity.
    Only trials with VERIFIED status passed the supplied geometric controls.
    """

    option: LocalPlanOption
    status: LocalPlanStatus
    plan: HorizontalAlignment | None = None
    revised_end_s_m: float | None = None
    downstream_shift_m: float | None = None
    diagnostic: str = ""


@dataclass(frozen=True, slots=True)
class LocalPlanScan:
    """Report attempted alternatives and termination independently."""

    trials: tuple[LocalPlanTrial, ...]
    stop: Stop

    @property
    def verified(self) -> tuple[LocalPlanTrial, ...]:
        """Return geometrically verified alternatives in catalogue order."""
        return tuple(trial for trial in self.trials if trial.status is LocalPlanStatus.VERIFIED)


def _sample(parent: HorizontalAlignment, s_m: float, approach: Approach) -> PlanSample:
    return parent.evaluate(
        EngineeringLocation(parent.domain.ref, parent.domain.spatial_context, s_m), approach=approach
    )


def _tie(sample: PlanSample) -> TieIn:
    return TieIn(sample.east_m, sample.north_m, sample.heading_rad)


def _tie_matches(plan: HorizontalAlignment, s_m: float, approach: Approach, tie: TieIn) -> bool:
    return Waypoint(
        s_m, approach, tie.east_m, tie.north_m, tie.heading_rad, plan.position_tolerance_m, plan.heading_tolerance_rad
    ).matches(plan)


def _connector(problem: TieInProblem, option: LocalPlanOption) -> tuple[tuple[HorizontalElement, ...], str]:
    if option.interior:
        compound = CompoundProblem(
            problem.run,
            problem.frame,
            (problem.start, *option.interior, problem.end),
            problem.position_tolerance_m,
            problem.heading_tolerance_rad,
            problem.max_abs_curvature_per_m,
        )
        (trial,) = scan_compound(compound, tuple((radius,) for radius in option.radii_m), budget=1).trials
        if trial.plan is not None and trial.status is CompoundStatus.VERIFIED:
            return trial.plan.elements, ""
        return (), f"{trial.status}: {trial.leg_status or trial.diagnostic}"
    (radius,) = option.radii_m
    if radius is not None:
        scan = scan_tie_ins(problem, (radius,), budget=1)
        if scan.plans:
            return scan.plans[0].elements, ""
        trial = scan.trials[0]
        return (), f"{trial.status}: {trial.diagnostic}"
    start, end = problem.start, problem.end
    east, north = end.east_m - start.east_m, end.north_m - start.north_m
    return (
        HorizontalElement(
            "straight", HorizontalKind.TANGENT, 0, hypot(east, north), start.east_m, start.north_m, atan2(north, east)
        ),
    ), ""


def _unique_id(preferred: str, reserved: set[str]) -> str:
    identity = preferred
    suffix = 0
    while identity in reserved:
        suffix += 1
        identity = f"{preferred}/{suffix}"
    reserved.add(identity)
    return identity


def _retained(
    problem: LocalPlanProblem,
) -> tuple[tuple[HorizontalElement, ...], tuple[HorizontalElement, ...]]:
    parent, start, end = problem.parent, problem.start_s_m, problem.end_s_m
    prefix: list[HorizontalElement] = []
    suffix: list[HorizontalElement] = []
    reserved = {element.element_id for element in parent.elements}
    for element in parent.elements:
        if element.end_s_m <= start:
            prefix.append(element)
        elif element.start_s_m < start:
            cut = _sample(parent, start, Approach.FROM_LOWER_S)
            prefix.append(replace(element, length_m=start - element.start_s_m, end_curvature_per_m=cut.curvature_per_m))
        if element.start_s_m >= end:
            suffix.append(element)
        elif element.end_s_m > end:
            cut = _sample(parent, end, Approach.FROM_HIGHER_S)
            identity = element.element_id
            if element.start_s_m < start:
                identity = _unique_id(f"{identity}/retained-tail", reserved)
            suffix.append(
                replace(
                    element,
                    element_id=identity,
                    start_s_m=end,
                    length_m=element.length_m - (end - element.start_s_m),
                    east_m=cut.east_m,
                    north_m=cut.north_m,
                    heading_rad=cut.heading_rad,
                    start_curvature_per_m=cut.curvature_per_m,
                )
            )
    return tuple(prefix), tuple(suffix)


def _trial(
    problem: LocalPlanProblem,
    option: LocalPlanOption,
    ties: TieInProblem,
    prefix: tuple[HorizontalElement, ...],
    suffix: tuple[HorizontalElement, ...],
) -> LocalPlanTrial:
    try:
        connector, diagnostic = _connector(ties, option)
    except (ValueError, OverflowError) as error:
        return LocalPlanTrial(option, LocalPlanStatus.CONNECTOR_REJECTED, diagnostic=str(error))
    if not connector:
        return LocalPlanTrial(option, LocalPlanStatus.CONNECTOR_REJECTED, diagnostic=diagnostic)
    try:
        reserved = {element.element_id for element in problem.parent.elements}
        reserved.update(element.element_id for element in suffix)
        elements = list(prefix)
        station = problem.start_s_m
        for element in connector:
            identity = _unique_id(f"local/{element.element_id}", reserved)
            elements.append(replace(element, element_id=identity, start_s_m=station))
            station = elements[-1].end_s_m
        revised_end = station
        shift = revised_end - problem.end_s_m
        shifts = [shift]
        # Retained elements keep their world-space parameters. Only their
        # placement on the revised canonical axis is recomputed.
        for original, element in zip(
            (item for item in problem.parent.elements if item.end_s_m > problem.end_s_m), suffix, strict=True
        ):
            elements.append(replace(element, start_s_m=station))
            station = elements[-1].end_s_m
            shifts.append(station - original.end_s_m)
        ref = replace(problem.run, entity_id=f"{problem.run.entity_id}/local/{option.option_id}")
        plan = HorizontalAlignment(
            AlignmentDomain(ref, ties.frame, station),
            tuple(elements),
            ties.position_tolerance_m,
            ties.heading_tolerance_rad,
        )
        outcome = LocalPlanTrial(option, LocalPlanStatus.VERIFIED, plan, revised_end, shift)
        if max(map(abs, shifts)) > problem.max_abs_chainage_shift_m:
            return replace(outcome, status=LocalPlanStatus.CHAINAGE_SHIFT_REJECTED)
        if not (
            _tie_matches(plan, problem.start_s_m, Approach.FROM_HIGHER_S, ties.start)
            and _tie_matches(plan, revised_end, Approach.FROM_LOWER_S, ties.end)
        ):
            return replace(outcome, status=LocalPlanStatus.TIE_REJECTED)
        failed = tuple(index for index, waypoint in enumerate(problem.waypoints) if not waypoint.matches(plan))
        if failed:
            return replace(
                outcome, status=LocalPlanStatus.WAYPOINT_REJECTED, diagnostic=f"Failed waypoint indices: {failed}"
            )
        return outcome
    except (ValueError, OverflowError) as error:
        return LocalPlanTrial(option, LocalPlanStatus.SPLICE_REJECTED, diagnostic=str(error))


def scan_local_plan(problem: LocalPlanProblem, options: tuple[LocalPlanOption, ...], *, budget: int) -> LocalPlanScan:
    """Generate and recheck a finite prefix of a local connector catalogue.

    Parameters
    ----------
    problem : LocalPlanProblem
        Parent, editable bounds and geometric controls.
    options : tuple of LocalPlanOption
        A nonempty ordered catalogue with distinct option identifiers.
    budget : int
        Maximum attempted alternatives, including rejections.

    Returns
    -------
    LocalPlanScan
        Each attempted option and its geometry outcome. Complete means every
        submitted option was attempted. Independently assess each verified
        candidate before comparing formation, costs or clearance.
    """
    if type(problem) is not LocalPlanProblem or type(budget) is not int or budget < 1:
        raise ValueError("Expected a local plan problem and positive trial budget")
    if type(options) is not tuple or not options or any(type(option) is not LocalPlanOption for option in options):
        raise ValueError("Expected a nonempty immutable option catalogue")
    if len({option.option_id for option in options}) != len(options):
        raise ValueError("Option identifiers must be distinct")
    parent = problem.parent
    start_approach = Approach.FROM_LOWER_S if problem.start_s_m > 0 else Approach.FROM_HIGHER_S
    end_approach = Approach.FROM_HIGHER_S if problem.end_s_m < parent.domain.length_m else Approach.FROM_LOWER_S
    attempted = options[:budget]
    stop = Stop.CAPPED if len(attempted) < len(options) else Stop.COMPLETE
    try:
        ties = TieInProblem(
            problem.run,
            parent.domain.spatial_context,
            _tie(_sample(parent, problem.start_s_m, start_approach)),
            _tie(_sample(parent, problem.end_s_m, end_approach)),
            parent.position_tolerance_m,
            parent.heading_tolerance_rad,
            problem.max_abs_curvature_per_m,
        )
        prefix, suffix = _retained(problem)
    except (ValueError, OverflowError) as error:
        return LocalPlanScan(
            tuple(
                LocalPlanTrial(option, LocalPlanStatus.SPLICE_REJECTED, diagnostic=str(error)) for option in attempted
            ),
            stop,
        )
    return LocalPlanScan(tuple(_trial(problem, option, ties, prefix, suffix) for option in attempted), stop)
