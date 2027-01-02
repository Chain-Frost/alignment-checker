"""Refine sampled corridor criteria using actual intermediate raster sections."""

from bisect import bisect_left, bisect_right
from dataclasses import dataclass, replace
from itertools import pairwise

from alignment_checker._validation import finite_number
from alignment_checker.corridor import SectionInput
from alignment_checker.geometry import Approach
from alignment_checker.incremental import ReachInput
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.review import Terrain
from alignment_checker.sections import (
    HeightProbe,
    _lerp,  # pyright: ignore[reportPrivateUsage]
)
from alignment_checker.terrain_formation import (
    FormationPlan,
    _section,  # pyright: ignore[reportPrivateUsage]
    resolve_reaches,
)


@dataclass(frozen=True, slots=True, kw_only=True)
class AdaptiveCriteria:
    """Project-selected controls for longitudinal midpoint screening.

    Parameters
    ----------
    max_station_spacing_m : float
        Maximum spacing between retained sections, in horizontal ground metres.
    interpolation_tolerance_m : float
        Maximum permitted midpoint deviation from linear ground elevation or
        signed probe height, in vertical metres.
    max_stations : int
        Maximum distinct chainages, including original and added sections.
        One-sided sections at a shared chainage count once.
    max_depth : int
        Maximum interval bisections beyond the first midpoint check, counted
        separately for each interval between consecutive original stations.
    """

    max_station_spacing_m: float
    interpolation_tolerance_m: float
    max_stations: int
    max_depth: int

    def __post_init__(self) -> None:
        """Require explicit finite scales and bounded station and depth counts."""
        spacing = finite_number(self.max_station_spacing_m, "max_station_spacing_m")
        tolerance = finite_number(self.interpolation_tolerance_m, "interpolation_tolerance_m")
        if spacing <= 0 or tolerance < 0:
            raise ValueError("Expected positive station spacing and nonnegative interpolation tolerance")
        if type(self.max_stations) is not int or self.max_stations < 1:
            raise ValueError("max_stations must be a positive integer")
        if type(self.max_depth) is not int or self.max_depth < 0:
            raise ValueError("max_depth must be a nonnegative integer")
        object.__setattr__(self, "max_station_spacing_m", spacing)
        object.__setattr__(self, "interpolation_tolerance_m", tolerance)


def probe_height(item: SectionInput, probe: HeightProbe) -> float | None:
    """Return the signed ground-to-reference height in metres where supported."""
    ground = item.terrain.elevation(probe.u_m)
    if ground is None:
        return None
    plane = item.request.design_pivot.z_m + probe.u_m * item.request.crossfall
    return finite_number(ground - (plane + probe.reference_offset_m), "probe height")


@dataclass(frozen=True, slots=True)
class _Sample:
    station: float
    coverage: tuple[tuple[float, float], ...]
    levels: tuple[float | None, ...]
    heights: tuple[float | None, ...]


def _sample(item: SectionInput, offsets: tuple[float, ...], probes: tuple[HeightProbe, ...]) -> _Sample:
    return _Sample(
        item.request.location.s_m,
        tuple((run[0].u_m, run[-1].u_m) for run in item.terrain.runs),
        tuple(item.terrain.elevation(offset) for offset in offsets),
        tuple(probe_height(item, probe) for probe in probes),
    )


def _unseen_band(a: float, m: float, b: float, boundaries: tuple[float, ...]) -> bool:
    lower, upper = sorted((a, b))
    # Include exact endpoints of the excursion for inclusive and exclusive bounds.
    if m < lower and bisect_left(boundaries, m) < bisect_right(boundaries, lower):
        return True
    if m > upper and bisect_left(boundaries, upper) < bisect_right(boundaries, m):
        return True
    # A complete band could lie between two neighbouring observed heights.
    for first, last in ((a, m), (m, b)):
        low, high = sorted((first, last))
        if bisect_right(boundaries, high) - bisect_left(boundaries, low) > 1:
            return True
    return False


def _deviates(a: float, m: float, b: float, fraction: float, tolerance: float) -> bool:
    return abs(m - _lerp(a, b, fraction)) > tolerance


