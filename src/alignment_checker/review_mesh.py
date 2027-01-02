"""Triangulate supplied corridor surfaces and export native 3D review meshes."""

import json
from dataclasses import asdict, dataclass
from enum import StrEnum
from functools import cache
from itertools import pairwise
from pathlib import Path
from xml.etree.ElementTree import Element, SubElement, tostring

from shapely import Polygon

from ._validation import finite_number, validate_identifier
from .contracts import RevisionRef
from .project import SpatialContext
from .spatial import FramedPolygon, validate_metre_frame
from .terrain import RasterSurface

type XYZ = tuple[float, float, float]
type Face = tuple[int, int, int]
type Section = tuple[XYZ | None, ...]


class MeshKind(StrEnum):
    """Distinguish supplied design and ground evidence."""

    FORMATION = "formation"
    TERRAIN = "terrain"


def _area(a: XYZ, b: XYZ, c: XYZ) -> float:
    return finite_number((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]), "twice triangle area")


def _point(point: XYZ) -> None:
    if type(point) is not tuple or len(point) != 3:
        raise ValueError("Expected an XYZ tuple")
    for value in point:
        finite_number(value, "Mesh coordinate")


@dataclass(frozen=True, slots=True)
class Mesh:
    """A revision-labelled surface with indexed XYZ triangles in metres.

    A part represents one source or treatment. Omissions have no faces.
    Empty geometry reports zero supported triangles.
    """

    name: str
    kind: MeshKind
    frame: SpatialContext
    source: RevisionRef
    vertices: tuple[XYZ, ...]
    triangles: tuple[Face, ...]
    coverage: RevisionRef | None = None

    def __post_init__(self) -> None:
        """Validate the frame, source, coordinates and connectivity."""
        validate_identifier(self.name)
        validate_metre_frame(self.frame)
        if type(self.kind) is not MeshKind or type(self.source) is not RevisionRef:
            raise TypeError("Expected a mesh kind and source revision")
        if self.frame.ref.project_id != self.source.project_id or (
            self.coverage is not None
            and (type(self.coverage) is not RevisionRef or self.coverage.project_id != self.source.project_id)
        ):
            raise ValueError("Mesh source, coverage and frame must belong to the same project")
        if type(self.vertices) is not tuple or type(self.triangles) is not tuple:
            raise TypeError("Vertices and triangles must be immutable tuples")
        for point in self.vertices:
            _point(point)
        for face in self.triangles:
            if (
                type(face) is not tuple
                or len(face) != 3
                or any(type(i) is not int or not 0 <= i < len(self.vertices) for i in face)
            ):
                raise ValueError("Invalid triangle vertex indices")
            a, b, c = face
            if _area(self.vertices[a], self.vertices[b], self.vertices[c]) <= 0:
                raise ValueError("Each triangle requires positive signed XY area")
        if len({i for face in self.triangles for i in face}) != len(self.vertices):
            raise ValueError("Unused mesh vertices")


def _add_cell[K](
    keys: tuple[K, K, K, K],
    points: tuple[XYZ, XYZ, XYZ, XYZ],
    vertices: dict[K, tuple[int, XYZ]],
    triangles: list[Face],
) -> None:
    a, b, c, d = points
    left, right = _area(a, b, c), _area(a, c, d)
    if left == 0 or right == 0 or (left > 0) != (right > 0):
        raise ValueError("Mesh cell collapses or folds in plan")
    first, second, third, fourth = (
        vertices.setdefault(key, (len(vertices), point))[0] for key, point in zip(keys, points, strict=True)
    )
    triangles.extend(
        ((first, second, third), (first, third, fourth))
        if left > 0
        else ((first, third, second), (first, fourth, third))
    )


def terrain_mesh(name: str, surface: RasterSurface, *, footprint: FramedPolygon | None = None) -> Mesh:
    """Build ground triangles from whole, supported native raster cells.

    A cell needs valid elevations at each of its four centres with agreement
    among overlapping tiles. If supplied, the footprint must cover the
    entire cell. Supply authoritative, disjoint footprint interiors to
    visualise separately assigned regional and survey parts. Faces interpolate
    linearly along the diagonal to (row + 1, column + 1).
    """
    if footprint is not None and footprint.frame != surface.frame:
        raise ValueError("Terrain footprint and raster must share the same frame")
    grid = surface.grid
    vertices: dict[tuple[int, int], tuple[int, XYZ]] = {}
    triangles: list[Face] = []

    def xy(r: int, c: int) -> tuple[float, float]:
        return (
            grid.origin_m[0] + c * grid.column_step_m[0] + r * grid.row_step_m[0],
            grid.origin_m[1] + c * grid.column_step_m[1] + r * grid.row_step_m[1],
        )

    @cache
    def sample(r: int, c: int) -> XYZ | None:
        value = surface._cell(r, c)  # pyright: ignore[reportPrivateUsage]
        return (*xy(r, c), value) if isinstance(value, float) else None

    for r in range(grid.rows - 1):
        for c in range(grid.columns - 1):
            keys = (r, c), (r, c + 1), (r + 1, c + 1), (r + 1, c)
            if footprint is not None and not footprint.geometry.covers(Polygon([xy(*key) for key in keys])):
                continue
            a, b, far, d = (sample(*key) for key in keys)
            if a is not None and b is not None and far is not None and d is not None:
                _add_cell(keys, (a, b, far, d), vertices, triangles)

    return Mesh(
        name,
        MeshKind.TERRAIN,
        surface.frame,
        surface.source.ref,
        tuple(point for _, point in vertices.values()),
        tuple(triangles),
        None if footprint is None else footprint.ref,
    )


