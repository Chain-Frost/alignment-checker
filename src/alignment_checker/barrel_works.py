"""Screen external cover and quantities for one straight concrete culvert arrangement."""

from dataclasses import dataclass
from fractions import Fraction
from itertools import pairwise
from math import isfinite, pi
from typing import TYPE_CHECKING

from alignment_checker._validation import finite_number
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.criteria import Bound, Criterion, Severity

if TYPE_CHECKING:
    from alignment_checker.culvert_catalogue import Installation
    from alignment_checker.culvert_geometry import CulvertGeometry


@dataclass(frozen=True, slots=True)
class BarrelEnvelope:
    """Uniform wall thickness and clear gap between identical units, in metres."""

    wall_m: float
    gap_m: float


@dataclass(frozen=True, slots=True)
class LevelSegment:
    """Affine elevation over an interval of horizontal barrel distance in metres."""

    start_m: float
    end_m: float
    start_rl_m: float
    end_rl_m: float


@dataclass(frozen=True, slots=True)
class CoverSurface:
    """Declared cover domain and surface RL measured against the crown plane."""

    source: RevisionRef
    start_m: float
    end_m: float
    segments: tuple[LevelSegment, ...]


@dataclass(frozen=True, slots=True)
class Headwall:
    """Centred portal slab extending outward from the end of the barrel."""

    width_m: float
    height_m: float
    thickness_m: float
    below_invert_m: float


@dataclass(frozen=True, slots=True)
class Trench:
    """Gross rectangular trench with a floor parallel to the inverts."""

    source: RevisionRef
    width_m: float
    below_invert_m: float
    existing_surface: tuple[LevelSegment, ...]


@dataclass(frozen=True, slots=True)
class WorksGeometry:
    """Explicit construction geometry for a pinned option, site, stage and datum.

    The revision identifies the whole input including each component's absence
    where its evidence has yet to be supplied.
    """

    ref: RevisionRef
    site: RevisionRef
    option: RevisionRef
    stock: RevisionRef
    stage: RevisionRef
    frame: RevisionRef
    datum: str
    envelope: BarrelEnvelope | None
    cover: CoverSurface | None
    inlet_wall: Headwall | None
    outlet_wall: Headwall | None
    trench: Trench | None


@dataclass(frozen=True, slots=True)
class CoverCheck:
    """Least cover and margin in vertical metres over the declared domain."""

    status: RuleStatus
    minimum_m: Fraction | None
    at_m: Fraction | None
    margin_m: Fraction | None


@dataclass(frozen=True, slots=True)
class BarrelWorks:
    """Physical quantities only, with gross trench kept separate from concrete."""

    geometry: WorksGeometry
    criterion: Criterion | None
    cover: CoverCheck
    envelope_width_m: Fraction | None
    barrel_concrete_m3: float | None
    inlet_wall_concrete_m3: float | None
    outlet_wall_concrete_m3: float | None
    gross_trench_m3: Fraction | None
    diagnostics: tuple[str, ...]


def _measure(value: float, name: str) -> Fraction:
    return Fraction(finite_number(value, name))


def _positive(value: float, name: str) -> Fraction:
    measure = _measure(value, name)
    if measure <= 0:
        raise ValueError(f"{name} must be positive")
    return measure


def _nonnegative(value: float, name: str) -> Fraction:
    measure = _measure(value, name)
    if measure < 0:
        raise ValueError(f"{name} must be nonnegative")
    return measure


def _segments(
    rows: tuple[LevelSegment, ...], start: Fraction, end: Fraction
) -> tuple[tuple[Fraction, Fraction, Fraction, Fraction], ...] | None:
    if type(rows) is not tuple:
        raise ValueError("Expected immutable surface segments")
    values = tuple(
        (
            _measure(row.start_m, "segment start"),
            _measure(row.end_m, "segment end"),
            _measure(row.start_rl_m, "segment start RL"),
            _measure(row.end_rl_m, "segment end RL"),
        )
        for row in rows
    )
    if any(not start <= x < y <= end for x, y, _, _ in values) or any(
        left[1] > right[0] for left, right in pairwise(values)
    ):
        raise ValueError("Surface intervals must increase without overlap inside the declared extent")
    if (
        not values
        or values[0][0] != start
        or values[-1][1] != end
        or any(left[1] != right[0] for left, right in pairwise(values))
    ):
        return None
    return values


