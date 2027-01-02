"""Compare approved formation alternatives on a fixed corridor."""

from collections.abc import Callable
from dataclasses import dataclass, replace

from alignment_checker.assessment import Evidence, Scope, frontier
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.corridor_criteria import CorridorCheck, CorridorCriteria
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.sections import SectionModel
from alignment_checker.terrain_formation import FormationPlan


@dataclass(frozen=True, slots=True)
class FormationTrial:
    """Retain the exact plan, sampled criteria and effective evidence."""

    plan: FormationPlan
    check: CorridorCheck
    evidence: Evidence


@dataclass(frozen=True, slots=True)
class FormationSelection:
    """Expose every alternative and the verified, potentially tied shortlist."""

    trials: tuple[FormationTrial, ...]
    selected: tuple[RevisionRef, ...]


def select_formations(
    geometry: AlignmentGeometry,
    policy: CorridorCriteria,
    scope: Scope,
    catalogue: tuple[tuple[RevisionRef, SectionModel], ...],
    assess: Callable[[RevisionRef, AlignmentGeometry, FormationPlan], Evidence],
    *,
    footprint_rule: RevisionRef,
) -> FormationSelection:
    """Rebuild sampled criteria before requesting independent footprint and value checks.

    Parameters
    ----------
    geometry, policy, scope
        Candidate geometry, common criteria and complete comparison basis.
    catalogue
        Distinct candidate revisions paired with project-approved models
        bound to this geometry. Only the model varies between plans.
    assess
        Fresh assessment excluding the reserved corridor rule.
    footprint_rule
        Mandatory full extent check, distinct from sampled local criteria.

    Returns
    -------
    FormationSelection
        Nondominated passing alternatives and all exclusions.
    """
    refs = tuple(key for key, _ in catalogue)
    if not refs or len(set(refs)) != len(refs) or any(key.project_id != scope.basis.project_id for key in refs):
        raise ValueError("Expected distinct project alternatives")
    if footprint_rule == policy.rule or not {policy.rule, footprint_rule} <= set(scope.required):
        raise ValueError("Require independent criteria and footprint rules")
    base = policy.plan_for(geometry)
    trials: list[FormationTrial] = []
    for key, model in catalogue:
        if (
            model.stage,
            model.operating_case,
            model.assessment_policy,
            model.tolerance_policy,
            model.evaluator,
            model.template.criteria,
        ) != (
            base.model.stage,
            base.model.operating_case,
            base.model.assessment_policy,
            base.model.tolerance_policy,
            base.model.evaluator,
            base.model.template.criteria,
        ):
            raise ValueError("Formation comparison context differs")
        plan = replace(base, model=model)

        def fixed(_: AlignmentGeometry, bound: FormationPlan = plan) -> FormationPlan:
            return bound

        check = replace(policy, plan_for=fixed).evaluate(geometry)
        row = Evidence(key, scope.basis, (), ())
        if check.status is RuleStatus.PASS:
            row = assess(key, geometry, plan)
            if row.candidate != key:
                raise ValueError("Wrong formation candidate")
        effective = replace(row, checks=(*row.checks, (policy.rule, check.status)))
        trials.append(FormationTrial(plan, check, effective))
    return FormationSelection(tuple(trials), frontier(scope, tuple(t.evidence for t in trials)))
