"""Geometry samples at resolved locations, independent of the evaluation engine."""

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum, auto

from alignment_checker._validation import finite_number, validate_identifier
from alignment_checker.contracts import EngineeringLocation, RevisionRef


class ReferenceKind(StrEnum):
    """Physical level represented by a profile or a mapped sample."""

    FINISHED_SURFACE = auto()
    SUBGRADE = auto()
    TRACK_FORMATION = auto()
    RAILHEAD = auto()
    BELT_CARRY = auto()
    BELT_RETURN = auto()
    DECK = auto()
    SOFFIT = auto()


class Approach(StrEnum):
    """Side of a knot from which to take derivatives in canonical station order."""

    FROM_LOWER_S = auto()
    FROM_HIGHER_S = auto()


@dataclass(frozen=True, slots=True)
class SampleQuery:
    """Bind a request to resolved geometry, reference level and one-sided limit.

    Parameters
    ----------
    location : EngineeringLocation
        Canonical horizontal engineering distance and frame. Resolve in the
        project snapshot before querying a provider.
    level_model : RevisionRef
        Immutable model defining the reference level, pivot and conversions.
    kind : ReferenceKind
        Requested physical surface. No implicit conversion is permitted.
    component_id : str
        Physical component within the model, for example a particular rail.
    vertical_datum : str
        Datum identifier in the resolved spatial context.
    approach : Approach
        Direction of approach for a one-sided sample. The provider must
        reject an unavailable side, including at an alignment endpoint.
    """

    location: EngineeringLocation
    level_model: RevisionRef
    kind: ReferenceKind
    component_id: str
    vertical_datum: str
    approach: Approach

    def __post_init__(self) -> None:
        """Check identity and reference metadata before evaluation."""
        if type(self.location) is not EngineeringLocation or type(self.level_model) is not RevisionRef:
            raise TypeError("Expected a location and level model revision")
        if self.location.alignment.project_id != self.level_model.project_id:
            raise ValueError("Level model and alignment must share a project")
        if type(self.kind) is not ReferenceKind or type(self.approach) is not Approach:
            raise TypeError("Expected a reference kind and approach")
        validate_identifier(self.component_id)
        validate_identifier(self.vertical_datum)


@dataclass(frozen=True, slots=True)
class AlignmentSample:
    """Point and derivatives in the requested engineering frame.

    Parameters
    ----------
    query : SampleQuery
        Request that produced the sample.
    plan_element_id, profile_element_id : str
        Distinct element roles within the pinned alignment revision.
    east_m, north_m, elevation_m : float
        East and north in the local frame and absolute level in its datum, in metres.
    heading_rad : float
        Radians counterclockwise from east. Unwrapped values are allowed.
    curvature_per_m : float
        Signed horizontal curvature in reciprocal metres, positive left.
    grade_dz_ds : float
        Rise per horizontal engineering metre, positive uphill.
    """

    query: SampleQuery
    plan_element_id: str
    profile_element_id: str
    east_m: float
    north_m: float
    elevation_m: float
    heading_rad: float
    curvature_per_m: float
    grade_dz_ds: float

    def __post_init__(self) -> None:
        """Reject incomplete sample identities and invalid measurements."""
        if type(self.query) is not SampleQuery:
            raise TypeError("Expected a sample query")
        validate_identifier(self.plan_element_id)
        validate_identifier(self.profile_element_id)
        for value in (
            self.east_m,
            self.north_m,
            self.elevation_m,
            self.heading_rad,
            self.curvature_per_m,
            self.grade_dz_ds,
        ):
            finite_number(value, "Sample ordinate")


type GeometryProvider = Callable[[SampleQuery], AlignmentSample]


def sample_at(provider: GeometryProvider, query: SampleQuery) -> AlignmentSample:
    """Call an explicitly supplied geometry provider and check response identity.

    Parameters
    ----------
    provider : GeometryProvider
        Deterministic callable bound to a snapshot. It owns domain, frame,
        datum, conversion and derivative availability checks.
    query : SampleQuery
        Resolved location and requested reference.

    Returns
    -------
    AlignmentSample
        Sample bound to the complete query. Identity alone does not prove accuracy.

    Raises
    ------
    TypeError
        If the request or provider response has the wrong type.
    ValueError
        If a response belongs to a different query.

    Notes
    -----
    Provider exceptions propagate. Callers must preserve missing evidence,
    never substitute a point or infer a passing rule from successful dispatch.
    """
    if type(query) is not SampleQuery:
        raise TypeError("Expected a sample query")
    result = provider(query)
    if type(result) is not AlignmentSample:
        raise TypeError("Expected an alignment sample")
    if result.query != query:
        raise ValueError("Sample does not match the requested query")
    return result
