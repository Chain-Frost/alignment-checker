"""Screen local plan/profile candidates against complete ordered culvert catalogues."""

from collections.abc import Callable
from dataclasses import dataclass, replace

from alignment_checker.assessment import Evidence, Scope
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.criteria import Criterion
from alignment_checker.culvert_screen import (
    CrossingLevels,
    CulvertOption,
    DesignFlow,
    OptionAssessment,
    screen_culverts,
)
from alignment_checker.geometry import Approach, ReferenceKind
from alignment_checker.joint_local import JointLocalControls, JointLocalSearch, search_joint_local
from alignment_checker.local_plan import LocalPlanOption, LocalPlanProblem, LocalPlanTrial
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.waterways import CrossingKey

type _Manifest = tuple[tuple[CrossingKey, tuple[DesignFlow, ...]], ...]


@dataclass(frozen=True, slots=True)
class HydraulicSite:
    """Resolved station, current levels, complete design cases and ordered alternatives."""

    station_m: float
    levels: CrossingLevels
    flows: tuple[DesignFlow, ...]
    options: tuple[CulvertOption, ...]


@dataclass(frozen=True, slots=True)
class HydraulicInventory:
    """Approved occurrence, ordered design flows and mandatory checks paired with candidate inputs."""

    basis: RevisionRef
    required: _Manifest
    sites: tuple[HydraulicSite, ...]


@dataclass(frozen=True, slots=True)
class HydraulicTrial:
    """Retain all solved options, including failures and incomplete cases."""

    profile: RevisionRef
    outcomes: tuple[tuple[OptionAssessment, ...], ...]
    status: RuleStatus


@dataclass(frozen=True, slots=True)
class HydraulicSearch:
    """Joint optimisation evidence with the additional hydraulic screening record."""

    search: JointLocalSearch
    trials: tuple[HydraulicTrial, ...]


def _screen(
    geometry: AlignmentGeometry,
    inventory: HydraulicInventory | None,
    basis: RevisionRef,
    criteria: dict[RevisionRef, Criterion],
    manifests: dict[RevisionRef, _Manifest],
) -> HydraulicTrial:
    profile = geometry.profile
    if inventory is None or not inventory.required:
        return HydraulicTrial(profile.level_model, (), RuleStatus.UNVERIFIED)
    if inventory.basis != basis:
        raise ValueError("Stale hydraulic comparison basis")
    if type(inventory.required) is not tuple or any(
        type(pair) is not tuple or len(pair) != 2 or type(pair[1]) is not tuple for pair in inventory.required
    ):
        raise ValueError("Expected an immutable hydraulic manifest")
    if manifests.setdefault(profile.alignment, inventory.required) != inventory.required:
        raise ValueError("Hydraulic manifest changed between profiles on the same plan")
    required = dict(inventory.required)
    sites = {site.levels.key: site for site in inventory.sites}
    duplicate = len(required) != len(inventory.required) or len(sites) != len(inventory.sites)
    if duplicate or required.keys() != sites.keys():
        raise ValueError("Missing, duplicate or extra crossing")
    outcomes: list[tuple[OptionAssessment, ...]] = []
    status = RuleStatus.PASS
    for key, events in inventory.required:
        site = sites[key]
        levels = site.levels
        if (
            key.alignment != profile.alignment
            or levels.profile != profile.level_model
            or levels.datum != profile.vertical_datum
            or profile.kind is not ReferenceKind.SUBGRADE
            or not 0 < site.station_m < profile.plan_length_m
        ):
            raise ValueError("Stale crossing or incompatible profile")
        z = profile.evaluate(site.station_m, Approach.FROM_HIGHER_S).elevation_m
        other = profile.evaluate(site.station_m, Approach.FROM_LOWER_S).elevation_m
        if z != other or dict(levels.levels_m).get("subgrade") != z:
            raise ValueError("Inconsistent crossing subgrade")
        if not events or events != site.flows:
            raise ValueError("Incomplete hydraulic event inventory")
        if any(option.generated_for != levels for option in site.options):
            raise ValueError("Each joint search option must be bound to the current crossing levels")
        for event in events:
            for rule in event.requirements:
                if criteria.setdefault(rule.ref, rule) != rule:
                    raise ValueError(f"Conflicting hydraulic criterion for revision {rule.ref}")
        rows = screen_culverts(levels, site.flows, site.options)
        outcomes.append(rows)
        if all(row.status is RuleStatus.FAIL for row in rows):
            status = RuleStatus.FAIL
        elif status is RuleStatus.PASS and not any(row.status is RuleStatus.PASS for row in rows):
            status = RuleStatus.UNVERIFIED
    return HydraulicTrial(profile.level_model, tuple(outcomes), status)


def search_hydraulic_corridors(
    problem: LocalPlanProblem,
    options: tuple[LocalPlanOption, ...],
    scope: Scope,
    bind: Callable[[LocalPlanTrial], JointLocalControls | None],
    resolve: Callable[[AlignmentGeometry], HydraulicInventory | None],
    assess: Callable[[AlignmentGeometry, tuple[OptionAssessment, ...]], Evidence],
    *,
    plan_rule: RevisionRef,
    profile_rule: RevisionRef,
    footprint_rule: RevisionRef,
    hydraulic_rule: RevisionRef,
    plan_budget: int,
    profile_budget: int,
) -> HydraulicSearch:
    """Refresh event hydraulics before independent footprint assessment and valuation.

    Parameters
    ----------
    problem, options, scope, bind
        Joint search inputs with candidate-specific profile rebinding.
    resolve
        Rebuild the complete crossing inventory and project-ordered options
        on each candidate. Return None for unknown spatial coverage.
    assess
        Evaluate remaining rules and objectives using the first verified
        option at every site in manifest order. Hydraulic evidence is reserved.
    plan_rule, profile_rule, footprint_rule, hydraulic_rule
        Distinct mandatory gates on the same comparison basis.
    plan_budget, profile_budget
        Global positive attempted plan and profile limits.

    Returns
    -------
    HydraulicSearch
        Only independently eligible rows can appear on the frontier.
    """
    if hydraulic_rule not in scope.required or hydraulic_rule in (plan_rule, profile_rule, footprint_rule):
        raise ValueError("Require a distinct hydraulic rule")
    trials: list[HydraulicTrial] = []
    criteria: dict[RevisionRef, Criterion] = {}
    manifests: dict[RevisionRef, _Manifest] = {}

    def evaluate(geometry: AlignmentGeometry) -> Evidence:
        trial = _screen(geometry, resolve(geometry), scope.basis, criteria, manifests)
        trials.append(trial)
        result = Evidence(trial.profile, scope.basis, (), ())
        if trial.status is RuleStatus.PASS:
            choices = tuple(next(r for r in rows if r.status is RuleStatus.PASS) for rows in trial.outcomes)
            result = assess(geometry, choices)
        return replace(result, checks=(*result.checks, (hydraulic_rule, trial.status)))

    search = search_joint_local(
        problem,
        options,
        scope,
        bind,
        evaluate,
        plan_rule=plan_rule,
        profile_rule=profile_rule,
        footprint_rule=footprint_rule,
        plan_budget=plan_budget,
        profile_budget=profile_budget,
    )
    return HydraulicSearch(search, tuple(trials))
