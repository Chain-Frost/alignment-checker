"""Grade lines and parabolic curves on canonical horizontal engineering distances."""

from bisect import bisect_left, bisect_right
from dataclasses import dataclass, replace
from enum import StrEnum, auto
from itertools import pairwise
from math import fma, isfinite

from alignment_checker._validation import finite_number, validate_identifier
from alignment_checker.contracts import EngineeringLocation, RevisionRef
from alignment_checker.geometry import Approach, ReferenceKind, SampleQuery


class VerticalErrorCode(StrEnum):
    """Identify structural or sampling failures of a vertical profile."""

    INVALID_PARTITION = auto()
    DISCONTINUOUS_ELEVATION = auto()
    DISCONTINUOUS_GRADE = auto()
    OUTSIDE_DOMAIN = auto()
    UNAVAILABLE_APPROACH = auto()
    INCOMPATIBLE_CONTEXT = auto()
    UNSUPPORTED_GEOMETRY = auto()
    MISSING_REFERENCE_MAPPING = auto()
    NUMERICAL_RANGE = auto()


class VerticalError(ValueError):
    """Carry a stable vertical geometry diagnostic."""

    def __init__(self, code: VerticalErrorCode, message: str) -> None:
        """Store the diagnostic and its code."""
        super().__init__(message)
        self.code = code


def _elevation(z_start_m: float, distance_m: float, g0: float, g1: float) -> float:
    grade_sum = g0 + g1
    mean_grade = grade_sum * 0.5 if isfinite(grade_sum) else g0 * 0.5 + g1 * 0.5
    try:
        return fma(distance_m, mean_grade, z_start_m)
    except OverflowError as exc:
        raise VerticalError(VerticalErrorCode.NUMERICAL_RANGE, "Elevation is outside the finite float range") from exc


@dataclass(frozen=True, slots=True)
class _Element:
    element_id: str
    s_start_m: float
    s_end_m: float
    z_start_m: float
    grade_start_dz_ds: float

    def __post_init__(self) -> None:
        validate_identifier(self.element_id)
        for name, value in (
            ("s_start_m", self.s_start_m),
            ("s_end_m", self.s_end_m),
            ("z_start_m", self.z_start_m),
            ("grade_start_dz_ds", self.grade_start_dz_ds),
        ):
            object.__setattr__(self, name, finite_number(value, name))
        if not 0 <= self.s_start_m < self.s_end_m:
            raise VerticalError(
                VerticalErrorCode.INVALID_PARTITION, "Element requires a nonnegative start and a positive length"
            )

    def _check_station(self, s_m: float) -> float:
        station = finite_number(s_m, "s_m")
        if not self.s_start_m <= station <= self.s_end_m:
            raise VerticalError(VerticalErrorCode.OUTSIDE_DOMAIN, "Station is outside the vertical element")
        return station

    @property
    def length_m(self) -> float:
        """Return the horizontal engineering length in metres."""
        return self.s_end_m - self.s_start_m


@dataclass(frozen=True, slots=True)
class GradeLine(_Element):
    """Represent a straight grade line.

    Parameters
    ----------
    element_id : str
        Opaque identity unique within the profile revision.
    s_start_m, s_end_m : float
        Canonical start and end in horizontal engineering metres.
    z_start_m : float
        Start elevation in metres, in the profile's physical reference and datum.
    grade_start_dz_ds : float
        Constant rise in metres per horizontal engineering metre.
    """

    def __post_init__(self) -> None:
        """Validate the defining values and derived endpoint."""
        _Element.__post_init__(self)
        _ = self.z_end_m

    @property
    def z_end_m(self) -> float:
        """Return the derived end elevation in metres."""
        return _elevation(self.z_start_m, self.length_m, self.grade_start_dz_ds, self.grade_start_dz_ds)

    @property
    def grade_end_dz_ds(self) -> float:
        """Return the constant grade at the end."""
        return self.grade_start_dz_ds

    @property
    def grade_rate_per_m(self) -> float:
        """Return the zero grade rate in reciprocal metres."""
        return 0.0

    def ordinates_at(self, s_m: float) -> tuple[float, float]:
        """Return elevation (m) and canonical grade at a station in the closed interval."""
        s_m = self._check_station(s_m)
        grade = self.grade_start_dz_ds
        return _elevation(self.z_start_m, s_m - self.s_start_m, grade, grade), grade


