# Inspect formation and terrain in 3D

Install the review extra with Python 3.14. The exporter writes triangles in the
supplied spatial frame and vertical datum. Supply formation breaklines from the
approved section geometry as explicit XYZ coordinates in metres. Use one ordered
cross section tuple per station and match the breaklines across the strip. Each
strip records a source revision. Split at treatment discontinuities and mark an absent
section or point with `None`. A panel is displayed when both ends and both sides
are supported. The exporter rejects a folded or collapsed panel in plan.

The formation and terrain are separate surfaces. The exporter creates terrain
triangles from an affine grid's four neighbouring cell centres when all four
elevations are present and overlapping tile values agree. The chosen diagonal
produces a piecewise-linear display surface. The review ground sampler continues
to use its own bilinear policy. Raster resolution describes spacing. Interpret
the display with the survey accuracy, datum and acquisition evidence.

Use authoritative, disjoint XY footprint interiors when displaying a combined
regional and survey surface. Use a distinct terrain mesh per assignment and keep
the regional footprint outside the entire survey assignment, including gaps.
The exporter includes whole cells covered by each footprint. It can leave an
unmeshed margin at an oblique boundary. The footprint determines the display
coverage and must be in the same frame as the raster. Its revision is recorded
in the export.

## Reproduce a synthetic view

The coordinates below declare a short asymmetric formation on the synthetic
survey from the section review example. Supply assessed formation coordinates for
project work. The example intentionally includes a survey gap at 25,500 m.

```python
from pathlib import Path

from shapely import box

from alignment_checker.contracts import RevisionRef
from alignment_checker.review_demo import FRAME, road, terrain
from alignment_checker.review_mesh import formation_mesh, terrain_mesh, write_review_mesh
from alignment_checker.spatial import FramedPolygon

boundary = FramedPolygon(
    RevisionRef("demo", "survey-review-footprint", "1"),
    FRAME,
    box(25_470, -30, 25_530, 30),
)
ground = terrain_mesh("Detailed survey", terrain(detailed=True, gap=True), footprint=boundary)
formation = formation_mesh(
    "Asymmetric formation",
    FRAME,
    road(lowered=True).profile.alignment,
    (
        ((25_470, -4, 101.8), (25_470, 0, 102.0), (25_470, 6, 101.7)),
        ((25_500, -4, 101.8), (25_500, 0, 102.0), (25_500, 6, 101.7)),
        ((25_530, -4, 101.8), (25_530, 0, 102.0), (25_530, 6, 101.7)),
    ),
)
collection = write_review_mesh((ground, formation), Path("review-mesh"))
print(collection)
```

The output directory must be new. Keep `review.vtm` with its VTP part files.
`mesh_metadata.json` records the frame, datum, source and footprint revisions
as well as face counts. An unsupported part is recorded with zero faces. The
export requires at least one supported part.

## Inspect in QGIS and ParaView

In QGIS, add each `*.2dm` through the **Mesh** tab in Data Source Manager.
Check the assigned horizontal CRS against the manifest. For a local coordinate
system, use the declared project CRS definition and keep it in its native frame
for review. The 2DM geometry carries XYZ and the accompanying manifest records
the vertical datum. Use the mesh layer's **Symbology** settings to show the
triangular mesh edges and inspect the **Bed Elevation** dataset where available.

In ParaView, open `review.vtm`, click **Apply**, and use **Surface With Edges**
to inspect triangulation. Use **Color By → Block Colors**, or **Extract Block**
to select a single named part. Rotate the view to examine the relative elevations.

- Apply **Clip** with a **Plane** origin of `(25500, 0, 0)` and normal
  `(1, 0, 0)`. Switch **Invert** to inspect either side.
- Apply **Slice** to the original collection with the same origin and normal.
  Inspect the cross section and the opening at the missing survey centre.
- Apply **Probe Location** to the original collection and enter
  `(25500, 0, 102)` as the centre. Inspect the result in **Spreadsheet View**.
  A validity mask of 1 identifies a point on the mesh. A probe through the
  missing ground can be checked by extracting the survey block first and
  inspecting the slice around the gap.

Treat the mesh as feasibility screening evidence. Use the independent
formation, terrain and quantity assessors to determine engineering results.

## Validation

Run `python -m pytest -q tests/test_review_mesh.py`. The controls cover an
affine grid, conflicting tile seams, NoData, conservative footprint clipping,
supplied asymmetric formation, skipped panels, invalid topology and XYZ export.
A native QGIS 3.40.6 MDAL check and ParaView 5.13.2 import, clip, slice and probe
checks used a synthetic gap and a separate formation strip. Target desktop and
representative project checks are tracked in issue #111.

## Interactive PyVista inspection

Install `python -m pip install ".[viewer]"` in a separate Python 3.14
environment with working VTK graphics. Reuse the two meshes defined above.

```python
from alignment_checker.inspection import inspect_meshes

inspect_meshes((ground, formation))
```

Drag or rotate the common clipping plane to expose both surfaces, orbit with
the mouse and pick a vertex to display its east, north and level. Distances
are metres at true scale. Pass `clip=False` for the whole scene. The optional
`off_screen=True` mode returns PNG bytes for regression inspection. The
display never supplies measurements back to the engineering engine.
