"""Apply a project event matrix to a single crossing option."""

from dataclasses import dataclass
from fractions import Fraction

from alignment_checker._validation import finite_number, validate_identifier
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.criteria import Bound, Criterion, Severity
from alignment_checker.culvert_screen import CrossingLevels, CulvertOption, DesignFlow, FlowResult, screen_culverts
from alignment_checker.formation import AssetKind, Coverage


@dataclass(frozen=True, slots=True)
class RequiredCase:
    """Resolved event and case with project rules and optional physical obstruction basis.

    An obstruction revision or roadway flow limit requires a reviewed
    external result. The steady culvert-only solver cannot supply either.
    """

    event: RevisionRef
    case: RevisionRef
    freeboard: tuple[Criterion, ...]
    obstruction: RevisionRef | None = None
    afflux: Criterion | None = None
    receptor: RevisionRef | None = None
    baseline_model: RevisionRef | None = None
    roadway_flow: Criterion | None = None


@dataclass(frozen=True, slots=True)
class PairedLevels:
    """Matched existing and proposed peak RLs at one pinned upstream receptor."""

    receptor: RevisionRef
    baseline_model: RevisionRef
    existing_m: float
    proposed_m: float


@dataclass(frozen=True, slots=True)
class ModelObservation:
    """External result scoped to full design and boundary inputs, on the site datum.

    The review covers proposed headwater, physical obstruction, road overflow
    and any paired receptor levels. Retain model and review artefacts outside
    this record. Missing review never qualifies an external result.
    """

    levels: CrossingLevels
    option: CulvertOption
    flow: DesignFlow
    obstruction: RevisionRef | None
    model: RevisionRef
    result: RevisionRef
    completed: bool
    qa_passed: bool
    coverage: Coverage
    datum: str
    headwater_m: float
    roadway_m3_s: float
    paired: PairedLevels | None = None


@dataclass(frozen=True, slots=True)
class HydraulicReview:
    """Independently retained approval for the precise model output and input case."""

    ref: RevisionRef
    approved: ModelObservation


@dataclass(frozen=True, slots=True)
class ModelCase:
    """Current model output and its separately retained review."""

    observation: ModelObservation
    review: HydraulicReview | None

    @property
    def option(self) -> CulvertOption:
        """Return the exact installation assessed."""
        return self.observation.option


@dataclass(frozen=True, slots=True)
class CaseCheck:
    """Positive or zero margin meets the inclusive threshold in the rule unit."""

    rule: Criterion
    measured: Fraction | None
    margin: Fraction | None
    status: RuleStatus


def _status(states: tuple[RuleStatus, ...]) -> RuleStatus:
    if RuleStatus.FAIL in states:
        return RuleStatus.FAIL
    return RuleStatus.PASS if states and all(s is RuleStatus.PASS for s in states) else RuleStatus.UNVERIFIED


@dataclass(frozen=True, slots=True)
class CaseResult:
    """Trace one required row, including missing evidence and solver diagnostics."""

    required: RequiredCase
    flow: DesignFlow | None
    hydraulic: FlowResult | ModelCase | None
    checks: tuple[CaseCheck, ...]
    issues: tuple[str, ...]

    @property
    def status(self) -> RuleStatus:
        """Keep known failures when another check lacks data."""
        result = _status(tuple(c.status for c in self.checks))
        if result is RuleStatus.PASS and self.issues:
            return RuleStatus.UNVERIFIED
        return result


@dataclass(frozen=True, slots=True)
class CaseAssessment:
    """Retain option and fixed geometry even if all evidence is absent."""

    levels: CrossingLevels
    option: CulvertOption
    rows: tuple[CaseResult, ...]

    @property
    def status(self) -> RuleStatus:
        """All declared events and cases are mandatory."""
        return _status(tuple(r.status for r in self.rows))


def _check(rule: Criterion, value: Fraction | None) -> CaseCheck:
    if value is None:
        return CaseCheck(rule, None, None, RuleStatus.UNVERIFIED)
    margin = value - Fraction(rule.limit) if rule.direction is Bound.MINIMUM else Fraction(rule.limit) - value
    status = RuleStatus.PASS if margin >= 0 else RuleStatus.FAIL
    return CaseCheck(rule, value, margin, status if rule.source.approval else RuleStatus.UNVERIFIED)


