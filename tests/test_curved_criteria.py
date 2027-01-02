"""Independent analytic controls for bounded curved criteria classification."""

from dataclasses import replace
from fractions import Fraction
from itertools import pairwise
from math import cos, pi, sin, sqrt

import pytest
from scipy.special import fresnel
from shapely import (
    Polygon,
    box,  # pyright: ignore[reportUnknownVariableType]
)
from test_criteria_zones import _area, _geometry  # pyright: ignore[reportPrivateUsage]

from alignment_checker.criteria_zones import CriteriaMap, CurveRefinement, ZoneClass
from alignment_checker.horizontal import HorizontalElement, HorizontalKind

# Synthetic numerical controls for positions at metre scale, independent of any project requirements.
REFINEMENT = CurveRefinement(0.001, 0.25, 1e-11, 128)
COVERAGE = _area("survey", box(-1, -5, 11, 5))
BASELINE = ZoneClass("soil", COVERAGE)


@pytest.mark.parametrize("sign", [1, -1])
def test_arc_narrow_contact_between_cuts(sign: int) -> None:
    """Both bend directions retain a 20 μm contact between dyadic cut stations."""
    arc = _geometry(HorizontalElement("arc", HorizontalKind.ARC, 0, 10, 0, 0, 0, sign * 0.1, sign * 0.1))
    contact = 3.14159
    x, y = 10 * sin(contact / 10), sign * 10 * (1 - cos(contact / 10))
    fault = ZoneClass("fault", _area("fault", box(x - 1e-5, y - 1e-5, x + 1e-5, y + 1e-5)))
    mapping = CriteriaMap(COVERAGE, (BASELINE, fault), REFINEMENT)

    cuts = mapping.boundaries(arc)
    assert cuts[0] == 0
    assert cuts[-1] == 10
    assert max(b - a for a, b in pairwise(cuts)) <= REFINEMENT.max_station_span_m
    a, b = next((a, b) for a, b in pairwise(cuts) if a < contact < b)
    assert mapping.at(arc, contact) == ("soil", "fault")
    assert mapping.at(arc, (Fraction(a) + Fraction(b)) / 2) == ("soil", "fault")
    assert mapping.at(arc, a) == ("soil", "fault")
    assert mapping.at(arc, b) == ("soil", "fault")
    assert mapping.at(arc, 0) == ("soil",)
    assert mapping.at(arc, 10) == ("soil",)


def test_clothoid_fresnel_contact_and_shared_class_coverage() -> None:
    """A Fresnel reference locates a narrow overlap while adjacent classes cover the reach."""
    end_k = 0.15
    length = 8
    spiral = _geometry(HorizontalElement("spiral", HorizontalKind.CLOTHOID, 0, length, 0, 0, 0, 0, end_k))
    contact = 3.37
    scale = sqrt(pi * length / end_k)
    s, c = fresnel(contact / scale)
    x, y = scale * float(c), scale * float(s)
    left = ZoneClass("left", _area("left", box(-1, -5, x, 5)))
    right = ZoneClass("right", _area("right", box(x, -5, 11, 5)))
    seam = ZoneClass("seam", _area("seam", box(x - 1e-5, y - 1e-5, x + 1e-5, y + 1e-5)))
    mapping = CriteriaMap(COVERAGE, (left, right, seam), REFINEMENT)

    cuts = mapping.boundaries(spiral)
    a, b = next((a, b) for a, b in pairwise(cuts) if a < contact < b)
    assert mapping.at(spiral, contact) == ("left", "right", "seam")
    assert mapping.at(spiral, (a + b) / 2) == ("left", "right", "seam")
    assert mapping.at(spiral, 0) == ("left",)
    assert mapping.at(spiral, length) == ("right",)


def test_mixed_seam_and_exact_tangent_cut() -> None:
    """Keep exact tangent polygon events and join a tangent to a left arc."""
    tangent = HorizontalElement("tangent", HorizontalKind.TANGENT, 0, 2, 0, 0, 0)
    arc = HorizontalElement("arc", HorizontalKind.ARC, 2, 8, 2, 0, 0, 0.1, 0.1)
    plan = _geometry(tangent, arc)
    tip = ZoneClass("point", _area("point", Polygon([(1, 0), (1.25, 0.5), (0.75, 0.5)])))
    seam = ZoneClass("seam", _area("seam", box(2.002, -0.01, 2.003, 0.01)))
    mapping = CriteriaMap(COVERAGE, (BASELINE, tip, seam), REFINEMENT)

    assert mapping.boundaries(plan)[:3] == (0, 1, 2)
    assert mapping.at(plan, Fraction(3, 2)) == ("soil",)
    assert mapping.at(plan, 1) == ("soil", "point")
    assert mapping.at(plan, 2) == ("soil", "seam")


@pytest.mark.parametrize("survey_gap", [True, False])
def test_narrow_hole_preserves_unverified_evidence(survey_gap: bool) -> None:
    """Neither a survey gap nor a narrow gap in the class union can be sampled away."""
    arc = _geometry(HorizontalElement("arc", HorizontalKind.ARC, 0, 10, 0, 0, 0, 0.1, 0.1))
    contact = 5.013
    x, y = 10 * sin(contact / 10), 10 * (1 - cos(contact / 10))
    hole = box(x - 1e-5, y - 1e-5, x + 1e-5, y + 1e-5)
    partial = _area("partial", Polygon(box(-1, -5, 11, 5).exterior, [hole.exterior]))
    coverage = partial if survey_gap else COVERAGE
    labels = (BASELINE,) if survey_gap else (ZoneClass("soil", partial),)
    mapping = CriteriaMap(coverage, labels, REFINEMENT)

    cuts = mapping.boundaries(arc)
    a, b = next((a, b) for a, b in pairwise(cuts) if a < contact < b)
    assert mapping.at(arc, 0) == ("soil",)
    expected = "unresolved map coverage" if survey_gap else "unresolved mapped class coverage"
    with pytest.raises(ValueError, match=expected):
        mapping.at(arc, (a + b) / 2)


def test_refinement_budget_and_coordinate_resolution() -> None:
    """Exhaustion or working precision below the chord tolerance fails closed."""
    arc = _geometry(HorizontalElement("arc", HorizontalKind.ARC, 0, 10, 0, 0, 0, 0.1, 0.1))
    mapping = CriteriaMap(COVERAGE, (BASELINE,), replace(REFINEMENT, max_panels=1))
    with pytest.raises(ValueError, match="panel budget exhausted"):
        mapping.boundaries(arc)

    far_arc = _geometry(HorizontalElement("arc", HorizontalKind.ARC, 0, 10, 1e16, 0, 0, 0.1, 0.1))
    far_mapping = CriteriaMap(COVERAGE, (BASELINE,), REFINEMENT)
    with pytest.raises(ArithmeticError, match="working precision"):
        far_mapping.boundaries(far_arc)
