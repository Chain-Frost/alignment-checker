"""Independently rescreen a finite profile catalogue on one fixed tangent."""

from dataclasses import dataclass, replace
from decimal import Decimal
from math import fsum, inf, nextafter

from alignment_checker.assessment import Evidence, Interval, Objective, Scan, Scope, reassess
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.criteria import Criterion
from alignment_checker.horizontal import HorizontalKind
from alignment_checker.hydraulic_screen import HydraulicScreen, PeakLevel, screen_peak_levels
from alignment_checker.pricing import Ledger
from alignment_checker.profile_search import ProfileLimits
from alignment_checker.scenario import WorkScenario
from alignment_checker.waterways import DrainageNetwork


@dataclass(frozen=True, slots=True)
class Alternative:
    """A resolved design and reviewed, event-specific external peak inputs."""

    work: WorkScenario
    peaks: tuple[PeakLevel, ...]


@dataclass(frozen=True, slots=True)
class Study:
    """A single comparison basis for placement cost and gross fill minimisation."""

    basis: RevisionRef
    formation_rule: RevisionRef
    limits: ProfileLimits
    clearance: Criterion
    events: tuple[RevisionRef, ...]
    network: DrainageNetwork
    alternatives: tuple[Alternative, ...]
    budget: int

    def __post_init__(self) -> None:
        """Reject mixed commercial, spatial and engineering bases."""
        if (
            type(self.alternatives) is not tuple
            or not self.alternatives
            or type(self.budget) is not int
            or self.budget < 1
        ):
            raise ValueError("Invalid study inventory or budget")
        base = self.alternatives[0].work
        graph = self.network.basis
        plan = base.record.geometry.plan
        if (
            graph.scenario != self.basis
            or graph.stage != base.model.stage
            or len(plan.elements) != 1
            or plan.elements[0].kind is not HorizontalKind.TANGENT
        ):
            raise ValueError("Study requires one tangent and matched drainage scenario and stage")
        ids: set[RevisionRef] = set()
        levels: set[RevisionRef] = set()
        first = base.bands[0].inputs[0].request
        if (
            type(self.events) is not tuple
            or not self.events
            or len({e.entity_id for e in self.events}) != len(self.events)
            or any(e.project_id != self.basis.project_id for e in self.events)
        ):
            raise ValueError("Invalid required events")
        for item in self.alternatives:
            work = item.work
            g = work.record.geometry
            req = work.bands[0].inputs[0].request
            if work.scenario in ids or g.profile.level_model in levels:
                raise ValueError("Duplicate candidate or profile identity")
            ids.add(work.scenario)
            levels.add(g.profile.level_model)
            level = base.record.geometry.profile.level_model
            normal = replace(
                work.model,
                probes=tuple(replace(p, reference=level) for p in work.model.probes),
                rules=tuple(replace(r, height_reference=level) for r in work.model.rules),
            )
            if (
                normal != base.model
                or any(p.reference != g.profile.level_model for p in work.model.probes)
                or work.area_tolerance_m2 != base.area_tolerance_m2
                or work.max_candidates != base.max_candidates
                or len(work.bands) != len(base.bands)
                or work.engine != base.engine
                or g.project != base.record.geometry.project
                or g.plan != plan
                or work.record.stations != base.record.stations
                or work.book != base.book
                or work.schedule != base.schedule
                or work.placements != base.placements
                or work.owner != base.owner
                or work.model.stage != graph.stage
                or work.model.operating_case != base.model.operating_case
                or work.model.assessment_policy != base.model.assessment_policy
                or work.zones != base.zones
                or req.asset != first.asset
                or req.terrain != graph.terrain
                or req.zone_context != first.zone_context
            ):
                raise ValueError("Incomparable study input")
            for band, original in zip(work.bands, base.bands, strict=True):
                if len(band.inputs) != len(original.inputs):
                    raise ValueError("Incomparable meshes")
                for s, t in zip(band.inputs, original.inputs, strict=True):
                    if (s.request.location, s.request.crossfall, s.terrain.runs, s.terrain.sample.query.approach) != (
                        t.request.location,
                        t.request.crossfall,
                        t.terrain.runs,
                        t.terrain.sample.query.approach,
                    ):
                        raise ValueError("Incomparable terrain or mesh")
            if type(item.peaks) is not tuple or any(type(p) is not PeakLevel for p in item.peaks):
                raise ValueError("Invalid peak inventory")
        self.scope()

    def scope(self) -> Scope:
        """Bind the three required decisions to the two minimisation objectives."""
        currency = self.alternatives[0].work.book.financial.currency
        return Scope(
            self.basis,
            (self.formation_rule, self.limits.rule, self.clearance.ref),
            (Objective("placement", currency), Objective("gross_fill", "m3")),
        )


def _amount(x: Decimal, direction: float) -> float:
    value = float(x)
    if (direction < 0 and value > x) or (direction > 0 and value < x):
        return nextafter(value, direction)
    return value


def screen_study(study: Study) -> Scan:
    """Rebuild the declared evidence and return the eligible finite frontier.

    Results concern the three declared checks only. A capped run covers the
    evaluated prefix. No whole-project feasibility or clearance is implied.
    """
    return screen_details(study)[0]


def screen_details(study: Study) -> tuple[Scan, dict[RevisionRef, HydraulicScreen]]:
    """Retain the original clearance evidence for each evaluated candidate."""
    screens: dict[RevisionRef, HydraulicScreen] = {}
    scope = study.scope()
    catalogue = {a.work.scenario: a for a in study.alternatives}

    def evaluate(key: RevisionRef) -> Evidence:
        item = catalogue[key]
        work = item.work
        g = work.record.geometry
        priced = work.assess()
        quantities = [r.quantities for r in priced.reaches if r.quantities is not None]
        statuses = {s.result.status for r in priced.reaches for s in r.evaluations}
        formation = RuleStatus.FAIL if RuleStatus.FAIL in statuses else RuleStatus.UNVERIFIED
        if len(quantities) == len(priced.reaches) and statuses == {RuleStatus.PASS}:
            formation = RuleStatus.PASS
        profile = RuleStatus.PASS if study.limits.accepts(g.profile) else RuleStatus.FAIL
        water = screen_peak_levels(
            g,
            study.network,
            asset=work.bands[0].inputs[0].request.asset,
            formation=work.model.template.ref,
            criterion=study.clearance,
            events=study.events,
            evidence=item.peaks,
        )
        screens[key] = water
        values: tuple[Interval, ...] = ()
        if priced.pricing is not None:
            total = next(x.total for x in priced.pricing.ledgers if x.ledger is Ledger.CAPEX)
            if total is not None:
                fill = fsum(q.fill_m3 for q in quantities)
                values = (
                    Interval(scope.objectives[0], _amount(total.low, -inf), _amount(total.high, inf)),
                    Interval(scope.objectives[1], fill, fill),
                )
        return Evidence(
            key,
            study.basis,
            ((study.formation_rule, formation), (study.limits.rule, profile), (study.clearance.ref, water.status)),
            values,
        )

    return reassess(scope, tuple(catalogue), evaluate, budget=study.budget), screens
