"""Horizontal alignment evaluation in canonical engineering metres."""

from bisect import bisect_right
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from enum import StrEnum, auto
from fractions import Fraction
from math import atan2, ceil, cos, floor, hypot, isfinite, pi, remainder, sin, tau, ulp

from alignment_checker._validation import finite_number, validate_identifier
from alignment_checker.contracts import EngineeringLocation, RevisionRef
from alignment_checker.geometry import Approach
from alignment_checker.project import AlignmentDomain


class HorizontalKind(StrEnum):
    """Supported element families."""

    TANGENT = auto()
    ARC = auto()
    CLOTHOID = auto()


class HorizontalErrorCode(StrEnum):
    """Diagnose construction and query failures."""

    INVALID_ELEMENT = auto()
    OUTSIDE_DOMAIN = auto()
    INCOMPATIBLE_CONTEXT = auto()
    UNSUPPORTED_GEOMETRY = auto()
    STATION_GAP = auto()
    STATION_OVERLAP = auto()
    POSITION_DISCONTINUITY = auto()
    HEADING_DISCONTINUITY = auto()
    APPROACH_UNAVAILABLE = auto()
    AMBIGUOUS_PROJECTION = auto()
    NUMERICAL_FAILURE = auto()


class HorizontalError(ValueError):
    """A horizontal kernel failure with a machine-readable cause."""

    def __init__(self, code: HorizontalErrorCode, message: str) -> None:
        """Record the cause and diagnostic detail."""
        super().__init__(message)
        self.code = code


def principal_heading(heading_rad: float) -> float:
    """Reduce a finite heading to the principal interval in radians.

    Preserve the conventional binary64 full turn in inputs within one turn.
    Beyond that range, use trigonometric argument reduction so accumulated
    error from division by a rounded value of 2π cannot change direction.
    """
    heading = finite_number(heading_rad, "Heading")
    return remainder(heading, tau) if -tau <= heading <= tau else atan2(sin(heading), cos(heading))


def _positive(value: float, name: str) -> float:
    number = finite_number(value, name)
    if number <= 0:
        raise ValueError(f"{name} must be positive")
    return number


def _check_finite(*values: float) -> None:
    if not all(map(isfinite, values)):
        raise HorizontalError(HorizontalErrorCode.NUMERICAL_FAILURE, "Nonfinite horizontal geometry calculation")


@dataclass(frozen=True, slots=True)
class HorizontalElement:
    """Defining geometry of one element in the alignment's local frame.

    Parameters
    ----------
    element_id : str
        Unique element identity in this alignment revision.
    kind : HorizontalKind
        Tangent has two zero curvatures, arc has equal nonzero curvatures,
        and clothoid has two distinct endpoint curvatures.
    start_s_m, length_m : float
        Canonical start and strictly positive horizontal engineering length in m.
    east_m, north_m : float
        Element start coordinates in the local engineering frame in m.
    heading_rad : float
        Start tangent direction in rad counterclockwise from east.
    start_curvature_per_m, end_curvature_per_m : float
        Signed endpoint curvatures in reciprocal metres, positive left.
    """

    element_id: str
    kind: HorizontalKind
    start_s_m: float
    length_m: float
    east_m: float
    north_m: float
    heading_rad: float
    start_curvature_per_m: float = 0.0
    end_curvature_per_m: float = 0.0

    def __post_init__(self) -> None:
        """Validate the defining parameters and representable end chainage."""
        validate_identifier(self.element_id)
        if type(self.kind) is not HorizontalKind:
            raise HorizontalError(HorizontalErrorCode.UNSUPPORTED_GEOMETRY, f"Unsupported family for {self.element_id}")
        for name in (
            "start_s_m",
            "length_m",
            "east_m",
            "north_m",
            "start_curvature_per_m",
            "end_curvature_per_m",
        ):
            object.__setattr__(self, name, finite_number(getattr(self, name), name))
        if self.start_s_m < 0 or self.length_m <= 0 or self.end_s_m <= self.start_s_m or not isfinite(self.end_s_m):
            raise HorizontalError(
                HorizontalErrorCode.INVALID_ELEMENT, f"Invalid chainage interval for {self.element_id}"
            )
        k0, k1 = self.start_curvature_per_m, self.end_curvature_per_m
        match self.kind:
            case HorizontalKind.TANGENT:
                valid = k0 == k1 == 0
            case HorizontalKind.ARC:
                valid = k0 == k1 != 0
            case HorizontalKind.CLOTHOID:
                valid = k0 != k1
        if not valid:
            raise HorizontalError(HorizontalErrorCode.INVALID_ELEMENT, f"Curvature incompatible with {self.kind}")
        _check_finite(self.length_m * k0, self.length_m * k1)
        object.__setattr__(self, "heading_rad", principal_heading(self.heading_rad))

    @property
    def end_s_m(self) -> float:
        """Return the derived inclusive end chainage in metres."""
        return self.start_s_m + self.length_m


