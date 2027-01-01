"""Pinned project context for resolving canonical engineering locations."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum, auto
from types import MappingProxyType

from ._validation import finite_number, validate_identifier
from .contracts import EngineeringLocation, RevisionRef
from .geometry import AlignmentSample, Approach, GeometryProvider, SampleQuery, sample_at
from .stationing import StationMap


class DistanceBasis(StrEnum):
    """Horizontal distance basis declared by a spatial context."""

    GROUND = auto()
    GRID = auto()


@dataclass(frozen=True, slots=True)
class SpatialContext:
    """Describe a revisioned frame with explicit horizontal and vertical metadata.

    Parameters
    ----------
    ref : RevisionRef
        Identity of the spatial context in the project snapshot.
    horizontal_crs, vertical_datum : str
        Pinned definitions or identifiers. Geodetic interpretation is upstream.
    horizontal_unit, vertical_unit : str
        Declared units of the axes. An assigned engineering frame uses metres
        ("m") on each axis.
    distance_basis : DistanceBasis
        Ground or grid. Only ground supports canonical engineering chainage.
    coordinate_epoch : float or None
        Coordinate epoch in decimal years, when required by the frame.
    requires_coordinate_epoch : bool
        Whether the frame definition requires a coordinate epoch.
    """

    ref: RevisionRef
    horizontal_crs: str
    vertical_datum: str
    horizontal_unit: str
    vertical_unit: str
    distance_basis: DistanceBasis
    coordinate_epoch: float | None = None
    requires_coordinate_epoch: bool = False

    def __post_init__(self) -> None:
        """Validate declared metadata without interpreting CRS definitions."""
        if type(self.ref) is not RevisionRef:
            raise TypeError("Expected a spatial context revision reference")
        for value in (self.horizontal_crs, self.vertical_datum, self.horizontal_unit, self.vertical_unit):
            validate_identifier(value)
        if type(self.distance_basis) is not DistanceBasis:
            raise TypeError("Expected a DistanceBasis")
        if type(self.requires_coordinate_epoch) is not bool:
            raise TypeError("requires_coordinate_epoch must be a bool")
        if self.coordinate_epoch is not None:
            epoch = finite_number(self.coordinate_epoch, "coordinate_epoch")
            object.__setattr__(self, "coordinate_epoch", epoch)
        elif self.requires_coordinate_epoch:
            raise ValueError("This spatial context requires a coordinate epoch")


@dataclass(frozen=True, slots=True)
class AlignmentDomain:
    """Declare the canonical interval and frame of an alignment revision.

    Parameters
    ----------
    ref, spatial_context : RevisionRef
        Alignment and assigned frame revisions in the same project. The frame
        applies over the entire interval.
    length_m : float
        Positive horizontal engineering length in metres. The canonical
        interval includes both endpoints, from zero to this length.
    """

    ref: RevisionRef
    spatial_context: RevisionRef
    length_m: float

    def __post_init__(self) -> None:
        """Reject malformed references and invalid lengths."""
        if type(self.ref) is not RevisionRef or type(self.spatial_context) is not RevisionRef:
            raise TypeError("Expected alignment and spatial context revision references")
        if self.ref.project_id != self.spatial_context.project_id:
            raise ValueError("Alignment and frame must belong to the same project")
        length = finite_number(self.length_m, "length_m")
        if length <= 0:
            raise ValueError("length_m must be positive")
        object.__setattr__(self, "length_m", length)


def _index[T: (SpatialContext, AlignmentDomain)](
    project_id: str, records: tuple[T, ...], record_type: type[T]
) -> Mapping[str, T]:
    indexed: dict[str, T] = {}
    for record in records:
        if type(record) is not record_type:
            raise TypeError(f"Expected {record_type.__name__} records")
        if record.ref.project_id != project_id:
            raise ValueError("Snapshot records must belong to its project")
        if record.ref.entity_id in indexed:
            raise ValueError(f"Duplicate {record_type.__name__} entity in snapshot: {record.ref.entity_id!r}")
        indexed[record.ref.entity_id] = record
    return MappingProxyType(indexed)


@dataclass(frozen=True, slots=True)
class ProjectSnapshot:
    """Index one pinned revision per frame and alignment entity in a project.

    Resolution uses separate typed catalogues. The same complete revision
    reference cannot identify a snapshot, frame or alignment in two roles.

    Parameters
    ----------
    ref : RevisionRef
        Identity and pinned revision of this project snapshot.
    spatial_contexts : tuple of SpatialContext
        Immutable frame catalogue.
    alignments : tuple of AlignmentDomain
        Immutable domains with frame references assigned for their full bounds.
    """

    ref: RevisionRef
    spatial_contexts: tuple[SpatialContext, ...]
    alignments: tuple[AlignmentDomain, ...]
    _frames: Mapping[str, SpatialContext] = field(init=False, repr=False, compare=False)
    _domains: Mapping[str, AlignmentDomain] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        """Build indexes and validate project and frame assignments."""
        if type(self.ref) is not RevisionRef:
            raise TypeError("Expected a project snapshot revision reference")
        if type(self.spatial_contexts) is not tuple or type(self.alignments) is not tuple:
            raise TypeError("Snapshot catalogues must be tuples")
        frames = _index(self.project_id, self.spatial_contexts, SpatialContext)
        domains = _index(self.project_id, self.alignments, AlignmentDomain)
        frame_refs = {frame.ref for frame in frames.values()}
        if self.ref in frame_refs:
            raise ValueError("Snapshot and spatial context must use distinct revision references")
        for domain in domains.values():
            if domain.ref == self.ref or domain.ref in frame_refs:
                raise ValueError("Snapshot, spatial contexts and alignments must use distinct revision references")
            frame = frames.get(domain.spatial_context.entity_id)
            if frame is None or frame.ref != domain.spatial_context:
                raise ValueError(f"Assigned frame revision is missing for alignment {domain.ref.entity_id!r}")
            if frame.distance_basis is not DistanceBasis.GROUND or (frame.horizontal_unit, frame.vertical_unit) != (
                "m",
                "m",
            ):
                raise ValueError("Assigned engineering frames require ground distance and metre axes")
        object.__setattr__(self, "_frames", frames)
        object.__setattr__(self, "_domains", domains)

    @property
    def project_id(self) -> str:
        """Return the project identified by this snapshot."""
        return self.ref.project_id

    def resolve(self, location: EngineeringLocation) -> tuple[AlignmentDomain, SpatialContext]:
        """Resolve an engineering location within this project's pinned state.

        Parameters
        ----------
        location : EngineeringLocation
            Revision-bound location in canonical horizontal engineering metres.

        Returns
        -------
        tuple of AlignmentDomain and SpatialContext
            The pinned domain and its assigned spatial context.

        Raises
        ------
        TypeError
            If the location has the wrong type.
        ValueError
            If the project or revision differs, the frame is unassigned, or
            the location is outside the canonical interval.
        """
        if type(location) is not EngineeringLocation:
            raise TypeError("Expected an EngineeringLocation")
        if location.alignment.project_id != self.project_id:
            raise ValueError("Location belongs to a different project")
        domain = self._domains.get(location.alignment.entity_id)
        if domain is None or domain.ref != location.alignment:
            raise ValueError("Alignment revision is missing from the snapshot")
        frame = self._frames.get(location.spatial_context.entity_id)
        if frame is None or frame.ref != location.spatial_context:
            raise ValueError("Spatial context revision is missing from the snapshot")
        if frame.ref != domain.spatial_context:
            raise ValueError("Spatial context is not assigned to the alignment")
        if location.s_m > domain.length_m:
            raise ValueError("Location is outside the alignment's canonical interval")
        return domain, frame

    def validate_station_map(self, stations: StationMap) -> None:
        """Verify a station map covers exactly its assigned canonical domain.

        Parameters
        ----------
        stations : StationMap
            Branch-qualified map for an alignment revision in this snapshot.

        Raises
        ------
        ValueError
            If the alignment or frame is stale, or the horizontal lengths differ.
        """
        if type(stations) is not StationMap:
            raise TypeError("Expected a station map")
        domain, _ = self.resolve(stations.location(0))
        if stations.length_m != domain.length_m:
            raise ValueError("Station map length differs from the pinned alignment length")

    def sample(self, provider: GeometryProvider, query: SampleQuery) -> AlignmentSample:
        """Check snapshot and endpoint consistency before requesting geometry.

        Parameters
        ----------
        provider : GeometryProvider
            Evaluator bound to this snapshot. It checks the level model,
            components, internal knots and conversion availability.
        query : SampleQuery
            Requested position, level, datum and one-sided limit.

        Returns
        -------
        AlignmentSample
            Provider result matching the request.

        Raises
        ------
        ValueError
            If references, domain, datum, endpoint approach or response disagree.
        """
        if type(query) is not SampleQuery:
            raise TypeError("Expected a sample query")
        domain, frame = self.resolve(query.location)
        if query.vertical_datum != frame.vertical_datum:
            raise ValueError("Query vertical datum differs from the assigned frame")
        if (query.location.s_m == 0 and query.approach is Approach.FROM_LOWER_S) or (
            query.location.s_m == domain.length_m and query.approach is Approach.FROM_HIGHER_S
        ):
            raise ValueError("Requested approach lies outside the alignment")
        return sample_at(provider, query)
