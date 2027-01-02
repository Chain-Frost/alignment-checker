"""Independently apply external cover to every joined road and crossing option."""

from dataclasses import dataclass, replace

from alignment_checker.assessment import Evidence, Scope, frontier
from alignment_checker.barrel_works import BarrelWorks, WorksGeometry, screen_barrel_works
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.corridor_crossings import CorridorSearch, Independence, search_corridor
from alignment_checker.criteria import Bound, Criterion, Severity
from alignment_checker.waterways import CrossingInventory, CrossingKey


@dataclass(frozen=True, slots=True)
class CoverRequirement:
    """One site-specific hard cover check across its whole catalogue."""

    crossing: CrossingKey
    criterion: Criterion


@dataclass(frozen=True, slots=True)
class CoveredCorridor:
    """Keep the preliminary search separate from final cover eligibility."""

    preliminary: CorridorSearch
    scope: Scope
    requirements: tuple[CoverRequirement, ...]
    works: tuple[BarrelWorks, ...]
    assessments: tuple[Evidence, ...]
    frontier: tuple[RevisionRef, ...]

    @property
    def complete(self) -> bool:
        """Check completeness for the stated ranking, excluding quantity-only diagnostics."""
        return self.preliminary.complete and all(
            e.status(self.scope) is not RuleStatus.UNVERIFIED for e in self.assessments
        )


def assess_cover(
    *,
    ref: RevisionRef,
    inventory: CrossingInventory,
    approval: Independence,
    requirements: tuple[CoverRequirement, ...],
    works: tuple[WorksGeometry, ...],
    max_trials: int,
) -> CoveredCorridor:
    """Rebuild and rank the approved product with external cover as a hard rule.

    Parameters
    ----------
    ref
        Distinct assessment revision pinning the entire cover and search basis.
    inventory, approval
        Independent crossing register and reviewed site inputs.
    requirements
        One resolved minimum per occurrence in inventory order.
    works
        Option-specific surface and product evidence. Omission cannot grant a pass.
    max_trials
        Resource ceiling for the full product before any filtering.

    Returns
    -------
    CoveredCorridor
        Every joined assessment and the recomputed frontier. Costs are unchanged.
    """
    if type(requirements) is not tuple or tuple(r.crossing for r in requirements) != tuple(
        c.key for c in inventory.occurrences
    ):
        raise ValueError("Require one ordered cover rule per crossing")
    if (
        type(works) is not tuple
        or len({w.ref for w in works}) != len(works)
        or len({w.option for w in works}) != len(works)
    ):
        raise ValueError("Repeated or ambiguous works")
    if ref.project_id != inventory.alignment.project_id or ref.entity_id == approval.corridor.entity_id:
        raise ValueError("Expected a separate assessment revision in this project")
    rules: dict[RevisionRef, Criterion] = {}
    for site in approval.sites:
        for _, existing in site.study.crown_rules:
            rules[existing.ref] = existing
        for case in site.study.cases:
            for existing in (*case.freeboard, case.afflux, case.roadway_flow):
                if existing is not None:
                    rules[existing.ref] = existing
    for r in requirements:
        rule = r.criterion
        if (
            rule.metric != "barrel.cover"
            or rule.asset != "road"
            or rule.unit != "m"
            or rule.direction is not Bound.MINIMUM
            or rule.severity is not Severity.HARD
            or rule.limit < 0
        ):
            raise ValueError("Expected a hard minimum barrel cover in metres")
        if rules.setdefault(rule.ref, rule) != rule or rule.ref.project_id != ref.project_id:
            raise ValueError("Conflicting cover rule revisions")
    pre = search_corridor(
        approval.sites, ref=approval.corridor, inventory=inventory, independence=approval, max_trials=max_trials
    )
    keys = tuple(replace(ref, entity_id=f"{ref.entity_id}/cover/{i}") for i in range(len(requirements)))
    scope = Scope(ref, (*pre.scope.required, *keys), pre.scope.objectives)
    available = {w.option: w for w in works}
    checks: dict[RevisionRef, RuleStatus] = {}
    reports: list[BarrelWorks] = []
    for site, requirement in zip(pre.sites, requirements, strict=True):
        for trial in site.trials:
            key = trial.installation.option.ref
            if key in checks:
                raise ValueError("Ambiguous site option")
            row = available.pop(key, None)
            checks[key] = RuleStatus.UNVERIFIED
            if row is not None:
                result = screen_barrel_works(
                    trial.geometry, trial.installation, row, minimum_cover=requirement.criterion
                )
                checks[key] = result.cover.status
                reports.append(result)
    if available:
        raise ValueError("Unused construction evidence")
    evaluations: list[Evidence] = []
    for joined in pre.trials:
        extra = tuple((k, checks[t.installation.option.ref]) for k, t in zip(keys, joined.sites, strict=True))
        e = joined.evidence
        evaluations.append(replace(e, basis=ref, checks=(*e.checks, *extra)))
    attempts = tuple(evaluations)
    return CoveredCorridor(pre, scope, requirements, tuple(reports), attempts, frontier(scope, attempts))
