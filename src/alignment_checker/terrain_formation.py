"""Resolve staged raster terrain into one-sided formation reach inputs."""

from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from fractions import Fraction
from hashlib import sha256
from itertools import pairwise
from math import ceil, cos, floor, sin

from alignment_checker._validation import finite_number
from alignment_checker.contracts import EngineeringLocation, RevisionRef
from alignment_checker.corridor import SectionInput
from alignment_checker.formation import AssetKind, SectionPoint, SectionRequest
from alignment_checker.geometry import AlignmentSample, Approach, ReferenceKind, SampleQuery
from alignment_checker.incremental import CorridorRevision, ReachInput
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.review import (
    Terrain,
    _check_sources,  # pyright: ignore[reportPrivateUsage]
)
from alignment_checker.sections import SectionModel, TerrainProfile, ZoneBinding
from alignment_checker.terrain import RasterQuery, RasterSurface, SurfaceReason

type Pixel = tuple[Fraction, Fraction]
type SectionKey = tuple[float, Approach]


def _coordinates(values: tuple[float, ...], name: str) -> tuple[float, ...]:
    if type(values) is not tuple:
        raise TypeError(f"{name} must be supplied as an immutable tuple")
    coordinates = tuple(finite_number(value, name) for value in values)
    if any(first >= second for first, second in pairwise(coordinates)):
        raise ValueError(f"{name} must be strictly increasing")
    return coordinates


@dataclass(frozen=True, slots=True, kw_only=True)
class FormationPlan:
    """Project-resolved instructions for sampling and identifying a formation partition.

    Parameters
    ----------
    model, asset, zone_context, zones
        Formation model, asset applicability and pinned spatial rule coverage.
    owner_namespace : RevisionRef
        Stable namespace for physical reach ownership. Retain it when adopting
        replacement ground for the same corridor and operating context.
    sampling_method : RevisionRef
        Project revision authorising the prescribed sampling and interpolation.
    start_m, end_m : float
        Inclusive partition limits in canonical horizontal ground metres.
    sample_stations_m, split_stations_m : tuple of float
        Additional section stations and explicit ownership seams, respectively.
        Both must be ordered and within the plan extent.
    offsets_m : tuple of float
        Increasing transverse ground metre offsets spanning the centreline,
        with positive offsets to canonical left. The centreline is inserted
        when omitted.
    crossfall : float
        Constant rise per horizontal metre to canonical left, about the axis.
    max_candidates : int
        Explicit candidate budget per section side.
    area_tolerance_m2 : float
        Permitted section area discrepancy in square metres.
    maximum_resolution_m : float or None
        Optional upper bound on raster spacing in ground metres.
    """

    model: SectionModel
    asset: AssetKind
    zone_context: RevisionRef
    owner_namespace: RevisionRef
    sampling_method: RevisionRef
    start_m: float
    end_m: float
    sample_stations_m: tuple[float, ...]
    offsets_m: tuple[float, ...]
    crossfall: float
    max_candidates: int
    area_tolerance_m2: float
    zones: tuple[ZoneBinding, ...] = ()
    maximum_resolution_m: float | None = None
    split_stations_m: tuple[float, ...] = ()

    def __post_init__(self) -> None:
        """Validate project bindings, sampling coordinates and numerical controls."""
        if type(self.model) is not SectionModel or type(self.asset) is not AssetKind:
            raise TypeError("Expected a SectionModel and AssetKind")
        if self.asset not in self.model.template.assets:
            raise ValueError("Asset is outside the template applicability")
        for ref in (self.zone_context, self.owner_namespace, self.sampling_method):
            if type(ref) is not RevisionRef:
                raise TypeError("Expected immutable plan revision references")
            if ref.project_id != self.model.template.ref.project_id:
                raise ValueError("Plan revisions must belong to the model project")
        if type(self.zones) is not tuple or any(type(binding) is not ZoneBinding for binding in self.zones):
            raise TypeError("Expected an immutable tuple of zone bindings")
        if any(binding.catalogue != self.zone_context for binding in self.zones):
            raise ValueError("Zone bindings must use the requested catalogue")
        if len({binding.zone.ref for binding in self.zones}) != len(self.zones):
            raise ValueError("Expected distinct zone revisions")

        start = finite_number(self.start_m, "start_m")
        end = finite_number(self.end_m, "end_m")
        if not 0 <= start < end:
            raise ValueError("Expected an increasing nonnegative plan extent")
        stations = _coordinates(self.sample_stations_m, "sample stations")
        splits = _coordinates(self.split_stations_m, "split stations")
        if any(not start <= station <= end for station in (*stations, *splits)):
            raise ValueError("Sampling and split stations must be within the plan extent")
        offsets = _coordinates(self.offsets_m, "offsets")
        if len(offsets) < 2 or not offsets[0] < 0 < offsets[-1]:
            raise ValueError("Transverse offsets must span both sides of the centreline")
        if type(self.max_candidates) is not int or self.max_candidates < 1:
            raise ValueError("max_candidates must be a positive integer")
        tolerance = finite_number(self.area_tolerance_m2, "area_tolerance_m2")
        if tolerance < 0:
            raise ValueError("area_tolerance_m2 must be nonnegative")
        if self.maximum_resolution_m is not None:
            resolution = finite_number(self.maximum_resolution_m, "maximum_resolution_m")
            if resolution <= 0:
                raise ValueError("maximum_resolution_m must be positive")
            object.__setattr__(self, "maximum_resolution_m", resolution)
        object.__setattr__(self, "start_m", start + 0.0)
        object.__setattr__(self, "end_m", end)
        object.__setattr__(self, "sample_stations_m", stations)
        object.__setattr__(self, "split_stations_m", splits)
        object.__setattr__(self, "offsets_m", offsets)
        object.__setattr__(self, "crossfall", finite_number(self.crossfall, "crossfall"))
        object.__setattr__(self, "area_tolerance_m2", tolerance)


