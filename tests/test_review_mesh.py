"""Analytic mesh witnesses and native export structure checks."""

import json
from dataclasses import replace
from pathlib import Path
from xml.etree.ElementTree import parse

import numpy as np
import pytest
from shapely import Polygon

from alignment_checker.contracts import RevisionRef
from alignment_checker.review_demo import FRAME
from alignment_checker.review_mesh import Mesh, formation_mesh, terrain_mesh, write_review_mesh
from alignment_checker.spatial import FramedPolygon
from alignment_checker.terrain import RasterGrid, RasterSource, RasterSurface, RasterTile

REF = RevisionRef("demo", "ground", "2")
FORMATION = RevisionRef("demo", "road", "1")


def _raster(*, gap: bool = False, seam: bool = False) -> RasterSurface:
    # Rotated affine grid: E=100+3c-5r, N=200+4c+12r; Z=90+2c-r.
    r, c = np.indices((3, 4))
    values = (90 + 2 * c - r).astype(np.float64)
    mask = np.ones_like(values, dtype=bool)
    mask[1, 1] = not gap
    tile = RasterTile(RevisionRef("demo", "tile", "2"), 0, 0, values, mask)
    halo = RasterTile(RevisionRef("demo", "halo", "2"), 1, 1, np.array([[91.1]]), np.array([[True]]))
    return RasterSurface(
        RasterSource(REF, "ground", "base", "design", "survey", "control"),
        FRAME,
        RasterGrid(3, 4, (100, 200), (3, 4), (-5, 12)),
        (tile, halo) if seam else (tile,),
    )


def _formation() -> Mesh:
    return formation_mesh(
        "Asymmetric formation",
        FRAME,
        FORMATION,
        (
            ((100, 201, 100), (100, 210, 103), (100, 230, 99)),
            ((110, 202, 101), (111, 212, 104), None),
            None,
            ((140, 200, 103), (140, 211, 106), (140, 228, 102)),
            ((150, 200, 104), (150, 211, 107), (150, 228, 103)),
        ),
    )


@pytest.mark.parametrize("missing", ["gap", "seam"])
def test_terrain_leaves_gap_and_conflicting_seam_open(missing: str) -> None:
    """Omit every panel incident to unsupported ground."""
    full = terrain_mesh("Complete", _raster())
    absent = terrain_mesh("Missing", _raster(gap=missing == "gap", seam=missing == "seam"))
    assert len(full.triangles) == 12
    assert (98, 216, 91) in full.vertices
    assert len(absent.triangles) == 4
    assert len(absent.vertices) == 6
    assert (98, 216, 91) not in absent.vertices
    assert all(point in full.vertices for point in absent.vertices)


def test_terrain_footprint_keeps_only_whole_cells() -> None:
    """Keep exact edge contact and omit straddling cells."""
    surface = _raster()
    frame_area = FramedPolygon(
        RevisionRef("demo", "coverage", "1"), FRAME, Polygon(((98, 200), (104, 200), (104, 217), (98, 217)))
    )
    kept = terrain_mesh("Assigned area", surface, footprint=frame_area)
    assert kept.triangles == ()  # The western vertex of the first cell lies outside.
    exact = FramedPolygon(frame_area.ref, FRAME, Polygon(((95, 200), (103, 200), (103, 216), (95, 216))))
    kept = terrain_mesh("Assigned area", surface, footprint=exact)
    assert len(kept.triangles) == 2
    assert kept.coverage == exact.ref
    with pytest.raises(ValueError, match="same frame"):
        terrain_mesh("Bad footprint", surface, footprint=replace(exact, frame=replace(FRAME, vertical_datum="other")))


def test_formation_preserves_vertices_and_open_panels() -> None:
    """Carry supplied XYZ and preserve the missing cross section."""
    mesh = _formation()
    assert len(mesh.triangles) == 6
    assert len(mesh.vertices) == 10
    assert (111, 212, 104) in mesh.vertices
    assert (100, 230, 99) not in mesh.vertices
    for face in mesh.triangles:
        eastings = [mesh.vertices[i][0] for i in face]
        assert max(eastings) <= 111 or min(eastings) >= 140


def test_formation_rejects_unsupported_topology() -> None:
    """Reject folded panels and mismatched breakline counts."""
    with pytest.raises(ValueError, match="collapses or folds"):
        formation_mesh("Fold", FRAME, FORMATION, (((0, 0, 0), (0, 2, 1)), ((2, 2, 0), (2, 0, 1))))
    with pytest.raises(ValueError, match="breaklines"):
        formation_mesh("Mismatched", FRAME, FORMATION, (((0, 0, 0), (0, 2, 1)), ((2, 2, 0),)))


def test_native_formats_and_metadata(tmp_path: Path) -> None:
    """Retain triangle topology, elevations and provenance in both exports."""
    ground = terrain_mesh("Survey terrain", _raster(gap=True))
    design = _formation()
    blank = replace(ground, name="Missing reach", vertices=(), triangles=())
    collection = write_review_mesh((blank, ground, design), tmp_path / "output")
    xml = parse(collection)  # noqa: S314
    datasets = xml.findall("vtkMultiBlockDataSet/DataSet")
    assert [item.attrib["name"] for item in datasets] == [ground.name, design.name]
    assert [item.attrib["index"] for item in datasets] == ["1", "2"]
    polydata = parse(collection.parent / "formation-3.vtp").find("PolyData/Piece")  # noqa: S314
    assert polydata is not None
    assert polydata.attrib["NumberOfPolys"] == "6"
    vtk_points = polydata.find("Points/DataArray")
    assert vtk_points is not None
    assert vtk_points.text is not None
    assert tuple(map(float, vtk_points.text.split())) == tuple(x for vertex in design.vertices for x in vertex)
    sms = (collection.parent / "formation-3.2dm").read_text().splitlines()
    assert sms[0] == "MESH2D"
    assert sms[1] == "E3T 1 1 2 3 1"
    assert sms[7] == "ND 1 100 201 100"
    metadata = json.loads((collection.parent / "mesh_metadata.json").read_text())
    assert metadata["parts"][0]["vtk"] is None
    assert metadata["frame"]["vertical_datum"] == FRAME.vertical_datum
    with pytest.raises(FileExistsError):
        write_review_mesh((ground, design), collection.parent)
    assert collection.exists()
