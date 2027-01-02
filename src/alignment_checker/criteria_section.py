"""Resolve conditional criteria and measure one side of a transverse section."""

from dataclasses import replace
from datetime import date

from alignment_checker.batter_register import measure_batters
from alignment_checker.conditional_register import CriteriaConfig
from alignment_checker.conditions import Context
from alignment_checker.contracts import RevisionRef
from alignment_checker.criteria import Scope
from alignment_checker.formation import SectionResult, TemplateRevision
from alignment_checker.register import ProfileObservations, RegisterResult


def assess_batter_side(
    config: CriteriaConfig,
    scope: Scope,
    as_of: date,
    context: Context,
    section: SectionResult,
    template: TemplateRevision,
    *,
    evidence: RevisionRef,
    required_metrics: tuple[str, ...],
    additional: ProfileObservations | None = None,
) -> RegisterResult:
    """Bind a local register to the actual section station and selected side.

    Parameters
    ----------
    config, scope, as_of
        Project inventory, pinned evaluation domain and departure date.
    context : Context
        Supply the side and resolved site conditions including any required
        height probe evidence. The station comes from the section.
    section, template
        Resolved geometry and its exact template revision.
    evidence : RevisionRef
        Identity of the side-specific measurement.
    required_metrics : tuple of str
        Independently required hard metrics including a batter extremum for
        exactly one orientation. Check both orientations separately on mixed sides.

    additional : ProfileObservations, optional
        Non-batter evidence for this candidate, basis and scope. Stale
        batches cannot supply missing observations.

    Returns
    -------
    RegisterResult
        Assessment of the selected side. Missing orientations
        cannot borrow evidence from the opposite side.
    """
    if context.side is None:
        raise ValueError("A section side is required")
    station = section.request.location.s_m
    if context.chainage_m is not None and context.chainage_m != station:
        raise ValueError("Context chainage differs from section station")
    # Establish the requested orientation independently of optional site evidence.
    cut = any(metric in ("batter.cut.minimum", "batter.cut.maximum") for metric in required_metrics)
    fill = any(metric in ("batter.fill.minimum", "batter.fill.maximum") for metric in required_metrics)
    if cut == fill:
        raise ValueError("Require hard batter extrema for exactly one orientation")
    if context.earthwork is not None and context.earthwork != ("cut" if cut else "fill"):
        raise ValueError("Earthwork conflicts with the required batter orientation")
    local = replace(context, chainage_m=station, earthwork="cut" if cut else "fill")
    register = config.resolve(scope, as_of, local, required_metrics=required_metrics)
    measured = measure_batters(section, template)
    selected = replace(
        measured,
        segments=tuple(
            s for s in measured.segments if s.side.value == local.side and s.condition.value == local.earthwork
        ),
    )
    batch = selected.observations(register, evidence)
    observations = batch.observations
    if additional is not None:
        if type(additional) is not ProfileObservations:
            raise TypeError("Expected revision-bound profile observations")
        if any(o.metric.startswith("batter.") or o.scope != scope for o in additional.observations):
            raise ValueError("Supplementary evidence cannot supply batters or another scope")
        if additional.level_model == batch.level_model and additional.basis == batch.basis:
            observations += additional.observations
    return register.assess(observations)