def _volume(value: Fraction) -> float:
    try:
        result = float(value)
    except OverflowError as exc:
        raise ValueError("Concrete volume is outside the finite representable range") from exc
    if not isfinite(result) or (value > 0 and result == 0):
        raise ValueError("Concrete volume is outside the finite representable range")
    return result


def _check_binding(geometry: CulvertGeometry, installation: Installation, works: WorksGeometry) -> None:
    from ryan_crossings.classes.culvert import CircularBarrelDefinition, RectangularBarrelDefinition

    option, item = installation.option, installation.item
    if (
        (works.site, works.option, works.stock, works.stage, works.frame, works.datum)
        != (geometry.ref, option.ref, item.ref, geometry.stage, geometry.frame, geometry.datum)
        or option.generated_for != geometry.to_crossing_levels()
        or option.crossing != geometry.key
        or option.datum != geometry.datum
    ):
        raise ValueError("Works evidence does not bind to the catalogue option and site")
    plan = installation.pricing.plan
    if plan.revision != option.ref or {charge.key.stage for charge in plan.charges} != {geometry.stage}:
        raise ValueError("Catalogue installation stage does not match the site")
    sources = tuple(component.source for component in (works.cover, works.trench) if component is not None)
    if any(
        ref.project_id != geometry.ref.project_id
        for ref in (works.ref, works.stage, works.frame, option.ref, item.ref, *sources)
    ):
        raise ValueError("Works evidence spans projects")
    definition = option.definition
    dimensions = (geometry.length_m, geometry.inlet_invert_m, geometry.outlet_invert_m, item.roughness)
    expected = (
        CircularBarrelDefinition(item.span_mm, *dimensions)
        if item.shape == "pipe"
        else RectangularBarrelDefinition(item.span_mm, item.rise_mm, *dimensions)
    )
    if definition.roadway is not None or len(definition.groups) != 1:
        raise ValueError("Expected a single catalogue group without roadway geometry")
    (group,) = definition.groups
    if group.name != item.ref.entity_id or group.quantity != item.count or group.barrel != expected:
        raise ValueError("Hydraulic barrel definition does not match the stock and site")


def _wall(
    wall: Headwall | None,
    width: Fraction,
    outer_above_invert: Fraction,
    wall_m: Fraction,
    opening_area: Fraction,
) -> float | None:
    if wall is None:
        return None
    slab_width = _positive(wall.width_m, "headwall width")
    height = _positive(wall.height_m, "headwall height")
    thickness = _positive(wall.thickness_m, "headwall thickness")
    recess = _nonnegative(wall.below_invert_m, "headwall below invert")
    if slab_width < width or recess < wall_m or height - recess < outer_above_invert:
        raise ValueError("Headwall does not contain the external barrel arrangement")
    return _volume((slab_width * height - opening_area) * thickness)


def _positive_integral(a: Fraction, b: Fraction, length: Fraction) -> Fraction:
    if min(a, b) >= 0:
        return length * (a + b) / 2
    if max(a, b) <= 0:
        return Fraction()
    high, low = max(a, b), min(a, b)
    return length * high * high / (2 * (high - low))


