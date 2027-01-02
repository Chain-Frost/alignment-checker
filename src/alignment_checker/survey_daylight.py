"""Slice a surveyed triangular surface along a tangent in station-offset coordinates."""

from dataclasses import dataclass, replace
from fractions import Fraction as F
from itertools import pairwise

from alignment_checker._validation import finite_number
from alignment_checker.contracts import RevisionRef
from alignment_checker.events import WitnessScope
from alignment_checker.formation import ComponentOperator, Side
from alignment_checker.horizontal import HorizontalKind
from alignment_checker.moving_daylight import MovingDaylightWitness, MovingKnot, MovingSide
from alignment_checker.sections import SideTreatment
from alignment_checker.vertical import GradeLine

type Point = tuple[float, float, float]
type _XYZ = tuple[F, F, F]
type _Face = tuple[_XYZ, ...]
type _Pair = tuple[F, F]
type _Span = tuple[MovingKnot, MovingKnot]


@dataclass(frozen=True, slots=True)
class SurveyMesh:
    """Survey revision and explicit faces in (station, signed offset, absolute RL) metres."""

    terrain: RevisionRef
    alignment: RevisionRef
    frame: RevisionRef
    datum: str
    faces: tuple[tuple[Point, Point, Point], ...]


def _face(vertices: tuple[Point, Point, Point]) -> _Face:
    if type(vertices) is not tuple or len(vertices) != 3:
        raise ValueError("A survey triangle requires three vertices")
    points: list[_XYZ] = []
    for p in vertices:
        if type(p) is not tuple or len(p) != 3:
            raise ValueError("Expected station, offset and elevation")
        x, y, z = p
        points.append((F(finite_number(x, "station")), F(finite_number(y, "offset")), F(finite_number(z, "RL"))))
    (a, b, _), (c, d, _), (e, f, _) = points
    if (c - a) * (f - b) == (e - a) * (d - b):
        raise ValueError("Degenerate survey triangle in plan")
    return tuple(points)


def _edges(face: _Face) -> tuple[tuple[_XYZ, _XYZ], ...]:
    return tuple(pairwise((*face, face[0])))


def _section(face: _Face, s: F) -> tuple[_Pair, _Pair]:
    pts: list[_Pair] = []
    for (a, u, z), (b, v, w) in _edges(face):
        if a == s:
            pts.append((u, z))
        if min(a, b) < s < max(a, b):
            t = (s - a) / (b - a)
            pts.append((u + t * (v - u), z + t * (w - z)))
    return min(pts), max(pts)


def _path(treatment: SideTreatment, fall: F) -> tuple[_Pair, ...]:
    u = F(treatment.width_m)
    z = u * fall
    points = [(F(0), F(0)), (u, z)]
    for leg in treatment.legs:
        u += F(leg.run_m)
        z += F(leg.rise_m)
        points.append((u, z))
    return tuple(points)


def _at(left: _Pair, right: _Pair, u: F) -> F:
    a, z = left
    b, w = right
    return z if a == b else z + (w - z) * (u - a) / (b - a)