def _row(
    levels: CrossingLevels,
    option: CulvertOption,
    required: RequiredCase,
    flow: DesignFlow | None,
    external: ModelCase | None,
) -> CaseResult:
    if flow is None:
        return CaseResult(required, None, None, (), ("MISSING_FLOW",))
    if flow.requirements != required.freeboard or flow.crossing != levels.key or flow.datum != levels.datum:
        raise ValueError("Flow does not match site or mandatory requirements")
    if finite_number(flow.discharge_m3_s, "flow") <= 0:
        raise ValueError("Expected positive design flow")
    finite_number(flow.tailwater_rl_m, "tailwater")
    if external is None:
        if required.obstruction is not None or required.roadway_flow is not None or required.afflux is not None:
            return CaseResult(required, flow, None, (), ("EXTERNAL_MODEL_REQUIRED",))
        raw = screen_culverts(levels, (flow,), (option,))[0].events[0]
        checks = tuple(CaseCheck(c.criterion, c.actual_m, c.margin_m, c.status) for c in raw.checks)
        return CaseResult(required, flow, raw, checks, raw.diagnostics)
    if (
        external.observation.levels,
        external.option,
        external.observation.flow,
        external.observation.obstruction,
        external.observation.datum,
    ) != (
        levels,
        option,
        flow,
        required.obstruction,
        levels.datum,
    ):
        raise ValueError("Stale or mismatched model case")
    hw = finite_number(external.observation.headwater_m, "headwater")
    road = finite_number(external.observation.roadway_m3_s, "roadway flow")
    if not 0 <= road <= flow.discharge_m3_s:
        raise ValueError("Roadway flow outside steady crossing discharge")
    if external.review is None:
        return CaseResult(required, flow, external, (), ("MISSING_REVIEW",))
    obs = external.observation
    if external.review.approved != obs:
        return CaseResult(required, flow, external, (), ("STALE_REVIEW",))
    if obs.completed is not True or obs.qa_passed is not True or obs.coverage is not Coverage.COMPLETE:
        return CaseResult(required, flow, external, (), ("UNQUALIFIED_RESULT",))
    named = dict(levels.levels_m)
    results: list[CaseCheck] = []
    issues: list[str] = []
    crest = named.get("overflow_crest")
    if crest is None:
        issues.append("MISSING_CREST")
    elif road > 0 and hw < crest:
        raise ValueError("Roadway flow below the declared overflow crest")
    elif hw > crest and road == 0:
        issues.append("UNRESOLVED_SPILL")
    elif (hw >= crest or road > 0) and required.roadway_flow is None:
        issues.append("UNASSESSED_OVERFLOW")
    for rule in required.freeboard:
        z = named.get(rule.metric.removesuffix(".headwater_freeboard"))
        results.append(_check(rule, None if z is None else Fraction(z) - Fraction(hw)))
    if required.afflux is not None:
        pair = external.observation.paired
        if pair is not None and (pair.receptor, pair.baseline_model) != (required.receptor, required.baseline_model):
            raise ValueError("Mismatched afflux receptor or baseline")
        delta = (
            None
            if pair is None
            else Fraction(finite_number(pair.proposed_m, "proposed RL"))
            - Fraction(finite_number(pair.existing_m, "existing RL"))
        )
        results.append(_check(required.afflux, delta))
    if required.roadway_flow is not None:
        results.append(_check(required.roadway_flow, Fraction(road)))
    return CaseResult(required, flow, external, tuple(results), tuple(issues))


