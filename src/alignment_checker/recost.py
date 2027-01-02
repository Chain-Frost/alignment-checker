"""Rebuild treatment-specific construction charges from fresh section assessments."""

from dataclasses import dataclass
from decimal import Decimal

from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.corridor import CorridorAssessment, SectionInput, assess_reach
from alignment_checker.earthworks import QuantityKey
from alignment_checker.formation import Side
from alignment_checker.pricing import (
    Charge,
    ChargeKey,
    ChargeSupport,
    FixedPlan,
    Ledger,
    MeasureUnit,
    PricingResult,
    RateBook,
    ValueRange,
    price_plan,
)
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.sections import SectionModel, ZoneBinding


@dataclass(frozen=True, slots=True)
class WorkBand:
    """One homogeneous partition, with distinct one-sided endpoint observations."""

    envelope: RevisionRef
    inputs: tuple[SectionInput, ...]


@dataclass(frozen=True, slots=True)
class Placement:
    """Bind the complete selected left/right rule pair and volume basis to a CAPEX scope."""

    left: tuple[RevisionRef, ...]
    right: tuple[RevisionRef, ...]
    quantity: QuantityKey
    scope: str


@dataclass(frozen=True, slots=True)
class Repriced:
    """Retain fresh assessments even if a partition lacks quantities or scope."""

    reaches: tuple[CorridorAssessment, ...]
    charges: tuple[Charge, ...]
    pricing: PricingResult | None


def reprice_formation(
    geometry: AlignmentGeometry,
    model: SectionModel,
    bands: tuple[WorkBand, ...],
    *,
    zones: tuple[ZoneBinding, ...],
    owner: RevisionRef,
    event: RevisionRef,
    scenario: RevisionRef,
    schedule: RevisionRef,
    placements: tuple[Placement, ...],
    book: RateBook,
    max_candidates: int,
    area_tolerance_m2: float,
) -> Repriced:
    """Reassess the whole alignment and price its sampled volume ledger once.

    Parameters
    ----------
    geometry, model, bands, zones
        Resolved candidate and complete ordered homogeneous partitions. Split at
        all terrain, model, ownership and geometry events before submission.
    owner, event, scenario
        Single physical owner, construction event and scenario revisions.
    schedule, placements, book
        Authorised mapping revision, rule and quantity bindings, and project rates.
    max_candidates, area_tolerance_m2
        Section search cap and project area tolerance in square metres.

    Returns
    -------
    Repriced
        An unresolved section or absent binding withholds the whole quote.
        Missing rates remain explicit in pricing. Check ledger completeness
        separately from all other engineering criteria.
    """
    if type(bands) is not tuple or not bands or any(type(b) is not WorkBand or len(b.inputs) < 2 for b in bands):
        raise ValueError("Expected nonempty work bands with both limits")
    if type(placements) is not tuple or any(type(p) is not Placement for p in placements):
        raise TypeError("Expected immutable placement bindings")
    lookup = {(p.left, p.right, p.quantity): p.scope for p in placements}
    if len(lookup) != len(placements):
        raise ValueError("Ambiguous placement scope")
    project = geometry.project.project_id
    refs = [b.envelope for b in bands] + [i.trace_ref for b in bands for i in b.inputs]
    if len(set(refs)) != len(refs) or any(
        type(r) is not RevisionRef or r.project_id != project
        for r in (*refs, owner, event, scenario, schedule, book.revision)
    ):
        raise ValueError("Expected distinct local trace and envelope references and one project")
    cursor = 0.0
    first = bands[0].inputs[0].request
    for band in bands:
        if band.inputs[0].request.location.s_m != cursor:
            raise ValueError("Gap or overlap in work bands")
        cursor = band.inputs[-1].request.location.s_m
        for item in band.inputs:
            request = item.request
            if (request.asset, request.terrain, request.zone_context) != (
                first.asset,
                first.terrain,
                first.zone_context,
            ):
                raise ValueError("Mixed formation inputs")
    if cursor != geometry.plan.domain.length_m:
        raise ValueError("Incomplete alignment")
    reaches = tuple(
        assess_reach(
            geometry,
            model,
            b.inputs,
            zones=zones,
            owner=owner,
            envelope=b.envelope,
            max_candidates=max_candidates,
            area_tolerance_m2=area_tolerance_m2,
        )
        for b in bands
    )
    charges: list[Charge] = []
    for reach in reaches:
        q = reach.quantities
        if q is None:
            return Repriced(reaches, (), None)
        pairs = set[tuple[tuple[RevisionRef, ...], tuple[RevisionRef, ...]]]()
        for section in q.sections:
            rules = {s.side: s.rules for s in section.result.sides}
            pairs.add((rules[Side.LEFT], rules[Side.RIGHT]))
        if len(pairs) != 1:
            return Repriced(reaches, (), None)
        left, right = pairs.pop()
        support = ChargeSupport(q.sections[0].result.request.location, q.sections[-1].result.request.location)
        for line in q.volumes:
            scope = lookup.get((left, right, line.key))
            if scope is None:
                return Repriced(reaches, (), None)
            key = ChargeKey(
                owner,
                model.stage,
                event,
                scope,
                Ledger.CAPEX,
                MeasureUnit.M3,
                line.key.item,
                line.key.state.entity_id,
                support,
            )
            charges.append(
                Charge(key, ValueRange.exact(Decimal(line.volume_m3)), q.sampled_envelope.ref, RuleStatus.PASS)
            )
    if not charges:
        return Repriced(reaches, (), None)
    plan = FixedPlan(event, scenario, schedule, (Ledger.CAPEX,), tuple(charges), (), ())
    return Repriced(reaches, tuple(charges), price_plan(plan, book))
