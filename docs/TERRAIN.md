# Raster and spatial assessment

Install `alignment-checker[gis]` to use `alignment_checker.terrain` and
`alignment_checker.spatial`. The kernels take in-memory data. The application
owns ingestion, project manifest resolution, and selection of the applicable
surface, exclusions, footprint, and tie requirements. See [GIS-01](https://github.com/Chain-Frost/alignment-checker/issues/7),
[ADR 0002](adr/0002-surface-contract.md), and [ADR 0006](adr/0006-verification-controls.md).

## Raster inputs and evidence

| Input | Requirements |
|---|---|
| `RasterSource` | Pinned revision and declared role, scenario, stage, acquisition, source and optional source accuracy. Use explicit IDs for a baseline scenario and stage. |
| `SpatialContext` | Resolved horizontal CRS and vertical datum, metre axes, grid or ground distance basis, and epoch when required. Inputs are explicitly mapped to east, north and up. |
| `RasterGrid` | Global sample-centre origin, column and row step vectors in frame metres, and row and column counts. Row and column vectors may be rotated, sheared, or sign-reversed. An adapter converts corner-based origins to sample centres. |
| `RasterTile` | Pinned rectangular subarray with zero-based global row and column starts, a float64 elevation array and an explicit Boolean validity mask. Overlapping halos must agree exactly in both validity and elevation at shared cells. |
| `RasterQuery` | Surface revision, output frame, east and north, scenario and stage. Supply a maximum supported sample spacing in output-frame metres when the applicable policy has one. |

The sampling method is centre-based bilinear interpolation. Outer sample
centres define the inclusive support envelope. On a lattice line or centre,
only the nonzero-weight samples participate. Interior queries use the full
stencil across tiles. Missing tiles or masked support return unknown.
Contradictory halos return unknown with a seam conflict, independent of tile
order. The result identifies support by global row and column keys and
reports the output frame, source, method, and operation when applicable.
Spacing is the greater of the two affine axis lengths. Source accuracy is a
separate declaration and remains unknown when absent.

Without an operation the pinned frames must be identical. The supported
operation is a planar similarity transform with an explicit constant
vertical offset and an inclusive source bounding rectangle. Its source and
target frames are bound by full metadata, including compatible epochs. The
operation accepts an independent absolute control set and a supplied
per-ordinate tolerance. Check the controls over the intended extent and
record their provenance. The numeric fit of a supplied set alone cannot
establish its independence, extent or suitability. Operation scale is target
metres per source metre. Ground chainage, grid length and slope length retain
their respective bases.

`RasterSurface.check_footprint` accepts a complete polygon in the raster
frame. It checks the footprint against every intersected bilinear patch,
including gaps between valid point samples, and reports the observed coverage
reasons. The check is against the supplied geometry. Constructing and
verifying the complete swept treatment footprint, including transitions, is
the caller's responsibility. A check scans rows and then patches in each
row's occupied span. Wide or horizontally disconnected footprints can still
require substantial work.

Sampling preserves the exact side of lattice boundaries using a rational
fallback for sensitive binary64 inverse coordinates. With a similarity
operation, its stored coefficients are composed with the grid inverse in
rational arithmetic to avoid rounding intermediate world coordinates. A footprint vertex whose
computed pixel coordinate rounds onto an adjacent grid line leaves coverage
unverified. The similarity inverse checks the computed source location
against the declared closed bounds. Rounding can leave an inverse control
point just outside a source boundary. Supply sufficiently resolved input
coordinates. The lattice rejects steps that cannot
resolve adjacent centres across its extent, including an interior loss of
precision away from the corners. The bounded buckets index immutable tile
extents and avoid a per-cell catalogue. Tile data are in memory. The
evaluator has no terrain-value cache.

## Exclusions and mandatory tie-ins

Provide `FramedPolygon` records for the full footprint, exclusion coverage
and each exclusion. Polygon validity, finite XY and consistent pinned frames
are checked at entry. Use one explicit contact rule per assessment. Any
contact includes a shared edge or point. Positive area applies only to a
positive polygon overlap in square frame metres. STRtree selects candidates
and GEOS evaluates full geometry, including holes. A demonstrated
intersection fails under the chosen rule. Absence of any hit passes only
with complete declared coverage. A disjoint or partially covered area
returns unverified when no failure has been established.

A `TieIn` binds its target to a canonical engineering location, physical
reference kind, component, model revision, datum and approach. Supply the
required radial horizontal and absolute vertical tolerances in metres. For
optional bearing and grade requirements, specify heading and tolerance in
radians counterclockwise from east, and signed grade and tolerance in rise
per horizontal metre. Heading differences are reduced to the shorter angular
distance. Limits are inclusive. Missing required sample evidence yields an
unverified outcome.

Assess terrain coverage and exclusions separately. A verified exclusion
result still needs all other required evidence, including terrain and the
formation model, before a candidate can be cleared.

## Synthetic controls

Predeclared in [the issue claim](https://github.com/Chain-Frost/alignment-checker/issues/7#issuecomment-8284966650).
Use absolute `1e-9 m` for the small float64 sample and operation controls
and `1e-9 m²` for the 0.02 m² footprint overlap. Compare classifications,
revision identities, coverage and stencil membership exactly. These numeric
tolerances allow rounding in a few arithmetic operations while exposing
incorrect signs, scale, stencils and datum shifts. They supply no project
design or operational thresholds.

- The plane `z = 2x + 3y + 10` gives 25.5, 26 and 26.5 m at the declared
  seam controls. Test tiled, untiled, reversed tile order and two-worker
  evaluation. Test masks, absent support, seam disagreement, zero-weight
  edges, rotation and insufficient resolution.
- Independently known engineering `(1000, 100, 25)` maps to grid
  `(399.98, 2000.2, 55)`. Test both directions against those known values,
  a missing compatible operation, incompatible epochs and outside-domain
  operation use.
- Stations at 0 and 10 m miss an exclusion from 4.9 to 5.1 m, while the
  actual footprint overlaps it by 0.02 m². Verify boundary touch, holes,
  partial coverage, empty-catalogue handling, exact indexed candidate
  counts and independent mandatory tie-in residuals.
- A masked interior patch makes the full footprint unsupported despite
  valid corner samples. Relocate the seam and reverse tile order.

## Synthetic performance observation

One Linux x86-64 executor, one worker, Python 3.14.11, NumPy 2.6.0,
Shapely 2.2.0 / GEOS 3.14.1. The first and repeated timings use in-process
data, with no disk reads or cache hits. No operational threshold was set.

| Workload | Observations |
|---|---|
| Exclusions | 25,000 one-metre squares, lower-left `(5i,8j)` for `i=0..199, j=0..124`; 50 unit-square footprints based at `(5i+0.2,0.2)`. Index build 0.072 s, first queries 0.005 s, repeated queries 0.004 s, full scan 0.683 s. The index returned 50 bounding-box candidates and all 50 exact hit sets matched the full scan. Process peak RSS through this workload was about 50 MiB. |
| Raster | 512 × 512 samples at 1 m spacing, 16 tiles of 128 × 128, no halo, masked where `(column+17*row) mod 101 == 0`. For query index `i=0..99999`, XY is `(i mod 511 + 0.25, (113i) mod 511 + 0.5)`. Tiled queries took 2.717 s first and 2.240 s repeated, untiled 2.885 s. All three produced the same 95,891 value results and 4,109 unknown results. An independent plane and four-cell mask calculation verified their elevations and coverage. Cumulative process peak RSS was about 259 MiB with three full sample-result vectors retained. |

## Qualification boundary

These controls cover the in-memory raster and polygon kernels and a
controlled constant-shift operation. File readers, TIN/breakline semantics,
survey and vertical-grid pipelines, observation/stratum interpretation,
dynamic CRS transformations, frame partition joins, and native 12d
comparison require separate implementation and evidence. Accuracy, permitted
contact, acceptable spacing, resource ceilings and design limits must come
from the project criteria. Independent code review and final revision CI
are tracked in the implementation PR.
