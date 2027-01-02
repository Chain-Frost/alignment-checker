"""Read-only comparisons at explicitly paired canonical distances on two road revisions."""

from dataclasses import dataclass, replace
from itertools import pairwise
from math import cos, sin
from urllib.parse import quote

from alignment_checker._validation import finite_number, validate_identifier
from alignment_checker.contracts import EngineeringLocation, RevisionRef
from alignment_checker.geometry import AlignmentSample, Approach, SampleQuery
from alignment_checker.project import SpatialContext
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.terrain import RasterQuery, RasterSurface

type Pair = tuple[float, float]


def _interval(start: float, end: float) -> None:
    if not 0 <= finite_number(start, "start") < finite_number(end, "end"):
        raise ValueError("Expected a positive ordered reach in ground metres")


@dataclass(frozen=True, slots=True)
class Window:
    """Select an inclusive baseline reach with read-only context and optional editable interiors."""

    start_m: float
    end_m: float
    context_m: float = 0
    editable: tuple[Pair, ...] = ()

    def __post_init__(self) -> None:
        """Require separated editable intervals with locked endpoints."""
        _interval(self.start_m, self.end_m)
        if finite_number(self.context_m, "context") < 0 or type(self.editable) is not tuple:
            raise ValueError("Invalid context or editable ranges")
        prev = -1
        for interval in self.editable:
            a, b = interval
            _interval(a, b)
            if type(interval) is not tuple or a <= prev or a < self.start_m or b > self.end_m:
                raise ValueError("Editable intervals must be separated and inside the window")
            prev = b


@dataclass(frozen=True, slots=True)
class Patch:
    """Assign the whole native section to a survey within inclusive baseline limits."""

    start_m: float
    end_m: float
    surface: RasterSurface

    def __post_init__(self) -> None:
        """Reject invalid intervals."""
        _interval(self.start_m, self.end_m)


@dataclass(frozen=True, slots=True)
class Terrain:
    """Revisioned regional surface and disjoint, explicitly assigned finer strips."""

    regional: RasterSurface
    patches: tuple[Patch, ...] = ()

    def __post_init__(self) -> None:
        """Forbid ambiguous seams, incompatible frames and silent changes of purpose."""
        if type(self.patches) is not tuple:
            raise TypeError("Expected immutable patches")
        prev = -1
        r = self.regional
        for p in self.patches:
            f = p.surface
            if p.start_m < prev or f.frame != r.frame or f.grid.resolution_m >= r.grid.resolution_m:
                raise ValueError("Overlapping, unsorted, incompatible or non-finer survey")
            if f.source.ref == r.source.ref or (f.source.role, f.source.stage, f.source.scenario) != (
                r.source.role,
                r.source.stage,
                r.source.scenario,
            ):
                raise ValueError("Expected a distinct compatible terrain revision")
            prev = p.end_m

    def refine(self, patch: Patch) -> Terrain:
        """Return a child terrain assignment, replacing only an exact matching interval."""
        old = tuple(p for p in self.patches if (p.start_m, p.end_m) != (patch.start_m, patch.end_m))
        return Terrain(self.regional, tuple(sorted((*old, patch), key=lambda p: p.start_m)))

    def at(self, s_m: float) -> RasterSurface:
        """Select source by baseline ground distance, even when its data are missing."""
        if finite_number(s_m, "distance") < 0:
            raise ValueError("Negative distance")
        return next((p.surface for p in reversed(self.patches) if p.start_m <= s_m <= p.end_m), self.regional)


@dataclass(frozen=True, slots=True)
class Point:
    """One axis observation with native left-positive ground offsets and elevations in metres."""

    s_m: float
    east_m: float
    north_m: float
    design_m: float
    ground_m: float | None
    source: str
    resolution_m: float
    reason: str | None
    offsets: tuple[tuple[float, float | None], ...]
    alignment: str

    @property
    def depth_m(self) -> float | None:
        """Return signed design less ground, positive for fill."""
        return None if self.ground_m is None else finite_number(self.design_m - self.ground_m, "depth")


