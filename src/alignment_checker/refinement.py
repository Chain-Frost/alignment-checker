"""Refine unresolved full-width exclusion checks on a finite candidate set."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from itertools import pairwise

from alignment_checker._validation import finite_number
from alignment_checker.assessment import Evidence, Scope, Stop, dominates_values, frontier
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.horizontal import HorizontalAlignment
from alignment_checker.project import ProjectSnapshot
from alignment_checker.spatial import ExclusionContact, ExclusionIndex
from alignment_checker.sweep import SweepBounds, SweepExclusions, SweepSection, assess_sweep_exclusions, bound_sweep


@dataclass(frozen=True, slots=True)
class Footprint:
    """Bind a candidate to its entire partition of signed affine strips.

    Each pair defines the inward limits of one reach in metres. The
    source pins the selected treatment inventory, including any jumps.
    """

    candidate: RevisionRef
    project: ProjectSnapshot
    plan: HorizontalAlignment
    source: RevisionRef
    strips: tuple[tuple[SweepSection, SweepSection], ...]

    def __post_init__(self) -> None:
        """Require complete ordered coverage, including both sides of jumps."""
        if type(self.project) is not ProjectSnapshot or type(self.plan) is not HorizontalAlignment:
            raise TypeError("Expected a snapshot and plan")
        if any(
            type(r) is not RevisionRef or r.project_id != self.project.project_id for r in (self.source, self.candidate)
        ):
            raise ValueError("Footprint revisions differ from project")
        if self.plan.domain not in self.project.alignments:
            raise ValueError("Missing plan domain")
        if type(self.strips) is not tuple or not self.strips:
            raise ValueError("Expected a nonempty strip partition")
        end = 0.0
        for pair in self.strips:
            if type(pair) is not tuple or len(pair) != 2 or any(type(s) is not SweepSection for s in pair):
                raise TypeError("Expected immutable section pairs")
            a, b = pair
            if a.s_m != end or b.s_m <= end:
                raise ValueError("Missing, reversed or overlapping footprint reaches")
            end = b.s_m
        if end != self.plan.domain.length_m:
            raise ValueError("Incomplete footprint domain")


@dataclass(frozen=True, slots=True)
class Resolution:
    """Limit unclassified area in m² and panel count per strip."""

    gap_m2: float
    panels: int

    def __post_init__(self) -> None:
        """Reject invalid enclosure controls."""
        if finite_number(self.gap_m2, "area gap") < 0 or type(self.panels) is not int or self.panels <= 0:
            raise ValueError("Invalid sweep resolution")


@dataclass(frozen=True, slots=True)
class Attempt:
    """Retain a full candidate check and its numerical evidence."""

    resolution: Resolution
    evidence: Evidence
    strips: tuple[tuple[SweepBounds, SweepExclusions], ...]


@dataclass(frozen=True, slots=True)
class Refinement:
    """Keep the original inventory, ordered attempts and latest eligibility."""

    scope: Scope
    rule: RevisionRef
    initial: tuple[Evidence, ...]
    attempts: tuple[Attempt, ...]
    latest: tuple[Evidence, ...]
    eligible_frontier: tuple[RevisionRef, ...]
    stop: Stop


def refine_footprints(
    scope: Scope,
    rows: tuple[Evidence, ...],
    rule: RevisionRef,
    footprints: tuple[Footprint, ...],
    survey: ExclusionIndex,
    contact: ExclusionContact,
    resolutions: tuple[Resolution, ...],
    *,
    budget: int,
    cancelled: Callable[[], bool] | None = None,
) -> Refinement:
    """Escalate competitive candidates with only the footprint unresolved.

    Parameters
    ----------
    scope, rows, rule
        Fixed assessment basis, independently valued rows and required
        exclusion rule. Explicitly mark unresolved footprint checks.
    footprints
        Full candidate geometry for each unresolved, otherwise eligible row.
    survey, contact
        Common framed exclusions and approved contact convention.
    resolutions
        Increasing effort levels, with nonincreasing area gaps.
    budget
        Maximum number of whole candidate checks across all levels.
    cancelled
        Cooperative stop between candidate checks.

    Returns
    -------
    Refinement
        A complete stop means the configured schedule was exhausted or
        no competitive rows remained. Inspect all remaining unknowns.
    """
    if type(rows) is not tuple or not rows or rule not in scope.required:
        raise ValueError("Expected independent assessments and required footprint rule")
    if type(budget) is not int or budget <= 0 or type(resolutions) is not tuple or not resolutions:
        raise ValueError("Expected a positive budget and resolution schedule")
    if any(type(r) is not Resolution for r in resolutions):
        raise TypeError("Invalid resolution schedule")
    for a, b in pairwise(resolutions):
        if a == b or b.gap_m2 > a.gap_m2 or b.panels < a.panels:
            raise ValueError("Resolution must increase")
    if (
        type(survey) is not ExclusionIndex
        or type(contact) is not ExclusionContact
        or survey.coverage.frame.ref.project_id != scope.basis.project_id
    ):
        raise ValueError("Expected project survey and contact convention")
    if type(footprints) is not tuple or any(type(f) is not Footprint for f in footprints):
        raise TypeError("Expected an immutable footprint inventory")
    geometry = {f.candidate: f for f in footprints}
    if len(geometry) != len(footprints):
        raise ValueError("Duplicate footprint")
    front = frontier(scope, rows)
    current = {r.candidate: r for r in rows}
    pending: set[RevisionRef] = set()
    for row in rows:
        checks = dict(row.checks)
        if (
            row.values
            and checks.get(rule) is RuleStatus.UNVERIFIED
            and all(checks.get(k) is RuleStatus.PASS for k in scope.required if k != rule)
        ):
            pending.add(row.candidate)
    if not pending.issubset(geometry) or not geometry.keys() <= current.keys():
        raise ValueError("Missing or foreign candidate geometry")
    for f in footprints:
        if (
            f.plan.domain.spatial_context != survey.coverage.frame.ref
            or survey.coverage.frame not in f.project.spatial_contexts
        ):
            raise ValueError("Incompatible survey frame")
    attempts: list[Attempt] = []

    def finish(stop: Stop) -> Refinement:
        return Refinement(scope, rule, rows, tuple(attempts), tuple(current.values()), front, stop)

    for level in resolutions:
        for ref, row in current.items():
            if ref not in pending or any(dominates_values(scope, current[w], row) for w in front):
                continue
            if len(attempts) >= budget:
                return finish(Stop.CAPPED)
            if cancelled is not None and cancelled():
                return finish(Stop.CANCELLED)
            f = geometry[ref]
            records: list[tuple[SweepBounds, SweepExclusions]] = []
            for start, end in f.strips:
                bounds = bound_sweep(
                    f.project, f.plan, f.source, start, end, area_gap_limit_m2=level.gap_m2, max_panels=level.panels
                )
                records.append((bounds, assess_sweep_exclusions(bounds, survey, contact)))
            statuses = {x.status for _, x in records}
            status = RuleStatus.UNVERIFIED
            if RuleStatus.FAIL in statuses:
                status = RuleStatus.FAIL
            elif statuses == {RuleStatus.PASS}:
                status = RuleStatus.PASS
            updated = replace(row, checks=tuple((k, status if k == rule else s) for k, s in row.checks))
            attempts.append(Attempt(level, updated, tuple(records)))
            current[ref] = updated
            if status is not RuleStatus.UNVERIFIED:
                pending.remove(ref)
            if status is RuleStatus.PASS:
                front = frontier(scope, tuple(current.values()))
    return finish(Stop.COMPLETE)
