"""Analytic screening controls use exact integer witnesses and metre-scale synthetic frames."""

from dataclasses import replace

import pytest

from alignment_checker.review import Dependency, Patch, Terrain, Window, compare, projected_pairs, reassess
from alignment_checker.review_demo import demo, road, terrain


def test_corridor_and_window() -> None:
    """Match every local observation against a full parent traverse, including context."""
    parent = demo(whole=True)
    local = demo()
    assert len(parent.rows) == 601
    assert parent.rows[235:276] == local.rows
    assert len(local.selected) == 31
    assert all(
        r.baseline.ground_m == r.option.ground_m and r.delta_m == 0 for r in parent.rows if not 24000 <= r.s_m <= 27000
    )
    assert local.critical(1) == (local.at(25500),)
    row = local.at(25500)
    assert (row.baseline.depth_m, row.option.depth_m, row.design_change_m, row.ground_change_m, row.delta_m) == (
        11,
        6,
        -3,
        2,
        -5,
    )
    assert row.option.offsets[0] == (-50, 95)
    assert row.option.offsets[-1] == (50, 97)
    for s in (24000, 27000):
        assert local.at(s).design_change_m == 0
    with pytest.raises(ValueError, match="No sample"):
        local.at(25501)
    with pytest.raises(ValueError, match="positive integer"):
        local.critical(0)


def test_remeasure_locked_and_missing() -> None:
    """Keep locked geometry exact, propagate the missing survey through all centreline deltas."""
    fixed = demo(fixed=True)
    assert fixed.window.editable == ()
    assert all(r.design_change_m == 0 and r.baseline.alignment == r.option.alignment for r in fixed.rows)
    assert fixed.at(25500).delta_m == -2
    gap = demo(fixed=True, gap=True)
    missing = gap.at(25500)
    assert missing.option.reason == "nodata_support"
    assert missing.ground_change_m is missing.delta_m is missing.option.depth_m is None
    assert missing not in gap.critical(100)
    assert missing.option.resolution_m == 10
    assert gap.at(23900).option.resolution_m == 100


def test_phased_surveys() -> None:
    """Adjoining patches use downstream ownership, including a replacement with NoData."""
    parent = Terrain(terrain())
    survey = terrain(detailed=True)
    first = parent.refine(Patch(24000, 25500, survey))
    second = first.refine(Patch(25500, 27000, terrain(detailed=True, gap=True)))
    assert parent.at(25000) is parent.regional
    assert first.at(25500) is survey
    assert second.at(25500) is second.patches[1].surface
    assert second.at(25500).source.ref.revision_id == "gap"
    assert second.refine(Patch(25500, 27000, survey)).at(25500) is survey
    consumers = (
        Dependency("haul"),
        Dependency("far", ((0, 900),)),
        Dependency("inlet", ((25400, 25500),)),
        Dependency("downstream", ((26000, 30000),)),
    )
    window = Window(25500, 27000)
    assert reassess(window, first, second, consumers) == ("haul", "inlet", "downstream")
    assert reassess(window, first, first, consumers) == ()
    assert reassess(Window(0, 900, 0, ((10, 20),)), first, first, consumers) == ("haul", "far")
    with pytest.raises(ValueError, match="Overlapping"):
        first.refine(Patch(25000, 26000, survey))
    with pytest.raises(ValueError, match="non-finer"):
        parent.refine(Patch(0, 100, parent.regional))
    with pytest.raises(ValueError, match="compatible terrain"):
        parent.refine(Patch(0, 100, replace(survey, source=replace(survey.source, stage="other"))))


def test_locks_and_correspondence() -> None:
    """Reject between-sample edits, false correspondence, incompatible metadata and missing seams."""
    g = road()
    h = road(lowered=True)
    t = Terrain(terrain())
    w = Window(24000, 27000)
    pairs = ((24000, 24000), (27000, 27000))
    with pytest.raises(ValueError, match="Locked geometry"):
        compare("locked", w, g, h, t, t, pairs, (0,))
    with pytest.raises(ValueError, match="identity"):
        compare("bad", w, g, g, t, t, ((24000, 24000), (27000, 27001)), (0,))
    with pytest.raises(ValueError, match="increasing"):
        compare("bad", w, g, g, t, t, (*pairs, pairs[-1]), (0,))
    with pytest.raises(ValueError, match="boundary"):
        compare("bad", w, g, g, t, t.refine(Patch(25000, 27000, terrain(detailed=True))), pairs, (0,))
    with pytest.raises(ValueError, match="datum"):
        compare(
            "bad",
            w,
            g,
            g,
            t,
            Terrain(replace(t.regional, frame=replace(t.regional.frame, vertical_datum="other"))),
            pairs,
            (0,),
        )
    with pytest.raises(ValueError, match="separated"):
        Window(0, 100, 0, ((1, 20), (15, 35)))
    with pytest.raises(ValueError, match="finite"):
        Window(0, float("nan"))
    with pytest.raises(ValueError, match="offsets"):
        compare("bad", w, g, g, t, t, pairs, (1,))
    assert (
        projected_pairs(
            g, h, (24000, 27000), station_tolerance_m=1e-7, distance_tolerance_m=1e-7, maximum_separation_m=0
        )
        == pairs
    )
    with pytest.raises(ValueError, match="monotone"):
        projected_pairs(g, h, (1, 1), station_tolerance_m=1e-7, distance_tolerance_m=1e-7, maximum_separation_m=0)


def test_conflicting_terrain_identity() -> None:
    """Reject reuse of a surface identity with a different grid or validity mask."""
    g = road()
    t = Terrain(terrain())
    other = Terrain(replace(terrain(detailed=True), source=t.regional.source))
    with pytest.raises(ValueError, match="revision metadata"):
        compare("conflict", Window(24000, 27000), g, g, t, other, ((24000, 24000), (27000, 27000)), (0,))
    modified = terrain(gap=True)
    tile = modified.tiles[0]
    assert tile.elevation(1, 255) is None
    with pytest.raises(ValueError, match="revision cells"):
        reassess(Window(0, 1), t, Terrain(replace(t.regional, tiles=(tile,))), ())
    assert reassess(Window(0, 1), t, Terrain(terrain()), (Dependency("global"),)) == ()