@dataclass(frozen=True, slots=True)
class VerticalExtremum:
    """Locate an interior stationary point in canonical metres.

    Parameters
    ----------
    s_m, elevation_m : float
        Canonical horizontal position and elevation in metres.
    is_crest : bool
        True for a maximum and False for a minimum.
    """

    s_m: float
    elevation_m: float
    is_crest: bool


@dataclass(frozen=True, slots=True)
class ParabolicCurve(_Element):
    """Represent a parabola with linearly changing grade.

    Parameters
    ----------
    element_id : str
        Opaque identity unique within the profile revision.
    s_start_m, s_end_m : float
        Canonical start and end in horizontal engineering metres.
    z_start_m : float
        Start elevation in metres, in the profile's physical reference and datum.
    grade_start_dz_ds, grade_end_dz_ds : float
        Initial and final rise in metres per horizontal engineering metre.
        Use GradeLine for a constant grade.
    """

    grade_end_dz_ds: float

    def __post_init__(self) -> None:
        """Validate the defining values, endpoint and optional extremum."""
        _Element.__post_init__(self)
        object.__setattr__(self, "grade_end_dz_ds", finite_number(self.grade_end_dz_ds, "grade_end_dz_ds"))
        if self.grade_start_dz_ds == self.grade_end_dz_ds:
            raise VerticalError(VerticalErrorCode.UNSUPPORTED_GEOMETRY, "Use GradeLine for a constant grade")
        if not isfinite(self.grade_rate_per_m) or self.grade_rate_per_m == 0.0:
            raise VerticalError(
                VerticalErrorCode.NUMERICAL_RANGE, "Grade rate is outside the representable float range"
            )
        _ = self.z_end_m
        _ = self.interior_extremum()

    @property
    def z_end_m(self) -> float:
        """Return the derived end elevation in metres."""
        return _elevation(self.z_start_m, self.length_m, self.grade_start_dz_ds, self.grade_end_dz_ds)

    @property
    def grade_rate_per_m(self) -> float:
        """Return the constant second elevation derivative in reciprocal metres."""
        delta = self.grade_end_dz_ds - self.grade_start_dz_ds
        if isfinite(delta):
            return delta / self.length_m
        half_delta = self.grade_end_dz_ds * 0.5 - self.grade_start_dz_ds * 0.5
        return (half_delta / self.length_m) * 2.0

    def interior_extremum(self) -> VerticalExtremum | None:
        """Find the isolated interior crest or sag, if there is one."""
        g0, g1 = self.grade_start_dz_ds, self.grade_end_dz_ds
        if not (g0 < 0.0 < g1 or g1 < 0.0 < g0):
            return None

        # Use the nearer endpoint for the root's coordinate and scale large
        # opposing grades before summing their magnitudes.
        start_magnitude, end_magnitude = abs(g0), abs(g1)
        if start_magnitude <= end_magnitude:
            ratio = start_magnitude / end_magnitude
            ratio = ratio / (1.0 + ratio)
            station = fma(ratio, self.length_m, self.s_start_m)
            elevation = _elevation(self.z_start_m, ratio * self.length_m, g0, 0.0)
        else:
            ratio = end_magnitude / start_magnitude
            ratio = ratio / (1.0 + ratio)
            station = fma(-ratio, self.length_m, self.s_end_m)
            elevation = _elevation(self.z_end_m, -ratio * self.length_m, g1, 0.0)
        if not self.s_start_m < station < self.s_end_m:
            raise VerticalError(
                VerticalErrorCode.NUMERICAL_RANGE, "Interior extremum has no representable interior station"
            )
        return VerticalExtremum(station, elevation, is_crest=g0 > 0.0)

    def ordinates_at(self, s_m: float) -> tuple[float, float]:
        """Return elevation (m) and canonical grade at a station in the closed interval."""
        s_m = self._check_station(s_m)
        if s_m == self.s_start_m:
            return self.z_start_m, self.grade_start_dz_ds
        if s_m == self.s_end_m:
            return self.z_end_m, self.grade_end_dz_ds

        # Interpolate from the closer endpoint to avoid rounding a near-end
        # fraction to one. Halve the difference only if it would overflow.
        from_start = s_m - self.s_start_m
        from_end = self.s_end_m - s_m
        if from_start <= from_end:
            distance, near_grade, far_grade = from_start, self.grade_start_dz_ds, self.grade_end_dz_ds
        else:
            distance, near_grade, far_grade = from_end, self.grade_end_dz_ds, self.grade_start_dz_ds
        fraction = distance / self.length_m
        delta = far_grade - near_grade
        if isfinite(delta):
            grade = fma(fraction, delta, near_grade)
        else:
            grade = fma(2.0 * fraction, far_grade * 0.5 - near_grade * 0.5, near_grade)
        if from_start <= from_end:
            return _elevation(self.z_start_m, from_start, self.grade_start_dz_ds, grade), grade
        return _elevation(self.z_end_m, -from_end, self.grade_end_dz_ds, grade), grade


