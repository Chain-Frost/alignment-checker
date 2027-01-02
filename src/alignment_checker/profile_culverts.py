"""Reassess surveyed culvert alternatives for a revised road profile."""

from dataclasses import dataclass, replace
from hashlib import sha256
from json import dumps

from alignment_checker.contracts import RevisionRef
from alignment_checker.crossing_cases import CaseAssessment, ModelCase, RequiredCase, assess_cases
from alignment_checker.culvert_catalogue import Installation, StockItem, generate_installations
from alignment_checker.culvert_geometry import CulvertGeometry, SiteLevel, ToeInvertPolicy, derive_culvert_geometry
from alignment_checker.culvert_screen import DesignFlow
from alignment_checker.events import WitnessScope
from alignment_checker.formation import Coverage
from alignment_checker.pricing import RateBook
from alignment_checker.survey_daylight import SurveyMesh
from alignment_checker.vertical import ReferenceOffset, VerticalProfile
from alignment_checker.waterways import CrossingInventory, CrossingOccurrence


@dataclass(frozen=True, slots=True)
class ProfileCulvertSite:
    """Current candidate's geometry, catalogue and independently supplied events.

    `geometry_ref` identifies the site's inputs apart from the candidate
    profile. `formation` identifies the resolved formation and crossfall.
    Supplementary RLs must reference the derived profile-specific geometry.
    The supplied boundary evidence must apply to the stated candidate profile.
    """

    crossing: CrossingOccurrence
    profile: RevisionRef
    mesh: SurveyMesh
    geometry_ref: RevisionRef
    formation: RevisionRef
    road_reference: ReferenceOffset
    invert_policy: ToeInvertPolicy
    crossfall: float
    position_tolerance_m: float
    angle_tolerance_rad: float
    cases: tuple[RequiredCase, ...]
    flows: tuple[DesignFlow, ...]
    items: tuple[StockItem, ...]
    book: RateBook
    skew_ds_du: float = 0
    supplementary_levels: tuple[SiteLevel, ...] = ()
    models: tuple[ModelCase, ...] = ()


@dataclass(frozen=True, slots=True)
class ProfileCulvertOption:
    """Fresh installation quantities, cost and mandatory hydraulic checks."""

    installation: Installation
    assessment: CaseAssessment


@dataclass(frozen=True, slots=True)
class ProfileCulvertResult:
    """Evidence for one occurrence on the stated candidate profile."""

    crossing: CrossingOccurrence
    profile: RevisionRef
    geometry: CulvertGeometry | None
    options: tuple[ProfileCulvertOption, ...]
    issue: str | None


def profile_culvert_geometry_ref(site: RevisionRef, profile: RevisionRef) -> RevisionRef:
    """Bind a site input revision to one immutable candidate profile."""
    if site.project_id != profile.project_id:
        raise ValueError("Site and profile must belong to the same project")
    data = dumps((site.revision_id, profile.entity_id, profile.revision_id), separators=(",", ":"))
    return replace(site, revision_id=sha256(data.encode("utf-8")).hexdigest())


