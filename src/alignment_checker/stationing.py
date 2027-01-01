"""Map canonical engineering distances to branch-qualified display stations."""

from bisect import bisect_right
from dataclasses import dataclass, field
from enum import StrEnum, auto
from fractions import Fraction
from math import isfinite, ulp

from alignment_checker._validation import finite_number, validate_identifier
from alignment_checker.contracts import EngineeringLocation, RevisionRef


class EquationSide(StrEnum):
    """Distinguish the two labels at an internal station equation."""

    BACK = auto()
    AHEAD = auto()


class StationErrorCode(StrEnum):
    """Identify why a station query could not return its requested result."""

    OUTSIDE_DOMAIN = auto()
    INCOMPATIBLE_CONTEXT = auto()
    AMBIGUOUS_STATION = auto()
    STATION_NOT_FOUND = auto()
    UNREPRESENTABLE_STATION = auto()


class StationError(ValueError):
    """Report a station query failure with a stable code."""

    def __init__(self, code: StationErrorCode, message: str) -> None:
        """Store the query failure code and its diagnostic message."""
        super().__init__(message)
        self.code = code


def _translate(value: float, source_origin: float, target_origin: float) -> float:
    candidate = target_origin + (value - source_origin)
    if isfinite(candidate) and ulp(value) == ulp(candidate) and source_origin + (candidate - target_origin) == value:
        return candidate

    # At differing float resolutions, a binary round trip can keep one of
    # several possible inputs. Preserve authored decimals only when their
    # exact translated decimal value itself has a round-trip float spelling.
    exact = Fraction(str(target_origin)) + Fraction(str(value)) - Fraction(str(source_origin))
    try:
        candidate = float(exact)
    except OverflowError as exc:
        raise StationError(StationErrorCode.UNREPRESENTABLE_STATION, "Translated station is not representable") from exc
    if Fraction(str(candidate)) != exact:
        raise StationError(StationErrorCode.UNREPRESENTABLE_STATION, "Translated station is not representable")
    return candidate


def _interior_coordinate(value: float, source_origin: float, target_origin: float, target_end: float) -> float:
    candidate = _translate(value, source_origin, target_origin)
    if not target_origin < candidate < target_end:
        raise StationError(StationErrorCode.UNREPRESENTABLE_STATION, "Interior station does not remain interior")
    if _translate(candidate, target_origin, source_origin) != value:
        raise StationError(StationErrorCode.UNREPRESENTABLE_STATION, "Interior station does not round trip")
    return candidate


@dataclass(frozen=True, slots=True)
class StationBranch:
    """Map one canonical interval to a linearly increasing display station.

    Parameters
    ----------
    branch_id : str
        Opaque, unique identifier within the station map.
    s_start_m, s_end_m : float
        Canonical horizontal engineering distances in metres. The range
        has positive length and the display station has unit slope.
    station_start_m : float
        Display station at the branch start, in metres. It may be negative.
    """

    branch_id: str
    s_start_m: float
    s_end_m: float
    station_start_m: float
    _station_end_m: float = field(init=False, repr=False)

    def __post_init__(self) -> None:
        """Validate the interval and both display endpoints."""
        validate_identifier(self.branch_id)

        start = finite_number(self.s_start_m, "s_start_m")
        end = finite_number(self.s_end_m, "s_end_m")
        station = finite_number(self.station_start_m, "station_start_m")
        if start < 0 or end <= start:
            raise ValueError("Branch must have a nonnegative start and positive length")
        try:
            display_end = _translate(end, start, station)
            restored_end = _translate(display_end, station, start)
        except StationError as exc:
            raise ValueError("Display interval end must be representable and round trip") from exc
        if display_end <= station or restored_end != end:
            raise ValueError("Display interval must have increasing endpoints that round trip")

        object.__setattr__(self, "s_start_m", start)
        object.__setattr__(self, "s_end_m", end)
        object.__setattr__(self, "station_start_m", station)
        object.__setattr__(self, "_station_end_m", display_end)

    @property
    def station_end_m(self) -> float:
        """Return the end label in metres, including a back equation label."""
        return self._station_end_m


@dataclass(frozen=True, slots=True)
class StationMatch:
    """Bind a display label to its branch and canonical engineering location.

    Parameters
    ----------
    branch_id : str
        Branch of the display label.
    station_m : float
        Display station in metres.
    location : EngineeringLocation
        Canonical location in the map's pinned alignment and spatial context.
    equation_side : EquationSide or None
        Back or ahead at a shared internal endpoint, otherwise None.
    """

    branch_id: str
    station_m: float
    location: EngineeringLocation
    equation_side: EquationSide | None = None

    def __post_init__(self) -> None:
        """Validate the binding metadata without inferring map membership."""
        validate_identifier(self.branch_id)
        if type(self.location) is not EngineeringLocation:
            raise TypeError("Expected an EngineeringLocation")
        if self.equation_side is not None and type(self.equation_side) is not EquationSide:
            raise TypeError("Expected an EquationSide or None")
        object.__setattr__(self, "station_m", finite_number(self.station_m, "station_m"))