def survey_section(
    mesh: SurveyMesh, station_m: float, lower_offset_m: float | F, upper_offset_m: float | F
) -> tuple[tuple[F, F], ...]:
    """Return an exact, continuously covered transverse survey section.

    Parameters
    ----------
    mesh
        Survey faces in canonical station-offset-RL metres. The caller binds
        the survey revision, alignment, frame and datum.
    station_m, lower_offset_m, upper_offset_m
        Interior canonical station and signed metre limits of the section.

    Returns
    -------
    tuple
        Exact (signed offset, RL) knots, ordered towards canonical left. The
        survey limits from both station directions must describe one polyline.
    """
    if type(mesh.faces) is not tuple:
        raise ValueError("Expected immutable survey faces")
    station = F(finite_number(station_m, "station"))
    lower = lower_offset_m if isinstance(lower_offset_m, F) else F(finite_number(lower_offset_m, "lower offset"))
    upper = upper_offset_m if isinstance(upper_offset_m, F) else F(finite_number(upper_offset_m, "upper offset"))
    if not lower < upper:
        raise ValueError("Expected an increasing section offset interval")
    before: list[tuple[_Pair, _Pair]] = []
    after: list[tuple[_Pair, _Pair]] = []
    for vertices in mesh.faces:
        face = _face(vertices)
        low, high = min(p[0] for p in face), max(p[0] for p in face)
        if low <= station <= high:
            a, b = _section(face, station)
            start, end = max(lower, a[0]), min(upper, b[0])
            if start < end:
                segment = ((start, _at(a, b, start)), (end, _at(a, b, end)))
                if low < station:
                    before.append(segment)
                if station < high:
                    after.append(segment)

    def polyline(segments: list[tuple[_Pair, _Pair]]) -> tuple[_Pair, ...]:
        if not segments:
            raise ValueError("Missing survey coverage at the crossing station")
        points = [min(segments)[0]]
        if points[0][0] != lower:
            raise ValueError("Missing survey coverage within the section")
        for inner, outer in sorted(segments):
            if inner != points[-1]:
                raise ValueError("Gapped, conflicting or overlapping survey section")
            if len(points) > 1 and _at(points[-2], outer, inner[0]) == inner[1]:
                points.pop()
            points.append(outer)
        if points[-1][0] != upper:
            raise ValueError("Missing survey coverage within the section")
        return tuple(points)

    points = polyline(before)
    if points != polyline(after):
        raise ValueError("Conflicting terrain across the survey station seam")
    return points


def _strip(face: _Face, stations: _Pair, sign: int, grade: GradeLine, path: tuple[_Pair, ...]) -> list[_Span]:
    sections: list[tuple[_Pair, _Pair]] = []
    for s in stations:
        p, q = _section(face, s)
        sections.append((p, q) if sign == 1 else ((-q[0], q[1]), (-p[0], p[1])))
    panels: list[_Span] = []
    for a, b in pairwise(path):
        edge: list[_Pair] = []
        for s, (p, q) in zip(stations, sections, strict=True):
            lo, hi = max(p[0], a[0]), min(q[0], b[0])
            if lo > hi:
                break
            pivot = F(grade.z_start_m) + F(grade.grade_start_dz_ds) * s
            for u in (lo, hi):
                edge.append((u, _at(p, q, u) - pivot - _at(a, b, u)))
        if len(edge) == 4:
            x, y, w, z = edge
            if x[0] < y[0] or w[0] < z[0]:
                panels.append((MovingKnot((x[0], w[0]), (x[1], w[1])), MovingKnot((y[0], z[0]), (y[1], z[1]))))
    return panels


def _runs(panels: list[_Span]) -> tuple[tuple[MovingKnot, ...], ...]:
    runs: list[list[MovingKnot]] = []
    for a, b in sorted(panels, key=lambda span: span[0].offsets_m):
        if runs and runs[-1][-1] == a:
            runs[-1].append(b)
        else:
            if runs and any(x > y for x, y in zip(runs[-1][-1].offsets_m, a.offsets_m, strict=True)):
                raise ValueError("Overlapping survey triangles")
            runs.append([a, b])
    return tuple(tuple(run) for run in runs)


def _seam(before: MovingSide, after: MovingSide) -> None:
    def limits(side: MovingSide, i: int) -> list[tuple[_Pair, _Pair]]:
        return [
            ((a.offsets_m[i], a.signed_heights_m[i]), (b.offsets_m[i], b.signed_heights_m[i]))
            for run in side.runs
            for a, b in pairwise(run)
        ]

    left, right = limits(before, 1), limits(after, 0)
    j = 0
    for p, q in left:
        while j < len(right) and right[j][1][0] < p[0]:
            j += 1
        k = j
        while k < len(right) and right[k][0][0] <= q[0]:
            a, b = right[k]
            for u in (max(a[0], p[0]), min(b[0], q[0])):
                if _at(p, q, u) != _at(a, b, u):
                    raise ValueError("Survey RL conflict across a station seam")
            k += 1


