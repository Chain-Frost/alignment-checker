# Reproducible earthworks evidence export

`alignment_checker.result_export` publishes a local evidence bundle from a
resolved `ProjectSnapshot`, a supplied scenario revision and one ordered,
contiguous partition of existing `EarthworksReach` results. It preserves the
reach owner, sampled-envelope revision, canonical start and end distances,
material item and state, condition and layer basis. The quantities retain the
[average end area method and sampled-envelope limitations](EARTHWORKS.md).

Supply the frame's exact horizontal WKT1 as `SpatialContext.horizontal_crs`.
Version 1 accepts author-approved projected (`PROJCS`) and local (`LOCAL_CS`)
metre frames with coordinates already expressed in the supplied frame. It
checks the WKT envelope, bracket balance and top-level unit scale. The source
owner supplies the correct horizontal definition, axis interpretation and
vertical datum. The export preserves XY as given, writes the author's WKT as a
package-local SRS, and records the vertical datum, coordinate epoch, distance
basis and frame revision as evidence. Where ground coordinates differ from
projected grid coordinates, give the actual local ground CRS. GeoPackage
features are XY sampled envelopes used for screening. The optional profile
report supplies levels in the declared vertical datum and metres.

## Publish and verify

Use an existing local directory controlled by the caller. Supply exact immutable
source bytes, an independently recorded lowercase SHA-256 digest for each
artifact, a UTC-convertible authored timestamp, the running code's full commit
SHA, and explicit assumptions and limitations. List source artifacts in the order
you want them archived. A source with role `profile_request` and format
`profile-request-v1` is validated and sampled with the [stateless profile
operation](PROFILE_IO.md). Its project, snapshot, scenario, alignment, frame,
reference level, datum and alignment extent must match the partition. The
export re-evaluates every section at its recorded station and side and requires
exact same-runtime elevation and grade agreement, including sections absent
from the requested profile samples. Other
sources are retained with their declared revision, role and format as opaque
bytes. The caller is responsible for the completeness and provenance of those
sources and the prior assessment.

```python
from pathlib import Path

from alignment_checker.result_export import ExportRequest, publish_export, read_export


def archive(root: Path, request: ExportRequest) -> Path:
    """Publish and verify one prepared screening bundle."""
    manifest = publish_export(root, "screening-001", request)
    report = read_export(root, "screening-001")
    assert report["snapshot"] == {
        "entity": request.project.ref.entity_id,
        "revision": request.project.ref.revision_id,
    }
    return manifest
```

| File | Contents |
|---|---|
| `manifest.json` | Canonical compact v1 JSON and one terminating LF. Records the project, snapshot, scenario, alignment, stage, case, terrain, policy, full frame, code and environment, source and output formats, sizes and SHA-256 digests. |
| `source-NN.bin` | Exact verified bytes of each caller-declared source revision. |
| `footprints.gpkg` | OGC GeoPackage 1.3.1 feature table `sampled_envelopes`, with XY polygon geometry, CRS, extent and reach provenance. WKB is little-endian and the geometry column accepts polygon and multipolygon. SRS `100000` is local to the package. |
| `quantities.csv` | UTF-8 CSV in reach and item/state order. Volume is in m³. `layer` is `0` for gross earthworks or `1` for placed layers. Import identity columns as text to preserve IDs. An assessed reach with zero volume remains represented in the GeoPackage. |
| `profile.json` | Optional exact v1 sample report from the archived profile request. |

Export limits are 32 sources of 1 MiB each, 2,048 reaches, 100,000 sections,
200,000 coordinates, 32,768 quantity rows, 64 MiB per output and 128 KiB for the
manifest. Source and output filenames are generated. Use a run ID of up to 64
lowercase ASCII letters, digits, hyphens or underscores, starting with a letter
or digit and excluding reserved device names.

A directory creation reserves the run ID, including against competing writers.
The writer flushes data and publishes the complete manifest by same-directory
rename. Readers require the complete manifest, known schema and exact hashes
and byte counts for all listed artifacts. Treat run directories and their
parents as trusted local storage without concurrent external mutation. SHA-256
here checks content identity. Transfer authenticity requires a trusted channel.
Use a new run ID for another attempt after a process interruption leaves an
incomplete directory. If final directory syncing fails after publication,
`PUBLICATION_UNCERTAIN` preserves the bundle for verification. Error codes do
not expose absolute paths or content. Windows directory persistence, power-loss
recovery and network filesystems require separate qualification.

The v1 evidence bundle is portable for inspection and same-environment replay.
Repeat with the same inputs, run ID and authored timestamp in two output roots
to check byte reproducibility. SQLite/GEOS versions may affect encoded bytes.
Scenario resolution, cache reuse, workflow resume, native CAD interoperability
and whole-project qualification remain tracked under #15 and #14.

## Synthetic acceptance control

Run `python -m pytest tests/test_result_export.py`. Over the 45–55 m canonical
reach of the existing 100 m tangent, terrain is level and the embankment is 1 m
high. The 4 m platform and two 2H:1V batters give a 6 m² fill section and 60 m³
gross fill. The 0.25 m layer over the platform contributes a separate 10 m³. The
sampled envelope is 10 m × 8 m. The analytic comparison uses absolute tolerance
`1e-9` m² or m³ and zero relative tolerance for this axis-aligned synthetic
geometry. Exact assertions cover IDs, metadata, bounds, profile samples, schema,
checksums and same-environment bytes. The test reads the artifacts with CSV,
SQLite and GEOS, and additionally opens and converts the GeoPackage with GDAL
when its `ogrinfo` and `ogr2ogr` commands are installed. The GDAL test reports a
skip explicitly if those readers are unavailable. See the [OGC GeoPackage
1.3.1 encoding standard](https://www.geopackage.org/spec131/), sections 1.1 and
2.1, for the container, feature tables and geometry encoding.
