"""Retain inward survey evidence at revised seams and common control points."""

from collections.abc import Iterable
from dataclasses import dataclass
from itertools import combinations, product
from math import isfinite
from typing import cast

from shapely import GeometryCollection, LineString, MultiLineString, MultiPoint, Point
from shapely.geometry.base import BaseGeometry

from alignment_checker._validation import finite_number
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.terrain import XY, RasterQuery, SurfaceSample
from alignment_checker.terrain_hierarchy import TerrainAssignment


@dataclass(frozen=True, slots=True)
class SurveyDifference:
    """All inward samples and worst absolute discrepancies in ground metres."""

    xy_m: XY
    previous: tuple[SurfaceSample, ...]
    current: tuple[SurfaceSample, ...]
    seam_m: float | None
    change_m: float | None


@dataclass(frozen=True, slots=True)
class SurveyComparison:
    """Sampled evidence only. Keep separate from volume convergence."""

    previous: RevisionRef
    current: RevisionRef
    spacing_m: float
    seam_limit_m: float
    change_limit_m: float
    differences: tuple[SurveyDifference, ...]
    status: RuleStatus


def _coordinates(g: BaseGeometry) -> Iterable[XY]:
    if isinstance(g, (Point, LineString)):
        for point in g.coords:
            yield float(point[0]), float(point[1])
    elif isinstance(g, (MultiLineString, GeometryCollection, MultiPoint)):
        for part in cast(Iterable[BaseGeometry], g.geoms):  # pyright: ignore[reportUnknownMemberType]
            yield from _coordinates(part)
    else:
        raise ValueError("Unsupported seam geometry")


type _Network = dict[XY, set[RevisionRef]]


def _seams(a: TerrainAssignment, b: TerrainAssignment, spacing: float, own: _Network, other: _Network) -> None:
    for left, right in combinations(a.areas, 2):
        common = left.region.geometry.boundary.intersection(right.region.geometry.boundary)  # pyright: ignore[reportUnknownMemberType]
        if common.is_empty:
            continue
        # Split against the opposite assignment before densification. Both
        # inward polygons of a coincident edge contribute the same subedge.
        for area in b.areas:
            part = common.intersection(area.region.geometry)  # pyright: ignore[reportUnknownMemberType]
            if part.is_empty:
                continue
            for xy in _coordinates(part.segmentize(spacing)):  # pyright: ignore[reportUnknownMemberType]
                own.setdefault(xy, set()).update((left.surface.source.ref, right.surface.source.ref))
                other.setdefault(xy, set()).add(area.surface.source.ref)
        for gap in b.missing:
            uncovered = common.intersection(gap)  # pyright: ignore[reportUnknownMemberType]
            if uncovered.is_empty:
                continue
            for xy in _coordinates(uncovered.segmentize(spacing)):  # pyright: ignore[reportUnknownMemberType]
                own.setdefault(xy, set()).update((left.surface.source.ref, right.surface.source.ref))


def _incident(a: TerrainAssignment, xy: XY, seams: dict[XY, set[RevisionRef]]) -> tuple[SurfaceSample, ...]:
    # Preserve topological incidence through rounding of oblique subdivisions.
    if xy not in seams:
        return a.samples(xy)
    point = Point(xy)
    return tuple(
        area.surface.sample(
            RasterQuery(area.surface.source.ref, a.footprint.frame, xy, a.scenario, a.stage, a.maximum_resolution_m)
        )
        for area in a.areas
        if area.surface.source.ref in seams[xy] or area.region.geometry.covers(point)
    )


def compare_surveys(
    previous: TerrainAssignment,
    current: TerrainAssignment,
    controls: tuple[XY, ...],
    *,
    spacing_m: float,
    seam_limit_m: float,
    change_limit_m: float,
) -> SurveyComparison:
    """Check the revised seams and compare every old/new inward pair.

    Parameters
    ----------
    previous, current
        Distinct assignments for the same footprint, scenario and stage.
    controls
        Required interior or boundary checkpoints in the common metre frame.
    spacing_m
        Positive maximum distance between probes along either seam network.
    seam_limit_m, change_limit_m
        Inclusive approved limits for current disagreement and absolute change.

    Returns
    -------
    SurveyComparison
        Proven exceedance takes precedence over unresolved coverage.
    """
    if (
        previous.ref == current.ref
        or previous.footprint != current.footprint
        or previous.scenario != current.scenario
        or previous.layers[0].surface.source.role != current.layers[0].surface.source.role
        or previous.stage != current.stage
    ):
        raise ValueError("Require distinct revisions in one survey context")
    if (
        not controls
        or finite_number(spacing_m, "spacing") <= 0
        or min(finite_number(seam_limit_m, "seam"), finite_number(change_limit_m, "change")) < 0
    ):
        raise ValueError("Invalid comparison controls")
    old: _Network = {}
    new: _Network = {}
    _seams(previous, current, spacing_m, old, new)
    _seams(current, previous, spacing_m, new, old)
    unresolved = not (previous.covered and current.covered)
    failed = False
    rows: list[SurveyDifference] = []
    for xy in sorted(old.keys() | new.keys() | set(controls)):
        before, after = _incident(previous, xy, old), _incident(current, xy, new)
        a = [s.elevation_m for s in before if s.elevation_m is not None]
        b = [s.elevation_m for s in after if s.elevation_m is not None]
        seam = max(b) - min(b) if len(b) >= 2 or len(b) == len(after) == 1 else None
        change = max((abs(x - y) for x, y in product(a, b)), default=None)
        if (
            len(a) < max(1, len(old.get(xy, ())))
            or len(b) < max(1, len(new.get(xy, ())))
            or len(a) != len(before)
            or len(b) != len(after)
        ):
            unresolved = True
        if (seam is not None and not isfinite(seam)) or (change is not None and not isfinite(change)):
            raise ValueError("Nonfinite elevation discrepancy")
        if (seam is not None and seam > seam_limit_m) or (change is not None and change > change_limit_m):
            failed = True
        rows.append(SurveyDifference(xy, before, after, seam, change))
    status = RuleStatus.FAIL if failed else RuleStatus.UNVERIFIED if unresolved else RuleStatus.PASS
    return SurveyComparison(previous.ref, current.ref, spacing_m, seam_limit_m, change_limit_m, tuple(rows), status)
