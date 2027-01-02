"""Integrate excavation and replacement over overlapping affine surface meshes."""

from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction as F
from itertools import combinations, pairwise

from alignment_checker._validation import finite_number
from alignment_checker.contracts import RevisionRef
from alignment_checker.materials import MaterialMeasure, MaterialRef, MaterialState
from alignment_checker.project import DistanceBasis, SpatialContext
from alignment_checker.stripping import GroundClass
from alignment_checker.survey_volumes import GrossMeasures

type _Vertex = tuple[float, float, float]
type _Triangle = tuple[_Vertex, _Vertex, _Vertex]
type _Point = tuple[F, F]
type _Polygon = tuple[_Point, ...]
type _Elevation = Callable[[_Point], F]
type _Face = tuple[_Polygon, _Elevation]
type _Cell = tuple[_Polygon, tuple[_Elevation, ...]]


@dataclass(frozen=True, slots=True)
class GeologicalSurface:
    """A revisioned set of affine faces as (east, north, RL) triples in metres."""

    ref: RevisionRef
    frame: SpatialContext
    triangles: tuple[_Triangle, ...]


@dataclass(frozen=True, slots=True)
class GeologicalLayer:
    """An interpreted stratum down to its base with a load-specific classification."""

    base: GeologicalSurface
    material: MaterialRef
    disposition: GroundClass


@dataclass(frozen=True, slots=True)
class GeologicalRemoval:
    """Bank excavation and its portion additional to gross cut, by base revision."""

    base: RevisionRef
    material: MaterialRef
    disposition: GroundClass
    bank_m3: F
    additional_m3: F


@dataclass(frozen=True, slots=True)
class GeologicalBalance:
    """Exact geological quantities with provenance and state measures for haul."""

    approval: RevisionRef
    frame: RevisionRef
    ground: RevisionRef
    design: RevisionRef
    bases: tuple[RevisionRef, ...]
    gross: GrossMeasures
    removals: tuple[GeologicalRemoval, ...]
    replacement_m3: F
    measures: tuple[MaterialMeasure, ...]


def _cross(a: _Point, b: _Point, c: _Point) -> F:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _fan(polygon: _Polygon) -> tuple[tuple[_Point, _Point, _Point], ...]:
    return tuple((polygon[0], left, right) for left, right in pairwise(polygon[1:]))


def _area(polygon: _Polygon) -> F:
    return sum((_cross(*triangle) for triangle in _fan(polygon)), F(0)) / 2


def _clip(polygon: _Polygon, height: _Elevation) -> _Polygon:
    """Keep the closed positive side of an affine function, including tangencies."""
    if not polygon:
        return ()
    points: list[_Point] = []
    for left, right in pairwise((*polygon, polygon[0])):
        a, b = height(left), height(right)
        if a >= 0:
            points.append(left)
        if a * b < 0:
            ratio = a / (a - b)
            points.append((left[0] + ratio * (right[0] - left[0]), left[1] + ratio * (right[1] - left[1])))
    return tuple(points)


def _intersect(polygon: _Polygon, face: _Polygon) -> _Polygon:
    for a, b in pairwise((*face, face[0])):
        polygon = _clip(polygon, lambda point: _cross(a, b, point))  # noqa: B023 - evaluated before the next edge
        if not polygon:
            break
    return polygon


def _face(triangle: _Triangle) -> _Face:
    if type(triangle) is not tuple or len(triangle) != 3:
        raise ValueError("Expected three vertices per surface face")
    points: list[_Point] = []
    levels: list[F] = []
    for vertex in triangle:
        if type(vertex) is not tuple or len(vertex) != 3:
            raise ValueError("Expected three coordinates per vertex")
        x, y, z = (F(finite_number(value, "surface coordinate")) for value in vertex)
        points.append((x, y))
        levels.append(z)
    a, b, c = points
    za, zb, zc = levels
    det = _cross(a, b, c)
    if not det:
        raise ValueError("Degenerate surface face")

    def elevation(point: _Point) -> F:
        return za + ((zb - za) * _cross(a, point, c) + (zc - za) * _cross(a, b, point)) / det

    return ((a, b, c) if det > 0 else (a, c, b)), elevation


