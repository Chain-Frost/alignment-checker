"""Independent tangent plane and breakline controls for survey-derived supports."""

from dataclasses import replace
from fractions import Fraction as F

import pytest
from corridor_control import ASSET, DEM, FRAME, ROAD, model_for, ref, round_trip

from alignment_checker.contracts import RuleStatus
from alignment_checker.events import WitnessScope
from alignment_checker.formation import Side
from alignment_checker.moving_daylight import MovingDaylightPartition, discover_moving_daylight
from alignment_checker.survey_daylight import Point, SurveyMesh, survey_witnesses

SCOPE = WitnessScope(round_trip().geometry, model_for(), ASSET, DEM, ref("zones"))
TREAT = SCOPE.model.treatments[0].ref
type Faces = tuple[tuple[Point, Point, Point], ...]


def survey_quad(a: Point, b: Point, c: Point, d: Point) -> Faces:
    """Build two faces across the first and third corners."""
    return ((a, b, c), (a, c, d))


def survey_strip(start: int, end: int, z: int) -> Faces:
    """Create a flat 16 m survey strip."""
    return survey_quad((start, -8, z), (end, -8, z), (end, 8, z), (start, 8, z))


MESH = SurveyMesh(DEM, ROAD, FRAME.ref, FRAME.vertical_datum, survey_strip(0, 100, 10))


def _solve(mesh: SurveyMesh, fall: float = 0) -> MovingDaylightPartition:
    witnesses = survey_witnesses(SCOPE, mesh, source=ref("derived"), left=TREAT, right=TREAT, crossfall=fall)
    return discover_moving_daylight(SCOPE, witnesses)


def test_transverse_plane() -> None:
    """Solve 12 - u/2 = 10 ± u/8 separately on each side."""
    plane = survey_quad((0, -8, 9), (100, -8, 9), (100, 8, 11), (0, 8, 11))
    result = _solve(replace(MESH, faces=plane))
    for cell in result.cells:
        s = (cell.start_m + cell.end_m) / 2
        assert cell.offset_at(s) == (F(16, 5) if cell.side is Side.LEFT else F(16, 3))
    flat = _solve(MESH, 0.125)
    assert flat.status is RuleStatus.PASS
    for cell in flat.cells:
        assert cell.offset_at((cell.start_m + cell.end_m) / 2) == (F(9, 2) if cell.side is Side.LEFT else F(7, 2))


def test_moving_crest() -> None:
    """A surveyed crest shifts from offset 3 to 5 with linearly falling RL."""
    a, b = (0, 3, 10.5), (100, 5, 9.5)
    mesh = replace(
        MESH,
        faces=(
            survey_quad((0, 0, 10), (100, 0, 10), b, a)
            + survey_quad(a, b, (100, 8, 9), (0, 8, 9))
            + survey_quad((0, -8, 10), (100, -8, 10), (100, 0, 10), (0, 0, 10))
        ),
    )
    result = _solve(mesh)
    for cell in result.cells:
        s = (cell.start_m + cell.end_m) / 2
        assert cell.issue is None
        assert cell.offset_at(s) == (3 + s / 50 if cell.side is Side.LEFT else 4)
    assert result == _solve(replace(mesh, faces=tuple(reversed(mesh.faces))))


def test_rational_limits() -> None:
    """Keep the exact diagonal crossing of the platform and refuse a rounded split."""
    result = _solve(replace(MESH, faces=survey_quad((0, -6, 10), (100, -6, 10), (100, 6, 10), (0, 6, 10))))
    assert F(100, 3) in result.unrepresentable_stations_m
    assert result.status is RuleStatus.UNVERIFIED
    with pytest.raises(ValueError, match="unrepresentable"):
        _ = result.split_stations_m


def test_missing_and_conflicting_survey() -> None:
    """Leave a missing swathe open and reject a step, an overlap and a collapsed triangle."""
    gap = _solve(replace(MESH, faces=survey_strip(0, 40, 10) + survey_strip(60, 100, 10)))
    assert gap.status is RuleStatus.UNVERIFIED
    assert all(c.issue is not None for c in gap.cells if c.start_m < 50 < c.end_m)
    with pytest.raises(ValueError, match="seam"):
        _solve(replace(MESH, faces=survey_strip(0, 50, 10) + survey_strip(50, 100, 9)))
    with pytest.raises(ValueError, match="Overlapping"):
        _solve(replace(MESH, faces=MESH.faces * 2))
    with pytest.raises(ValueError, match="Degenerate"):
        _solve(replace(MESH, faces=(((0, 0, 0), (1, 1, 0), (2, 2, 2)),)))
    with pytest.raises(ValueError, match="datum"):
        _solve(replace(MESH, datum="other"))