@dataclass(frozen=True, slots=True)
class Row:
    """One explicit correspondence, indexed by baseline distance."""

    s_m: float
    baseline: Point
    option: Point

    @property
    def design_change_m(self) -> float:
        """Return the change in design elevation at this pair, in metres."""
        return finite_number(self.option.design_m - self.baseline.design_m, "design change")

    @property
    def ground_change_m(self) -> float | None:
        """Return ground change including lateral movement and terrain replacement."""
        a, b = self.baseline.ground_m, self.option.ground_m
        return None if a is None or b is None else finite_number(b - a, "ground change")

    @property
    def delta_m(self) -> float | None:
        """Return signed depth change in metres if both observations are supported."""
        a, b = self.baseline.depth_m, self.option.depth_m
        return None if a is None or b is None else finite_number(b - a, "depth change")


@dataclass(frozen=True, slots=True)
class Review:
    """Sampled screening evidence including context, without any compliance inference."""

    name: str
    frame: SpatialContext
    window: Window
    rows: tuple[Row, ...]
    level: str

    @property
    def selected(self) -> tuple[Row, ...]:
        """Exclude read-only context from reported window statistics."""
        return tuple(r for r in self.rows if self.window.start_m <= r.s_m <= self.window.end_m)

    def at(self, s_m: float) -> Row:
        """Require an exact sample instead of snapping or interpolating."""
        finite_number(s_m, "distance")
        for r in self.rows:
            if r.s_m == s_m:
                return r
        raise ValueError("No sample at this baseline distance")

    def critical(self, limit: int = 5) -> tuple[Row, ...]:
        """Rank known absolute sampled depth changes, retaining distance order for ties."""
        if type(limit) is not int or limit < 1:
            raise ValueError("Expected positive integer limit")
        values = [(abs(d), r) for r in self.selected if (d := r.delta_m) is not None]
        return tuple(r for _, r in sorted(values, key=lambda x: -x[0])[:limit])


def _id(ref: RevisionRef) -> str:
    return "/".join(quote(x, safe="") for x in (ref.project_id, ref.entity_id, ref.revision_id))


def _sample(g: AlignmentGeometry, s: float, side: Approach | None = None) -> AlignmentSample:
    p = g.profile
    approach = side or (Approach.FROM_LOWER_S if s == p.plan_length_m else Approach.FROM_HIGHER_S)
    return g.sample(
        SampleQuery(
            EngineeringLocation(p.alignment, p.spatial_context, s),
            p.level_model,
            p.kind,
            p.component_id,
            p.vertical_datum,
            approach,
        )
    )


def _point(g: AlignmentGeometry, s: float, surface: RasterSurface, offsets: tuple[float, ...]) -> Point:
    a = _sample(g, s)
    source = surface.source

    def query(x: float) -> RasterQuery:
        xy = (a.east_m - x * sin(a.heading_rad), a.north_m + x * cos(a.heading_rad))
        return RasterQuery(source.ref, surface.frame, xy, source.scenario, source.stage)

    centre = surface.sample(query(0))
    section = tuple((x, centre.elevation_m if x == 0 else surface.sample(query(x)).elevation_m) for x in offsets)
    return Point(
        s,
        a.east_m,
        a.north_m,
        a.elevation_m,
        centre.elevation_m,
        _id(source.ref),
        surface.grid.resolution_m,
        None if centre.reason is None else centre.reason.value,
        section,
        _id(g.profile.alignment),
    )


def _locks(g: AlignmentGeometry, ranges: tuple[Pair, ...], same_plan: bool, same_vertical: bool) -> tuple[object, ...]:
    # Compare exact element definitions, translating only downstream engineering distances.
    def shift(x: float, y: float) -> float | None:
        total = 0.0
        for left, right in ranges:
            if left <= x and y <= right:
                return None
            if x < right and y > left:
                raise ValueError("Split changed geometry at editable boundaries before comparison")
            if x >= right:
                total += right - left
        return total

    plan = (
        ()
        if same_plan
        else tuple(
            replace(e, start_s_m=e.start_s_m - d)
            for e in g.plan.elements
            if (d := shift(e.start_s_m, e.start_s_m + e.length_m)) is not None
        )
    )
    profile = (
        ()
        if same_vertical
        else tuple(
            replace(v, s_start_m=v.s_start_m - d, s_end_m=v.s_end_m - d)
            for v in g.profile.elements
            if (d := shift(v.s_start_m, v.s_end_m)) is not None
        )
    )
    return plan, profile


