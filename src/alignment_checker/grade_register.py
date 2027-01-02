"""Apply project-approved signed grade criteria to fixed-plan alternatives."""

from collections.abc import Callable
from dataclasses import dataclass, replace

from alignment_checker.assessment import Evidence, Interval, Objective, Scan, Scope
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.criteria import Observation, Severity
from alignment_checker.profile_search import ProfileLimits, search_profiles
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.register import ProfileObservations, ProjectRegister, RegisterResult
from alignment_checker.vertical import VerticalProfile

MINIMUM_GRADE = "profile.grade.minimum"
MAXIMUM_GRADE = "profile.grade.maximum"
GRADE_UNIT = "m/m"


@dataclass(frozen=True, slots=True)
class GradeSearch:
    """Keep the comparison and the register results for geometry-screened candidates."""

    scan: Scan
    grades: tuple[tuple[RevisionRef, RegisterResult], ...]


def assess_profile_grade(
    profile: VerticalProfile,
    register: ProjectRegister,
    *,
    additional_observations: ProfileObservations | None = None,
) -> RegisterResult:
    """Assess both exact extrema of the full signed source-plane grade.

    Grades are fractional dz/ds in the canonical direction. Affine grade on
    each element makes the envelope exact from its endpoints, including
    both sides of each join. The register subject is the fixed alignment
    revision. Its project scope must resolve the source reference/component
    and full domain. The grade evidence revision identifies the candidate
    level model. Additional observations must measure other metrics for the
    same scope and candidate.
    """
    if profile.alignment != register.scope.subject:
        raise ValueError("Grade register subject must match the profile alignment revision")
    extra: tuple[Observation, ...] = ()
    if additional_observations is not None:
        if type(additional_observations) is not ProfileObservations:
            raise TypeError("Expected revision-bound profile observations")
        if (
            additional_observations.level_model == profile.level_model
            and additional_observations.basis == register.basis.ref
        ):
            extra = additional_observations.observations
    if any(o.scope != register.scope or o.metric in (MINIMUM_GRADE, MAXIMUM_GRADE) for o in extra):
        raise ValueError("Additional observations must share the register scope and cannot replace grade")
    low, high = profile.grade_bounds()
    return register.assess(
        (
            Observation(profile.level_model, register.scope, MINIMUM_GRADE, GRADE_UNIT, low, low),
            Observation(profile.level_model, register.scope, MAXIMUM_GRADE, GRADE_UNIT, high, high),
            *extra,
        )
    )


def search_registered_profiles(
    baseline: AlignmentGeometry,
    alternatives: tuple[VerticalProfile, ...],
    limits: ProfileLimits,
    register: ProjectRegister,
    scope: Scope,
    assess: Callable[[AlignmentGeometry], Evidence],
    *,
    budget: int,
    penalty_objective: Objective | None = None,
    additional_observations: Callable[[AlignmentGeometry], ProfileObservations] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> GradeSearch:
    """Compare editable profiles with independent grade and downstream evidence.

    Parameters
    ----------
    baseline, alternatives, limits
        Fixed-plan catalogue and independent source geometry limits as in
        `search_profiles`. Every applicable register hard rule also controls
        eligibility.
    register : ProjectRegister
        Approved rules in the fixed alignment scope. This adapter measures
        only minimum and maximum signed grade (m/m).
    scope : Scope
        Comparison basis pinning the register, engineering checks and
        valuation. Include every applicable hard register rule revision.
    assess : callable
        Return fresh evidence for the remaining checks and objective intervals
        from the supplied geometry. Omit the register's checks and optional
        preference objective from callback results.
    budget, cancelled
        Candidate budget and cancellation hook as in `search_profiles`.
    penalty_objective : Objective, optional
        When supplied, minimise the register's weighted preference penalty as
        the last objective. Use the unit specified by the project's weights.
    additional_observations : callable, optional
        Recompute other register evidence from the candidate geometry after
        the hard grade check. Return ProfileObservations with the source
        level revision. Stale batches supply no evidence.

    Returns
    -------
    GradeSearch
        Candidate scan and detailed register results for profiles passing the
        legacy geometry screen. Register failures skip downstream assessment.
    """
    if baseline.profile.alignment != register.scope.subject:
        raise ValueError("Grade register subject must match the baseline alignment revision")
    hard = tuple(
        rule for rule in register.basis.rules if rule.asset == register.scope.asset and rule.severity is Severity.HARD
    )
    if limits.rule in {rule.ref for rule in hard} or any(rule.ref not in scope.required for rule in hard):
        raise ValueError("Comparison scope must include distinct applicable register hard rules")
    register.extrema_bounds("profile.grade", GRADE_UNIT)
    if penalty_objective is not None and (
        penalty_objective.maximise or scope.objectives[-1] != penalty_objective or not register.weights
    ):
        raise ValueError("Require a weighted preference and a final minimisation objective")

    grades: list[tuple[RevisionRef, RegisterResult]] = []

    def verify(geometry: AlignmentGeometry) -> Evidence:
        ref = geometry.profile.level_model
        result = assess_profile_grade(geometry.profile, register)
        if additional_observations is not None and not any(
            item.rule.severity is Severity.HARD and item.effective.status is RuleStatus.FAIL
            for item in result.report.results
        ):
            result = assess_profile_grade(
                geometry.profile, register, additional_observations=additional_observations(geometry)
            )
        grades.append((ref, result))
        checks = tuple(
            (item.rule.ref, item.effective.status)
            for item in result.report.results
            if item.rule.severity is Severity.HARD and item.rule.asset == register.scope.asset
        )
        if not result.eligible:
            return Evidence(ref, scope.basis, checks, ())
        evidence = assess(geometry)
        if type(evidence) is not Evidence or type(evidence.checks) is not tuple or type(evidence.values) is not tuple:
            raise TypeError("Expected immutable downstream evidence")
        values = evidence.values
        penalty = result.penalty
        if penalty_objective is not None:
            if values and tuple(value.objective for value in values) != scope.objectives[:-1]:
                raise ValueError("Downstream objective order, direction or units differ")
            if penalty is None:
                values = ()
            elif values or len(scope.objectives) == 1:
                values = (*values, Interval(penalty_objective, penalty, penalty))
        return replace(evidence, checks=(*checks, *evidence.checks), values=values)

    scan = search_profiles(baseline, alternatives, limits, scope, verify, budget=budget, cancelled=cancelled)
    return GradeSearch(scan, tuple(grades))
