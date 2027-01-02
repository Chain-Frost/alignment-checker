"""Reduce finite searches using independently supported group enclosures."""

from collections.abc import Callable
from dataclasses import dataclass

from alignment_checker.assessment import Evidence, Interval, Scope, dominates_values, frontier
from alignment_checker.contracts import RevisionRef, RuleStatus


@dataclass(frozen=True, slots=True)
class CandidateGroup:
    """Disjoint alternatives with a common objective envelope and proof source."""

    source: RevisionRef
    basis: RevisionRef
    members: tuple[RevisionRef, ...]
    bounds: tuple[Interval, ...]


@dataclass(frozen=True, slots=True)
class Reduction:
    """Retain fresh evaluations and exclusion certificates in traversal order."""

    evaluated: tuple[Evidence, ...]
    excluded: tuple[tuple[CandidateGroup, RevisionRef], ...]
    selected: tuple[RevisionRef, ...]


def reduce_candidates(
    scope: Scope,
    groups: tuple[CandidateGroup, ...],
    verify: Callable[[CandidateGroup], bool],
    assess: Callable[[RevisionRef], Evidence],
) -> Reduction:
    """Skip entire groups only under strict worst-to-best dominance.

    Parameters
    ----------
    scope, groups
        Fixed basis and complete inventory in project priority order.
    verify
        Independently check the source, full membership and conservative
        enclosure on the pinned basis. Return False for any uncertainty.
    assess
        Fresh full engineering evaluation independent of group construction.

    Returns
    -------
    Reduction
        Verified shortlist, assessed rows and witnesses for skipped groups.
        Exclusions make no feasibility claim about skipped members.
    """
    seen: set[RevisionRef] = set()
    if not groups:
        raise ValueError("Empty search")
    for group in groups:
        if (
            group.basis != scope.basis
            or group.source.project_id != scope.basis.project_id
            or type(group.members) is not tuple
            or not group.members
        ):
            raise ValueError("Invalid group basis or inventory")
        for key in group.members:
            if key.project_id != scope.basis.project_id or key in seen:
                raise ValueError("Duplicate or foreign candidate")
            seen.add(key)
        Evidence(group.members[0], group.basis, (), group.bounds).status(scope)
    active: list[Evidence] = []
    rows: list[Evidence] = []
    excluded: list[tuple[CandidateGroup, RevisionRef]] = []
    for group in groups:
        certified = bool(group.bounds) and verify(group) is True
        if certified:
            proxy = Evidence(group.members[0], group.basis, (), group.bounds)
            witness = next((row for row in active if dominates_values(scope, row, proxy)), None)
            if witness is not None:
                excluded.append((group, witness.candidate))
                continue
        for key in group.members:
            row = assess(key)
            if row.candidate != key:
                raise ValueError("Wrong candidate")
            status = row.status(scope)
            if (
                certified
                and row.values
                and any(v.low < b.low or v.high > b.high for v, b in zip(row.values, group.bounds, strict=True))
            ):
                raise ValueError("Evidence contradicts certified bounds")
            rows.append(row)
            if status is RuleStatus.PASS and not any(dominates_values(scope, a, row) for a in active):
                active = [a for a in active if not dominates_values(scope, row, a)]
                active.append(row)
    return Reduction(tuple(rows), tuple(excluded), frontier(scope, tuple(active)))