def formation_mesh(
    name: str,
    frame: SpatialContext,
    source: RevisionRef,
    sections: tuple[Section | None, ...],
) -> Mesh:
    """Build formation triangles from explicit, ordered XYZ cross sections.

    Supply one tuple per ordered section and one vertex per matching
    breakline in consistent transverse order. Supply None for an absent
    section or vertex. Every panel needs four known vertices. Pass distinct
    strips as separate meshes at treatment boundaries or discontinuities.
    """
    if type(sections) is not tuple:
        raise TypeError("Sections must be immutable tuples")
    counts = {len(section) for section in sections if section is not None}
    if len(counts) > 1 or (counts and min(counts) < 2):
        raise ValueError("Supply the same two or more breaklines at each section")
    for section in sections:
        if section is None:
            continue
        if type(section) is not tuple:
            raise TypeError("Each section must be an immutable tuple")
        for point in section:
            if point is not None:
                _point(point)

    vertices: dict[tuple[int, int], tuple[int, XYZ]] = {}
    triangles: list[Face] = []
    for r, (start, end) in enumerate(pairwise(sections)):
        if start is None or end is None:
            continue
        for c in range(len(start) - 1):
            a, b, far, d = start[c], end[c], end[c + 1], start[c + 1]
            if a is not None and b is not None and far is not None and d is not None:
                keys = (r, c), (r + 1, c), (r + 1, c + 1), (r, c + 1)
                _add_cell(keys, (a, b, far, d), vertices, triangles)
    return Mesh(
        name, MeshKind.FORMATION, frame, source, tuple(point for _, point in vertices.values()), tuple(triangles)
    )


def _vtk_array(parent: Element, values: str, **attrs: str) -> None:
    SubElement(parent, "DataArray", {"format": "ascii", **attrs}).text = values


def _write_part(output: Path, basename: str, mesh: Mesh) -> None:
    points, triangles = mesh.vertices, mesh.triangles
    root = Element("VTKFile", type="PolyData", version="0.1", byte_order="LittleEndian")
    piece = SubElement(
        SubElement(root, "PolyData"),
        "Piece",
        NumberOfPoints=str(len(points)),
        NumberOfVerts="0",
        NumberOfLines="0",
        NumberOfStrips="0",
        NumberOfPolys=str(len(triangles)),
    )
    _vtk_array(
        SubElement(piece, "Points"),
        " ".join(str(x) for point in points for x in point),
        type="Float64",
        NumberOfComponents="3",
    )
    polys = SubElement(piece, "Polys")
    _vtk_array(polys, " ".join(str(i) for face in triangles for i in face), type="Int64", Name="connectivity")
    _vtk_array(polys, " ".join(str(3 * i) for i in range(1, len(triangles) + 1)), type="Int64", Name="offsets")
    (output / f"{basename}.vtp").write_bytes(tostring(root, encoding="utf-8", xml_declaration=True))
    with (output / f"{basename}.2dm").open("w", encoding="ascii", newline="\n") as stream:
        stream.write("MESH2D\n")
        for n, (a, b, c) in enumerate(triangles, 1):
            stream.write(f"E3T {n} {a + 1} {b + 1} {c + 1} 1\n")
        for n, (x, y, z) in enumerate(points, 1):
            stream.write(f"ND {n} {x} {y} {z}\n")


def write_review_mesh(meshes: tuple[Mesh, ...], output: Path) -> Path:
    """Write a ParaView collection, QGIS meshes and revision metadata.

    Parameters
    ----------
    meshes : tuple of Mesh
        Distinct, named mesh parts in one frame. Empty parts have a manifest
        record without a native file.
    output : Path
        New output directory under an existing parent.

    Returns
    -------
    Path
        Path to the ParaView collection. QGIS mesh parts and the JSON
        manifest sit alongside it.
    """
    if type(meshes) is not tuple or not meshes:
        raise ValueError("Supply an immutable, nonempty collection of mesh parts")
    frame = meshes[0].frame
    if len({mesh.name for mesh in meshes}) != len(meshes) or any(mesh.frame != frame for mesh in meshes):
        raise ValueError("Mesh names must be distinct and frames must match")
    if not any(mesh.triangles for mesh in meshes):
        raise ValueError("No supported triangles in the collection")

    output.mkdir()
    path = output / "review.vtm"
    root = Element("VTKFile", type="vtkMultiBlockDataSet", version="1.0", byte_order="LittleEndian")
    dataset = SubElement(root, "vtkMultiBlockDataSet")
    manifest: list[dict[str, object]] = []
    try:
        for index, mesh in enumerate(meshes):
            basename = f"{mesh.kind}-{index + 1}"
            if mesh.triangles:
                _write_part(output, basename, mesh)
                SubElement(dataset, "DataSet", index=str(index), name=mesh.name, file=f"{basename}.vtp")
            manifest.append(
                {
                    "name": mesh.name,
                    "kind": mesh.kind,
                    "source": asdict(mesh.source),
                    "coverage": None if mesh.coverage is None else asdict(mesh.coverage),
                    "triangles": len(mesh.triangles),
                    "vertices": len(mesh.vertices),
                    "vtk": f"{basename}.vtp" if mesh.triangles else None,
                    "qgis": f"{basename}.2dm" if mesh.triangles else None,
                }
            )
        (output / "mesh_metadata.json").write_text(
            json.dumps(
                {"schema": 1, "purpose": "Feasibility screening", "frame": asdict(frame), "parts": manifest}, indent=2
            )
            + "\n",
            encoding="utf-8",
        )
        path.write_bytes(tostring(root, encoding="utf-8", xml_declaration=True))
    except Exception:
        for candidate in output.iterdir():
            candidate.unlink()
        output.rmdir()
        raise
    return path
