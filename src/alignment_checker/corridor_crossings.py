"""Jointly screen a common road profile across independent waterways."""

from dataclasses import dataclass, replace
from fractions import Fraction as F
from itertools import product
from math import inf, prod

from alignment_checker.assessment import Evidence, Interval, Scope, frontier
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.criteria import Criterion
from alignment_checker.crossing_cases import ModelCase
from alignment_checker.crossing_search import (
    CrossingSearch,
    CrossingStudy,
    CrossingTrial,
    GradeChoice,
    evaluate_site,
    outward_float,
)
from alignment_checker.culvert_catalogue import StockItem
from alignment_checker.pricing import Ledger, PricingResult, price_plan
from alignment_checker.waterways import CrossingInventory


@dataclass(frozen=True, slots=True)
class Site:
    """Ordered grade choices, site-specific levels and supporting observations."""

    study: CrossingStudy
    choices: tuple[GradeChoice, ...]
    models: tuple[ModelCase, ...] = ()


@dataclass(frozen=True, slots=True)
class Independence:
    """Approval for one ordered set of pinned studies and their entire product."""

    review: RevisionRef
    corridor: RevisionRef
    sites: tuple[RevisionRef, ...]


@dataclass(frozen=True, slots=True)
class CorridorTrial:
    """One common road and one installed arrangement at every crossing."""

    sites: tuple[CrossingTrial, ...]
    cost: PricingResult
    evidence: Evidence


@dataclass(frozen=True, slots=True)
class CorridorSearch:
    """Keep the independence review, all site evidence and joined trials."""

    independence: Independence
    scope: Scope
    sites: tuple[CrossingSearch, ...]
    trials: tuple[CorridorTrial, ...]
    frontier: tuple[RevisionRef, ...]

    @property
    def complete(self) -> bool:
        """Remain provisional for unsupported layouts or missing evidence."""
        return all(s.complete for s in self.sites) and all(
            t.evidence.status(self.scope) is not RuleStatus.UNVERIFIED for t in self.trials
        )


def _validate(
    sites: tuple[Site, ...], inventory: CrossingInventory, ref: RevisionRef, independence: Independence
) -> None:
    if type(sites) is not tuple or len(sites) < 2 or tuple(s.study.crossing for s in sites) != inventory.occurrences:
        raise ValueError("Require the entire ordered multi-crossing inventory")
    if len({c.key.reach.entity_id for c in inventory.occurrences}) != len(sites) or len(
        {c.start.s_m for c in inventory.occurrences}
    ) != len(sites):
        raise ValueError("Repeated reach or coincident crossing requires joint modelling")
    first = sites[0].study
    pins = tuple(s.study.ref for s in sites)
    if type(independence) is not Independence or independence.corridor != ref or independence.sites != pins:
        raise ValueError("Stale independence review")
    refs = (ref, independence.review, *pins)
    if any(type(r) is not RevisionRef or r.project_id != inventory.alignment.project_id for r in refs) or len(
        {r.entity_id for r in refs}
    ) != len(refs):
        raise ValueError("Distinct corridor, independence review and site revisions required")
    layouts = [c.layout.entity_id for s in sites for c in s.choices]
    if len(set(layouts)) != len(layouts):
        raise ValueError("Site layouts must be unique across the corridor")

    def profiles(site: Site) -> tuple[object, ...]:
        return tuple((c.grade, c.profile, c.road) for c in site.choices)

    stock: dict[RevisionRef, StockItem] = {}
    rules: dict[RevisionRef, Criterion] = {}
    for site in sites:
        s = site.study
        for item in s.items:
            if stock.setdefault(item.ref, item) != item:
                raise ValueError("Conflicting stock revision")
        criteria = [rule for _, rule in s.crown_rules]
        for case in s.cases:
            criteria.extend(case.freeboard)
            criteria.extend(r for r in (case.afflux, case.roadway_flow) if r is not None)
        for rule in criteria:
            if rules.setdefault(rule.ref, rule) != rule:
                raise ValueError("Conflicting rule revision")
        if (
            s.inventory != inventory
            or s.scope != first.scope
            or s.mesh != first.mesh
            or s.crossfall != first.crossfall
            or s.limits != first.limits
            or s.book != first.book
            or s.fill_scope != first.fill_scope
            or profiles(site) != profiles(sites[0])
        ):
            raise ValueError("Inconsistent road, inventory, survey, locks or valuation")


def _combine(scope: Scope, rows: tuple[CrossingTrial, ...], results: tuple[CrossingSearch, ...]) -> CorridorTrial:
    first = rows[0]
    if any(r.gross != first.gross for r in rows):
        raise ValueError("Shared road quantities disagree")
    ids = tuple(r.installation.option.ref.entity_id for r in rows)
    key = replace(scope.basis, entity_id=scope.basis.entity_id + "/trial/" + "".join(f"{len(i)}:{i}" for i in ids))
    # Retain all original site owners. The first combined plan alone includes bulk fill.
    plan = first.combined.plan
    charges = (*plan.charges, *(c for r in rows[1:] for c in r.installation.pricing.plan.charges))
    joined = price_plan(replace(plan, revision=key, scope_evidence=scope.basis, charges=charges), first.combined.book)
    cost = next(line.total for line in joined.ledgers if line.ledger is Ledger.CAPEX)
    checks = tuple((ref, r.evidence.status(s.scope)) for ref, r, s in zip(scope.required, rows, results, strict=True))
    area = first.gross.footprint_m2
    values = (
        ()
        if cost is None
        else (
            Interval(scope.objectives[0], outward_float(F(cost.low), -inf), outward_float(F(cost.high), inf)),
            Interval(scope.objectives[1], outward_float(area, -inf), outward_float(area, inf)),
        )
    )
    return CorridorTrial(rows, joined, Evidence(key, scope.basis, checks, values))


def search_corridor(
    sites: tuple[Site, ...],
    *,
    inventory: CrossingInventory,
    ref: RevisionRef,
    independence: Independence,
    max_trials: int,
) -> CorridorSearch:
    """Enumerate common grades by the full product of site catalogues.

    Parameters
    ----------
    sites, inventory
        One site per occurrence in authoritative inventory order.
    ref, independence
        Pinned study and approval of hydraulic independence, disjoint
        installation works and unchanged boundary conditions across choices.
    max_trials
        Explicit positive resource ceiling. Refuse oversized studies before solving.

    Returns
    -------
    CorridorSearch
        Non-dominated eligible combinations and full per-site diagnostics.
    """
    _validate(sites, inventory, ref, independence)
    if (
        type(max_trials) is not int
        or max_trials < 1
        or len(sites[0].choices) * prod(len(s.study.items) for s in sites) > max_trials
    ):
        raise ValueError("Invalid or exceeded trial budget")
    results = tuple(evaluate_site(s.study, s.choices, s.models) for s in sites)
    scope = Scope(ref, tuple(s.study.ref for s in sites), results[0].scope.objectives)
    trials: list[CorridorTrial] = []
    for choice in sites[0].choices:
        groups = tuple(tuple(t for t in s.trials if t.choice.profile == choice.profile) for s in results)
        for rows in product(*groups):
            trials.append(_combine(scope, rows, results))
    return CorridorSearch(
        independence, scope, results, tuple(trials), frontier(scope, tuple(t.evidence for t in trials))
    )
