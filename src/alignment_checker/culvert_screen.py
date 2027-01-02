"""Optional known-flow crossing screen using Ryan Crossings and Ryan Culverts."""

from dataclasses import dataclass
from fractions import Fraction
from importlib.metadata import version
from math import isfinite

from culvert_solver import HydraulicResultStatus, solve_crossing_hydraulics
from ryan_crossings.classes.culvert import CrossingDefinition, ScenarioResult
from ryan_crossings.functions.culvert.adapter import build_solver_crossing

from alignment_checker._validation import finite_number, validate_identifier
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.criteria import Bound, Criterion, Severity
from alignment_checker.formation import AssetKind
from alignment_checker.waterways import CrossingKey


@dataclass(frozen=True, slots=True)
class DesignFlow:
    """One event and boundary case, with separate flow and tailwater sources."""

    crossing: CrossingKey
    case: RevisionRef
    event: RevisionRef
    source: RevisionRef
    discharge_m3_s: float
    tailwater_source: RevisionRef
    tailwater_rl_m: float
    datum: str
    requirements: tuple[Criterion, ...]


@dataclass(frozen=True, slots=True)
class CrossingLevels:
    """Fixed alignment and named RLs in metres, including the lowest overflow crest."""

    key: CrossingKey
    profile: RevisionRef
    formation: RevisionRef
    asset: AssetKind
    datum: str
    levels_m: tuple[tuple[str, float], ...]


@dataclass(frozen=True, slots=True)
class CulvertOption:
    """Revisioned solver input with inverts on the declared datum."""

    ref: RevisionRef
    datum: str
    crossing: CrossingKey
    definition: CrossingDefinition
    generated_for: CrossingLevels | None = None


@dataclass(frozen=True, slots=True)
class FreeboardCheck:
    """Actual freeboard and residual above the inclusive minimum, both in metres."""

    criterion: Criterion
    actual_m: Fraction | None
    margin_m: Fraction | None
    status: RuleStatus


@dataclass(frozen=True, slots=True)
class FlowResult:
    """Keep upstream level, warnings and original solve for independent assessment."""

    flow: DesignFlow
    result: ScenarioResult | None
    diagnostics: tuple[str, ...]
    checks: tuple[FreeboardCheck, ...]

    @property
    def status(self) -> RuleStatus:
        """A failed supported check controls even when other checks lack evidence."""
        return _status(tuple(c.status for c in self.checks))


def _status(states: tuple[RuleStatus, ...]) -> RuleStatus:
    if RuleStatus.FAIL in states:
        return RuleStatus.FAIL
    if states and all(s is RuleStatus.PASS for s in states):
        return RuleStatus.PASS
    return RuleStatus.UNVERIFIED


@dataclass(frozen=True, slots=True)
class OptionAssessment:
    """One option against every requested event on a shared crossing basis."""

    levels: CrossingLevels
    option: CulvertOption
    events: tuple[FlowResult, ...]
    culverts_version: str
    crossings_version: str

    @property
    def status(self) -> RuleStatus:
        """Require a supported pass on every event."""
        return _status(tuple(e.status for e in self.events))


def _solve(option: CulvertOption, flow: DesignFlow, levels: dict[str, float]) -> FlowResult:
    try:
        solution = solve_crossing_hydraulics(
            build_solver_crossing(option.definition), total_discharge=flow.discharge_m3_s, tailwater=flow.tailwater_rl_m
        )
    except (ValueError, ArithmeticError, RuntimeError) as exc:
        return FlowResult(flow, None, (f"{type(exc).__name__}: {exc}",), ())
    result = ScenarioResult(
        option.definition.name, flow.event.entity_id, solution, crossing_definition=option.definition
    )
    hw = solution.headwater_elevation
    issues = [*result.warning_codes, *result.applicability_codes]
    if solution.status is not HydraulicResultStatus.VALID:
        issues.append(solution.status.value)
    if not isfinite(hw):
        issues.append("NONFINITE_HEADWATER")
    if "overflow_crest" not in levels or hw >= levels["overflow_crest"]:
        issues.append("OVERFLOW_NOT_EXCLUDED")
    checks: list[FreeboardCheck] = []
    for rule in flow.requirements:
        level = levels.get(rule.metric.removesuffix(".headwater_freeboard"))
        actual = None if level is None or not isfinite(hw) else Fraction(level) - Fraction(hw)
        margin = None if actual is None else actual - Fraction(rule.limit)
        status = RuleStatus.UNVERIFIED
        if margin is not None and rule.source.approval is not None and not issues:
            status = RuleStatus.PASS if margin >= 0 else RuleStatus.FAIL
        checks.append(FreeboardCheck(rule, actual, margin, status))
    return FlowResult(flow, result, tuple(issues), tuple(checks))


