# Resolve formation reaches from staged raster terrain

Use `alignment_checker.terrain_formation.resolve_reaches` to build earthworks
inputs from pinned alignment geometry, assigned terrain and a formation
sampling plan. The geometry must use a subgrade or track formation profile.
The rasters and zone coverage must share its resolved ground metre frame and
vertical datum. Survey patch intervals must lie on the alignment.

The project supplies the formation model, zone catalogue and coverage,
crossfall, sampling method, signed transverse offsets, candidate limit and
area tolerance. Positive offsets point to alignment left. The resolver evaluates
the centreline even when the offset list omits zero. The example uses synthetic
controls. Supply project-approved settings for production screening.

```python
from alignment_checker.incremental import Consumer, recalculate
from alignment_checker.review import Patch, Terrain
from alignment_checker.terrain_formation import FormationPlan, resolve_reaches

plan = FormationPlan(
    model=approved_section_model,
    asset=asset,
    zone_context=zone_catalogue_revision,
    zones=zone_bindings,
    owner_namespace=earthworks_namespace,
    sampling_method=sampling_method_revision,
    start_m=0,
    end_m=3000,
    split_stations_m=(1000, 2000),
    sample_stations_m=(500, 1500, 2500),
    offsets_m=(-20, -10, 0, 10, 20),
    crossfall=0,
    max_candidates=8,
    area_tolerance_m2=1e-9,
)

regional = Terrain(regional_raster)
before = resolve_reaches(geometry, regional, plan)
survey_owners = tuple(reach.owner for reach in before if 1000 <= reach.sections[0].request.location.s_m < 2000)
consumers = (
    Consumer("survey reach drainage", survey_owners),
    Consumer("corridor haul"),
)
baseline = recalculate(geometry, before, start_m=plan.start_m, end_m=plan.end_m, consumers=consumers)

adopted = regional.refine(Patch(1000, 2000, survey_raster))
current = resolve_reaches(geometry, adopted, plan)
result = recalculate(
    geometry,
    current,
    start_m=plan.start_m,
    end_m=plan.end_m,
    previous=baseline,
    consumers=consumers,
)
```

## Reach boundaries and coverage

The resolver inserts plan-element, profile-element, survey-patch, authored
station-rule and transition boundaries. Use `split_stations_m` to add ownership
seams, including anticipated survey limits. Use `sample_stations_m` to add
interior sections without changing ownership. At each shared station, the
sections on either side use the inward geometry and their own assigned
terrain. Adjacent survey patches may give different elevations at the same
seam. A survey patch with missing support retains its assignment.

The transverse trace is a piecewise-linear approximation of bilinear raster
samples. Every segment between retained offsets requires positive-weight
raster support along that segment, including both endpoints. A missing
sample, a conflicting tile overlap, or an unavailable cell between samples
leaves a gap. If one part of an interval lacks support, the whole interval
between those prescribed offsets is omitted. Choose a sampling lattice
sufficient to resolve the terrain and the expected formation width and
daylight extent. The optional maximum spacing is applied to the raster
queries.

The station-rule boundaries are known from the authored model. Where
applicability changes with height or spatial zone membership, supply any
additional resolved event stations and follow the formation evaluator's
transition requirements. Verify terrain and rule coverage independently
between sampled sections and across the swept footprint.

## Ownership and reassessment

Reach owners use the plan namespace, alignment and operating context entities,
and the exact interval bounds. Retain the same namespace and bounds when
replacing terrain within an existing partition. Revisions of sampled traces
and the reach envelope reflect changes in sampling or evaluation inputs.
The assigned terrain revision participates in each reach's inputs. A survey
revision at a shared endpoint affects the side that actually uses that
survey. Changing partition bounds retires the former interval owner and
creates new owners for the new intervals.

Bind downstream calculations to all reach owners and external inputs that
can affect them. Update owner bindings if the partition changes. An
unverified reach withholds corridor totals. Compare incremental results
with an independent run omitting `previous` during qualification.
See [incremental reassessment](INCREMENTAL.md) for dependency propagation.

Run `python -m pytest -q tests/test_terrain_formation.py`. Synthetic controls
check one-sided adjacent survey assignments, geometry and rule boundary
splits, selective/full assessment parity, transverse gaps, and analytic
prism volumes to an absolute tolerance of 1e-9 m³.
