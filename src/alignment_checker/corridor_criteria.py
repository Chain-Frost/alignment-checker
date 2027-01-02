"""Rebuild and check sampled design criteria on each proposed corridor."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date
from itertools import pairwise, product
from typing import Literal

from alignment_checker.adaptive_criteria import AdaptiveCriteria, probe_height, refine_criteria
from alignment_checker.batter_register import measure_batters
from alignment_checker.conditional_register import CriteriaConfig
from alignment_checker.conditions import Context
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.criteria import Observation, Scope, Severity
from alignment_checker.criteria_zones import CriteriaMap
from alignment_checker.formation import Side
from alignment_checker.geometry import Approach
from alignment_checker.incremental import ReachInput, recalculate
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.register import RegisterResult
from alignment_checker.review import Terrain
from alignment_checker.sections import evaluate_section
from alignment_checker.terrain_formation import FormationPlan, formation_seams, resolve_exact_station, resolve_reaches
from alignment_checker.vertical import ParabolicCurve


def _height_samples(reaches: tuple[ReachInput, ...], thresholds: set[float]) -> set[float]:
    """Propose extra sections inside crossed bands. Always resample actual ground there."""
    extra: set[float] = set()
    if not thresholds:
        return extra
    targets = {0.0, *thresholds, *(-value for value in thresholds)}
    for reach in reaches:
        for first, last in pairwise(reach.sections):
            start, end = first.request.location.s_m, last.request.location.s_m
            for probe in reach.model.probes:
                a, b = probe_height(first, probe), probe_height(last, probe)
                if a is None or b is None or a == b:
                    continue
                splits = sorted((target - a) / (b - a) for target in targets if min(a, b) < target < max(a, b))
                if not splits:
                    continue
                for fraction in (*splits, *((x + y) / 2 for x, y in pairwise([0.0, *splits, 1.0]))):
                    station = start + fraction * (end - start)
                    if not start < station < end:
                        raise ValueError("Height band cannot be resolved at machine precision")
                    extra.add(station)
    return extra


@dataclass(frozen=True, slots=True)
class StationCheck:
    """Locate a local assessment and its exact applicability evidence."""

    station_m: float
    approach: Approach
    context: Context
    terrain: RevisionRef
    result: RegisterResult
    confirmed: bool = True


@dataclass(frozen=True, slots=True)
class CorridorCheck:
    """Retain candidate identity, local findings and unresolved evidence."""

    level_model: RevisionRef
    checks: tuple[StationCheck, ...]
    issues: tuple[str, ...]

    @property
    def status(self) -> RuleStatus:
        """Prioritise proven hard violations over incomplete evidence."""
        if any(
            item.rule.severity is Severity.HARD and item.effective.status is RuleStatus.FAIL
            for row in self.checks
            if row.confirmed
            for item in row.result.report.results
        ):
            return RuleStatus.FAIL
        if self.issues or not self.checks or any(not row.result.eligible for row in self.checks):
            return RuleStatus.UNVERIFIED
        return RuleStatus.PASS


@dataclass(frozen=True, slots=True)
class CorridorCriteria:
    """Apply one project policy to fresh plan and profile revisions.

    Parameters
    ----------
    rule, scenario, config, as_of
        Mandatory aggregate check revision, project scenario, full design
        inventory and date. Pin these and all source revisions in the
        comparison basis.
    terrain, plan_for
        Current raster hierarchy and resolver for the candidate formation.
        The resolver must supply a full-length plan and current probe bindings.
    grades, cut, fill
        Mandatory grade and cut/fill extremum metric names.
        The latter are applied only to orientations present on each side.
    design_speed_kmh, authority
        Uniform operating inputs for this comparison.
    geology, zones
        Optional centreline classifications. All overlapping classes apply.
    adaptive : AdaptiveCriteria, optional
        Rebuild extra midpoint sections before evaluating any rule. Budget
        exhaustion prevents eligibility.
    """

    rule: RevisionRef
    scenario: RevisionRef
    config: CriteriaConfig
    as_of: date
    terrain: Terrain
    plan_for: Callable[[AlignmentGeometry], FormationPlan]
    grades: tuple[str, ...]
    cut: tuple[str, ...]
    fill: tuple[str, ...]
    design_speed_kmh: float | None = None
    authority: str | None = None
    geology: CriteriaMap | None = None
    zones: CriteriaMap | None = None
    adaptive: AdaptiveCriteria | None = None

    def __post_init__(self) -> None:
        """Require an explicit hard manifest and project-local identities."""
        if self.adaptive is not None and type(self.adaptive) is not AdaptiveCriteria:
            raise TypeError("Expected adaptive criteria controls")
        if self.rule.project_id != self.config.basis.ref.project_id or self.scenario.project_id != self.rule.project_id:
            raise ValueError("Foreign corridor criteria")
        for metrics, prefix in ((self.grades, "profile.grade"), (self.cut, "batter.cut"), (self.fill, "batter.fill")):
            if type(metrics) is not tuple or any(m not in (f"{prefix}.minimum", f"{prefix}.maximum") for m in metrics):
                raise ValueError(f"Invalid required metrics for {prefix}")
        if not (self.grades or self.cut or self.fill):
            raise ValueError("Empty corridor criteria manifest")

    def evaluate(self, geometry: AlignmentGeometry) -> CorridorCheck:
        """Recompute sections, classifications and effective limits without a cache.

        The check covers the sampled sections and inward limits of plan,
        profile, terrain, classification and criterion chainage partitions.
        An unresolved section or missing classification blocks ranking.
        """
        rows: list[StationCheck] = []
        issues: list[str] = []
        try:
            self._evaluate(geometry, rows, issues)
        except (ValueError, ArithmeticError) as exc:
            issues.append(str(exc))
        return CorridorCheck(geometry.profile.level_model, tuple(rows), tuple(issues))

    def _evaluate(self, geometry: AlignmentGeometry, rows: list[StationCheck], issues: list[str]) -> None:
        plan = self.plan_for(geometry)
        profile = geometry.profile
        if plan.start_m != 0 or plan.end_m != profile.plan_length_m:
            raise ValueError("Formation plan must cover the whole candidate")
        if plan.model.template.criteria != self.config.basis.ref:
            raise ValueError("Template criteria revision mismatch")
        scope = Scope(
            profile.alignment,
            self.scenario,
            plan.model.stage.entity_id,
            plan.model.operating_case.entity_id,
            plan.asset.value,
        )
        cuts = set(plan.split_stations_m)
        for _, condition in self.config.conditions:
            for cut in (condition.min_chainage_m, condition.max_chainage_m):
                if cut is not None and 0 < cut < plan.end_m:
                    cuts.add(float(cut))
        for mapping in (self.geology, self.zones):
            if mapping is not None:
                cuts.update(s for s in mapping.boundaries(geometry) if 0 < s < plan.end_m)
        samples = set(plan.sample_stations_m)
        for element in profile.elements:
            if isinstance(element, ParabolicCurve) and (peak := element.interior_extremum()) is not None:
                samples.add(peak.s_m)
        plan = replace(plan, split_stations_m=tuple(sorted(cuts)), sample_stations_m=tuple(sorted(samples)))
        if (
            self.adaptive
            and len(samples.union(formation_seams(geometry, self.terrain, plan))) > self.adaptive.max_stations
        ):
            raise ValueError("Adaptive criteria station budget exhausted by initial partition")
        reaches = resolve_reaches(geometry, self.terrain, plan)
        heights = {
            float(value)
            for _, condition in self.config.conditions
            for value in (condition.min_height_m, condition.max_height_m)
            if value is not None
        }
        extra = _height_samples(reaches, heights)
        if extra:
            if (
                self.adaptive
                and len(extra.union(samples, formation_seams(geometry, self.terrain, plan)))
                > self.adaptive.max_stations
            ):
                raise ValueError("Adaptive criteria station budget exhausted by height proposals")
            plan = replace(plan, sample_stations_m=tuple(sorted(samples | extra)))
            reaches = resolve_reaches(geometry, self.terrain, plan)
        if self.adaptive is not None:
            reaches = refine_criteria(geometry, self.terrain, plan, reaches, heights, self.adaptive)
        revision = recalculate(geometry, reaches, start_m=0, end_m=plan.end_m)
        if revision.volumes is None:
            issues.append("Incomplete formation quantities")
        probes = {p.ref: p for p in plan.model.probes}
        bindings = {r.ref: r.height_probe for r in plan.model.rules}
        for reach, assessment in zip(reaches, revision.assessments, strict=True):
            start, end = (reach.sections[i].request.location.s_m for i in (0, -1))
            interior = start + (end - start) / 2
            if not start < interior < end:
                raise ValueError("No representable interior station")
            # Inward limits use the open band's selectors. At an isolated
            # survey end neither inward row necessarily represents the point.
            exact = resolve_exact_station(geometry, self.terrain, plan, reach)
            observations = [
                (
                    item,
                    evaluation,
                    interior if item.request.location.s_m in (start, end) else item.request.location.s_m,
                )
                for item, evaluation in zip(reach.sections, assessment.evaluations, strict=True)
            ]
            for point in (exact, reach.sections[-1]) if end == plan.end_m else (exact,):
                trace = replace(point.trace_ref, entity_id=point.trace_ref.entity_id + "/point")
                at_point = evaluate_section(
                    geometry.project,
                    point.request,
                    point.terrain,
                    plan.model,
                    trace_ref=trace,
                    zones=plan.zones,
                    max_candidates=plan.max_candidates,
                )
                observations.append((replace(point, trace_ref=trace), at_point, point.request.location.s_m))
            for item, evaluation, selector in observations:
                section = evaluation.result
                station = section.request.location.s_m
                measured = measure_batters(section, plan.model.template)
                if measured.issues or len(section.sides) != 2:
                    issues.append(f"Unresolved section at {station}")
                    continue
                grade = evaluation.sample.grade_dz_ds
                grades = tuple(
                    Observation(profile.level_model, scope, f"profile.grade.{name}", "m/m", grade, grade)
                    for name in ("minimum", "maximum")
                )
                for side in section.sides:
                    selected = {bindings[r] for r in side.rules}
                    if len(selected) != 1:
                        issues.append(f"Ambiguous height probe at {station}")
                        continue
                    probe = probes[next(iter(selected))]
                    ground = probe_height(item, probe)
                    if ground is None or probe.reference != profile.level_model:
                        issues.append(f"Missing or stale height probe at {station}")
                        continue
                    height = abs(ground)
                    segments = tuple(s for s in measured.segments if s.side == side.side)
                    if not segments and (self.cut or self.fill):
                        issues.append(f"No measured batter at {station} on {side.side}")
                        continue
                    kinds: tuple[Literal["cut", "fill"] | None, ...] = tuple(
                        kind for kind in ("cut", "fill") if any(s.condition.value == kind for s in segments)
                    ) or (None,)
                    for kind in kinds:
                        if kind and ((kind == "cut" and ground <= 0) or (kind == "fill" and ground >= 0)):
                            issues.append(f"Height probe does not establish {kind} at {station} on {side.side}")
                            continue
                        local = replace(measured, segments=tuple(s for s in segments if s.condition.value == kind))
                        required = self.cut if kind == "cut" else self.fill if kind == "fill" else ()
                        if kind and (self.cut or self.fill) and not required:
                            issues.append(f"No mandatory {kind} batter metric at {station}")
                            continue
                        try:
                            approach = item.terrain.sample.query.approach
                            confirmed_rocks = (
                                self.geology.confirmed_at(geometry, selector, station, approach)
                                if self.geology
                                else (None,)
                            )
                            confirmed_zones = (
                                self.zones.confirmed_at(geometry, selector, station, approach)
                                if self.zones
                                else (None,)
                            )
                            rocks = self.geology.at(geometry, selector) if self.geology else (None,)
                            zones = self.zones.at(geometry, selector) if self.zones else (None,)
                        except ValueError as exc:
                            issues.append(f"Station {station} {side.side}: {exc}")
                            continue
                        for rock, zone in product(rocks, zones):
                            context = Context(
                                selector,
                                rock,
                                zone,
                                self.design_speed_kmh,
                                "left" if side.side == Side.LEFT else "right",
                                kind,
                                height,
                                self.authority,
                            )
                            try:
                                register = self.config.resolve(
                                    scope, self.as_of, context, required_metrics=self.grades + required
                                )
                                batch = local.observations(register, item.trace_ref)
                                result = register.assess((*grades, *batch.observations))
                                rows.append(
                                    StationCheck(
                                        station,
                                        item.terrain.sample.query.approach,
                                        context,
                                        section.request.terrain,
                                        result,
                                        rock in confirmed_rocks and zone in confirmed_zones,
                                    )
                                )
                            except ValueError as exc:
                                issues.append(f"Station {station} {side.side}: {exc}")
                                continue