def _validate_span(element: HorizontalElement, position_tolerance_m: float) -> None:
    start, end, length = element.start_s_m, element.end_s_m, element.length_m
    allowance = max(2 * ulp(length), position_tolerance_m)
    if abs((end - start) - length) <= allowance:
        return
    # Authored decimal boundaries can also establish an exact local span.
    decimal_span = Fraction(str(end)) - Fraction(str(start))
    if abs(decimal_span - Fraction(str(length))) > allowance:
        raise HorizontalError(
            HorizontalErrorCode.NUMERICAL_FAILURE,
            f"Element {element.element_id} length is underresolved on the canonical axis",
        )


def _curvature(element: HorizontalElement, u: float) -> float:
    t = u / element.length_m
    return (1 - t) * element.start_curvature_per_m + t * element.end_curvature_per_m


def _relative(element: HorizontalElement, u: float) -> tuple[float, float, float, float]:
    """Return local tangent/left coordinates, turn and curvature at distance u."""
    k0 = element.start_curvature_per_m
    if element.kind is HorizontalKind.TANGENT:
        return u, 0.0, 0.0, 0.0
    if element.kind is HorizontalKind.ARC:
        turn = u * k0
        half_turn = remainder(turn, tau) * 0.5
        chord = u * (2 * sin(half_turn) / turn) if turn else u
        if abs(turn) < 1e-8:
            chord = u
        return chord * cos(half_turn), chord * sin(half_turn), turn, k0
    k1 = _curvature(element, u)
    a, b = u * k0, u * k1
    turn = a * 0.5 + b * 0.5
    if u == 0:
        return 0.0, 0.0, 0.0, k0
    x, y = _integrate_clothoid(a, b)
    return u * x, u * y, turn, k1


def _world(element: HorizontalElement, u: float) -> tuple[float, float, float, float]:
    x, y, turn, k = _relative(element, u)
    c, s = cos(element.heading_rad), sin(element.heading_rad)
    east = element.east_m + (c * x - s * y)
    north = element.north_m + (s * x + c * y)
    _check_finite(east, north)
    # Reduce the turn first so a large turn cannot absorb the start heading.
    return east, north, remainder(element.heading_rad + remainder(turn, tau), tau), k


def _integrate_clothoid(a: float, b: float) -> tuple[float, float]:
    from scipy.integrate import quad

    def angle(t: float) -> float:
        return t * ((1 - t * 0.5) * a + (t * 0.5) * b)

    def integrate_component(trig: Callable[[float], float]) -> float:
        result = quad(lambda t: trig(angle(t)), 0.0, 1.0, epsabs=2e-14, epsrel=2e-14, limit=256, full_output=True)
        if len(result) != 3:
            raise HorizontalError(HorizontalErrorCode.NUMERICAL_FAILURE, "Clothoid quadrature did not converge")
        value, error, _ = result
        _check_finite(value, error)
        return value

    return integrate_component(cos), integrate_component(sin)


@dataclass(frozen=True, slots=True)
class PlanSample:
    """Plan point with canonical identity and one-sided directional derivatives.

    East and north are in local engineering metres. Heading is measured
    counterclockwise from east in rad and curvature is in reciprocal m.
    Reverse samples retain the canonical location, ID and canonical approach.
    """

    location: EngineeringLocation
    element_id: str
    approach: Approach
    east_m: float
    north_m: float
    heading_rad: float
    curvature_per_m: float


@dataclass(frozen=True, slots=True)
class PlanProjection:
    """Closest plan sample and the query displacement in metres.

    Distance is nonnegative. Left offset is the displacement dotted with the
    sample's left normal. A clamped endpoint can also have a tangential residual.
    """

    sample: PlanSample
    distance_m: float
    left_offset_m: float