def screen_barrel_works(
    geometry: CulvertGeometry,
    installation: Installation,
    works: WorksGeometry,
    *,
    minimum_cover: Criterion | None = None,
) -> BarrelWorks:
    """Check cover and calculate preliminary concrete and gross excavation.

    Parameters
    ----------
    geometry, installation
        Matching straight site and concrete pipe or box catalogue records.
    works
        Candidate-bound evidence. Distance is horizontal from inlet to
        outlet. Vertical sections are perpendicular to the plan axis.
    minimum_cover
        Resolved hard minimum for road metric `barrel.cover` in metres.
        An absent or unapproved criterion leaves the check unverified.

    Returns
    -------
    BarrelWorks
        Available quantities and cover check. Gaps withhold the affected
        result. Quantities do not authorise charges or modify road earthworks.

    Raises
    ------
    ValueError
        Evidence is stale, incompatible, malformed or outside this model.
    """
    _check_binding(geometry, installation, works)
    if minimum_cover is not None and (
        minimum_cover.ref.project_id != geometry.ref.project_id
        or minimum_cover.asset != "road"
        or minimum_cover.metric != "barrel.cover"
        or minimum_cover.unit != "m"
        or minimum_cover.direction is not Bound.MINIMUM
        or minimum_cover.severity is not Severity.HARD
        or minimum_cover.limit < 0
    ):
        raise ValueError("Expected a compatible hard minimum cover criterion")

    length = _positive(geometry.length_m, "barrel length")
    inlet = _measure(geometry.inlet_invert_m, "inlet invert")
    outlet = _measure(geometry.outlet_invert_m, "outlet invert")
    slope = (outlet - inlet) / length
    item = installation.item
    if works.envelope is None:
        return BarrelWorks(
            works,
            minimum_cover,
            CoverCheck(RuleStatus.UNVERIFIED, None, None, None),
            None,
            None,
            None,
            None,
            None,
            ("MISSING_EXTERNAL_ENVELOPE",),
        )

    wall = _positive(works.envelope.wall_m, "barrel wall")
    gap = _nonnegative(works.envelope.gap_m, "barrel gap")
    if item.count == 1 and gap:
        raise ValueError("Clear gap only applies between barrels")
    span, rise = Fraction(item.span_mm, 1000), Fraction(item.rise_mm, 1000)
    width = item.count * (span + 2 * wall) + (item.count - 1) * gap
    crown = rise + wall
    pipe = item.shape == "pipe"
    inner_area = span * rise * item.count * (Fraction(pi) / 4 if pipe else 1)
    shell_area = Fraction(pi) * wall * (span + wall) if pipe else 2 * wall * (span + rise + 2 * wall)
    barrel_volume = _volume(shell_area * length * item.count)

    diagnostics: list[str] = []
    cover = CoverCheck(RuleStatus.UNVERIFIED, None, None, None)
    if works.cover is None:
        diagnostics.append("MISSING_COVER_SURFACE")
    else:
        start = _measure(works.cover.start_m, "cover start")
        end = _measure(works.cover.end_m, "cover end")
        if not 0 <= start < end <= length:
            raise ValueError("Cover domain must be within the barrel")
        rows = _segments(works.cover.segments, start, end)
        if rows is None:
            diagnostics.append("INCOMPLETE_COVER_SURFACE")
        else:
            actual, distance = min(
                (rl - (inlet + slope * s + crown), s) for a, b, za, zb in rows for s, rl in ((a, za), (b, zb))
            )
            margin = None if minimum_cover is None else actual - Fraction(minimum_cover.limit)
            status = RuleStatus.UNVERIFIED
            if margin is not None and minimum_cover is not None and minimum_cover.source.approval is not None:
                status = RuleStatus.PASS if margin >= 0 else RuleStatus.FAIL
            cover = CoverCheck(status, actual, distance, margin)
    if minimum_cover is None or minimum_cover.source.approval is None:
        diagnostics.append("MISSING_APPROVED_COVER_CRITERION")

    inlet_wall = _wall(works.inlet_wall, width, crown, wall, inner_area)
    outlet_wall = _wall(works.outlet_wall, width, crown, wall, inner_area)
    if inlet_wall is None:
        diagnostics.append("MISSING_INLET_HEADWALL")
    if outlet_wall is None:
        diagnostics.append("MISSING_OUTLET_HEADWALL")

    excavation = None
    if works.trench is None:
        diagnostics.append("MISSING_TRENCH")
    else:
        trench = works.trench
        trench_width = _positive(trench.width_m, "trench width")
        recess = _nonnegative(trench.below_invert_m, "trench below invert")
        if trench_width < width or recess < wall:
            raise ValueError("Trench does not contain the external barrel arrangement")
        rows = _segments(trench.existing_surface, Fraction(), length)
        if rows is None:
            diagnostics.append("INCOMPLETE_TRENCH_SURFACE")
        else:
            excavation = trench_width * sum(
                (
                    _positive_integral(za - inlet - slope * a + recess, zb - inlet - slope * b + recess, b - a)
                    for a, b, za, zb in rows
                ),
                start=Fraction(),
            )

    return BarrelWorks(
        works, minimum_cover, cover, width, barrel_volume, inlet_wall, outlet_wall, excavation, tuple(diagnostics)
    )
