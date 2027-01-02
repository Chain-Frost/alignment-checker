"""Closed-form area and volume controls with an independent transverse sign split."""

from dataclasses import replace
from fractions import Fraction as F

from corridor_control import ref
from test_survey_daylight import MESH, SCOPE, TREAT, survey_quad, survey_strip

from alignment_checker.contracts import RuleStatus
from alignment_checker.survey_daylight import SurveyMesh
from alignment_checker.survey_volumes import GrossMeasures, SurveyQuantities, survey_quantities


def _measure(mesh: SurveyMesh) -> SurveyQuantities:
    return survey_quantities(SCOPE, mesh, source=ref("sweep"), left=TREAT, right=TREAT, crossfall=0)


def test_ramp() -> None:
    """For h from 1.5 to 0.5 m the mean of h² is 13/12 m²."""
    for u in (6, 8):
        mesh = replace(MESH, faces=survey_quad((0, -u, 9.5), (100, -u, 10.5), (100, u, 10.5), (0, u, 9.5)))
        result = _measure(mesh)
        assert result.gross == GrossMeasures(F(800), F(0), F(1850, 3))
        if u == 6:
            assert result.partition.status is RuleStatus.UNVERIFIED
            assert F(100, 3) in result.partition.unrepresentable_stations_m


def test_mixed() -> None:
    """A central ridge gives 1/6 m² cut and 5/3 m² fill on each side."""
    faces = survey_quad((0, 0, 11.5), (100, 0, 11.5), (100, 2, 10), (0, 2, 10)) + survey_quad(
        (0, 2, 10), (100, 2, 10), (100, 8, 10), (0, 8, 10)
    )
    other = tuple(((a, -b, c), (d, -e, f), (g, -h, i)) for (a, b, c), (d, e, f), (g, h, i) in faces)
    assert _measure(replace(MESH, faces=faces + other)).gross == GrossMeasures(F(800), F(100, 3), F(1000, 3))


def test_incomplete() -> None:
    """A missing strip or an unreachable toe withholds the whole measurement."""
    for faces in (survey_strip(0, 49, 10) + survey_strip(50, 100, 10), survey_strip(0, 100, 8), ()):
        result = _measure(replace(MESH, faces=faces))
        assert result.gross is None
        assert result.partition.status is RuleStatus.UNVERIFIED