def _check(a: AlignmentGeometry, b: AlignmentGeometry, window: Window, pairs: tuple[Pair, ...]) -> None:
    mapping = dict(pairs)
    ranges = window.editable
    option = tuple((mapping[x], mapping[y]) for x, y in ranges)
    if a.profile.alignment == b.profile.alignment and (a.plan != b.plan or a.profile != b.profile):
        raise ValueError("Changed geometry requires a new revision")
    if a.plan.elements != b.plan.elements or a.profile.elements != b.profile.elements:
        same_plan = a.plan.elements == b.plan.elements
        same_vertical = a.profile.elements == b.profile.elements
        if _locks(a, ranges, same_plan, same_vertical) != _locks(b, option, same_plan, same_vertical):
            raise ValueError("Locked geometry changed")
    for (x, y), (u, v) in zip(ranges, option, strict=True):
        for s, t, side in ((x, u, Approach.FROM_HIGHER_S), (y, v, Approach.FROM_LOWER_S)):
            p, q = _sample(a, s, side), _sample(b, t, side)
            if (p.east_m, p.north_m, p.heading_rad, p.elevation_m, p.grade_dz_ds) != (
                q.east_m,
                q.north_m,
                q.heading_rad,
                q.elevation_m,
                q.grade_dz_ds,
            ):
                raise ValueError("Tie-in position, bearing, elevation or grade changed")
    for s, t in (*pairs, (a.profile.plan_length_m, b.profile.plan_length_m)):
        shift = 0.0
        for (x, y), (u, v) in zip(ranges, option, strict=True):
            if x < s < y:
                break
            if y <= s:
                shift += (v - u) - (y - x)
        else:
            if t != s + shift:
                raise ValueError("Locked distance mapping changed")


def _check_sources(before: Terrain, after: Terrain) -> None:
    # Pinned sources are normally shared objects. Check copied data once,
    # without comparing NumPy buffers through generated dataclass equality.
    seen: dict[RevisionRef, RasterSurface] = {}
    for t in (before, after):
        for surf in (t.regional, *(p.surface for p in t.patches)):
            original = seen.setdefault(surf.source.ref, surf)
            if original is surf:
                continue
            if (original.source, original.frame, original.grid) != (surf.source, surf.frame, surf.grid) or len(
                original.tiles
            ) != len(surf.tiles):
                raise ValueError("Conflicting terrain revision metadata")
            for a, b in zip(original.tiles, surf.tiles, strict=True):
                if a is b:
                    continue
                if (a.ref, a.row, a.column, a.shape) != (b.ref, b.row, b.column, b.shape) or any(
                    a.elevation(i, j) != b.elevation(i, j) for i in range(a.shape[0]) for j in range(a.shape[1])
                ):
                    raise ValueError("Conflicting terrain revision cells")


def compare(
    name: str,
    window: Window,
    baseline: AlignmentGeometry,
    option: AlignmentGeometry,
    regional: Terrain,
    updated: Terrain,
    pairs: tuple[Pair, ...],
    offsets: tuple[float, ...],
) -> Review:
    """Compare explicit, strictly increasing baseline/option pairs in ground metres.

    Include window, survey and editable endpoints within the clipped context.
    Offsets are metres left of each native heading. The caller establishes
    correspondence inside unlocked reaches. This operation never modifies geometry.
    """
    validate_identifier(name)
    a, b = baseline.profile, option.profile
    frame = regional.regional.frame
    for g, t in ((baseline, regional), (option, updated)):
        _, actual = g.project.resolve(EngineeringLocation(g.profile.alignment, g.profile.spatial_context, 0))
        if frame != actual or t.regional.frame != frame:
            raise ValueError("Coordinate frame or datum mismatch")
    _check_sources(regional, updated)
    if (regional.regional.source.role, regional.regional.source.stage, regional.regional.source.scenario) != (
        updated.regional.source.role,
        updated.regional.source.stage,
        updated.regional.source.scenario,
    ):
        raise ValueError("Incompatible ground role, stage or scenario")
    if (a.kind, a.component_id, a.level_model) != (b.kind, b.component_id, b.level_model):
        raise ValueError("Reference level mismatch")
    if baseline.plan.elements == option.plan.elements and any(s != t for s, t in pairs):
        raise ValueError("Identical plans require identity correspondence")
    if not offsets or 0 not in offsets or any(x >= y for x, y in pairwise(offsets)):
        raise ValueError("Require ordered section offsets including zero")
    for offset in offsets:
        finite_number(offset, "offset")
    lo = max(0, window.start_m - window.context_m)
    hi = min(a.plan_length_m, window.end_m + window.context_m)
    if (
        not pairs
        or pairs[0][0] != lo
        or pairs[-1][0] != hi
        or any(x >= u or y >= v for (x, y), (u, v) in pairwise(pairs))
    ):
        raise ValueError("Require increasing correspondence covering clipped context")
    required = {window.start_m, window.end_m, *(s for interval in window.editable for s in interval)}
    for patch in (*regional.patches, *updated.patches):
        if patch.end_m > a.plan_length_m:
            raise ValueError("Survey outside baseline")
        required.update(x for x in (patch.start_m, patch.end_m) if lo <= x <= hi)
    if not required.issubset(dict(pairs)):
        raise ValueError("Missing window, editable or terrain boundary")
    _check(baseline, option, window, pairs)
    rows = tuple(
        Row(s, _point(baseline, s, regional.at(s), offsets), _point(option, t, updated.at(s), offsets))
        for s, t in pairs
    )
    return Review(name, frame, window, rows, f"{a.kind.value} / {a.component_id} / {_id(a.level_model)}")


