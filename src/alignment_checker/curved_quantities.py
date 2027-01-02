"""Measure continuous gross earthworks on a single circular or tangent plan element."""

from collections.abc import Iterator
from dataclasses import replace
from fractions import Fraction as F
from itertools import pairwise
from math import tau

from alignment_checker._validation import finite_number
from alignment_checker.contracts import RevisionRef
from alignment_checker.events import WitnessScope
from alignment_checker.formation import ComponentOperator, Side, TransitionKind
from alignment_checker.horizontal import HorizontalKind
from alignment_checker.moving_daylight import (
    MovingDaylightCell,
    MovingDaylightWitness,
    MovingKnot,
    MovingSide,
    discover_moving_daylight,
)
from alignment_checker.survey_daylight import (
    SurveyMesh,
    _at,  # pyright: ignore[reportPrivateUsage]
    _edges,  # pyright: ignore[reportPrivateUsage]
    _Face,  # pyright: ignore[reportPrivateUsage]
    _face,  # pyright: ignore[reportPrivateUsage]
    _path,  # pyright: ignore[reportPrivateUsage]
    _runs,  # pyright: ignore[reportPrivateUsage]
    _seam,  # pyright: ignore[reportPrivateUsage]
    _strip,  # pyright: ignore[reportPrivateUsage]
)
from alignment_checker.survey_volumes import GrossMeasures, SurveyQuantities
from alignment_checker.vertical import GradeLine

type _Range = tuple[F, F]
type _Path = tuple[tuple[F, F], ...]


def _seams(scope: WitnessScope, length: F, left: RevisionRef, right: RevisionRef) -> dict[F, dict[Side, RevisionRef]]:
    transitions: dict[F, dict[Side, RevisionRef]] = {F(0): {Side.LEFT: left, Side.RIGHT: right}, length: {}}
    current = transitions[F(0)].copy()
    for binding in sorted(scope.model.transitions, key=lambda binding: binding.transition.start_m):
        change = binding.transition
        station = F(change.start_m)
        if change.kind is not TransitionKind.ABRUPT or not 0 < station < length:
            raise ValueError("Only interior abrupt treatment seams are supported")
        if change.endpoint_policy != scope.model.endpoint_policy or current[binding.side] != change.source:
            raise ValueError("Treatment seam conflicts with its source treatment or endpoint policy")
        current[binding.side] = change.target
        transitions.setdefault(station, {})[binding.side] = change.target
    return transitions


def _strips(faces: tuple[_Face, ...], band: _Range, limits: set[F]) -> Iterator[tuple[_Range, tuple[_Face, ...]]]:
    start, end = band
    splits = {start, end}
    starts: dict[F, list[int]] = {}
    ends: dict[F, list[int]] = {}
    left, right = max(limits), min(limits)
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
            for limit in limits:
                if min(u, v) < limit < max(u, v):
                    station = a + (b - a) * (limit - u) / (v - u)
                    if lo < station < hi:
                        splits.add(station)
    active: set[int] = set()
    for lo, hi in pairwise(sorted(splits)):
        active.difference_update(ends.get(lo, ()))
        active.update(starts.get(lo, ()))
        yield (lo, hi), tuple(faces[i] for i in active)