def _mesh(surface: GeologicalSurface) -> tuple[_Face, ...]:
    if type(surface.triangles) is not tuple or not surface.triangles:
        raise ValueError("Missing surface triangles")
    faces = tuple(_face(triangle) for triangle in surface.triangles)
    for (left, zl), (right, zr) in combinations(faces, 2):
        shared = _intersect(left, right)
        if _area(shared):
            raise ValueError("Overlapping faces in a surface")
        if any(zl(point) != zr(point) for point in shared):
            raise ValueError("Conflicting surface elevations at a seam")
    return faces


def _overlay(cells: tuple[_Cell, ...], mesh: tuple[_Face, ...]) -> tuple[_Cell, ...]:
    result: list[_Cell] = []
    for polygon, levels in cells:
        covered = F(0)
        for face, elevation in mesh:
            intersection = _intersect(polygon, face)
            area = _area(intersection)
            if area:
                covered += area
                result.append((intersection, (*levels, elevation)))
        if covered != _area(polygon):
            raise ValueError("Surface coverage is incomplete over the design footprint")
    return tuple(result)


def _split(polygons: tuple[_Polygon, ...], design: _Elevation, horizon: _Elevation) -> tuple[_Polygon, ...]:
    result: list[_Polygon] = []

    def difference(point: _Point) -> F:
        return design(point) - horizon(point)

    for polygon in polygons:
        values = [difference(point) for point in polygon]
        if min(values) < 0 < max(values):
            result.extend((_clip(polygon, difference), _clip(polygon, lambda point: -difference(point))))
        else:
            result.append(polygon)
    return tuple(result)


def _bearing(levels: tuple[F, ...], layers: tuple[GeologicalLayer, ...]) -> int:
    design, ground, *bases = levels
    target = min(design, ground)
    for index, ((top, base), layer) in enumerate(zip(pairwise((ground, *bases)), layers, strict=True)):
        if layer.disposition is GroundClass.COMPETENT and base < min(target, top):
            return index
    raise ValueError("Unproven competent bearing horizon")


def _midpoint(left: _Point, right: _Point) -> _Point:
    return (left[0] + right[0]) / 2, (left[1] + right[1]) / 2


def _volumes(cells: tuple[_Cell, ...], layers: tuple[GeologicalLayer, ...]) -> tuple[GrossMeasures, list[F], list[F]]:
    area = cut = fill = F(0)
    bank = [F(0)] * len(layers)
    extra = [F(0)] * len(layers)
    for polygon, levels in cells:
        design, ground, *bases = levels
        for upper, lower in pairwise((ground, *bases)):
            if any(upper(point) < lower(point) for point in polygon):
                raise ValueError("Crossed geological horizons")
        parts = (polygon,)
        for horizon in (ground, *bases):
            parts = _split(parts, design, horizon)
        for part in parts:
            for point in (*part, *(_midpoint(a, b) for a, b in pairwise((*part, part[0])))):
                _bearing(tuple(elev(point) for elev in levels), layers)
            for triangle in _fan(part):
                weight = _cross(*triangle) / 6
                if not weight:
                    continue
                # Each integrand is affine here. Average its values at the three corners.
                corners = tuple(tuple(elev(point) for elev in levels) for point in triangle)
                centre = tuple(sum(values, F(0)) / 3 for values in zip(*corners, strict=True))
                bearing = _bearing(centre, layers)
                area += 3 * weight
                for formation, existing, *ends in corners:
                    target = min(formation, existing)
                    cut += weight * (existing - target)
                    fill += weight * (formation - target)
                    for index, (top, base) in enumerate(pairwise((existing, *ends))):
                        if index > bearing:
                            break
                        bottom = min(target, top) if index == bearing else base
                        bank[index] += weight * (top - bottom)
                        extra[index] += weight * max(F(0), min(top, target) - bottom)
    return GrossMeasures(area, cut, fill), bank, extra


def _measure(material: MaterialRef, state: MaterialState, approval: RevisionRef, quantity: F) -> MaterialMeasure:
    try:
        volume = float(quantity)
    except OverflowError as exc:
        raise ValueError("Volume is outside the finite float range") from exc
    if volume <= 0:
        raise ValueError("Volume underflow")
    return MaterialMeasure(material, state, approval, volume_m3=volume)