def projected_pairs(
    baseline: AlignmentGeometry,
    option: AlignmentGeometry,
    distances: tuple[float, ...],
    *,
    station_tolerance_m: float,
    distance_tolerance_m: float,
    maximum_separation_m: float,
) -> tuple[Pair, ...]:
    """Project baseline locations onto a second plan, rejecting ties and non-monotone matches.

    Supply tolerances and the largest acceptable plan separation in ground metres.
    This is nearest-plan correspondence, not a perpendicular common transect or
    evidence that two crossings represent the same feature.
    """
    if finite_number(maximum_separation_m, "maximum separation") < 0 or not distances:
        raise ValueError("Expected distances and a non-negative separation")
    if (
        baseline.project.resolve(EngineeringLocation(baseline.profile.alignment, baseline.profile.spatial_context, 0))[
            1
        ]
        != option.project.resolve(EngineeringLocation(option.profile.alignment, option.profile.spatial_context, 0))[1]
    ):
        raise ValueError("Projection requires the same resolved frame")
    result: list[Pair] = []
    for s in distances:
        p = _sample(baseline, s)
        matches = option.plan.inverse(
            p.east_m,
            p.north_m,
            spatial_context=baseline.profile.spatial_context,
            station_tolerance_m=station_tolerance_m,
            distance_tolerance_m=distance_tolerance_m,
        )
        if len(matches) != 1 or matches[0].distance_m > maximum_separation_m:
            raise ValueError("Ambiguous or out-of-range projection")
        t = matches[0].sample.location.s_m
        if result and (s <= result[-1][0] or t <= result[-1][1]):
            raise ValueError("Non-monotone correspondence")
        result.append((s, t))
    return tuple(result)


@dataclass(frozen=True, slots=True)
class Dependency:
    """Identify a consumer by ID and the baseline intervals feeding it, empty for global."""

    name: str
    inputs: tuple[Pair, ...] = ()

    def __post_init__(self) -> None:
        """Validate declared influence intervals."""
        validate_identifier(self.name)
        if type(self.inputs) is not tuple:
            raise TypeError("Expected immutable dependencies")
        for interval in self.inputs:
            if type(interval) is not tuple:
                raise TypeError("Expected an interval")
            _interval(*interval)


def reassess(window: Window, before: Terrain, after: Terrain, consumers: tuple[Dependency, ...]) -> tuple[str, ...]:
    """Flag declared consumers of editable geometry or changed surface assignments.

    Includes both sides of seams and every global consumer. Revision identity
    is authoritative. Supply transitive dependencies, including off-site effects.
    This conservative filter neither reruns checks nor authorises reuse.
    """
    _check_sources(before, after)
    regional_change = before.regional.source.ref != after.regional.source.ref

    def keys(t: Terrain) -> set[tuple[float, float, RevisionRef]]:
        return {(p.start_m, p.end_m, p.surface.source.ref) for p in t.patches}

    changes = (*window.editable, *((a, b) for a, b, _ in keys(before) ^ keys(after)))
    if len({c.name for c in consumers}) != len(consumers):
        raise ValueError("Duplicate dependency name")
    return tuple(
        c.name
        for c in consumers
        if regional_change
        or (changes and (not c.inputs or any(a <= y and b >= x for x, y in c.inputs for a, b in changes)))
    )
