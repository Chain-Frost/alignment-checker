"""Reconcile a declared corridor capital inventory before common-basis pricing."""

from dataclasses import dataclass

from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.pricing import ChargeKey, FixedPlan, HardCheck, Ledger, PricingResult, RateBook, price_plan


@dataclass(frozen=True, slots=True)
class CapitalPackage:
    """Approved plan identity, scope evidence, charge inventory and required rules."""

    plan: RevisionRef
    scope: RevisionRef
    charges: tuple[ChargeKey, ...]
    rules: tuple[RevisionRef, ...]


@dataclass(frozen=True, slots=True)
class CorridorCapital:
    """Retain the declared inventory, individual evidence and single-rounding result."""

    inventory: tuple[CapitalPackage, ...]
    packages: tuple[PricingResult, ...]
    combined: PricingResult


def price_corridor(
    revision: RevisionRef,
    scenario: RevisionRef,
    approval: RevisionRef,
    inventory: tuple[CapitalPackage, ...],
    plans: tuple[FixedPlan, ...],
    book: RateBook,
) -> CorridorCapital:
    """Reprice every capital charge together after checking physical scope.

    Parameters
    ----------
    revision, scenario, approval
        New corridor plan, common scenario and reviewed coverage register.
    inventory
        Independently approved complete work breakdown in reporting order.
    plans, book
        Capital-only component plans and common dated rate book.

    Returns
    -------
    CorridorCapital
        Component diagnostics and consolidated pricing. Use only eligible
        results for ranking. The aggregate checks preserve component identities.
    """
    by_ref = {p.revision: p for p in plans}
    expected = {entry.plan for entry in inventory}
    if (
        type(inventory) is not tuple
        or not inventory
        or len({p.entity_id for p in expected}) != len(inventory)
        or revision.entity_id in {p.entity_id for p in expected}
        or len(by_ref) != len(plans)
        or set(by_ref) != expected
    ):
        raise ValueError("Incomplete, duplicate or stale capital package inventory")
    results: list[PricingResult] = []
    checks: list[HardCheck] = []
    for entry in inventory:
        plan = by_ref[entry.plan]
        if (
            plan.scenario != scenario
            or plan.scope_evidence != entry.scope
            or plan.ledgers != (Ledger.CAPEX,)
            or not entry.charges
            or tuple(charge.key for charge in plan.charges) != entry.charges
            or not entry.rules
            or plan.required_rules != entry.rules
        ):
            raise ValueError("Capital package differs from the approved scope")
        result = price_plan(plan, book)
        results.append(result)
        status = result.feasibility
        if status is RuleStatus.PASS and not result.eligible:
            status = RuleStatus.UNVERIFIED
        checks.append(HardCheck(revision, plan.revision, status, plan.scope_evidence))
    combined = FixedPlan(
        revision,
        scenario,
        approval,
        (Ledger.CAPEX,),
        tuple(charge for result in results for charge in result.plan.charges),
        tuple(entry.plan for entry in inventory),
        tuple(checks),
    )
    return CorridorCapital(inventory, tuple(results), price_plan(combined, book))