def _digest(*parts: object) -> str:
    return sha256(repr(parts).encode("utf-8")).hexdigest()


def _pixel(surface: RasterSurface, xy: tuple[float, float]) -> Pixel:
    return surface.grid.exact_pixel_coordinates((Fraction(xy[0]), Fraction(xy[1])))


def _covered_segment(surface: RasterSurface, first: Pixel, last: Pixel, cells: dict[tuple[int, int], bool]) -> bool:
    # Within consecutive lattice crossings the positive-weight stencil is
    # constant. Exact pixel arithmetic also handles a trace along a grid line.
    column, row = first
    dc, dr = last[0] - column, last[1] - row
    knots = {Fraction(0), Fraction(1)}
    for start, end in zip(first, last, strict=True):
        lower, upper = sorted((start, end))
        knots.update((centre - start) / (end - start) for centre in range(floor(lower) + 1, ceil(upper)))
    for a, b in pairwise(sorted(knots)):
        t = (a + b) / 2
        c, r = column + t * dc, row + t * dr
        for i in range(floor(r), ceil(r) + 1):
            for j in range(floor(c), ceil(c) + 1):
                key = (i, j)
                if key not in cells:
                    # Reuse the raster's tile and conflicting-overlap policy.
                    cells[key] = not isinstance(surface._cell(i, j), SurfaceReason)  # pyright: ignore[reportPrivateUsage]
                if not cells[key]:
                    return False
    return True


def _terrain_runs(
    surface: RasterSurface,
    sample: AlignmentSample,
    offsets: tuple[float, ...],
    maximum_resolution_m: float | None,
    cells: dict[tuple[int, int], bool],
) -> tuple[tuple[SectionPoint, ...], ...]:
    source = surface.source
    nx, ny = -sin(sample.heading_rad), cos(sample.heading_rad)
    previous: Pixel | None = None
    run: list[SectionPoint] = []
    runs: list[tuple[SectionPoint, ...]] = []
    for offset in offsets:
        xy = (sample.east_m + nx * offset, sample.north_m + ny * offset)
        level = surface.sample(
            RasterQuery(source.ref, surface.frame, xy, source.scenario, source.stage, maximum_resolution_m)
        ).elevation_m
        pixel = None if level is None else _pixel(surface, xy)
        if previous is None or pixel is None or not _covered_segment(surface, previous, pixel, cells):
            if len(run) >= 2:
                runs.append(tuple(run))
            run.clear()
        if level is not None:
            run.append(SectionPoint(offset, level))
        previous = pixel
    if len(run) >= 2:
        runs.append(tuple(run))
    return tuple(runs)


