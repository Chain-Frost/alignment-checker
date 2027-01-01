"""Portable identity, engineering location and rule vocabulary for assessment."""

from dataclasses import dataclass
from enum import StrEnum, auto
from math import isfinite


class RuleStatus(StrEnum):
    """Outcome of one rule, independent of solver or workflow completion."""

    PASS = auto()
    FAIL = auto()
    UNVERIFIED = auto()
    NOT_APPLICABLE = auto()


def _identifier(value: object) -> None:
    if type(value) is not str:
        raise TypeError("Identifiers must be strings")
    if not value or value != value.strip():
        raise ValueError("Identifiers must be nonempty and trimmed")


@dataclass(frozen=True, slots=True)
class RevisionRef:
    """Identify one immutable entity revision in a project.

    Parameters
    ----------
    project_id, entity_id, revision_id : str
        Opaque, case-sensitive identifiers. The project snapshot resolves them.
    """

    project_id: str
    entity_id: str
    revision_id: str

    def __post_init__(self) -> None:
        """Reject invalid identifiers without silently normalising them."""
        for value in (self.project_id, self.entity_id, self.revision_id):
            _identifier(value)


def _distance(value: object) -> float:
    if type(value) is not int and type(value) is not float:
        raise TypeError("s_m must be a built-in float or int")
    try:
        distance = float(value)
    except OverflowError as exc:
        raise ValueError("s_m is outside the finite float range") from exc
    if not isfinite(distance) or distance < 0 or distance != value:
        raise ValueError("s_m must be finite, nonnegative and representable without loss")
    return distance


@dataclass(frozen=True, slots=True)
class EngineeringLocation:
    """Locate a point along a canonical alignment.

    Parameters
    ----------
    alignment, spatial_context : RevisionRef
        Project-scoped references. Resolve both in the same snapshot and
        check frame assignment, coverage and alignment length before use.
    s_m : float
        Horizontal engineering distance from origin in metres. Display
        station equations, grid scaling and slope distance are excluded.

    Examples
    --------
    >>> line = RevisionRef("P", "road", "1")
    >>> frame = RevisionRef("P", "local", "2")
    >>> EngineeringLocation(line, frame, 60).s_m
    60.0
    """

    alignment: RevisionRef
    spatial_context: RevisionRef
    s_m: float

    def __post_init__(self) -> None:
        """Validate structure independently of project data."""
        if type(self.alignment) is not RevisionRef or type(self.spatial_context) is not RevisionRef:
            raise TypeError("Expected alignment and spatial context revision references")
        if self.alignment.project_id != self.spatial_context.project_id:
            raise ValueError("References must belong to the same project")
        object.__setattr__(self, "s_m", _distance(self.s_m))
