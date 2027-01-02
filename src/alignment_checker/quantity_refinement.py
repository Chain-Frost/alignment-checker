"""Adapt longitudinal section spacing using separate physical volume indicators."""

from dataclasses import dataclass, replace
from itertools import pairwise

from alignment_checker._validation import finite_number
from alignment_checker.earthworks import QuantityKey
from alignment_checker.incremental import CorridorRevision, recalculate
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.review import Terrain
from alignment_checker.terrain_formation import FormationPlan, formation_seams, resolve_reaches


@dataclass(frozen=True, slots=True)
class PanelChange:
    """Largest absolute change across distinct material, state, condition and layer keys."""

    start_m: float
    end_m: float
    midpoint_m: float
    change_m3: float
    accepted: bool


@dataclass(frozen=True, slots=True)
class Refinement:
    """Withhold the final corridor when any panel lacks evidence or exceeds the budget."""

    stations_m: tuple[float, ...]
    history: tuple[PanelChange, ...]
    result: CorridorRevision | None
    issue: str | None


def _volumes(revision: CorridorRevision) -> dict[QuantityKey, float]:
    if revision.volumes is None:
        raise ValueError("Incomplete formation quantities")
    return {v.key: finite_number(v.volume_m3, "volume") for v in revision.volumes}


def refine_quantities(
    geometry: AlignmentGeometry,
    terrain: Terrain,
    plan: FormationPlan,
    *,
    tolerance_m3: float,
    max_stations: int,
    max_spacing_m: float,
) -> Refinement:
    """Compare end-area volumes before and after sampling each panel midpoint.

    Parameters
    ----------
    geometry, terrain, plan
        Current geometry and approved survey, formation and sampling controls.
    tolerance_m3
        Maximum summed absolute change indicator per quantity key, distributed
        in proportion to panel length. This is not a bound on integration error.
    max_stations, max_spacing_m
        Unique station budget and maximum accepted panel length in metres.

    Returns
    -------
    Refinement
        Probe history and a fresh complete calculation only on convergence.
    """
    tolerance = finite_number(tolerance_m3, "volume tolerance")
    spacing = finite_number(max_spacing_m, "panel spacing")
    if tolerance < 0 or spacing <= 0 or type(max_stations) is not int or max_stations < 2:
        raise ValueError("Invalid refinement controls")
    stations = set(formation_seams(geometry, terrain, plan)) | set(plan.sample_stations_m)
    history: list[PanelChange] = []
    length = plan.end_m - plan.start_m

    def calculate(current: FormationPlan) -> CorridorRevision:
        reaches = resolve_reaches(geometry, terrain, current)
        return recalculate(geometry, reaches, start_m=current.start_m, end_m=current.end_m)

    pending = list(pairwise(sorted(stations, reverse=True)))
    try:
        while pending:
            end, start = pending.pop()
            if len(stations) >= max_stations:
                raise ValueError("Station budget exhausted")
            mid = start + (end - start) / 2
            if not start < mid < end:
                raise ValueError("No representable midpoint")
            stations.add(mid)
            panel = replace(plan, start_m=start, end_m=end, sample_stations_m=(), split_stations_m=())
            coarse = _volumes(calculate(panel))
            fine = _volumes(calculate(replace(panel, sample_stations_m=(mid,))))
            changes = (abs(coarse.get(k, 0.0) - fine.get(k, 0.0)) for k in coarse.keys() | fine.keys())
            change = max(changes, default=0.0)
            accepted = end - start <= spacing and change <= tolerance * ((end - start) / length)
            history.append(PanelChange(start, end, mid, change, accepted))
            if not accepted:
                pending.extend(((end, mid), (mid, start)))
        result = calculate(replace(plan, sample_stations_m=tuple(sorted(stations))))
        _volumes(result)
    except (ValueError, ArithmeticError) as exc:
        return Refinement(tuple(sorted(stations)), tuple(history), None, str(exc))
    return Refinement(tuple(sorted(stations)), tuple(history), result, None)
