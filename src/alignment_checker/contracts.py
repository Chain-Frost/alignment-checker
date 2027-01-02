"""Portable identity, engineering location and rule vocabulary for assessment."""

from dataclasses import dataclass
from enum import StrEnum, auto

from alignment_checker._validation import finite_number, validate_identifier


class RuleStatus(StrEnum):
    """Outcome of one rule, independent of solver or workflow completion."""

    PASS = auto()
    FAIL = auto()
    UNVERIFIED = auto()
    NOT_APPLICABLE = auto()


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
            validate_identifier(value)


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
        distance = finite_number(self.s_m, "s_m")
        if distance < 0:
            raise ValueError("s_m must be nonnegative")
        object.__setattr__(self, "s_m", distance)