@dataclass(frozen=True, slots=True)
class HorizontalAlignment:
    """Ordered plan elements pinned to the declared alignment and frame.

    Parameters
    ----------
    domain : AlignmentDomain
        Alignment and engineering frame revision with length in ground metres.
    elements : tuple[HorizontalElement, ...]
        Immutable sequence partitioning the complete canonical domain.
    position_tolerance_m, heading_tolerance_rad : float
        Explicit absolute tolerances for adjacent end/start comparisons in m
        and wrapped rad. Position tolerance also bounds local length lost to
        absolute chainage representation. Canonical partition boundaries must
        match exactly.
    """

    domain: AlignmentDomain
    elements: tuple[HorizontalElement, ...]
    position_tolerance_m: float
    heading_tolerance_rad: float
    _starts: tuple[float, ...] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        """Validate domain coverage, unique element IDs and adjacent geometry."""
        if type(self.domain) is not AlignmentDomain or type(self.elements) is not tuple:
            raise TypeError("Expected an alignment domain and immutable element tuple")
        p_tol = finite_number(self.position_tolerance_m, "Position tolerance")
        h_tol = finite_number(self.heading_tolerance_rad, "Heading tolerance")
        if p_tol < 0 or not 0 <= h_tol < pi:
            raise ValueError("Position tolerance must be nonnegative and heading tolerance in [0, pi)")
        ids: set[str] = set()
        end_s = 0.0
        for element in self.elements:
            if type(element) is not HorizontalElement:
                raise HorizontalError(HorizontalErrorCode.UNSUPPORTED_GEOMETRY, "Unsupported horizontal element")
            if element.element_id in ids:
                raise HorizontalError(HorizontalErrorCode.INVALID_ELEMENT, f"Duplicate element {element.element_id}")
            ids.add(element.element_id)
            _validate_span(element, p_tol)
            _check_boundary(end_s, element.start_s_m)
            end_s = element.end_s_m
        _check_boundary(end_s, self.domain.length_m)
        for i, element in enumerate(self.elements):
            east, north, heading, _ = _world(element, element.length_m)
            if i + 1 == len(self.elements):
                break
            following = self.elements[i + 1]
            if hypot(east - following.east_m, north - following.north_m) > p_tol:
                raise HorizontalError(
                    HorizontalErrorCode.POSITION_DISCONTINUITY, f"Position differs at {following.element_id}"
                )
            if abs(remainder(heading - following.heading_rad, tau)) > h_tol:
                raise HorizontalError(
                    HorizontalErrorCode.HEADING_DISCONTINUITY, f"Heading differs at {following.element_id}"
                )
        object.__setattr__(self, "_starts", tuple(element.start_s_m for element in self.elements))

    def _location(self, s: float) -> EngineeringLocation:
        return EngineeringLocation(self.domain.ref, self.domain.spatial_context, s)

    def _station(self, location: EngineeringLocation) -> float:
        if type(location) is not EngineeringLocation:
            raise TypeError("Expected an engineering location")
        if location.alignment != self.domain.ref or location.spatial_context != self.domain.spatial_context:
            raise HorizontalError(HorizontalErrorCode.INCOMPATIBLE_CONTEXT, "Plan alignment or frame revision differs")
        if location.s_m > self.domain.length_m:
            raise HorizontalError(HorizontalErrorCode.OUTSIDE_DOMAIN, "Canonical location is outside plan coverage")
        return location.s_m

    def _sample(self, index: int, location: EngineeringLocation, approach: Approach | None) -> PlanSample:
        s = location.s_m
        if approach is None:
            approach = Approach.FROM_LOWER_S if s == self.domain.length_m else Approach.FROM_HIGHER_S
        if type(approach) is not Approach:
            raise TypeError("Expected a canonical approach")
        if (s == 0 and approach is Approach.FROM_LOWER_S) or (
            s == self.domain.length_m and approach is Approach.FROM_HIGHER_S
        ):
            raise HorizontalError(HorizontalErrorCode.APPROACH_UNAVAILABLE, "Approach extends beyond plan coverage")
        if s == self._starts[index] and approach is Approach.FROM_LOWER_S:
            index -= 1
        element = self.elements[index]
        local = element.length_m if s == element.end_s_m else s - element.start_s_m
        if local >= element.length_m and s != element.end_s_m:
            raise HorizontalError(HorizontalErrorCode.NUMERICAL_FAILURE, "Interior chainage rounded to element end")
        east, north, heading, k = _world(element, local)
        return PlanSample(location, element.element_id, approach, east, north, heading, k)

    def evaluate(self, location: EngineeringLocation, *, approach: Approach | None = None) -> PlanSample:
        """Evaluate a canonical location in O(log N).

        Choose the higher-chainage side by default, except at the final endpoint.
        Request both sides explicitly to inspect a curvature jump.
        """
        s = self._station(location)
        return self._sample(bisect_right(self._starts, s) - 1, location, approach)

    def evaluate_many(self, locations: Iterable[EngineeringLocation]) -> tuple[PlanSample, ...]:
        """Evaluate nondecreasing canonical locations in O(N + Q)."""
        result: list[PlanSample] = []
        index = 0
        previous = 0.0
        for location in locations:
            s = self._station(location)
            if s < previous:
                raise ValueError("Locations must be in nondecreasing canonical order")
            while index + 1 < len(self._starts) and self._starts[index + 1] <= s:
                index += 1
            result.append(self._sample(index, location, None))
            previous = s
        return tuple(result)

    def evaluate_reversed(self, s_m: float, *, approach: Approach | None = None) -> PlanSample:
        """Evaluate a reversed traversal at distance from the canonical end.

        Supply approach in reversed order. The result reports its canonical
        side and station. Heading turns by π and signed curvature changes sign.
        """
        s = finite_number(s_m, "Reverse chainage")
        length = self.domain.length_m
        if not 0 <= s <= length:
            raise HorizontalError(HorizontalErrorCode.OUTSIDE_DOMAIN, "Reverse location is outside plan coverage")
        canonical = length - s
        if 0 < s < length and canonical in (0, length):
            raise HorizontalError(HorizontalErrorCode.NUMERICAL_FAILURE, "Reverse chainage rounded to an endpoint")
        if approach is not None and type(approach) is not Approach:
            raise TypeError("Expected an approach in reversed traversal order")
        canonical_approach = (
            Approach.FROM_HIGHER_S
            if approach is Approach.FROM_LOWER_S or (approach is None and s == length)
            else Approach.FROM_LOWER_S
        )
        sample = self.evaluate(self._location(canonical), approach=canonical_approach)
        return PlanSample(
            sample.location,
            sample.element_id,
            sample.approach,
            sample.east_m,
            sample.north_m,
            remainder(sample.heading_rad + pi, tau),
            -sample.curvature_per_m,
        )

    def inverse(
        self,
        east_m: float,
        north_m: float,
        *,
        spatial_context: RevisionRef,
        station_tolerance_m: float,
        distance_tolerance_m: float,
    ) -> tuple[PlanProjection, ...]:
        """Project a local-frame point onto the whole centreline.

        Return nearest local minima and qualifying endpoints within the
        specified absolute distance tolerance of the best result, sorted by
        canonical chainage. Station tolerance controls transition root
        refinement and representability. Both tolerances are positive metres.
        An arc centre can have infinitely many nearest points. If it ties
        for nearest, raise a typed ambiguity instead of selecting a point.
        """
        if spatial_context != self.domain.spatial_context:
            raise HorizontalError(HorizontalErrorCode.INCOMPATIBLE_CONTEXT, "Projection frame revision differs")
        east = finite_number(east_m, "Projection east")
        north = finite_number(north_m, "Projection north")
        station_tol = _positive(station_tolerance_m, "Projection station tolerance")
        distance_tol = _positive(distance_tolerance_m, "Projection distance tolerance")
        projections: dict[float, PlanProjection] = {}
        continuum_distance = float("inf")
        for index, element in enumerate(self.elements):
            c, s = cos(element.heading_rad), sin(element.heading_rad)
            de, dn = east - element.east_m, north - element.north_m
            x, y = c * de + s * dn, -s * de + c * dn
            _check_finite(x, y)
            candidates = _project_element(element, x, y, min(station_tol, distance_tol))
            if candidates is None:
                centre_distance = hypot(x, y)
                _check_finite(centre_distance)
                continuum_distance = min(continuum_distance, centre_distance)
                continue
            for local in candidates:
                canonical = element.start_s_m + local
                assigned_local = element.length_m if canonical == element.end_s_m else canonical - element.start_s_m
                if not element.start_s_m <= canonical <= element.end_s_m or abs(assigned_local - local) > min(
                    station_tol, distance_tol
                ):
                    raise HorizontalError(
                        HorizontalErrorCode.NUMERICAL_FAILURE, "Cannot represent projected canonical chainage"
                    )
                approach = Approach.FROM_HIGHER_S
                lookup_index = index
                if canonical == element.end_s_m:
                    lookup_index = min(index + 1, len(self.elements) - 1)
                    approach = Approach.FROM_LOWER_S
                sample = self._sample(lookup_index, self._location(canonical), approach)
                de, dn = east - sample.east_m, north - sample.north_m
                distance = hypot(de, dn)
                left = -sin(sample.heading_rad) * de + cos(sample.heading_rad) * dn
                _check_finite(distance, left)
                existing = projections.get(canonical)
                if existing is None or distance <= existing.distance_m:
                    projections[canonical] = PlanProjection(sample, distance, left)
        best = min((value.distance_m for value in projections.values()), default=float("inf"))
        if isfinite(continuum_distance) and continuum_distance - best <= distance_tol:
            raise HorizontalError(
                HorizontalErrorCode.AMBIGUOUS_PROJECTION, "An arc centre has a continuum of projections"
            )
        return tuple(projections[s] for s in sorted(projections) if projections[s].distance_m - best <= distance_tol)