def _terrain(side: MovingSide, path: _Path) -> MovingSide:
    # Lifting by the relative design heights leaves terrain minus axis grade,
    # a common datum on either side of the treatment seam.
    def elevation(u: F) -> F:
        a, b = next((a, b) for a, b in pairwise(path) if a[0] <= u <= b[0])
        return _at(a, b, u)

    runs = tuple(
        tuple(
            MovingKnot(
                knot.offsets_m,
                (
                    knot.signed_heights_m[0] + elevation(knot.offsets_m[0]),
                    knot.signed_heights_m[1] + elevation(knot.offsets_m[1]),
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
    seams: dict[F, dict[Side, RevisionRef]],
    fall: F,
    curvature: F,
) -> tuple[MovingDaylightWitness, ...]:
    walls = {c.slot for c in scope.model.template.components if c.component.operator is ComponentOperator.WALL}
    treatments = {t.ref: t for t in scope.model.treatments if not any(leg.slot in walls for leg in t.legs)}
    result: list[MovingDaylightWitness] = []
    selected: dict[Side, RevisionRef] = {}
    previous: dict[Side, _Path] = {}
    for start, end in pairwise(sorted(seams)):
        selected.update(seams[start])
        if any(key not in treatments for key in selected.values()):
            raise ValueError("Unknown or unsupported treatment")
        paths = {
            direction: _path(treatments[selected[direction]], sign * fall)
            for direction, sign in ((Side.LEFT, 1), (Side.RIGHT, -1))
        }
        limits = {u for u, _ in paths[Side.LEFT]} | {-u for u, _ in paths[Side.RIGHT]}
        if min(1 - curvature * u for u in limits) <= 0:
            raise ValueError("Treatment search reaches or crosses the centre of curvature")

        for span, active in _strips(faces, (start, end), limits):
            sides: list[MovingSide] = []
            for direction, sign in ((Side.LEFT, 1), (Side.RIGHT, -1)):
                path = paths[direction]
                panels = [panel for face in active for panel in _strip(face, span, sign, grade, path)]
                side = MovingSide(direction, selected[direction], _runs(panels))
                if result:
                    before = result[-1].sides[len(sides)]
                    old_path = previous[direction]
                    if old_path == path:
                        _seam(before, side)
                    else:
                        _seam(_terrain(before, old_path), _terrain(side, path))
                sides.append(side)
            ref = replace(source, entity_id=f"{source.entity_id}/span/{len(result)}")
            result.append(MovingDaylightWitness(ref, scope, *span, tuple(sides)))
            previous = paths
    return tuple(result)


def _section(cell: MovingDaylightCell, station: F, curvature: F) -> GrossMeasures:
    limit = cell.offset_at(station)
    witness = cell.witness
    if limit is None or witness is None:
        raise ValueError("Missing first daylight")
    t = (station - F(witness.start_m)) / (F(witness.end_m) - F(witness.start_m))

    def point(knot: MovingKnot) -> tuple[F, F]:
        a, b = knot.offsets_m
        c, d = knot.signed_heights_m
        return a + t * (b - a), c + t * (d - c)

    side = next(side for side in witness.sides if side.side is cell.side)
    k = curvature if cell.side is Side.LEFT else -curvature
    cut = fill = F(0)
    for a, b in pairwise(side.runs[0]):
        x, h = point(a)
        y, j = point(b)
        if x >= limit:
            break
        if y > limit:
            y, j = limit, F(0)
        pieces = ((x, h), (x + (y - x) * h / (h - j), F(0)), (y, j)) if h * j < 0 else ((x, h), (y, j))
        for (lo, p), (hi, q) in pairwise(pieces):
            width = hi - lo
            area = width * (p + q) / 2
            moment = width * ((2 * lo + hi) * p + (lo + 2 * hi) * q) / 6
            adjusted = area - k * moment
            if p + q >= 0:
                cut += adjusted
            else:
                fill -= adjusted
    return GrossMeasures(limit - k * limit**2 / 2, cut, fill)


def curved_quantities(
    scope: WitnessScope,
    mesh: SurveyMesh,
    *,
    source: RevisionRef,
    left: RevisionRef,
    right: RevisionRef,
    crossfall: float,
) -> SurveyQuantities:
    """Measure a single subturn circular arc or tangent to first daylight.

    Parameters
    ----------
    scope : WitnessScope
        Geometry with one constant grade and previously resolved side treatments.
        Model transitions may declare abrupt changes with a common endpoint policy.
    mesh : SurveyMesh
        Explicit triangle faces planar in canonical station, signed left-positive
        horizontal offset and absolute RL, all in metres on the scope datum.
    source : RevisionRef
        Derivation revision identifying geometry, survey model and resolved inputs.
    left, right : RevisionRef
        Treatment revisions on the respective sides before any declared seams.
    crossfall : float
        Constant design rise per metre of signed offset about the profile axis.

    Returns
    -------
    SurveyQuantities
        Exact partition evidence and, for complete coverage, gross horizontal
        footprint area (m²) and separate in-place cut and fill (m³).
        Inspect the partition for binary64 station handoff status.

    Raises
    ------
    ValueError
        Unsupported geometry, scope, treatment, or inconsistent survey evidence.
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
        or g.plan.elements[0].kind not in (HorizontalKind.TANGENT, HorizontalKind.ARC)
        or len(g.profile.elements) != 1
        or not isinstance(g.profile.elements[0], GradeLine)
    ):
        raise ValueError("Expected a single tangent or circular arc and one grade")
    length = F(d.length_m)
    curvature = F(g.plan.elements[0].start_curvature_per_m)
    if abs(curvature * length) >= F(tau):
        raise ValueError("Arc must sweep less than one complete turn")
    if type(mesh.faces) is not tuple:
        raise ValueError("Expected immutable survey faces")

    seams = _seams(scope, length, left, right)
    fall = F(finite_number(crossfall, "crossfall"))
    witnesses = _witnesses(scope, tuple(map(_face, mesh.faces)), g.profile.elements[0], source, seams, fall, curvature)
    partition = discover_moving_daylight(scope, witnesses)
    if any(cell.issue is not None or cell.first is None for cell in partition.cells):
        return SurveyQuantities(partition, None)

    area = cut = fill = F(0)
    for cell in partition.cells:
        span = cell.end_m - cell.start_m
        if not span:
            continue
        # For these planar faces and fixed paths, zero tracks are affine
        # between events. Their transverse first moments are at most cubic.
        for node, weight in ((1, 3), (3, 2), (5, 3)):
            section = _section(cell, cell.start_m + span * node / 6, curvature)
            scale = span * weight / 8
            area += section.footprint_m2 * scale
            cut += section.cut_m3 * scale
            fill += section.fill_m3 * scale
    return SurveyQuantities(partition, GrossMeasures(area, cut, fill))