def classify_geology(
    ground: GeologicalSurface,
    design: GeologicalSurface,
    layers: tuple[GeologicalLayer, ...],
    *,
    gross: GrossMeasures,
    approval: RevisionRef,
    fill: MaterialRef,
    replacement: MaterialRef,
) -> GeologicalBalance:
    """Integrate stripping, unsuitable removal and replacement over the design mesh.

    Parameters
    ----------
    ground, design
        Existing ground and formation in the same ground-metre frame.
        The design mesh defines the complete reviewed construction footprint.
    layers
        Complete ordered layer bases beneath ground, with approved material
        identity and bearing classification for the applied design loads.
    gross, approval
        Independent exact area, cut and fill controls for the same footprint
        and the approval of its ground, design, geology and classifications.
    fill, replacement
        Material revisions specified for gross fill and additional excavation.

    Returns
    -------
    GeologicalBalance
        Exact bank and additional volumes by stratum, plus compacted demand
        and material state measures. Incomplete or inconsistent evidence
        raises ValueError and withholds all quantities.
    """
    if type(approval) is not RevisionRef:
        raise ValueError("Expected a geological review revision")
    if type(gross) is not GrossMeasures or any(
        type(value) is not F for value in (gross.footprint_m2, gross.cut_m3, gross.fill_m3)
    ):
        raise ValueError("Expected exact gross controls")
    if (
        type(layers) is not tuple
        or not layers
        or any(type(layer) is not GeologicalLayer or type(layer.disposition) is not GroundClass for layer in layers)
    ):
        raise ValueError("Expected ordered, classified geological layers")

    surfaces = (design, ground, *(layer.base for layer in layers))
    if any(type(surface) is not GeologicalSurface or type(surface.ref) is not RevisionRef for surface in surfaces):
        raise ValueError("Expected revisioned geological surfaces")
    frame = design.frame
    if (
        type(frame) is not SpatialContext
        or (frame.horizontal_unit, frame.vertical_unit) != ("m", "m")
        or frame.distance_basis is not DistanceBasis.GROUND
        or frame.ref.project_id != approval.project_id
        or any(surface.frame != frame or surface.ref.project_id != approval.project_id for surface in surfaces)
    ):
        raise ValueError("Surfaces must share the reviewed ground-metre frame and datum")
    if len({surface.ref.entity_id for surface in surfaces}) != len(surfaces):
        raise ValueError("Repeated or conflicting surface revisions")
    materials: dict[str, MaterialRef] = {}
    for material in (fill, replacement, *(layer.material for layer in layers)):
        if (
            type(material) is not MaterialRef
            or material.revision.project_id != approval.project_id
            or materials.setdefault(material.revision.entity_id, material) != material
        ):
            raise ValueError("Mixed or conflicting material revisions")

    cells = tuple((polygon, (elevation,)) for polygon, elevation in _mesh(design))
    for surface in surfaces[1:]:
        cells = _overlay(cells, _mesh(surface))
    measured, bank, extra = _volumes(cells, layers)
    if measured != gross:
        raise ValueError("Surface partition differs from gross controls")
    additional = sum(extra, F(0))
    if sum(bank, F(0)) != gross.cut_m3 + additional or any(
        not 0 <= below <= total for total, below in zip(bank, extra, strict=True)
    ):
        raise ValueError("Geological removals do not conserve excavation")
    removals = tuple(
        GeologicalRemoval(layer.base.ref, layer.material, layer.disposition, total, below)
        for layer, total, below in zip(layers, bank, extra, strict=True)
        if total
    )
    measures = [_measure(row.material, MaterialState.BANK, approval, row.bank_m3) for row in removals]
    for material, volume in ((fill, gross.fill_m3), (replacement, additional)):
        if volume:
            measures.append(_measure(material, MaterialState.COMPACTED, approval, volume))
    return GeologicalBalance(
        approval,
        frame.ref,
        ground.ref,
        design.ref,
        tuple(layer.base.ref for layer in layers),
        gross,
        removals,
        additional,
        tuple(measures),
    )
