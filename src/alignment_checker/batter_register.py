"""Measure project batter ratio evidence from resolved transverse sections."""

from dataclasses import dataclass
from math import isfinite

from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.criteria import Observation
from alignment_checker.formation import (
    ComponentOperator,
    Coverage,
    HeightCondition,
    SectionPoint,
    SectionResult,
    Side,
    TemplateRevision,
)
from alignment_checker.register import ProfileObservations, ProjectRegister, RegisterResult

BATTER_RATIO_UNIT = "H:V"


@dataclass(frozen=True, slots=True)
class BatterSegment:
    """Locate a measured straight batter segment using resolved offsets and levels.

    The section supplies the canonical station, frame and selected treatment
    references. An outward rise is classified as cut orientation and an
    outward fall as fill orientation.
    """

    side: Side
    component_slot: str
    start: SectionPoint
    end: SectionPoint
    condition: HeightCondition
    ratio_hv: float


@dataclass(frozen=True, slots=True)
class BatterIssue:
    """Identify a section, side or component with incomplete ratio evidence."""

    reason: str
    side: Side | None = None
    component_slot: str | None = None


@dataclass(frozen=True, slots=True)
class BatterMeasurements:
    """Retain the exact resolved section and its measured batter segments."""

    section: SectionResult
    criteria: RevisionRef
    segments: tuple[BatterSegment, ...]
    issues: tuple[BatterIssue, ...]

    def range_hv(self, condition: HeightCondition) -> tuple[float, float] | None:
        """Return actual sampled-section extrema when evidence is complete."""
        if condition not in (HeightCondition.CUT, HeightCondition.FILL):
            raise ValueError("Batter ratio requires cut or fill orientation")
        values = [segment.ratio_hv for segment in self.segments if segment.condition is condition]
        if self.issues or not values:
            return None
        return min(values), max(values)

    def observations(self, register: ProjectRegister, evidence: RevisionRef) -> ProfileObservations:
        """Bind each supported extremum as an exact H:V scalar observation.

        The caller must pin the exact section, template and measurement method
        in the evidence revision, and resolve the scenario's spatial and
        reference-level applicability before binding the observations.
        """
        if self.criteria != register.basis.ref:
            raise ValueError("Template and register must share the same criteria revision")
        scope = register.scope
        request = self.section.request
        if (
            scope.subject != request.location.alignment
            or evidence.project_id != scope.subject.project_id
            or scope.asset != request.asset.value
            or scope.stage != request.stage.entity_id
            or scope.case != request.operating_case.entity_id
        ):
            raise ValueError("Batter evidence and criteria scope must share alignment, asset, stage and operating case")
        result: list[Observation] = []
        for condition in (HeightCondition.CUT, HeightCondition.FILL):
            limits = self.range_hv(condition)
            if limits is not None:
                for name, value in zip(("minimum", "maximum"), limits, strict=True):
                    result.append(
                        Observation(evidence, scope, f"batter.{condition}.{name}", BATTER_RATIO_UNIT, value, value)
                    )
        return ProfileObservations(request.reference_level, self.criteria, tuple(result))


def measure_batters(section: SectionResult, template: TemplateRevision) -> BatterMeasurements:
    """Measure H:V over each actual batter segment retained to first daylight.

    Parameters
    ----------
    section : SectionResult
        Resolved transverse section. A complete passing section must have
        contiguous outward breaklines through selected daylight on both sides.
    template : TemplateRevision
        Exact template that supplies the operator for each component slot.

    Returns
    -------
    BatterMeasurements
        Located finite ratios and diagnostics. Horizontal, collapsed or
        unrepresentable batter geometry withholds aggregate observations.
        The sampled section provides no longitudinal coverage.

    Raises
    ------
    ValueError
        The template revision or asset does not match the resolved request.
    """
    request = section.request
    if template.ref != request.template or request.asset not in template.assets:
        raise ValueError("Batter measurement requires the exact applicable section template")

    operators = {placement.slot: placement.component.operator for placement in template.components}
    segments: list[BatterSegment] = []
    issues: list[BatterIssue] = []
    if section.status is not RuleStatus.PASS or section.evidence.coverage is not Coverage.COMPLETE:
        issues.append(BatterIssue("incomplete_section"))

    for side in section.sides:
        selected = next((hit.point for hit in side.daylight_candidates if hit.ref == side.daylight_selected), None)
        if side.evidence.coverage is not Coverage.COMPLETE or selected is None or not side.breaklines:
            issues.append(BatterIssue("unresolved_daylight", side.side))
            continue
        sign = 1 if side.side is Side.LEFT else -1
        cursor = side.breaklines[0].points[0]
        if cursor.u_m != 0 or side.breaklines[-1].points[-1] != selected:
            issues.append(BatterIssue("unbounded_breaklines", side.side))
            continue
        for line in side.breaklines:
            operator = operators.get(line.component_slot)
            if operator is None or line.points[0] != cursor:
                issues.append(BatterIssue("unresolved_breakline", side.side, line.component_slot))
            cursor = line.points[-1]
            for start, end in zip(line.points, line.points[1:], strict=False):
                run = sign * (end.u_m - start.u_m)
                if not isfinite(run) or run <= 0:
                    issues.append(BatterIssue("invalid_outward_run", side.side, line.component_slot))
                    continue
                if operator is not ComponentOperator.BATTER:
                    continue
                rise = end.z_m - start.z_m
                ratio = run / abs(rise) if isfinite(rise) and rise != 0 else 0.0
                if not isfinite(ratio) or ratio <= 0:
                    issues.append(BatterIssue("unrepresentable_batter_ratio", side.side, line.component_slot))
                    continue
                condition = HeightCondition.CUT if rise > 0 else HeightCondition.FILL
                segments.append(BatterSegment(side.side, line.component_slot, start, end, condition, ratio))
    return BatterMeasurements(section, template.criteria, tuple(segments), tuple(issues))


def assess_batter_register(
    register: ProjectRegister, section: SectionResult, template: TemplateRevision, *, evidence: RevisionRef
) -> RegisterResult:
    """Recheck the full register with independently measured sectional ratios.

    Use the measurements' observations directly when the register also needs
    other kinds of evidence. This shortcut supplies only the batter metrics.
    """
    observations = profile_batter_observations(register, section, template, evidence=evidence)
    return register.assess(observations.observations)


def profile_batter_observations(
    register: ProjectRegister, section: SectionResult, template: TemplateRevision, *, evidence: RevisionRef
) -> ProfileObservations:
    """Bind measured ratios to the resolved section's source level revision."""
    return measure_batters(section, template).observations(register, evidence)