def _section(
    geometry: AlignmentGeometry,
    plan: FormationPlan,
    surface: RasterSurface,
    owner: RevisionRef,
    context_revision: str,
    station: float,
    approach: Approach,
    offsets: tuple[float, ...],
    cells: dict[tuple[int, int], bool],
    previous: TerrainProfile | None,
) -> SectionInput:
    profile = geometry.profile
    location = EngineeringLocation(profile.alignment, profile.spatial_context, station)
    sample = geometry.sample(
        SampleQuery(location, profile.level_model, profile.kind, profile.component_id, profile.vertical_datum, approach)
    )
    model = plan.model
    request = SectionRequest(
        location,
        plan.asset,
        profile.level_model,
        SectionPoint(0, sample.elevation_m),
        plan.crossfall,
        surface.source.ref,
        plan.zone_context,
        model.template.ref,
        model.rule_set,
        model.stage,
        model.operating_case,
        model.assessment_policy,
    )
    runs = (
        previous.runs
        if previous is not None and _placement(previous.sample) == _placement(sample)
        else _terrain_runs(surface, sample, offsets, plan.maximum_resolution_m, cells)
    )
    trace = RevisionRef(
        owner.project_id,
        f"{owner.entity_id}/trace/{station.hex()}",
        _digest(context_revision, request, sample, surface.source, runs),
    )
    return SectionInput(request, TerrainProfile(surface.source.ref, sample, surface.frame, runs), trace)


def _placement(sample: AlignmentSample) -> tuple[float, float, float]:
    return sample.east_m, sample.north_m, sample.heading_rad


def _inward_surface(terrain: Terrain, patch_starts: tuple[float, ...], start: float) -> RasterSurface:
    index = bisect_right(patch_starts, start) - 1
    patch = terrain.patches[index] if index >= 0 else None
    return patch.surface if patch is not None and start < patch.end_m else terrain.regional


def formation_seams(geometry: AlignmentGeometry, terrain: Terrain, plan: FormationPlan) -> tuple[float, ...]:
    """Return all ownership seams before querying terrain or allocating sections."""
    boundaries = {
        *plan.split_stations_m,
        *(element.start_s_m for element in geometry.plan.elements),
        *(element.s_start_m for element in geometry.profile.elements),
        *plan.model.station_boundaries(),
        *(s for patch in terrain.patches for s in (patch.start_m, patch.end_m)),
    }
    return (plan.start_m, *sorted(float(s) for s in boundaries if plan.start_m < s < plan.end_m), plan.end_m)


def resolve_reaches(geometry: AlignmentGeometry, terrain: Terrain, plan: FormationPlan) -> tuple[ReachInput, ...]:
    """Resolve an ordered raster-backed formation partition for incremental assessment.

    The reach partition splits at terrain patch, plan element, vertical
    element, authored station-rule, authored transition and explicit
    ownership boundaries. Each endpoint uses the terrain and geometry from
    inside its own reach. Unsupported transverse segments remain gaps.
    """
    return _resolve_reaches(geometry, terrain, plan, None, None)


