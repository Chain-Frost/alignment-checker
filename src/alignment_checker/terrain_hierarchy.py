"""Resolve reviewed survey priorities across a complete construction footprint."""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from typing import cast

from shapely import GeometryCollection, MultiPolygon, Point, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from alignment_checker.contracts import RevisionRef
from alignment_checker.spatial import FramedPolygon
from alignment_checker.terrain import XY, FootprintSupport, RasterQuery, RasterSurface, SurfaceSample


@dataclass(frozen=True, slots=True)
class SurveyLayer:
    """A source and its authorised use polygon, independent of data validity."""

    surface: RasterSurface
    mask: FramedPolygon


@dataclass(frozen=True, slots=True)
class AssignedArea:
    """The positive-area region exclusively assigned to one survey."""

    region: FramedPolygon
    surface: RasterSurface
    support: FootprintSupport


@dataclass(frozen=True, slots=True)
class TerrainAssignment:
    """Partition evidence including uncovered regions and one-sided sample access."""

    ref: RevisionRef
    footprint: FramedPolygon
    layers: tuple[SurveyLayer, ...]
    areas: tuple[AssignedArea, ...]
    missing: tuple[Polygon, ...]
    partition_verified: bool
    scenario: str
    stage: str
    maximum_resolution_m: float | None

    @property
    def covered(self) -> bool:
        """Require uninterrupted area support, without asserting seam continuity."""
        return self.partition_verified and not self.missing and all(a.support.covered for a in self.areas)

    def samples(self, xy_m: XY) -> tuple[SurfaceSample, ...]:
        """Return all incident inward sources in priority order, including seam disagreements."""
        query = RasterQuery(self.ref, self.footprint.frame, xy_m, self.scenario, self.stage, self.maximum_resolution_m)
        point = Point(xy_m)
        if not self.footprint.geometry.covers(point):
            raise ValueError("Outside assessed footprint")
        return tuple(
            a.surface.sample(replace(query, surface=a.surface.source.ref))
            for a in self.areas
            if a.region.geometry.covers(point)
        )


def _polygons(g: BaseGeometry) -> Iterator[Polygon]:
    if g.is_empty:
        return
    if isinstance(g, Polygon):
        yield g
    elif isinstance(g, (MultiPolygon, GeometryCollection)):
        for part in cast(Iterable[BaseGeometry], g.geoms):  # pyright: ignore[reportUnknownMemberType]
            yield from _polygons(part)


def assign_terrain(
    ref: RevisionRef,
    footprint: FramedPolygon,
    layers: tuple[SurveyLayer, ...],
    *,
    scenario: str,
    stage: str,
    maximum_resolution_m: float | None = None,
) -> TerrainAssignment:
    """Partition an XY footprint by approved precedence, highest priority first.

    Parameters
    ----------
    ref, footprint
        Assignment revision pinning the masks, ordering and source revisions,
        and the complete design envelope in their common metre frame.
    layers
        Ordered surveys. An assigned NoData hole cannot use a lower priority source.
    scenario, stage, maximum_resolution_m
        Required terrain context and optional largest pixel spacing in metres.

    Returns
    -------
    TerrainAssignment
        Exclusive polygon interiors, support diagnostics and any unassigned area.
    """
    if type(layers) is not tuple or not layers or len({a.surface.source.ref for a in layers}) != len(layers):
        raise ValueError("Expected distinct ordered surveys")
    frame = footprint.frame
    RasterQuery(ref, frame, (0, 0), scenario, stage, maximum_resolution_m)
    masks: dict[RevisionRef, FramedPolygon] = {}
    remaining: BaseGeometry = footprint.geometry
    areas: list[AssignedArea] = []
    for i, layer in enumerate(layers):
        surface, mask = layer.surface, layer.mask
        if surface.frame != frame or mask.frame != frame or surface.source.role != layers[0].surface.source.role:
            raise ValueError("Mixed survey frames or roles")
        if masks.setdefault(mask.ref, mask) != mask:
            raise ValueError("Conflicting survey mask revision")
        overlap = tuple(_polygons(remaining.intersection(mask.geometry)))  # pyright: ignore[reportUnknownMemberType]
        if not overlap:
            continue
        region = FramedPolygon(replace(ref, entity_id=f"{ref.entity_id}/region/{i}"), frame, MultiPolygon(overlap))
        support = surface.check_footprint(
            region, scenario=scenario, stage=stage, maximum_resolution_m=maximum_resolution_m
        )
        areas.append(AssignedArea(region, surface, support))
        remaining = remaining.difference(mask.geometry)  # pyright: ignore[reportUnknownMemberType]
    missing = tuple(_polygons(remaining))
    regions = [a.region.geometry for a in areas]
    parts = [*regions, *missing]
    verified = unary_union(parts).equals(footprint.geometry) and all(
        part.relate_pattern(other, "F********") for i, part in enumerate(parts) for other in parts[:i]
    )
    return TerrainAssignment(
        ref, footprint, layers, tuple(areas), missing, verified, scenario, stage, maximum_resolution_m
    )
