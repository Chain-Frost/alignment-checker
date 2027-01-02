"""Check material accounting against direct prism controls."""

from dataclasses import replace
from fractions import Fraction as F

import pytest
from corridor_control import ref

from alignment_checker.materials import MaterialRef, MaterialState
from alignment_checker.stripping import Column, EarthworkBalance, GroundClass, Stratum, classify_columns
from alignment_checker.survey_volumes import GrossMeasures

SOIL = MaterialRef(ref("soil"), "topsoil")
CLAY = MaterialRef(ref("clay"), "soft")
ROCK = MaterialRef(ref("rock"), "approved")
LAYERS = (
    Stratum(0.25, SOIL, GroundClass.STRIP),
    Stratum(0.75, CLAY, GroundClass.UNSUITABLE),
    Stratum(2, ROCK, GroundClass.COMPETENT),
)
COLUMNS = (Column(ref("cut"), 8, -0.5, LAYERS), Column(ref("fill"), 4, 1, LAYERS))
GROSS = GrossMeasures(F(12), F(4), F(4))


def run(cols: tuple[Column, ...] = COLUMNS, gross: GrossMeasures = GROSS) -> EarthworkBalance:
    """Bind independent area, volume and inventory controls."""
    return classify_columns(
        cols, inventory=tuple(c.ref for c in COLUMNS), gross=gross, approval=ref("review"), fill=ROCK, replacement=ROCK
    )


def test_balance() -> None:
    """Do not add stripping above design twice."""
    result = run()
    assert result.replacement_m3 == 5
    assert [r.additional_m3 for r in result.removals] == [0, 2, 1, 2]
    assert [m.volume_m3 for m in result.measures] == [2, 4, 1, 2, 4, 5]
    assert [m.state for m in result.measures] == [MaterialState.BANK] * 4 + [MaterialState.COMPACTED] * 2


@pytest.mark.parametrize("depth", [0.25, 0.75, 1, 1.5])
def test_contacts(depth: float) -> None:
    """At a contact, use the layer immediately below formation."""
    result = run((replace(COLUMNS[0], height_m=-depth), COLUMNS[1]), replace(GROSS, cut_m3=F(8 * depth)))
    assert sum(r.bank_m3 for r in result.removals) == 8 * max(depth, 0.75) + 3
    assert result.replacement_m3 == 8 * max(0, 0.75 - depth) + 3


def test_gaps() -> None:
    """Absent, shallow or inconsistent evidence cannot balance."""
    for cols in (COLUMNS[:1], COLUMNS[::-1], COLUMNS[:1] * 2):
        with pytest.raises(ValueError, match="column"):
            run(cols)
    with pytest.raises(ValueError, match="bearing"):
        run((replace(COLUMNS[0], layers=LAYERS[:-1]), COLUMNS[1]))
    with pytest.raises(ValueError, match="survey"):
        run(gross=replace(GROSS, cut_m3=F(5)))
    with pytest.raises(ValueError, match="stratum"):
        run((replace(COLUMNS[0], layers=LAYERS * 2), COLUMNS[1]))