def _check_boundary(previous_end: float, next_start: float) -> None:
    if previous_end != next_start:
        code = HorizontalErrorCode.STATION_GAP if previous_end < next_start else HorizontalErrorCode.STATION_OVERLAP
        raise HorizontalError(code, f"Canonical partition mismatch at {previous_end!r} and {next_start!r} m")


def _project_element(element: HorizontalElement, x: float, y: float, tol: float) -> tuple[float, ...] | None:
    length = element.length_m
    if element.kind is HorizontalKind.TANGENT:
        return (min(max(x, 0.0), length),)
    k = element.start_curvature_per_m
    if element.kind is HorizontalKind.ARC:
        # Normal projection using dimensionless components to avoid forming 1/k.
        a, b = 1 - k * y, k * x
        _check_finite(a, b)
        if a == b == 0:
            return None
        turn = length * k
        phase = atan2(b, a)
        low, high = sorted((0.0, turn))
        first, last = ceil((low - phase) / tau), floor((high - phase) / tau)
        if last - first >= 100_000:
            raise HorizontalError(HorizontalErrorCode.NUMERICAL_FAILURE, "Too many arc projection candidates")
        roots = tuple((phase + n * tau) / k for n in range(first, last + 1))
        return (0.0, *(u for u in roots if 0 < u < length), length)
    return _project_clothoid(element, x, y, tol)


