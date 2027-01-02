"""Integrate gross earthworks over the affine cells of a tangent survey mesh."""

from dataclasses import dataclass
from fractions import Fraction as F
from itertools import pairwise

from alignment_checker.contracts import RevisionRef
from alignment_checker.events import WitnessScope
from alignment_checker.moving_daylight import (
    MovingDaylightCell,
    MovingDaylightPartition,
    MovingKnot,
    discover_moving_daylight,
)
from alignment_checker.survey_daylight import SurveyMesh, survey_witnesses


@dataclass(frozen=True, slots=True)
class GrossMeasures:
    """Plan area to first daylight and separate in-place geometric volumes."""

    footprint_m2: F
    cut_m3: F
    fill_m3: F


@dataclass(frozen=True, slots=True)
class SurveyQuantities:
    """Retain exact partition evidence, including any station export restrictions."""

    partition: MovingDaylightPartition
    gross: GrossMeasures | None


def _section(cell: MovingDaylightCell, s: F) -> tuple[F, F, F]:
    limit = cell.offset_at(s)
    witness = cell.witness
    if limit is None or witness is None:
        raise ValueError("Missing first daylight")
    t = (s - F(witness.start_m)) / (F(witness.end_m) - F(witness.start_m))

    def point(knot: MovingKnot) -> tuple[F, F]:
        a, b = knot.offsets_m
        c, d = knot.signed_heights_m
        return a + t * (b - a), c + t * (d - c)

    side = next(side for side in witness.sides if side.side is cell.side)
    cut = fill = F(0)
    for a, b in pairwise(side.runs[0]):
        x, h = point(a)
        y, k = point(b)
        if x >= limit:
            break
        if y > limit:
            y, k = limit, F(0)
        width = y - x
        if h * k < 0:
            # A zero within the platform or an earlier non-daylighting leg.
            scale = width / (2 * abs(h - k))
            cut += scale * max(h, k) ** 2
            fill += scale * min(h, k) ** 2
        elif h + k >= 0:
            cut += width * (h + k) / 2
        else:
            fill -= width * (h + k) / 2
    return limit, cut, fill


def survey_quantities(
    scope: WitnessScope,
    mesh: SurveyMesh,
    *,
    source: RevisionRef,
    left: RevisionRef,
    right: RevisionRef,
    crossfall: float,
) -> SurveyQuantities:
    """Integrate a fixed tangent to the first authorised contact on each side.

    Parameters
    ----------
    scope, mesh, source, left, right, crossfall
        Inputs to survey_witnesses. Only planar faces and constant side
        treatments on a single grade have the required polynomial structure.

    Returns
    -------
    SurveyQuantities
        Any unsupported or missing cell withholds all gross quantities.
        A rational-only station partition can have exact geometric measures
        but still cannot pass binary64 handoff. Inspect partition.status.
    """
    witnesses = survey_witnesses(scope, mesh, source=source, left=left, right=right, crossfall=crossfall)
    part = discover_moving_daylight(scope, witnesses)
    if any(c.issue is not None or c.first is None for c in part.cells):
        return SurveyQuantities(part, None)
    area = cut = fill = F(0)
    for cell in part.cells:
        span = cell.end_m - cell.start_m
        if not span:
            continue
        # Positive open quadrature, exact through degree three. Point cells
        # have zero measure and may own a different first contact.
        for node, weight in ((1, 3), (3, 2), (5, 3)):
            width, excavation, embankment = _section(cell, cell.start_m + span * node / 6)
            scale = span * weight / 8
            area += width * scale
            cut += excavation * scale
            fill += embankment * scale
    return SurveyQuantities(part, GrossMeasures(area, cut, fill))
