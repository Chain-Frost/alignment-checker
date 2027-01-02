"""Shared-location survey evidence and mapping controls."""

from dataclasses import replace
from io import BytesIO

import pytest

from alignment_checker.inspection import inspect_meshes
from alignment_checker.review import Patch, Terrain, Window
from alignment_checker.review_demo import road, terrain
from alignment_checker.review_mesh import terrain_mesh
from alignment_checker.survey_review import Maturity, investigate, maturity_map, priority


def test_survey_seam_and_gap() -> None:
    """Locate a 2 m seam difference and retain unknown cross-section coverage."""
    t = Terrain(terrain())
    left = terrain(detailed=True)
    right = terrain(detailed=True, gap=True)
    t = t.refine(Patch(24000, 25500, left)).refine(Patch(25500, 27000, right))
    scan = investigate(
        road(),
        t,
        Window(23000, 28000),
        (25400, 25600),
        (-10, 0, 10),
        (Maturity(24000, 27000, "Preliminary"),),
        max_difference_m=1,
        max_spacing_m=20,
    )
    assert [r.s_m for r in scan] == [23000, 24000, 25400, 25500, 25600, 27000, 28000]
    assert "coarse grid" in scan[0].flags
    assert "unknown maturity" in scan[0].flags
    selected = priority(scan)[0]
    assert selected.s_m == 25500
    assert selected.seam
    assert selected.maturity == "Preliminary"
    assert "missing survey" in selected.flags
    assert "incomplete overlap" in selected.flags
    assert "seam discrepancy" in selected.flags
    # One ULP of the 94 m interpolated ground can survive subtraction.
    assert selected.comparisons[0].peak_m == pytest.approx(2, abs=2e-14, rel=0)
    assert selected.comparisons[1].peak_m == 0
    assert selected.comparisons[1].deltas_m[1] == (0, None)
    assert "vertical discrepancy" in scan[2].flags
    image = BytesIO()
    maturity_map(scan).savefig(image, format="png")  # pyright: ignore[reportUnknownMemberType]
    assert image.getvalue().startswith(b"\x89PNG")


def test_review_limits() -> None:
    """Grid density and declared accuracy remain separate evidence."""
    r = terrain()
    t = Terrain(replace(r, source=replace(r.source, accuracy="synthetic control")))
    scan = investigate(
        road(), t, Window(0, 100), (), (0,), (Maturity(0, 100, "fixed"),), max_difference_m=0, max_spacing_m=100
    )
    assert priority(scan) == ()
    assert scan[0].accuracy == "synthetic control"
    with pytest.raises(ValueError, match="overlap"):
        investigate(
            road(),
            t,
            Window(0, 100),
            (),
            (0,),
            (Maturity(0, 100, "fixed"), Maturity(10, 30, "other")),
            max_difference_m=1,
            max_spacing_m=1,
        )
    with pytest.raises(ValueError, match="finite"):
        investigate(road(), t, Window(0, 100), (), (0,), (), max_difference_m=float("nan"), max_spacing_m=1)
    mesh = terrain_mesh("ground", r)
    with pytest.raises(ValueError, match="distinct"):
        inspect_meshes((mesh, mesh))


def test_optional_viewer_clipped_and_whole() -> None:
    """Render both modes when the optional PyVista render backend is installed."""
    pytest.importorskip("pyvista")
    scene = (terrain_mesh("survey", terrain(detailed=True, gap=True)),)
    clipped = inspect_meshes(scene, off_screen=True)
    whole = inspect_meshes(scene, off_screen=True, clip=False)
    assert clipped is not None
    assert whole is not None
    assert clipped.startswith(b"\x89PNG")
    assert whole.startswith(b"\x89PNG")
    assert clipped != whole