type VerticalElement = GradeLine | ParabolicCurve


@dataclass(frozen=True, slots=True)
class ReferenceOffset:
    """Map the source profile to a same-datum centreline reference.

    Parameters
    ----------
    level_model : RevisionRef
        Target model revision defining the explicit mapping from this profile.
    kind : ReferenceKind
        Target physical reference kind.
    component_id : str
        Target physical component within the level model.
    offset_m : float
        Signed constant elevation offset in metres, added to the source level.
    """

    level_model: RevisionRef
    kind: ReferenceKind
    component_id: str
    offset_m: float

    def __post_init__(self) -> None:
        """Validate mapping metadata and units."""
        if type(self.level_model) is not RevisionRef or type(self.kind) is not ReferenceKind:
            raise TypeError("Expected a target model revision and reference kind")
        validate_identifier(self.component_id)
        object.__setattr__(self, "offset_m", finite_number(self.offset_m, "offset_m"))


@dataclass(frozen=True, slots=True)
class VerticalSample:
    """Describe the requested limit of the vertical profile.

    Parameters
    ----------
    location : EngineeringLocation
        Pinned canonical location, independent of traversal direction.
    profile_element_id : str
        Source element selected by the approach.
    elevation_m : float
        Elevation of the sampled reference in the profile's vertical datum.
    grade_dz_ds : float
        Rise per horizontal engineering metre in the sampling traversal.
    grade_rate_per_m : float
        Rate of change of grade per horizontal engineering metre.
    """

    location: EngineeringLocation
    profile_element_id: str
    elevation_m: float
    grade_dz_ds: float
    grade_rate_per_m: float

    @property
    def s_m(self) -> float:
        """Return canonical horizontal engineering distance in metres."""
        return self.location.s_m


