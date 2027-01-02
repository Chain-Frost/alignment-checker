# Ryan ecosystem reuse assessment

RES-07 under [#84](https://github.com/Chain-Frost/alignment-checker/issues/84),
source inspection on 2027-01-02. The [machine-readable inventory](reuse-inventory.json)
records 11 exact repository commits, package requirements, licence metadata,
source hashes, 28 actual function signatures and supporting test paths.
SHAs pin research evidence, not runtime dependency versions. No dependency is
added by this work.

Implementation, public exports and selected test sources were inspected.
Downstream packages and tests were not installed or executed in this audit.
Use the inventory's commit-pinned source/test URLs to assess each recommendation.

## Reuse decisions and consumers

| Owner and inspected API | Recommended boundary | Acceptance and existing consumer |
|---|---|---|
| Ryan Core: `ryan_core.units.convert_value`, `convert_exact`, `Quantity` | Reuse registered conversion on import and external handoff. | Preserve source labels and canonical units. Units cannot establish CRS, datum or reference level. Test unknown/incompatible units and original-value retention. #6/#9/#15. |
| Ryan Core: `functions.project_criteria.assess_project(criteria, observations)` | Reuse for external scalar cases where its contract fits. | Its criterion includes asset, metric, unit, limit, clause and cases. Alignment's revision-bound spatial rules, departures and four statuses are richer. Do not discard location/case evidence or replace accepted contracts. #3/#13. |
| Ryan Spatial: `functions.gdal.raster_grid.validate_same_grid(input_files)` | Raster preprocessing before mosaics. | Requires north-up, unsheared grids with compatible CRS, pixel size and whole-pixel offsets, not identical extents. Empty input passes; the adapter must require project input. It does not establish vertical datum. #7. |
| Ryan Spatial: `functions.gdal.terrain_mosaic.compose_terrain`, `compose_terrain_layers` | Optional preprocessing with priority and source-index evidence. | Metre-based projected horizontal CRS, raster dependencies, masks, source precedence and resampling evidence. Keep file creation outside kernels; bind vertical evidence separately. #7/#8. |
| Ryan Tools: `orchestrators.tuflow.initialiser.catchments.delineate_outlet_catchments` | Upstream service for a basin per crossing point. | Still in orchestration, not a public Spatial/Hydrology API. Agree extraction or a bounded external job with its owner. Test D8 convention, north-up assumptions, snapping, incomplete coverage and identity. #9/#13. |
| Ryan Tools: `functions.hydrology.d8.contributing_cells`, `stream_mask` | Reuse GRASS D8 logic through an agreed provider. | Codes -8..8 differ from other D8 encodings. Keep NoData distinct from sinks, reject cycles, test edges. Stream thresholds remain explicit project screening choices. #9. |
| Ryan Hydrology: `bom_ifd.parse_bom_ifd_csv`, `read_bom_ifd_csv` | Rainfall input for an external hydrology workflow. | Retains source bytes/digest and duration/probability labels. Preserve depth/intensity and AEP/EY/ARI conventions; rainfall is not discharge. Avoid a duplicate parser. #9/#13. |
| Ryan Hydrology: `catchment_characterisation.profile_metrics`, `export_reviewed` | Reviewed catchment-characteristic handoff. | Explicit outlet/headwater orientation, units and provenance. Equal-area catchment slope is not road grade or a datum transform. #9. |
| Ryan Crossings: `scenario_criterion_checks`, `assess_scenario` | External crossing assessment over design flow and solved cases. | Barrel dimensions include mm; elevations are m. Retain criterion records: an empty failure-message tuple alone cannot prove complete evidence. Bind crossing revision/event/datum. #9/#13. |
| Ryan Culverts: public `culvert_solver.solve_barrel_hydraulics` | Existing hydraulic engine through crossing workflows. | Require supplied geometry, roughness, tailwater and scope. Preserve solver warnings/native limitations. Do not implement a competing culvert engine or infer HY-8 parity. #9/#13/#14. |
| Ryan TUFLOW: `functions.tuflow.po_vector_units.validate_vector_threshold` and existing processors | Result parsing and unit checks at the external hydraulic boundary. | The inspected threshold helper alone cannot establish event identity or hydraulic adequacy. Inspect the relevant result processor before building its adapter and bind event/time/datum/model revision. #9/#13. |
| PyRORB: `integration.parse_run_bytes`, `run_model`, `run_conservative_model`; `project_json.load_project` | Optional rainfall-runoff job with explicit model and storm. | Preserve engine selection and engine-specific qualification. Basin area cannot supply parameters, losses or rainfall. Reuse manifests and provenance. #9/#13. |
| FFA Toolkit: `estimators.ordinary_lmoments.fit_gumbel_lmoments`, `fit_lognormal_lmoments`, `fit_lp3_lmoments` | Optional frequency evidence from reviewed annual maxima. | Review estimator, sample assumptions, units, scale and uncertainty. Inspected Python ≥3.12 dependencies pin SciPy 1.17.0, whereas this research environment used 1.18.1; qualify resolver compatibility or isolate the job. #9/#13. |
| PMP Toolkit: `workflow.assess_with_rules`, `assess_polygon` | Specialist extreme-rainfall workflow with qualified data/rules. | Require area/input evidence, registry coverage, method/season/duration eligibility and extras. PMP does not supply a routine AEP flow or PMF without further modelling. #9/#13. |
| Hydrology Datapack | Verified resource manifests and supported data readers. | Data distribution, not a numerical Python API. Resource-specific licences, editions, CRS, checksums and coverage remain evidence requirements. #9/#14. |

## Point catchments and incremental inflows

The inspected Ryan Tools module contains `delineate_outlet_catchments` and
`delineate_inflows`. The first constructs an upstream basin for each point;
the second partitions exterior flow entering an area of interest. They answer
different questions and overlap differently. Never substitute an incremental
AOI inflow area for a crossing's total upstream area.

The point function computes cell area from `abs(transform.a * transform.e)`
and snapping from north-up components. Validate the grid and datum before
calling it. With `clip_bounds`, the reported area is the clipped polygon area,
while elevation statistics still use the full selected cell set. Record the
clipping scope before consuming either measure.
Use two downstream crossings, one tributary, partial DEM coverage and a
snapping tie as adapter acceptance cases.

## Dependencies, licences and follow-up

Most inspected packages declare Python ≥3.11. That is not a Python 3.14
integration result. Preserve `>=3.14,<3.15` and Windows/Linux gates here.
Add optional extras only when an adapter is implemented and tested; do not
depend on all Ryan Tools. Native GDAL/raster tooling and specialist execution
belong to preprocessing/external jobs rather than core package import.

The inventory records SUL licence metadata and file digests, including differing
metadata spellings. Hydrology Datapack also has resource notices. Review rights
for the actual dataset used. No third-party implementation is copied by this
consolidation.

- #9/#13: build on the [optional crossing adapter exercise](authority-crosswalk.md#worked-check-of-the-existing-optional-ryan-adapter).
  Retain immutable geometry, event and frame references and preserve failed or unverified cases.
- #7: qualify the terrain provider and native dependencies in Python 3.14,
  including NoData, grid convention and horizontal/vertical metadata.
- #3/#15: reuse Core only where it removes duplication while retaining accepted
  contracts. Shared contract changes still require ADR/review under #2.
- #14: retain installed-wheel and representative/native evidence for each new
  adapter. Recheck actual APIs and dependencies when implementation starts.

These follow-ups remain in the existing implementation issues; this assessment
does not create competing adapter work. The historical pre-migration pointers
remain in the recovered HTML. [reuse-inventory.json](reuse-inventory.json)
supersedes those pointers for the current research snapshot.
