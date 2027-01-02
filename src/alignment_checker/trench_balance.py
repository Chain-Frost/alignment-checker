"""Reconcile a buried culvert strip with gross road formation quantities."""

from dataclasses import dataclass
from fractions import Fraction as F
from math import pi

from alignment_checker.barrel_works import BarrelWorks, WorksGeometry, screen_barrel_works
from alignment_checker.barrel_works import _positive_integral as _positive  # pyright: ignore[reportPrivateUsage]
from alignment_checker.contracts import RevisionRef
from alignment_checker.culvert_catalogue import Installation
from alignment_checker.culvert_geometry import CulvertGeometry
from alignment_checker.materials import MaterialMeasure, MaterialRef, MaterialState
from alignment_checker.survey_volumes import GrossMeasures


@dataclass(frozen=True, slots=True)
class TrenchBalance:
    """Volumes in m³ for the exclusive strip, including barrel void displacement."""

    approval: RevisionRef
    works: BarrelWorks
    formation: GrossMeasures
    common_cut_m3: F
    additional_cut_m3: F
    displaced_m3: F
    bank_m3: F
    compacted_m3: F
    measures: tuple[MaterialMeasure, ...]


def reconcile_trench(
    site: CulvertGeometry,
    installation: Installation,
    works: WorksGeometry,
    *,
    formation: GrossMeasures,
    approval: RevisionRef,
    bank: MaterialRef,
    backfill: MaterialRef,
) -> TrenchBalance:
    """Replace overlapping gross quantities on a single approved rectangular strip.

    Parameters
    ----------
    site, installation, works
        Bound geometry. Existing ground and formation must be laterally
        uniform on the full trench width and supplied at identical breaks.
        The cover profile here represents the entire formation surface.
    formation
        Independent gross road control restricted to that strip.
    approval
        Review of source surfaces, ownership, containment and material classes.
    bank, backfill
        Single bank and compacted materials for the strip.

    Returns
    -------
    TrenchBalance
        Replacement bank and compacted demands. No haul or cost is inferred.
    """
    if type(approval) is not RevisionRef or any(
        r.project_id != site.ref.project_id for r in (approval, bank.revision, backfill.revision)
    ):
        raise ValueError("Mixed project or missing strip approval")
    if bank.revision == backfill.revision and bank != backfill:
        raise ValueError("Conflicting material revision")
    report = screen_barrel_works(site, installation, works)
    envelope, trench, surface = works.envelope, works.trench, works.cover
    gross = report.gross_trench_m3
    if (
        gross is None
        or trench is None
        or envelope is None
        or surface is None
        or report.cover.minimum_m is None
        or surface.start_m != 0
        or surface.end_m != site.length_m
        or report.cover.minimum_m < 0
    ):
        raise ValueError("Require fully buried barrels and complete strip profiles")
    if surface.source != site.profile or trench.source != site.terrain:
        raise ValueError("Use the pinned formation profile and terrain")
    width, length = F(trench.width_m), F(site.length_m)
    cut = fill = F(0)
    for ground, road in zip(trench.existing_surface, surface.segments, strict=True):
        if (ground.start_m, ground.end_m) != (road.start_m, road.end_m):
            raise ValueError("Ground and formation breaks must match")
        span = F(road.end_m) - F(road.start_m)
        a, b = F(ground.start_rl_m) - F(road.start_rl_m), F(ground.end_rl_m) - F(road.end_rl_m)
        cut += width * _positive(a, b, span)
        fill += width * _positive(-a, -b, span)
    if formation != GrossMeasures(width * length, cut, fill):
        raise ValueError("Formation controls do not reconcile to this strip")
    item = installation.item
    outer_width = F(item.span_mm, 1000) + 2 * F(envelope.wall_m)
    outer_height = F(item.rise_mm, 1000) + 2 * F(envelope.wall_m)
    displacement = item.count * length * outer_width * outer_height
    if item.shape == "pipe":
        displacement *= F(pi) / 4
    extra = gross - cut
    demand = fill + extra - displacement
    if extra < 0 or demand < 0:
        raise ValueError("Inconsistent strip ownership or displacement")
    amounts: list[MaterialMeasure] = []
    for material, state, amount in ((bank, MaterialState.BANK, gross), (backfill, MaterialState.COMPACTED, demand)):
        if amount:
            if float(amount) == 0:
                raise ValueError("Material volume underflow")
            amounts.append(MaterialMeasure(material, state, approval, volume_m3=float(amount)))
    return TrenchBalance(approval, report, formation, cut, extra, displacement, gross, demand, tuple(amounts))