@dataclass(frozen=True, slots=True)
class VerticalProfile:
    """Cover exactly the resolved plan extent with an independent profile.

    Parameters
    ----------
    alignment, spatial_context : RevisionRef
        References pinned to the resolved canonical alignment domain.
    plan_length_m : float
        Plan extent from zero, in horizontal engineering metres.
    vertical_datum : str
        Declared datum assigned to this profile.
    level_model : RevisionRef
        Source reference model revision.
    kind : ReferenceKind
        Physical reference represented by the source profile.
    component_id : str
        Physical component within the source level model.
    elements : tuple of GradeLine or ParabolicCurve
        Ordered contiguous elements with unique IDs.
    elevation_tolerance_m, grade_tolerance : float
        Explicit absolute join tolerances. Exact by default.
    grade_breaks_m : tuple of float
        Explicit canonical internal boundaries where a grade break is permitted.
    reference_offsets : tuple of ReferenceOffset
        Explicit same-datum conversions from this source profile.
    """

    alignment: RevisionRef
    spatial_context: RevisionRef
    plan_length_m: float
    vertical_datum: str
    level_model: RevisionRef
    kind: ReferenceKind
    component_id: str
    elements: tuple[VerticalElement, ...]
    elevation_tolerance_m: float = 0.0
    grade_tolerance: float = 0.0
    grade_breaks_m: tuple[float, ...] = ()
    reference_offsets: tuple[ReferenceOffset, ...] = ()

    def __post_init__(self) -> None:
        """Validate reference identities, partition and join policies."""
        SampleQuery(
            EngineeringLocation(self.alignment, self.spatial_context, 0),
            self.level_model,
            self.kind,
            self.component_id,
            self.vertical_datum,
            Approach.FROM_HIGHER_S,
        )
        length = finite_number(self.plan_length_m, "plan_length_m")
        if length <= 0:
            raise VerticalError(VerticalErrorCode.INVALID_PARTITION, "Plan extent must be positive")
        object.__setattr__(self, "plan_length_m", length)

        for name, value in (
            ("elevation_tolerance_m", self.elevation_tolerance_m),
            ("grade_tolerance", self.grade_tolerance),
        ):
            tolerance = finite_number(value, name)
            if tolerance < 0:
                raise ValueError(f"{name} must be nonnegative")
            object.__setattr__(self, name, tolerance)
        self._validate_elements()
        self._validate_offsets()

    def _validate_elements(self) -> None:
        if type(self.elements) is not tuple or type(self.grade_breaks_m) is not tuple:
            raise TypeError("Profile elements and grade break declarations must be tuples")
        breaks = tuple(finite_number(s, "Grade break station") for s in self.grade_breaks_m)
        break_set = set(breaks)
        if len(breaks) != len(break_set):
            raise VerticalError(VerticalErrorCode.INVALID_PARTITION, "Duplicate declared grade break station")
        object.__setattr__(self, "grade_breaks_m", breaks)

        end = 0.0
        ids: set[str] = set()
        for element in self.elements:
            if type(element) not in (GradeLine, ParabolicCurve):
                raise VerticalError(VerticalErrorCode.UNSUPPORTED_GEOMETRY, "Expected a grade line or parabolic curve")
            if element.s_start_m != end:
                raise VerticalError(
                    VerticalErrorCode.INVALID_PARTITION,
                    f"Element {element.element_id!r} starts at {element.s_start_m} m; expected {end} m",
                )
            if element.element_id in ids:
                raise VerticalError(VerticalErrorCode.INVALID_PARTITION, f"Duplicate element ID {element.element_id!r}")
            ids.add(element.element_id)
            end = element.s_end_m
        if end != self.plan_length_m:
            raise VerticalError(
                VerticalErrorCode.INVALID_PARTITION, "Profile end does not equal the canonical plan length"
            )

        if break_set and break_set.difference(current.s_start_m for _, current in pairwise(self.elements)):
            raise VerticalError(
                VerticalErrorCode.INVALID_PARTITION, "A grade break must be an internal element boundary"
            )
        for previous, current in pairwise(self.elements):
            if abs(current.z_start_m - previous.z_end_m) > self.elevation_tolerance_m:
                raise VerticalError(
                    VerticalErrorCode.DISCONTINUOUS_ELEVATION,
                    f"Elevation join at {current.s_start_m} m exceeds tolerance",
                )
            if (
                current.s_start_m not in break_set
                and abs(current.grade_start_dz_ds - previous.grade_end_dz_ds) > self.grade_tolerance
            ):
                raise VerticalError(
                    VerticalErrorCode.DISCONTINUOUS_GRADE, f"Grade join at {current.s_start_m} m exceeds tolerance"
                )

    def _validate_offsets(self) -> None:
        if type(self.reference_offsets) is not tuple:
            raise TypeError("Reference offsets must be a tuple")
        keys = {(self.level_model, self.kind, self.component_id)}
        for offset in self.reference_offsets:
            if type(offset) is not ReferenceOffset:
                raise TypeError("Expected a ReferenceOffset")
            if offset.level_model.project_id != self.alignment.project_id:
                raise VerticalError(VerticalErrorCode.INCOMPATIBLE_CONTEXT, "Mapping belongs to another project")
            key = (offset.level_model, offset.kind, offset.component_id)
            if key in keys:
                raise VerticalError(VerticalErrorCode.INCOMPATIBLE_CONTEXT, "Duplicate level reference")
            keys.add(key)

    def evaluate(self, s_m: float, approach: Approach, *, reverse: bool = False) -> VerticalSample:
        """Evaluate the native physical reference at a traversal station.

        Parameters
        ----------
        s_m : float
            Metres along the chosen traversal. Reverse traversal starts at the
            canonical end. The result always retains the canonical location.
        approach : Approach
            Side of approach in the chosen traversal's station order.
        reverse : bool
            When true, swap the approach and negate grade. The second
            derivative and the physical elevation are traversal invariant.
        """
        station = finite_number(s_m, "s_m")
        if type(approach) is not Approach or type(reverse) is not bool:
            raise TypeError("Expected an Approach and a bool reverse flag")
        if not 0 <= station <= self.plan_length_m:
            raise VerticalError(VerticalErrorCode.OUTSIDE_DOMAIN, "Station is outside the vertical profile")
        if reverse:
            canonical = self.plan_length_m - station
            if 0 < station < self.plan_length_m and not 0 < canonical < self.plan_length_m:
                raise VerticalError(VerticalErrorCode.NUMERICAL_RANGE, "Reverse traversal station aliases an endpoint")
            opposite = Approach.FROM_HIGHER_S if approach is Approach.FROM_LOWER_S else Approach.FROM_LOWER_S
            point = self._evaluate_canonical(canonical, opposite)
            return replace(point, grade_dz_ds=-point.grade_dz_ds)
        return self._evaluate_canonical(station, approach)

    def _evaluate_canonical(self, station: float, approach: Approach) -> VerticalSample:
        if approach is Approach.FROM_LOWER_S:
            if station == 0:
                raise VerticalError(VerticalErrorCode.UNAVAILABLE_APPROACH, "No approach from below the profile start")
            index = bisect_left(self.elements, station, key=lambda element: element.s_start_m) - 1
        else:
            if station == self.plan_length_m:
                raise VerticalError(VerticalErrorCode.UNAVAILABLE_APPROACH, "No approach from above the profile end")
            index = bisect_right(self.elements, station, key=lambda element: element.s_start_m) - 1
        element = self.elements[index]
        elevation, grade = element.ordinates_at(station)
        location = EngineeringLocation(self.alignment, self.spatial_context, station)
        return VerticalSample(location, element.element_id, elevation, grade, element.grade_rate_per_m)

    def sample(self, query: SampleQuery) -> VerticalSample:
        """Evaluate a canonical query against the pinned level or a stated mapping."""
        if type(query) is not SampleQuery:
            raise TypeError("Expected a SampleQuery")
        if query.location.alignment != self.alignment or query.location.spatial_context != self.spatial_context:
            raise VerticalError(VerticalErrorCode.INCOMPATIBLE_CONTEXT, "Query belongs to another alignment or frame")
        if query.vertical_datum != self.vertical_datum:
            raise VerticalError(VerticalErrorCode.INCOMPATIBLE_CONTEXT, "Query vertical datum is incompatible")
        point = self.evaluate(query.location.s_m, query.approach)
        target = (query.level_model, query.kind, query.component_id)
        if target == (self.level_model, self.kind, self.component_id):
            return point
        for offset in self.reference_offsets:
            if target == (offset.level_model, offset.kind, offset.component_id):
                elevation = point.elevation_m + offset.offset_m
                if not isfinite(elevation):
                    raise VerticalError(
                        VerticalErrorCode.NUMERICAL_RANGE, "Mapped elevation is outside the finite float range"
                    )
                return replace(point, elevation_m=elevation)
        raise VerticalError(VerticalErrorCode.MISSING_REFERENCE_MAPPING, "Requested reference has no explicit mapping")

    def grade_bounds(self) -> tuple[float, float]:
        """Return the minimum and maximum canonical grades, including both join sides."""
        return (
            min(min(element.grade_start_dz_ds, element.grade_end_dz_ds) for element in self.elements),
            max(max(element.grade_start_dz_ds, element.grade_end_dz_ds) for element in self.elements),
        )