def _assess_site(scope: WitnessScope, inventory: CrossingInventory, site: ProfileCulvertSite) -> ProfileCulvertResult:
    ref = profile_culvert_geometry_ref(site.geometry_ref, site.profile)
    if any(level.geometry != ref for level in site.supplementary_levels):
        raise ValueError("Stale supplementary level for the candidate geometry")
    if any(model.observation.levels.profile != site.profile for model in site.models):
        raise ValueError("Stale hydraulic model for the candidate profile")
    try:
        geometry = derive_culvert_geometry(
            site.crossing,
            scope,
            site.mesh,
            inventory=inventory,
            ref=ref,
            formation=site.formation,
            skew_ds_du=site.skew_ds_du,
            crossfall=site.crossfall,
            road_reference=site.road_reference,
            invert_policy=site.invert_policy,
            position_tolerance_m=site.position_tolerance_m,
            angle_tolerance_rad=site.angle_tolerance_rad,
            supplementary_levels=site.supplementary_levels,
        )
    except (ValueError, ArithmeticError) as exc:
        if site.models:
            raise ValueError("Hydraulic models cannot be applied without current crossing geometry") from exc
        return ProfileCulvertResult(site.crossing, site.profile, None, (), str(exc))
    levels = geometry.to_crossing_levels()
    installations = generate_installations(
        levels,
        site.items,
        layout=ref,
        stage=geometry.stage,
        book=site.book,
        length_m=geometry.length_m,
        inlet_invert_m=geometry.inlet_invert_m,
        outlet_invert_m=geometry.outlet_invert_m,
    )
    by_option: dict[RevisionRef, list[ModelCase]] = {}
    for model in site.models:
        by_option.setdefault(model.option.ref, []).append(model)
    options = tuple(
        ProfileCulvertOption(
            install,
            assess_cases(levels, install.option, site.cases, site.flows, tuple(by_option.pop(install.option.ref, ()))),
        )
        for install in installations
    )
    if by_option:
        raise ValueError("Unused or stale hydraulic models for the candidate installations")
    return ProfileCulvertResult(site.crossing, site.profile, geometry, options, None)


def reassess_profile_culverts(
    previous: VerticalProfile,
    scope: WitnessScope,
    inventory: CrossingInventory,
    sites: tuple[ProfileCulvertSite, ...],
) -> tuple[ProfileCulvertResult, ...]:
    """Rebuild every registered culvert site on a newly revisioned profile.

    Parameters
    ----------
    previous, scope
        Previous profile and current plan/profile, terrain and resolved
        formation. Both profiles must use the same canonical domain and
        source component. The plan and drainage inventory are fixed inputs.
    inventory
        Complete crossing inventory for the current plan and formation stage.
    sites
        Exactly one candidate-specific request for each occurrence. Keep
        independently applicable boundary conditions and criteria with each site.

    Returns
    -------
    tuple of ProfileCulvertResult
        Site results in inventory order. Unsupported or uncovered geometry
        retains a diagnostic and withholds all installations at that site.

    Raises
    ------
    ValueError
        Missing sites, incomplete crossing inventory, changed profile basis
        or outdated site, level or hydraulic evidence.
    """
    current = scope.geometry.profile
    if (previous.alignment, previous.spatial_context, previous.plan_length_m, previous.vertical_datum) != (
        current.alignment,
        current.spatial_context,
        current.plan_length_m,
        current.vertical_datum,
    ) or (previous.kind, previous.component_id) != (current.kind, current.component_id):
        raise ValueError("Profile reassessment requires an unchanged canonical domain and subgrade component")
    prior_levels = {previous.level_model, *(mapping.level_model for mapping in previous.reference_offsets)}
    if current.level_model in prior_levels:
        raise ValueError("Reassessment requires a fresh candidate subgrade revision")
    if type(sites) is not tuple:
        raise ValueError("Expected an immutable site inventory")
    by_crossing = {site.crossing.key: site for site in sites}
    if (
        inventory.alignment != current.alignment
        or inventory.basis.stage != scope.model.stage
        or inventory.coverage is not Coverage.COMPLETE
        or len(by_crossing) != len(sites)
        or len(inventory.occurrences) != len(sites)
        or set(by_crossing) != {item.key for item in inventory.occurrences}
    ):
        raise ValueError("Exactly one site per occurrence in the complete current crossing inventory is required")
    if len({site.geometry_ref for site in sites}) != len(sites):
        raise ValueError("Site geometry revisions must be unique")
    for occurrence in inventory.occurrences:
        site = by_crossing[occurrence.key]
        if site.crossing != occurrence or site.profile != current.level_model:
            raise ValueError("Stale crossing occurrence or site profile")
        if site.road_reference.level_model in prior_levels:
            raise ValueError("Reassessment requires a fresh candidate finished-road revision")
    return tuple(_assess_site(scope, inventory, by_crossing[occurrence.key]) for occurrence in inventory.occurrences)