def _resolve_reaches(
    geometry: AlignmentGeometry,
    terrain: Terrain,
    plan: FormationPlan,
    previous: CorridorRevision | None,
    previous_terrain: Terrain | None,
) -> tuple[ReachInput, ...]:
    """Reuse transverse support from the workspace's own fixed-plan assessment."""
    if type(geometry) is not AlignmentGeometry or type(terrain) is not Terrain or type(plan) is not FormationPlan:
        raise TypeError("Expected resolved alignment geometry, terrain and formation plan")
    profile = geometry.profile
    project = geometry.project
    if plan.owner_namespace.project_id != project.project_id or plan.end_m > profile.plan_length_m:
        raise ValueError("Formation plan must belong to this project and lie within the alignment")
    if any(patch.end_m > profile.plan_length_m for patch in terrain.patches):
        raise ValueError("Terrain patches must lie within the alignment")
    _check_sources(terrain, terrain)
    if profile.kind not in (ReferenceKind.SUBGRADE, ReferenceKind.TRACK_FORMATION):
        raise ValueError("Formation sampling requires a subgrade or track formation profile")
    _, frame = project.resolve(EngineeringLocation(profile.alignment, profile.spatial_context, plan.start_m))
    if terrain.regional.frame != frame or any(binding.zone.frame != frame for binding in plan.zones):
        raise ValueError("Raster terrain and zones must use the resolved alignment frame")
    if any(rule.zone is not None and rule.zone.spatial_context != frame.ref for rule in plan.model.rules):
        raise ValueError("Zone rules must use the resolved alignment frame")

    seams = formation_seams(geometry, terrain, plan)
    offsets = tuple(sorted({0.0, *plan.offsets_m}))
    zone_evidence = tuple(
        (binding.zone.ref, binding.zone.geometry.wkb_hex, binding.coverage.ref, binding.coverage.geometry.wkb_hex)
        for binding in plan.zones
    )
    context_revision = _digest(
        "terrain-formation-v1",
        project.ref,
        frame,
        plan.sampling_method,
        plan.model,
        zone_evidence,
        offsets,
        plan.maximum_resolution_m,
        plan.max_candidates,
        plan.area_tolerance_m2,
    )
    sources = tuple(
        dict.fromkeys(
            (
                plan.sampling_method,
                plan.zone_context,
                *(ref for zone in plan.zones for ref in (zone.zone.ref, zone.coverage.ref)),
            )
        )
    )
    patch_starts = tuple(patch.start_m for patch in terrain.patches)
    old_starts = () if previous_terrain is None else tuple(patch.start_m for patch in previous_terrain.patches)
    previous_reaches = {} if previous is None else {entry.inputs.owner: entry.inputs for entry in previous.entries}
    reaches: list[ReachInput] = []
    for start, end in pairwise(seams):
        surface = _inward_surface(terrain, patch_starts, start)
        cells: dict[tuple[int, int], bool] = {}
        owner = RevisionRef(
            project.project_id,
            "formation-reach/"
            + _digest(
                plan.owner_namespace.entity_id,
                profile.alignment.entity_id,
                plan.model.stage.entity_id,
                plan.model.operating_case.entity_id,
                plan.asset.value,
                start.hex(),
                end.hex(),
            ),
            plan.owner_namespace.revision_id,
        )
        left = bisect_right(plan.sample_stations_m, start)
        right = bisect_left(plan.sample_stations_m, end)
        stations = (start, *plan.sample_stations_m[left:right], end)
        previous_sections: dict[SectionKey, TerrainProfile] = {}
        old = previous_reaches.get(owner)
        if (
            old is not None
            and previous_terrain is not None
            and surface is _inward_surface(previous_terrain, old_starts, start)
        ):
            previous_sections = {
                (section.request.location.s_m, section.terrain.sample.query.approach): section.terrain
                for section in old.sections
                if section.terrain.ref == surface.source.ref and section.terrain.frame == frame
            }
        section_keys = tuple(
            (station, Approach.FROM_LOWER_S if station == end else Approach.FROM_HIGHER_S) for station in stations
        )
        sections = tuple(
            _section(
                geometry,
                plan,
                surface,
                owner,
                context_revision,
                station,
                approach,
                offsets,
                cells,
                previous_sections.get((station, approach)),
            )
            for station, approach in section_keys
        )
        envelope = RevisionRef(
            owner.project_id, f"{owner.entity_id}/envelope", _digest(tuple(section.trace_ref for section in sections))
        )
        reaches.append(
            ReachInput(
                plan.model, sections, plan.zones, owner, envelope, plan.max_candidates, plan.area_tolerance_m2, sources
            )
        )
    return tuple(reaches)


def resolve_exact_station(
    geometry: AlignmentGeometry, terrain: Terrain, plan: FormationPlan, reach: ReachInput
) -> SectionInput:
    """Resolve an exact reach start on the higher-station geometry and point-owned survey.

    Call with a reach returned by resolve_reaches for this candidate. A
    survey's closed end can own the exact point while regional terrain
    supplies the open reach to its right.
    """
    first = reach.sections[0]
    station = first.request.location.s_m
    surface = terrain.at(station)
    if surface.source.ref == first.request.terrain:
        return first
    return _section(
        geometry,
        plan,
        surface,
        reach.owner,
        _digest("exact-station-v1", first.trace_ref),
        station,
        Approach.FROM_HIGHER_S,
        tuple(sorted({0.0, *plan.offsets_m})),
        {},
        None,
    )
