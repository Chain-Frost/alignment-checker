# Review a corridor in QGIS

Alignment Checker Review links a longitudinal profile to both sampled
alignment positions in a local review GeoPackage. The plugin targets QGIS
3.40 through 4.x and uses the Python and Qt supplied by QGIS. Use the separate
Alignment Checker Python 3.14 environment to export the data and run the MCP
server.

## Install and open

From the repository root, build the installation ZIP with the standard
library. This includes the plugin sources and metadata.

```python
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

plugin = Path("qgis_plugin/alignment_checker_review")
with ZipFile("alignment_checker_review.zip", "w", compression=ZIP_DEFLATED) as archive:
    for source in sorted((*plugin.glob("*.py"), plugin / "metadata.txt")):
        archive.write(source, source.relative_to(plugin.parent))
```

1. In QGIS open **Plugins → Manage and Install Plugins → Install from ZIP**,
   choose the ZIP and enable **Alignment Checker Review**.
2. Create a review GeoPackage using the [GIS export guide](REVIEW_GIS.md).
   In QGIS open **Plugins → Alignment Checker Review → Open Review
   GeoPackage**. Choose the exported `review.gpkg`. A new QGIS project is
   suitable for the synthetic control because it adopts the export's local CRS.

The plugin adds the alignment traces, both sets of sample locations, and
the depth comparison to the QGIS layer tree. It applies local built-in
symbology and opens the profile dock. Chart lines connect consecutive
known samples visually. Missing ground creates a gap and appears as
**unknown** in the selected pair's details, with the available reason.
Grey chart regions identify context beyond the review window.

## Navigate the linked evidence

- Click the profile to select the nearest sample, or use **Previous sample**
  and **Next sample** to move by one pair. The map highlights both actual
  positions. **Zoom map to pair** frames them, including when they coincide.
- To move from the map to the chart, activate `alignment_samples` or
  `depth_comparison` in the layer tree and use QGIS's **Select Features**
  tool. Selecting a row in either layer's attribute table also works. When
  a map action selects several pairs, the profile focuses the earliest
  newly selected pair.
- Scroll over the chart to zoom horizontally around the pointer. **Reset
  chart zoom** restores the full sampled length. Details report both
  native chainages and coordinates even when their map symbols coincide.

## Apply an MCP navigation request

Run the [read-only MCP review server](REVIEW_MCP.md) for the same `Review`
used to create the GeoPackage. For the default synthetic demo, export
`demo()` with `write_review_gis` and start the MCP server without flags.

Call `review_desktop_navigation` with an exact canonical baseline chainage,
for example `{"s_m": 25500, "action": "zoom"}`. The default action
`select` updates the highlighted pair. The `zoom` action also changes
the map extent. Copy the structured result's `navigation` object and
paste it into **Apply navigation JSON** in the dock.

QGIS applies the request only after you confirm the paste. Version 1
accepts a single matching sample, with review metadata and both position
and source witnesses checked against the active export. The payload
limit is 32 KiB. The server returns data over stdio and QGIS reads the
already-open local export. No service or file watcher runs in the plugin.

## Validation

Run `python -m pytest tests/test_desktop.py tests/test_review_mcp.py` in the
Alignment Checker development environment. Set `QGIS_PYTHON` to the absolute
path of the QGIS Python interpreter if its bindings are unavailable through
`/usr/bin/python3`. The desktop integration test uses the real QGIS and Qt
libraries with an offscreen canvas and a minimal interface wrapper. It checks
selection in both directions, the coincident-point zoom, explicit NoData,
a real MCP handoff, mismatch rejection and read-only export access.

The offscreen integration check has run on QGIS 3.40.6 with Qt 5. Native
validation on QGIS 4 and on an interactive desktop is pending.
