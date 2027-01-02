"""Integrate gross earthworks on a compound alignment with affine design faces."""

from bisect import bisect_right
from collections.abc import Iterator
from dataclasses import replace
from fractions import Fraction as F
from itertools import pairwise
from math import pi, remainder, tau

from alignment_checker._validation import finite_number
from alignment_checker.contracts import EngineeringLocation, RevisionRef
from alignment_checker.curved_quantities import (
    _section as _measure_section,  # pyright: ignore[reportPrivateUsage]
)
from alignment_checker.events import WitnessScope
from alignment_checker.formation import ComponentOperator, Side, Transition, TransitionKind
from alignment_checker.geometry import Approach
from alignment_checker.horizontal import HorizontalAlignment, HorizontalElement
from alignment_checker.moving_daylight import (
    MovingDaylightWitness,
    MovingKnot,
    MovingSide,
    discover_moving_daylight,
)
from alignment_checker.sections import SectionModel
from alignment_checker.survey_daylight import (
    SurveyMesh,
    _at,  # pyright: ignore[reportPrivateUsage]
    _edges,  # pyright: ignore[reportPrivateUsage]
    _Face,  # pyright: ignore[reportPrivateUsage]
    _face,  # pyright: ignore[reportPrivateUsage]
    _path,  # pyright: ignore[reportPrivateUsage]
    _runs,  # pyright: ignore[reportPrivateUsage]
    _seam,  # pyright: ignore[reportPrivateUsage]
)
from alignment_checker.survey_daylight import (
    _section as _survey_section,  # pyright: ignore[reportPrivateUsage]
)
from alignment_checker.survey_volumes import GrossMeasures, SurveyQuantities
from alignment_checker.vertical import GradeLine

type _Span = tuple[F, F]
type _Path = tuple[_Span, ...]
type _Paths = tuple[_Path, _Path]
_DIRECTIONS = ((Side.LEFT, 1), (Side.RIGHT, -1))


def _plan_limits(plan: HorizontalAlignment, offsets: _Span) -> None:
    turn_bound = F(0)
    for element in plan.elements:
        start, end = F(element.start_s_m), F(element.end_s_m)
        if end - start != F(element.length_m):
            raise ValueError("Compound plan requires exact canonical element lengths")
        k0, k1 = F(element.start_curvature_per_m), F(element.end_curvature_per_m)
        if any(1 - k * u <= 0 for k in (k0, k1) for u in offsets):
            raise ValueError("Treatment search reaches or crosses the centre of curvature")
        turn_bound += (end - start) * (abs(k0) + abs(k1)) / 2
    if turn_bound >= F(pi / 2):
        raise ValueError("Compound plan exceeds the supported injective turn bound")
    domain = plan.domain
    for element in plan.elements[1:]:
        location = EngineeringLocation(domain.ref, domain.spatial_context, element.start_s_m)
        before = plan.evaluate(location, approach=Approach.FROM_LOWER_S)
        after = plan.evaluate(location, approach=Approach.FROM_HIGHER_S)
        if (before.east_m, before.north_m) != (after.east_m, after.north_m) or remainder(
            before.heading_rad - after.heading_rad, tau
        ) != 0:
            raise ValueError("Compound plan requires coincident positions and tangent directions at joins")


def _schedule(model: SectionModel, side: Side, initial: RevisionRef, length: F) -> tuple[Transition, ...]:
    changes = tuple(
        sorted(
            (binding.transition for binding in model.transitions if binding.side is side),
            key=lambda transition: transition.start_m,
        )
    )
    for change in changes:
        if change.source != initial or change.endpoint_policy != model.endpoint_policy:
            raise ValueError("Treatment transition conflicts with its source treatment or endpoint policy")
        if change.end_m > length or (change.kind is TransitionKind.ABRUPT and change.start_m in (0, length)):
            raise ValueError("Treatment transition lies outside its supported station domain")
        if change.kind is TransitionKind.CONTINUOUS and change.method != model.linear_method:
            raise ValueError("Continuous treatment transition requires the bound linear method")
        initial = change.target
    return changes


def _blend(paths: _Paths, t: F) -> _Path:
    a, b = paths
    return tuple((u + t * (v - u), z + t * (w - z)) for (u, z), (v, w) in zip(a, b, strict=True))


def _band(
    span: _Span, changes: tuple[Transition, ...], initial: RevisionRef, paths: dict[RevisionRef, _Path]
) -> tuple[RevisionRef, _Paths]:
    start, end = span
    for change in changes:
        if end <= change.start_m:
            break
        if start >= change.end_m:
            initial = change.target
        else:
            lo, hi = F(change.start_m), F(change.end_m)
            ends = paths[change.source], paths[change.target]
            return initial, (_blend(ends, (start - lo) / (hi - lo)), _blend(ends, (end - lo) / (hi - lo)))
    return initial, (paths[initial], paths[initial])