def screen_culverts(
    levels: CrossingLevels, flows: tuple[DesignFlow, ...], options: tuple[CulvertOption, ...]
) -> tuple[OptionAssessment, ...]:
    """Solve the full supplied catalogue at one occurrence without ranking costs.

    Parameters
    ----------
    levels : CrossingLevels
        Fixed profile, formation and named controlling elevations on a common datum.
    flows : tuple of DesignFlow
        Complete project event inventory with positive flows, downstream RLs and
        applicable hard minima in metres. Supply resolved client rules for each case.
    options : tuple of CulvertOption
        Culvert-only alternatives at this site. No overflow or relief paths.

    Returns
    -------
    tuple of OptionAssessment
        All outcomes in input order. Missing levels, criteria, approval, warnings
        or potential overflow prevent a clean pass. Review before use as evidence.

    Raises
    ------
    ValueError
        Inconsistent scope, geometry, rule, discharge or revision inventory.
    """
    validate_identifier(levels.datum)
    key = levels.key
    refs = [key.graph, key.reach, key.alignment, levels.profile, levels.formation]
    if type(key.ordinal) is not int or key.ordinal < 0 or type(levels.asset) is not AssetKind:
        raise ValueError("Invalid crossing occurrence or asset")
    if any(type(v) is not tuple for v in (flows, options, levels.levels_m)) or not flows or not options:
        raise ValueError("Expected immutable inputs with events and alternatives")
    named: dict[str, float] = {}
    for name, value in levels.levels_m:
        validate_identifier(name)
        if name in named:
            raise ValueError("Repeated reference level")
        named[name] = finite_number(value, "reference level")
    if len({o.ref.entity_id for o in options}) != len(options) or len(
        {(f.event.entity_id, f.case.entity_id) for f in flows}
    ) != len(flows):
        raise ValueError("Repeated alternative or event")
    definitions: dict[RevisionRef, Criterion] = {}
    for flow in flows:
        if flow.crossing != key:
            raise ValueError("Flow crossing mismatch")
        refs.extend((flow.case, flow.event, flow.source, flow.tailwater_source))
        if flow.datum != levels.datum or finite_number(flow.discharge_m3_s, "flow") <= 0:
            raise ValueError("Expected positive design flow and matching datum")
        finite_number(flow.tailwater_rl_m, "tailwater RL")
        if type(flow.requirements) is not tuple or len({r.ref for r in flow.requirements}) != len(flow.requirements):
            raise ValueError("Invalid event rule inventory")
        for r in flow.requirements:
            refs.append(r.ref)
            if (
                r.asset != levels.asset.value
                or r.unit != "m"
                or r.direction is not Bound.MINIMUM
                or r.severity is not Severity.HARD
                or not r.metric.endswith(".headwater_freeboard")
                or definitions.setdefault(r.ref, r) != r
            ):
                raise ValueError("Incompatible or conflicting freeboard rule")
    for option in options:
        refs.append(option.ref)
        if option.generated_for is not None and option.generated_for != levels:
            raise ValueError("Stale generated crossing levels")
        if option.crossing != key:
            raise ValueError("Option crossing mismatch")
        if option.datum != levels.datum or option.definition.roadway is not None:
            raise ValueError("Expected a common datum and culvert-only geometry")
    if any(type(r) is not RevisionRef or r.project_id != key.graph.project_id for r in refs):
        raise ValueError("Mixed project or missing revision")
    versions = version("ryan-culverts"), version("ryan-crossings")
    return tuple(OptionAssessment(levels, o, tuple(_solve(o, f, named) for f in flows), *versions) for o in options)