def _project_clothoid(element: HorizontalElement, x: float, y: float, tol: float) -> tuple[float, ...]:
    from scipy.optimize import brentq

    length = element.length_m
    k0, k1 = element.start_curvature_per_m, element.end_curvature_per_m
    rate = abs(k1 / length - k0 / length)
    _check_finite(rate)

    def measures(u: float) -> tuple[float, float, float]:
        px, py, turn, k = _relative(element, u)
        dx, dy = px - x, py - y
        c, s = cos(turn), sin(turn)
        normal = -s * dx + c * dy
        g = c * dx + s * dy
        d = hypot(dx, dy)
        gp = 1 + k * normal
        _check_finite(g, gp, d)
        return g, gp, d

    def residual(u: float) -> float:
        return measures(u)[0]

    beginning, ending = -x, residual(length)
    roots: set[float] = set()
    if beginning >= 0:
        roots.add(0.0)
    if ending <= 0:
        roots.add(length)
    stack = [(0.0, length, beginning, ending)]
    for _ in range(100_000):
        if not stack:
            return tuple(sorted(roots))
        lo, hi, g_lo, g_hi = stack.pop()
        mid = lo + (hi - lo) * 0.5
        g, gp, d = measures(mid)
        half = max(mid - lo, hi - mid)
        k_bound = max(abs(_curvature(element, lo)), abs(_curvature(element, hi)))
        d_bound = d + half
        # Unit speed bounds displacement. g = (P-Q)·T, so
        # g' = 1 + k(P-Q)·N and g'' = k'(P-Q)·N - k²(P-Q)·T.
        g_bound = (1 + k_bound * d_bound) * half
        gp_bound = (rate + k_bound * k_bound) * d_bound * half
        if abs(g) > g_bound or gp < -gp_bound:
            continue
        if gp > gp_bound:
            if g_lo <= 0 <= g_hi:
                try:
                    roots.add(brentq(residual, lo, hi, xtol=tol * 0.5))
                except (ValueError, RuntimeError) as exc:
                    raise HorizontalError(
                        HorizontalErrorCode.NUMERICAL_FAILURE, "Projection root did not converge"
                    ) from exc
            continue
        if hi - lo <= tol or mid in (lo, hi):
            raise HorizontalError(
                HorizontalErrorCode.NUMERICAL_FAILURE,
                "Cannot isolate all clothoid projection minima at requested scale",
            )
        stack.append((mid, hi, g, g_hi))
        stack.append((lo, mid, g_lo, g))
    raise HorizontalError(HorizontalErrorCode.NUMERICAL_FAILURE, "Clothoid projection subdivision budget exhausted")
