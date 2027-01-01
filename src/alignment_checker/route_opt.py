"""Generate editable horizontal candidates by adaptive lateral-offset search."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from enum import StrEnum, auto
from itertools import pairwise, zip_longest
from math import atan2, cos, hypot, isfinite, pi, remainder, sin, tau

from alignment_checker._validation import finite_number, validate_identifier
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
from alignment_checker.routes import Route, Waypoint


class RouteShape(StrEnum):
    """Choose the permitted stitched horizontal geometry."""

    CLOTHOID = auto()
    ARC = auto()


@dataclass(frozen=True, slots=True)
class OffsetFamily:
    """Define one closed interval of signed midpoint offsets in ground metres."""

    name: str
    low_m: float
    high_m: float
    shape: RouteShape = RouteShape.CLOTHOID

    def __post_init__(self) -> None:
        """Validate an interval with optional zero width for a fixed trial."""
        validate_identifier(self.name)
        if type(self.shape) is not RouteShape:
            raise ValueError("Expected a route construction shape")
        low = finite_number(self.low_m, "Lower family offset")
        high = finite_number(self.high_m, "Upper family offset")
        if low > high:
            raise ValueError("Family offset bounds are reversed")
        object.__setattr__(self, "low_m", low)
        object.__setattr__(self, "high_m", high)


@dataclass(frozen=True, slots=True)
class RouteProblem:
    """Pin two chord-aligned tie-ins and the permitted offset search.

    Parameters
    ----------
    run, frame : RevisionRef
        Pin search inputs, score definitions, policies and the local ground
        frame. Use a new run revision when the problem inputs change.
    start_en_m, end_en_m : tuple of float
        East and north of the fixed endpoints, in local ground metres.
        The required tangent at each tie-in is from start toward end.
    families : tuple of OffsetFamily
        Distinct disjoint signed midpoint-offset bands. Positive is left
        of the chord. Offsets must be less than half the chord in magnitude.
    levels, beam_width : int
        Maximum dyadic subdivision rounds after seeding the band endpoints,
        and maximum intervals to split per family per round.
    position_tolerance_m, heading_tolerance_rad : float
        Explicit position and heading tolerances for joins and tie-ins.
    """

    run: RevisionRef
    frame: RevisionRef
    start_en_m: tuple[float, float]
    end_en_m: tuple[float, float]
    families: tuple[OffsetFamily, ...]
    levels: int
    beam_width: int
    position_tolerance_m: float
    heading_tolerance_rad: float

    def __post_init__(self) -> None:
        """Reject incompatible inputs before constructing geometry."""
        if (
            type(self.run) is not RevisionRef
            or type(self.frame) is not RevisionRef
            or self.run.project_id != self.frame.project_id
        ):
            raise ValueError("Expected same-project run and frame revisions")
        for point in (self.start_en_m, self.end_en_m):
            if type(point) is not tuple or len(point) != 2:
                raise ValueError("Expected an immutable east/north pair")
            for value in point:
                finite_number(value, "Tie-in coordinate")
        chord = finite_number(hypot(*self.chord_en_m), "Chord length")
        if chord <= 0:
            raise ValueError("Tie-ins must be distinct")
        if (
            type(self.families) is not tuple
            or not self.families
            or any(type(f) is not OffsetFamily for f in self.families)
        ):
            raise ValueError("Expected an immutable offset-family inventory")
        bands = sorted(self.families, key=lambda f: f.low_m)
        if (
            len({f.name for f in bands}) != len(bands)
            or any(a.high_m >= b.low_m for a, b in pairwise(bands))
            or any(max(abs(f.low_m), abs(f.high_m)) >= chord * 0.5 for f in bands)
        ):
            raise ValueError("Expected distinct disjoint families within the forward construction range")
        if type(self.levels) is not int or self.levels < 0 or type(self.beam_width) is not int or self.beam_width <= 0:
            raise ValueError("Expected nonnegative levels and a positive beam width")
        if (
            finite_number(self.position_tolerance_m, "Position tolerance") < 0
            or not 0 <= finite_number(self.heading_tolerance_rad, "Heading tolerance") < pi
        ):
            raise ValueError("Invalid tie-in tolerances")

    @property
    def chord_en_m(self) -> tuple[float, float]:
        """Return the endpoint displacement in ground metres."""
        return self.end_en_m[0] - self.start_en_m[0], self.end_en_m[1] - self.start_en_m[1]

    def endpoint_waypoints(self, plan: HorizontalAlignment) -> tuple[Waypoint, Waypoint]:
        """Provide candidate-specific canonical stations for fixed ground tie-ins."""
        if plan.domain.spatial_context != self.frame:
            raise ValueError("Plan frame differs from the route problem")
        east, north = self.chord_en_m
        heading = atan2(north, east)
        return (
            Waypoint(
                0,
                Approach.FROM_HIGHER_S,
                *self.start_en_m,
                heading,
                self.position_tolerance_m,
                self.heading_tolerance_rad,
            ),
            Waypoint(
                plan.domain.length_m,
                Approach.FROM_LOWER_S,
                *self.end_en_m,
                heading,
                self.position_tolerance_m,
                self.heading_tolerance_rad,
            ),
        )


@dataclass(frozen=True, slots=True)
class RouteTrial:
    """Retain the geometry, search measurements and construction diagnostic."""

    family: str
    offset_m: float
    level: int
    plan: HorizontalAlignment | None
    estimate: float | None = None
    refined: float | None = None
    error: HorizontalErrorCode | None = None


@dataclass(frozen=True, slots=True)
class RouteGeneration:
    """Record completed trials and the search stop independently of assessment."""

    stop: Stop
    trials: tuple[RouteTrial, ...]

    @property
    def routes(self) -> tuple[Route, ...]:
        """Return scored editable proposals for fresh independent screening."""
        return tuple(
            Route(trial.family, trial.plan, (trial.estimate, trial.refined))
            for trial in self.trials
            if trial.plan is not None and trial.estimate is not None and trial.refined is not None
        )


def _chain(
    ref: RevisionRef,
    problem: RouteProblem,
    east: float,
    north: float,
    heading: float,
    length: float,
    curvatures: tuple[tuple[float, float], ...],
) -> tuple[HorizontalElement, ...]:
    elements: list[HorizontalElement] = []
    station = 0.0
    local = AlignmentDomain(ref, problem.frame, length)
    for i, (start, end) in enumerate(curvatures):
        kind = HorizontalKind.CLOTHOID if start != end else (HorizontalKind.ARC if start else HorizontalKind.TANGENT)
        element = HorizontalElement(str(i + 1), kind, 0, length, east, north, heading, start, end)
        piece = HorizontalAlignment(local, (element,), 0, 0)
        sample = piece.evaluate(EngineeringLocation(ref, problem.frame, length))
        east, north, heading = sample.east_m, sample.north_m, sample.heading_rad
        elements.append(replace(element, start_s_m=station))
        station = elements[-1].end_s_m
    return tuple(elements)


def _construct(problem: RouteProblem, shape: RouteShape, offset: float) -> HorizontalAlignment:
    delta_e, delta_n = problem.chord_en_m
    half_chord = hypot(delta_e, delta_n) * 0.5
    heading = atan2(delta_n, delta_e)
    ref = RevisionRef(problem.run.project_id, f"{problem.run.entity_id}:route:{offset.hex()}", problem.run.revision_id)
    if offset == 0:
        elements = _chain(ref, problem, *problem.start_en_m, heading, half_chord * 2, ((0, 0),))
    else:
        # Symmetric heading about the half-route midpoint yields a chord
        # bearing of half the peak heading. Each half has zero net turn.
        turn = 2 * atan2(offset, half_chord)
        if turn == 0:
            raise HorizontalError(HorizontalErrorCode.NUMERICAL_FAILURE, "Offset is underresolved")
        pattern = (
            tuple(pairwise((0.0, turn, 0.0, -turn, 0.0)))
            if shape is RouteShape.CLOTHOID
            else ((turn, turn), (-turn, -turn))
        )
        unit = _chain(ref, problem, 0, 0, 0, 1, pattern)
        unit_domain = AlignmentDomain(ref, problem.frame, unit[-1].end_s_m)
        unit_plan = HorizontalAlignment(unit_domain, unit, 0, 0)
        sample = unit_plan.evaluate(EngineeringLocation(ref, problem.frame, unit_domain.length_m))
        length = hypot(half_chord, offset) / hypot(sample.east_m, sample.north_m)
        if not isfinite(length) or length <= 0 or not 0 < abs(turn / length) < float("inf"):
            raise HorizontalError(HorizontalErrorCode.NUMERICAL_FAILURE, "Offset scale is unrepresentable")
        first = tuple((a / length, b / length) for a, b in pattern)
        second = tuple((-a, -b) for a, b in first)
        elements = _chain(ref, problem, *problem.start_en_m, heading, length, first + second)
    domain = AlignmentDomain(ref, problem.frame, elements[-1].end_s_m)
    plan = HorizontalAlignment(domain, elements, problem.position_tolerance_m, problem.heading_tolerance_rad)
    if not all(control.matches(plan) for control in problem.endpoint_waypoints(plan)):
        raise HorizontalError(HorizontalErrorCode.NUMERICAL_FAILURE, "Constructed route misses a fixed tie-in")
    if offset != 0:
        point = plan.evaluate(EngineeringLocation(ref, problem.frame, elements[len(elements) // 2].start_s_m))
        east = problem.start_en_m[0] + delta_e * 0.5 - sin(heading) * offset
        north = problem.start_en_m[1] + delta_n * 0.5 + cos(heading) * offset
        if (
            hypot(point.east_m - east, point.north_m - north) > problem.position_tolerance_m
            or abs(remainder(point.heading_rad - heading, tau)) > problem.heading_tolerance_rad
        ):
            raise HorizontalError(HorizontalErrorCode.NUMERICAL_FAILURE, "Constructed route misses its midpoint")
    return plan


def _interleave(pending: dict[str, tuple[float, ...]]) -> Iterator[tuple[str, float]]:
    names = sorted(pending)
    for row in zip_longest(*(pending[name] for name in names)):
        for name, offset in zip(names, row, strict=True):
            if offset is not None:
                yield name, offset


def _trial(
    problem: RouteProblem,
    family: OffsetFamily,
    offset: float,
    level: int,
    estimate: Callable[[HorizontalAlignment], float],
    evaluate: Callable[[HorizontalAlignment], float | None],
) -> RouteTrial:
    try:
        plan = _construct(problem, family.shape, offset)
    except HorizontalError as exc:
        return RouteTrial(family.name, offset, level, None, error=exc.code)
    proxy = finite_number(estimate(plan), "Coarse score")
    refined = evaluate(plan)
    if refined is not None:
        refined = finite_number(refined, "Refined score")
    return RouteTrial(family.name, offset, level, plan, proxy, refined)


def _rank(trial: RouteTrial) -> tuple[int, float]:
    if trial.refined is not None:
        return 0, trial.refined
    if trial.estimate is not None:
        return 1, trial.estimate
    return 2, 0.0


def generate_routes(
    problem: RouteProblem,
    estimate: Callable[[HorizontalAlignment], float],
    evaluate: Callable[[HorizontalAlignment], float | None],
    *,
    budget: int,
    cancelled: Callable[[], bool] | None = None,
) -> RouteGeneration:
    """Construct and refine diverse alternatives through bounded bisection.

    Parameters
    ----------
    problem : RouteProblem
        Pinned end controls, search families and resolution policy.
    estimate : callable
        Finite lower-is-better proxy score of a constructed plan.
    evaluate : callable
        Lower-is-better refined search score for the same plan, using the
        supplied project model to resolve zoned treatments, actual selected
        footprint and other cost drivers. Return None for missing evidence.
        Final eligibility requires fresh independent assessment.
    budget : int
        Maximum attempted offsets, including unresolved construction or scores.
    cancelled : callable, optional
        Check for cancellation before each attempted geometry.

    Returns
    -------
    RouteGeneration
        Attempts in deterministic order. A complete stop exhausts the
        configured beam and depth. No global optimality or infeasibility
        claim follows from completion.
    """
    if type(problem) is not RouteProblem or type(budget) is not int or budget <= 0:
        raise ValueError("Expected a route problem and positive trial budget")
    families = {family.name: family for family in problem.families}
    bands: dict[str, tuple[tuple[float, float], ...]] = {
        family.name: ((family.low_m, family.high_m),) for family in problem.families
    }
    pending: dict[str, tuple[float, ...]] = {
        name: tuple(dict.fromkeys(intervals[0])) for name, intervals in bands.items()
    }
    tried: dict[float, RouteTrial] = {}
    for level in range(problem.levels + 1):
        for name, offset in _interleave(pending):
            if len(tried) == budget:
                return RouteGeneration(Stop.CAPPED, tuple(tried.values()))
            if cancelled is not None and cancelled():
                return RouteGeneration(Stop.CANCELLED, tuple(tried.values()))
            tried[offset] = _trial(problem, families[name], offset, level, estimate, evaluate)
        if level == problem.levels:
            break
        pending = {}
        for name, intervals in bands.items():
            ranked = sorted(intervals, key=lambda pair: (sorted(_rank(tried[offset]) for offset in pair), pair))
            splits: list[tuple[float, float]] = []
            midpoints: list[float] = []
            for lo, hi in ranked:
                mid = lo + (hi - lo) * 0.5
                if lo < mid < hi:
                    midpoints.append(mid)
                    splits.extend(((lo, mid), (mid, hi)))
                if len(midpoints) == problem.beam_width:
                    break
            pending[name] = tuple(midpoints)
            bands[name] = tuple(splits)
        if not any(pending.values()):
            break
    return RouteGeneration(Stop.COMPLETE, tuple(tried.values()))