def _strips(faces: tuple[_Face, ...], band: _Span, limits: set[_Span]) -> Iterator[tuple[_Span, tuple[_Face, ...]]]:
    start, end = band
    splits = {start, end}
    starts: dict[F, list[int]] = {}
    ends: dict[F, list[int]] = {}
    left, right = max(map(max, limits)), min(map(min, limits))
    for i, face in enumerate(faces):
        lo = max(start, min(p[0] for p in face))
        hi = min(end, max(p[0] for p in face))
        if lo >= hi or max(p[1] for p in face) < right or min(p[1] for p in face) > left:
            continue
        starts.setdefault(lo, []).append(i)
        ends.setdefault(hi, []).append(i)
        splits.update((lo, hi))
        for (a, u, _), (b, v, _) in _edges(face):
            if lo < a < hi:
                splits.add(a)
            edge_lo, edge_hi = max(lo, min(a, b)), min(hi, max(a, b))
            if edge_lo >= edge_hi:
                continue
            for p, q in limits:
                d0 = u - p - (q - p) * (a - start) / (end - start)
                d1 = v - p - (q - p) * (b - start) / (end - start)
                if d0 * d1 < 0:
                    station = a + (b - a) * d0 / (d0 - d1)
                    if edge_lo < station < edge_hi:
                        splits.add(station)
    active: set[int] = set()
    for lo, hi in pairwise(sorted(splits)):
        active.difference_update(ends.get(lo, ()))
        active.update(starts.get(lo, ()))
        yield (lo, hi), tuple(faces[i] for i in active)


def _panels(
    face: _Face, span: _Span, sign: int, grade: GradeLine, paths: _Paths
) -> list[tuple[MovingKnot, MovingKnot]]:
    sections: list[tuple[_Span, _Span]] = []
    for station in span:
        p, q = _survey_section(face, station)
        sections.append((p, q) if sign == 1 else ((-q[0], q[1]), (-p[0], p[1])))
    panels: list[tuple[MovingKnot, MovingKnot]] = []
    for first, last in zip(pairwise(paths[0]), pairwise(paths[1]), strict=True):
        edge: list[_Span] = []
        for station, (p, q), (a, b) in zip(span, sections, (first, last), strict=True):
            lo, hi = max(p[0], a[0]), min(q[0], b[0])
            if lo > hi:
                break
            pivot = F(grade.z_start_m) + F(grade.grade_start_dz_ds) * station
            for u in (lo, hi):
                edge.append((u, _at(p, q, u) - pivot - _at(a, b, u)))
        if len(edge) == 4:
            x, y, w, z = edge
            if x[0] < y[0] or w[0] < z[0]:
                panels.append((MovingKnot((x[0], w[0]), (x[1], w[1])), MovingKnot((y[0], z[0]), (y[1], z[1]))))
    return panels


def _terrain(side: MovingSide, paths: _Paths) -> MovingSide:
    def elevation(path: _Path, u: F) -> F:
        a, b = next((a, b) for a, b in pairwise(path) if a[0] <= u <= b[0])
        return _at(a, b, u)

    runs = tuple(
        tuple(
            MovingKnot(
                knot.offsets_m,
                (
                    knot.signed_heights_m[0] + elevation(paths[0], knot.offsets_m[0]),
                    knot.signed_heights_m[1] + elevation(paths[1], knot.offsets_m[1]),
                ),
            )
            for knot in run
        )
        for run in side.runs
    )
    return replace(side, runs=runs)