def survey_witnesses(
    scope: WitnessScope,
    mesh: SurveyMesh,
    *,
    source: RevisionRef,
    left: RevisionRef,
    right: RevisionRef,
    crossfall: float,
) -> tuple[MovingDaylightWitness, ...]:
    """Derive inward side limits from explicit planar survey triangles.

    Parameters
    ----------
    scope, mesh
        Fixed tangent and grade with survey vertices in its pinned local frame.
    source
        Unique derivation revision covering inputs, treatments and crossfall.
    left, right
        Independently resolved fixed treatment revisions for the entire span.
    crossfall
        Constant rise per metre towards positive (left) offset about the axis.

    Returns
    -------
    tuple of MovingDaylightWitness
        Exact panel tracks for moving daylight discovery, retaining uncovered runs.

    Raises
    ------
    ValueError
        Stale scope, unsupported geometry, invalid or conflicting triangles.
    """
    g = scope.geometry
    d = g.plan.domain
    if (mesh.terrain, mesh.alignment, mesh.frame, mesh.datum) != (
        scope.terrain,
        d.ref,
        d.spatial_context,
        g.profile.vertical_datum,
    ) or source.project_id != d.ref.project_id:
        raise ValueError("Survey scope, frame or datum mismatch")
    if (
        len(g.plan.elements) != 1
        or g.plan.elements[0].kind is not HorizontalKind.TANGENT
        or len(g.profile.elements) != 1
        or not isinstance(g.profile.elements[0], GradeLine)
        or scope.model.transitions
    ):
        raise ValueError("Expected a single tangent, grade and fixed treatments")
    grade = g.profile.elements[0]
    if type(mesh.faces) is not tuple:
        raise ValueError("Expected immutable survey faces")
    fall = F(finite_number(crossfall, "crossfall"))
    treatments = {t.ref: t for t in scope.model.treatments}
    walls = {c.slot for c in scope.model.template.components if c.component.operator is ComponentOperator.WALL}
    if any(key not in treatments or any(leg.slot in walls for leg in treatments[key].legs) for key in (left, right)):
        raise ValueError("Unknown or unsupported treatment")
    paths = (
        (Side.LEFT, 1, left, _path(treatments[left], fall)),
        (Side.RIGHT, -1, right, _path(treatments[right], -fall)),
    )
    limits = {sign * u for _, sign, _, path in paths for u, _ in path}
    length = F(d.length_m)
    splits = {F(0), length}
    starts: dict[F, list[int]] = {}
    ends: dict[F, list[int]] = {}
    faces = tuple(map(_face, mesh.faces))
    for i, face in enumerate(faces):
        lo = max(F(0), min(p[0] for p in face))
        hi = min(length, max(p[0] for p in face))
        if lo >= hi or max(p[1] for p in face) < min(limits) or min(p[1] for p in face) > max(limits):
            continue
        starts.setdefault(lo, []).append(i)
        ends.setdefault(hi, []).append(i)
        splits.update((lo, hi))
        for (a, u, _), (b, v, _) in _edges(face):
            if lo < a < hi:
                splits.add(a)
            for h in limits:
                if min(u, v) < h < max(u, v):
                    s = a + (b - a) * (h - u) / (v - u)
                    if lo < s < hi:
                        splits.add(s)
    active: set[int] = set()
    result: list[MovingDaylightWitness] = []
    for i, (start, end) in enumerate(pairwise(sorted(splits))):
        active.difference_update(ends.get(start, ()))
        active.update(starts.get(start, ()))
        sides: list[MovingSide] = []
        for direction, sign, key, path in paths:
            panels = [panel for j in active for panel in _strip(faces[j], (start, end), sign, grade, path)]
            side = MovingSide(direction, key, _runs(panels))
            if result:
                _seam(result[-1].sides[len(sides)], side)
            sides.append(side)
        ref = replace(source, entity_id=f"{source.entity_id}/span/{i}")
        result.append(MovingDaylightWitness(ref, scope, start, end, tuple(sides)))
    return tuple(result)
