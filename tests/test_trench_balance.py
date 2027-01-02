"""Independent cut, fill and culvert displacement controls."""

from dataclasses import replace
from fractions import Fraction as F
from math import pi

import pytest
from corridor_control import ref
from test_barrel_works import SINGLE_PIPE, TWIN_BOX, _case  # pyright: ignore[reportPrivateUsage]
from test_stripping import ROCK, SOIL

from alignment_checker.barrel_works import CoverSurface, LevelSegment, Trench, WorksGeometry
from alignment_checker.culvert_catalogue import StockItem
from alignment_checker.survey_volumes import GrossMeasures
from alignment_checker.trench_balance import TrenchBalance, reconcile_trench


def strip(item: StockItem = TWIN_BOX) -> WorksGeometry:
    """Build a full-width strip crossing from one metre cut to one metre fill."""
    site, _, works = _case(item)
    return replace(
        works,
        ref=ref("strip"),
        cover=CoverSurface(site.profile, 0, 8, (LevelSegment(0, 8, 12, 12),)),
        trench=Trench(site.terrain, 4, 0.25, (LevelSegment(0, 8, 13, 11),)),
    )


GROSS = GrossMeasures(F(32), F(8), F(8))


def run(works: WorksGeometry, item: StockItem = TWIN_BOX, gross: GrossMeasures = GROSS) -> TrenchBalance:
    """Use approved fixture materials and a separate formation control."""
    site, installation, _ = _case(item)
    return reconcile_trench(
        site, installation, works, formation=gross, approval=ref("approval"), bank=SOIL, backfill=ROCK
    )


def test_boxes() -> None:
    """Count cut once and deduct the internal void as well as concrete."""
    result = run(strip())
    assert result.bank_m3 == 78
    assert result.common_cut_m3 == 8
    assert result.additional_cut_m3 == 70
    assert result.displaced_m3 == 35
    assert result.compacted_m3 == 43
    assert [m.volume_m3 for m in result.measures] == [78, 43]


def test_pipe() -> None:
    """Deduct the external diameter disk without using trench width."""
    result = run(strip(SINGLE_PIPE), SINGLE_PIPE)
    assert result.displaced_m3 == F(pi) * F(25, 8)
    assert result.compacted_m3 == 78 - result.displaced_m3


def test_embankment() -> None:
    """The trench floor can sit entirely above existing ground."""
    w = strip()
    assert w.trench is not None
    result = run(
        replace(w, trench=replace(w.trench, existing_surface=(LevelSegment(0, 8, 9, 9),))),
        gross=GrossMeasures(F(32), F(0), F(96)),
    )
    assert result.bank_m3 == 0
    assert result.compacted_m3 == 61


def test_invalid() -> None:
    """Refuse wrong ownership, unsupported contacts and incomplete evidence."""
    w = strip()
    assert w.cover is not None
    with pytest.raises(ValueError, match="controls"):
        run(w, gross=replace(GROSS, cut_m3=F(9)))
    with pytest.raises(ValueError, match="pinned"):
        run(replace(w, cover=replace(w.cover, source=ref("other"))))
    for surface in (None, replace(w.cover, segments=()), replace(w.cover, segments=(LevelSegment(0, 8, 10, 12),))):
        with pytest.raises(ValueError, match="fully buried"):
            run(replace(w, cover=surface))