def assess_cases(
    levels: CrossingLevels,
    option: CulvertOption,
    required: tuple[RequiredCase, ...],
    flows: tuple[DesignFlow, ...],
    models: tuple[ModelCase, ...] = (),
) -> CaseAssessment:
    """Assess the independently declared inventory in order, retaining missing rows.

    Parameters
    ----------
    levels, option
        Fixed design and declared reference elevations.
    required
        Complete resolved mandatory case register. Each row needs freeboard
        criteria, plus any receptor afflux and road discharge limits.
    flows, models
        Design flows and any reviewed model results keyed to the same cases.

    Returns
    -------
    CaseAssessment
        Governing hard status with per-case checks and diagnostics.

    Raises
    ------
    ValueError
        Mixed projects, duplicate or stale evidence, or inconsistent criteria.
    """
    if any(type(v) is not tuple for v in (required, flows, models, levels.levels_m)) or not required:
        raise ValueError("Expected an immutable nonempty case register")
    validate_identifier(levels.datum)
    if type(levels.key.ordinal) is not int or levels.key.ordinal < 0 or type(levels.asset) is not AssetKind:
        raise ValueError("Invalid occurrence or asset")
    keys = {(r.event, r.case) for r in required}
    by_flow = {(f.event, f.case): f for f in flows}
    by_model = {(m.observation.flow.event, m.observation.flow.case): m for m in models}
    if (
        len({(r.event.entity_id, r.case.entity_id) for r in required}) != len(required)
        or len(by_flow) != len(flows)
        or len(by_model) != len(models)
        or not by_model.keys() <= by_flow.keys() <= keys
    ):
        raise ValueError("Duplicate or unexpected evidence or case")
    if (
        option.crossing != levels.key
        or (option.generated_for is not None and option.generated_for != levels)
        or option.datum != levels.datum
        or len(dict(levels.levels_m)) != len(levels.levels_m)
    ):
        raise ValueError("Conflicting site, datum or reference elevations")
    for name, z in levels.levels_m:
        validate_identifier(name)
        finite_number(z, name)
    refs = [levels.key.graph, levels.key.alignment, levels.key.reach, levels.profile, levels.formation, option.ref]
    rules: dict[RevisionRef, Criterion] = {}
    for r in required:
        refs.extend((r.event, r.case))
        if r.afflux is not None:
            if r.receptor is None or r.baseline_model is None:
                raise ValueError("Missing afflux receptor or baseline")
            refs.extend((r.receptor, r.baseline_model))
        elif r.receptor is not None or r.baseline_model is not None:
            raise ValueError("Receptor requires an afflux rule")
        if r.obstruction is not None:
            refs.append(r.obstruction)
        if type(r.freeboard) is not tuple or not r.freeboard or len({c.ref for c in r.freeboard}) != len(r.freeboard):
            raise ValueError("Expected distinct mandatory freeboard rules")
        for c in r.freeboard:
            if not c.metric.endswith(".headwater_freeboard") or c.unit != "m" or c.direction is not Bound.MINIMUM:
                raise ValueError("Invalid freeboard rule")
        for extra, metric, unit in ((r.afflux, "afflux", "m"), (r.roadway_flow, "roadway_discharge", "m3/s")):
            if extra is not None and (
                extra.metric != metric or extra.unit != unit or extra.direction is not Bound.MAXIMUM
            ):
                raise ValueError("Invalid maximum criterion")
        for c in (*r.freeboard, r.afflux, r.roadway_flow):
            if c is not None:
                if c.asset != levels.asset.value or c.severity is not Severity.HARD or rules.setdefault(c.ref, c) != c:
                    raise ValueError("Conflicting rule or scope")
                refs.append(c.ref)
    for f in flows:
        refs.extend((f.source, f.tailwater_source))
    for m in models:
        refs.extend((m.observation.model, m.observation.result))
        if m.review is not None:
            refs.append(m.review.ref)
        if m.observation.paired is not None:
            refs.extend((m.observation.paired.receptor, m.observation.paired.baseline_model))
    if any(type(ref) is not RevisionRef or ref.project_id != levels.key.graph.project_id for ref in refs):
        raise ValueError("Mixed project or missing evidence identity")
    return CaseAssessment(
        levels,
        option,
        tuple(
            _row(levels, option, r, by_flow.get((r.event, r.case)), by_model.get((r.event, r.case))) for r in required
        ),
    )