def _needs_refinement(
    first: _Sample, middle: _Sample, last: _Sample, boundaries: tuple[float, ...], controls: AdaptiveCriteria
) -> bool:
    left, right = middle.station - first.station, last.station - middle.station
    if max(left, right) > controls.max_station_spacing_m or not first.coverage == middle.coverage == last.coverage:
        return True
    fraction = left / (last.station - first.station)
    tolerance = controls.interpolation_tolerance_m
    for a, m, b in zip(first.levels, middle.levels, last.levels, strict=True):
        if a is not None and m is not None and b is not None and _deviates(a, m, b, fraction, tolerance):
            return True
    return any(
        _deviates(a, m, b, fraction, tolerance) or _unseen_band(a, m, b, boundaries)
        for a, m, b in zip(first.heights, middle.heights, last.heights, strict=True)
        if a is not None and m is not None and b is not None
    )


def refine_criteria(
    geometry: AlignmentGeometry,
    terrain: Terrain,
    plan: FormationPlan,
    reaches: tuple[ReachInput, ...],
    thresholds: set[float],
    controls: AdaptiveCriteria,
) -> tuple[ReachInput, ...]:
    """Resolve a denser sampled formation partition with the original ownership.

    Supply reaches resolved for the same geometry, terrain and plan. Earlier
    extra samples in those reaches are preserved. Thresholds are criterion
    height magnitudes in metres. Authored formation bands and zero are also
    checked. Every checked midpoint is retained for independent assessment.

    Raises
    ------
    ValueError
        A station or depth budget is exhausted, or an interval cannot supply
        a representable interior station. The partial partition is discarded.
    """
    magnitudes = {finite_number(value, "criterion height threshold") for value in thresholds}
    if any(value < 0 for value in magnitudes):
        raise ValueError("Criterion height thresholds must be nonnegative")
    end = plan.start_m
    for reach in reaches:
        coordinates = tuple(section.request.location.s_m for section in reach.sections)
        if coordinates[0] != end or any(first >= last for first, last in pairwise(coordinates)):
            raise ValueError("Adaptive criteria requires an ordered, contiguous original partition")
        end = coordinates[-1]
    if end != plan.end_m:
        raise ValueError("Adaptive criteria requires the complete original partition")
    for rule in plan.model.rules:
        if (band := rule.height_band) is not None:
            magnitudes.add(band.lower_m)
            if band.upper_m is not None:
                magnitudes.add(band.upper_m)
    boundaries = tuple(sorted({0.0, *magnitudes, *(-value for value in magnitudes)}))

    initial = {section.request.location.s_m for reach in reaches for section in reach.sections}
    stations = initial | set(plan.sample_stations_m)
    if len(stations) > controls.max_stations:
        raise ValueError("Adaptive criteria station budget exhausted by original stations")

    offsets = tuple(sorted({0.0, *plan.offsets_m}))
    splits = set(plan.split_stations_m)
    probes = plan.model.probes
    for reach in reaches:
        endpoints = tuple(_sample(section, offsets, probes) for section in reach.sections)
        splits.add(endpoints[0].station)
        splits.add(endpoints[-1].station)
        cells: dict[tuple[int, int], bool] = {}
        for left, right in pairwise(endpoints):
            pending = [(left, right, 0)]
            while pending:
                first, last, depth = pending.pop()
                station = first.station + (last.station - first.station) / 2
                if not first.station < station < last.station:
                    raise ValueError(f"No representable adaptive midpoint in {first.station} to {last.station} m")
                if station not in stations and len(stations) >= controls.max_stations:
                    raise ValueError(f"Adaptive criteria station budget exhausted at {station} m")
                surface = terrain.at(station)
                item = _section(
                    geometry,
                    plan,
                    surface,
                    reach.owner,
                    reach.envelope.revision_id,
                    station,
                    Approach.FROM_HIGHER_S,
                    offsets,
                    cells,
                    None,
                )
                stations.add(station)
                middle = _sample(item, offsets, probes)
                if _needs_refinement(first, middle, last, boundaries, controls):
                    if depth == controls.max_depth:
                        raise ValueError(
                            f"Adaptive criteria depth budget exhausted in {first.station} to {last.station} m"
                        )
                    pending.extend(((middle, last, depth + 1), (first, middle, depth + 1)))

    return resolve_reaches(
        geometry,
        terrain,
        replace(plan, sample_stations_m=tuple(sorted(stations)), split_stations_m=tuple(sorted(splits))),
    )