def _witnesses(
    scope: WitnessScope,
    faces: tuple[_Face, ...],
    grade: GradeLine,
    source: RevisionRef,
    initial: tuple[RevisionRef, RevisionRef],
    fall: F,
) -> tuple[MovingDaylightWitness, ...]:
    plan = scope.geometry.plan
    length = F(plan.domain.length_m)
    model = scope.model
    walls = {part.slot for part in model.template.components if part.component.operator is ComponentOperator.WALL}
    treatments = {t.ref: t for t in model.treatments if not any(leg.slot in walls for leg in t.legs)}
    boundaries = {F(0), length, *(F(element.start_s_m) for element in plan.elements)}
    side_data: list[tuple[Side, int, RevisionRef, tuple[Transition, ...], dict[RevisionRef, _Path]]] = []
    extents: list[F] = []
    for (side, sign), key in zip(_DIRECTIONS, initial, strict=True):
        changes = _schedule(model, side, key, length)
        used = {key, *(change.target for change in changes)}
        if not used <= treatments.keys():
            raise ValueError("Unknown or unsupported treatment")
        paths = {ref: _path(treatments[ref], sign * fall) for ref in used}
        extents.append(sign * max(path[-1][0] for path in paths.values()))
        for change in changes:
            boundaries.update((F(change.start_m), F(change.end_m)))
            if change.kind is TransitionKind.CONTINUOUS:
                a, b = treatments[change.source], treatments[change.target]
                if (
                    a.platform_slot != b.platform_slot
                    or tuple((leg.slot, leg.daylight) for leg in a.legs)
                    != tuple((leg.slot, leg.daylight) for leg in b.legs)
                    or any(
                        F(x.rise_m) * F(y.run_m) != F(y.rise_m) * F(x.run_m)
                        for x, y in zip(a.legs, b.legs, strict=True)
                    )
                ):
                    raise ValueError("Continuous transitions require matching slots, daylight flags and leg slopes")
        side_data.append((side, sign, key, changes, paths))
    _plan_limits(plan, (extents[1], extents[0]))

    previous_paths: dict[Side, _Paths] = {}
    result: list[MovingDaylightWitness] = []
    for start, end in pairwise(sorted(boundaries)):
        bands = [
            (side, sign, *_band((start, end), changes, key, paths)) for side, sign, key, changes, paths in side_data
        ]
        limits = {(sign * p, sign * q) for _, sign, _, (a, b) in bands for (p, _), (q, _) in zip(a, b, strict=True)}
        for span, active in _strips(faces, (start, end), limits):
            sides: list[MovingSide] = []
            for direction, sign, key, band_paths in bands:
                a, b = (_blend(band_paths, (station - start) / (end - start)) for station in span)
                panels = [panel for face in active for panel in _panels(face, span, sign, grade, (a, b))]
                side = MovingSide(direction, key, _runs(panels))
                if result:
                    before = result[-1].sides[len(sides)]
                    previous = previous_paths[direction]
                    if previous[1] == a:
                        _seam(before, side)
                    else:
                        _seam(_terrain(before, previous), _terrain(side, (a, b)))
                sides.append(side)
                previous_paths[direction] = a, b
            ref = replace(source, entity_id=f"{source.entity_id}/span/{len(result)}")
            result.append(MovingDaylightWitness(ref, scope, *span, tuple(sides)))
    return tuple(result)


def _curvature(element: HorizontalElement, station: F) -> F:
    a, b = F(element.start_curvature_per_m), F(element.end_curvature_per_m)
    return a + (b - a) * (station - F(element.start_s_m)) / F(element.length_m)


def compound_quantities(
    scope: WitnessScope,
    mesh: SurveyMesh,
    *,
    source: RevisionRef,
    left: RevisionRef,
    right: RevisionRef,
    crossfall: float,
) -> SurveyQuantities:
    """Measure gross footprint, cut and fill along a bounded compound plan.

    Parameters
    ----------
    scope : WitnessScope
        Pinned compound horizontal plan, single constant grade and formation
        model. Side-treatment applicability is resolved for the full domain.
        Linear transitions preserve component order, slopes and daylight flags.
    mesh : SurveyMesh
        Explicit terrain triangles planar in canonical station, signed
        left-positive horizontal offset and absolute RL, in metres.
    source : RevisionRef
        Derivation revision identifying the survey, geometry and treatment inputs.
    left, right : RevisionRef
        Initial treatment revisions on their respective sides.
    crossfall : float
        Constant rise per metre of signed offset about the profile axis.

    Returns
    -------
    SurveyQuantities
        Exact daylight partition and, with complete coverage, horizontal area
        in m² and separate in-place cut and fill in m³. Inspect partition status
        before handing rational split stations to binary64 consumers.

    Raises
    ------
    ValueError
        Unsupported geometry or transition, stale inputs or contradictory survey.
    """
    geometry = scope.geometry
    plan = geometry.plan
    domain = plan.domain
    if (mesh.terrain, mesh.alignment, mesh.frame, mesh.datum) != (
        scope.terrain,
        domain.ref,
        domain.spatial_context,
        geometry.profile.vertical_datum,
    ) or source.project_id != domain.ref.project_id:
        raise ValueError("Survey scope, frame or datum mismatch")
    grades = geometry.profile.elements
    if len(grades) != 1 or not isinstance(grade := grades[0], GradeLine):
        raise ValueError("Expected one constant grade")
    if type(mesh.faces) is not tuple:
        raise ValueError("Expected immutable survey faces")

    fall = F(finite_number(crossfall, "crossfall"))
    witnesses = _witnesses(scope, tuple(map(_face, mesh.faces)), grade, source, (left, right), fall)
    partition = discover_moving_daylight(scope, witnesses)
    if any(cell.issue is not None or cell.first is None for cell in partition.cells):
        return SurveyQuantities(partition, None)

    starts = tuple(F(element.start_s_m) for element in plan.elements)
    area = cut = fill = F(0)
    for cell in partition.cells:
        duration = cell.end_m - cell.start_m
        if not duration:
            continue
        element = plan.elements[bisect_right(starts, cell.start_m) - 1]
        # Open five-point Newton-Cotes integrates degree <= 5. The
        # curvature-weighted volume polynomial has degree <= 4.
        for node, weight in enumerate((11, -14, 26, -14, 11), start=1):
            station = cell.start_m + duration * node / 6
            section = _measure_section(cell, station, _curvature(element, station))
            scale = duration * weight / 20
            area += section.footprint_m2 * scale
            cut += section.cut_m3 * scale
            fill += section.fill_m3 * scale
    return SurveyQuantities(partition, GrossMeasures(area, cut, fill))