@dataclass(frozen=True, slots=True)
class StationMap:
    """Resolve display station equations for one alignment revision.

    Parameters
    ----------
    alignment, spatial_context : RevisionRef
        References within the same project. The caller supplies the
        alignment's assigned spatial context from its resolved snapshot.
    branches : tuple of StationBranch
        Ordered, contiguous partition starting at zero. The final end is L
        in canonical engineering metres and must match the alignment's
        length when attached to geometry. The branch owning a canonical
        boundary is the ahead branch, except at L. Inverse lookup also
        exposes the back label at each internal boundary.

    Notes
    -----
    Boundary comparisons are exact on stored binary64 values. Branch end
    labels and interior coordinates use the same translation policy, which
    uses binary64 at equal float spacing when it round trips.
    Otherwise it tries exact translation of the shortest round-trip decimal
    spellings, preserving ordinary decimal inputs such as 0.1 and 100.1.
    A binding must round trip under the same translation policy and remain
    interior in both domains. Inputs that would alias another coordinate
    or cross an endpoint raise a station error. No distance tolerance is used.

    Examples
    --------
    >>> line = RevisionRef("P", "road", "1")
    >>> frame = RevisionRef("P", "local", "1")
    >>> stations = StationMap(line, frame, (StationBranch("a", 0, 50, 0),
    ...                                    StationBranch("b", 50, 100, 100)))
    >>> stations.forward(stations.location(60)).station_m
    110.0
    """

    alignment: RevisionRef
    spatial_context: RevisionRef
    branches: tuple[StationBranch, ...]

    def __post_init__(self) -> None:
        """Validate the references and canonical partition."""
        EngineeringLocation(self.alignment, self.spatial_context, 0)
        if type(self.branches) is not tuple:
            raise TypeError("Branches must be a tuple")
        if not self.branches:
            raise ValueError("At least one branch is required")
        end = 0.0
        ids: set[str] = set()
        for branch in self.branches:
            if type(branch) is not StationBranch:
                raise TypeError("Expected a StationBranch")
            if branch.s_start_m != end:
                raise ValueError("Branches must start at 0 m and be contiguous and ordered")
            if branch.branch_id in ids:
                raise ValueError("Duplicate station branch ID")
            ids.add(branch.branch_id)
            end = branch.s_end_m

    @property
    def length_m(self) -> float:
        """Return the end of the canonical station domain in metres."""
        return self.branches[-1].s_end_m

    def location(self, s_m: float) -> EngineeringLocation:
        """Bind a canonical distance in metres within [0, L] to this map."""
        s_m = finite_number(s_m, "s_m")
        if not 0 <= s_m <= self.length_m:
            raise StationError(StationErrorCode.OUTSIDE_DOMAIN, "Canonical station is outside the station map")
        return EngineeringLocation(self.alignment, self.spatial_context, s_m)

    def forward(self, location: EngineeringLocation, *, back: bool = False) -> StationMatch:
        """Resolve a canonical location, optionally requesting a back label.

        An internal boundary defaults to its ahead label. Requesting a
        back label at a location without a station equation raises an error.
        """
        if type(back) is not bool:
            raise TypeError("back must be a bool")
        if type(location) is not EngineeringLocation:
            raise TypeError("Expected an EngineeringLocation")
        if location.alignment != self.alignment or location.spatial_context != self.spatial_context:
            raise StationError(StationErrorCode.INCOMPATIBLE_CONTEXT, "Location belongs to another alignment or frame")
        if location.s_m > self.length_m:
            raise StationError(StationErrorCode.OUTSIDE_DOMAIN, "Canonical station is outside the station map")

        index = bisect_right(self.branches, location.s_m, key=lambda branch: branch.s_start_m) - 1
        branch = self.branches[index]
        if back:
            if index == 0 or location.s_m != branch.s_start_m:
                raise StationError(StationErrorCode.STATION_NOT_FOUND, "No back label at the requested location")
            previous = self.branches[index - 1]
            return StationMatch(previous.branch_id, previous.station_end_m, location, EquationSide.BACK)
        if location.s_m == branch.s_start_m:
            side = EquationSide.AHEAD if index else None
            return StationMatch(branch.branch_id, branch.station_start_m, location, side)
        if location.s_m == self.length_m:
            return StationMatch(branch.branch_id, branch.station_end_m, location)

        station = _interior_coordinate(location.s_m, branch.s_start_m, branch.station_start_m, branch.station_end_m)
        return StationMatch(branch.branch_id, station, location)

    def inverse(self, station_m: float, *, branch_id: str | None = None) -> tuple[StationMatch, ...]:
        """Return all branch-ordered matches to a display station in metres.

        Both labels at an internal equation are included in the inverse
        domain. Use a branch ID to restrict matches when it is known.
        """
        station = finite_number(station_m, "station_m")
        if branch_id is not None:
            validate_identifier(branch_id)
        matches: list[StationMatch] = []
        for index, branch in enumerate(self.branches):
            if branch_id is not None and branch_id != branch.branch_id:
                continue
            if not branch.station_start_m <= station <= branch.station_end_m:
                continue

            side = None
            if station == branch.station_start_m:
                s_m = branch.s_start_m
                if index:
                    side = EquationSide.AHEAD
            elif station == branch.station_end_m:
                s_m = branch.s_end_m
                if index < len(self.branches) - 1:
                    side = EquationSide.BACK
            else:
                s_m = _interior_coordinate(station, branch.station_start_m, branch.s_start_m, branch.s_end_m)
            location = EngineeringLocation(self.alignment, self.spatial_context, s_m)
            matches.append(StationMatch(branch.branch_id, station, location, side))

        return tuple(matches)

    def inverse_one(self, station_m: float, *, branch_id: str | None = None) -> StationMatch:
        """Resolve one display station, raising for an absent or ambiguous match."""
        matches = self.inverse(station_m, branch_id=branch_id)
        if len(matches) == 1:
            return matches[0]
        if matches:
            raise StationError(StationErrorCode.AMBIGUOUS_STATION, "Display station matches multiple branches")
        raise StationError(StationErrorCode.STATION_NOT_FOUND, "No match for the display station")
