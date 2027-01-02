# GIS export for a corridor review

Install the development environment or the `plan` and `gis` extras to run the
synthetic example. GIS export accepts a sampled review in an explicit
ground-metre frame with author-supplied `LOCAL_CS` or `PROJCS` WKT1 and a
vertical datum. The output retains XY as supplied.

```python
from pathlib import Path

from alignment_checker.review_demo import demo
from alignment_checker.review_gis import write_review_gis

package = write_review_gis(demo(gap=True), Path("corridor-gis"))
```

The destination must be a new directory under an existing parent. The presence
of the final `review.gpkg` indicates that the GeoPackage and the three QML files
were written. Use a new directory to retry after a process interruption.

| Layer | Geometry and evidence |
| --- | --- |
| `alignment_traces` | Straight XY connectors between consecutive positions of the same alignment revision, with canonical bounds, baseline or option role, endpoint sample IDs, and window or edit scope. |
| `alignment_samples` | Both actual XY positions for each pair, role, alignment revision, canonical baseline and native alignment distances, design and ground elevations, depth, revision-qualified terrain source, terrain resolution and ground status or reason. |
| `depth_comparison` | Paired difference at the option XY. The canonical baseline distance identifies the pair. Its feature ID joins to both rows through `alignment_samples.pair_id`. |
| `terrain_offsets` | Native cross-section offsets and ground elevations linked by `sample_id`. Offsets in metres are positive left of their respective alignment. |
| `editable_intervals` | Exact editable bounds in canonical ground metres. An empty table represents a locked review. |
| `review_metadata` | Review name, frame and revision, datum, units, epoch, design level, exact review bounds and requested context length. |

Open the GeoPackage in QGIS and add the three spatial layers. Apply each
matching `.qml` file through **Layer Properties → Symbology → Style → Load
Style**. Place `depth_comparison` above the other layers to see paired change
categories. Filter the samples or the traces on `role` to inspect either
alignment when positions coincide. The trace style distinguishes approach,
editable and locked lengths and uses dotted lines where a sample-to-sample
connector crosses a window or edit boundary. The exact bounds are in the
attribute tables. A connector depicts the relationship between two sampled
positions. Review elevations and terrain evidence exist at sample positions.

Depth is design elevation minus ground elevation. Positive depth indicates
fill and negative depth indicates cut at that sample. The reported delta is
option depth minus baseline depth and can reflect both terrain and design
changes. Missing values are SQL NULL and carry `unverified` status. The sample
and comparison styles mark those positions with a cross. This export records
feasibility screening evidence.
