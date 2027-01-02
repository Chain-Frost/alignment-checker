# Alignment Checker

Python-first feasibility screening and optimisation for roads, rail and conveyors. Compare alignment alternatives against terrain, environmental constraints, earthworks, waterways and cost. Editable exchange with 12d for detailed design awaits [native verification](docs/NATIVE_VALIDATION.md).

**Engineering status** — The portable screening baseline uses synthetic validation. [Engineering qualification](https://github.com/Chain-Frost/alignment-checker/issues/14) remains open. Screening does not certify design compliance.

- [Agent instructions](AGENTS.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Architecture considerations and investigation register](docs/ARCHITECTURE_REGISTER.md)
- [Commercial software feature evidence](docs/COMMERCIAL_FEATURES.md)
- [Research evidence, reproducible studies and reuse decisions](docs/research/README.md)
- [Synthetic 8 km route comparison using the production kernels](docs/research/engine-8km.md)
- [Architecture decision records](docs/adr/README.md)
- [Roadmap and work fronts](docs/ROADMAP.md)
- [Engineering assurance](docs/ENGINEERING_ASSURANCE.md)
- [Development and governance](docs/DEVELOPMENT.md)
- [Project workspace context](docs/PROJECT_CONTEXT.md)

Commercial benchmarks: Trimble Quantm, Softree Optimal, Autodesk InfraWorks, Bentley OpenRoads/OpenRail, 12d and specialist conveyor software. Evaluate using representative project data, not marketing claims. No licensed standards or confidential project data in this public repository.

Licence: [Sustainable Use License 1.0](LICENSE), matching Ryan Tools. Python 3.14 only; Windows primary, Linux supported for computation and agent development.

[Formation templates and zoned treatments](docs/FORMATION.md) are a core capability.

See [the portable assessment types](docs/adr/0013-shared-contracts.md)
and [coordination issue #2](https://github.com/Chain-Frost/alignment-checker/issues/2)
for review status. Development packaging and CI are tracked under #1.

## Screening examples

- [Recalculate formation and quantities in a staged project workspace](docs/WORKSPACE.md).
- [Adopt staged survey and design revisions, inspect 3D meshes and review affected work](docs/SECTION_WORKFLOW.md).
- [Review a 3 km section of a 60 km road with staged terrain, plots, QGIS and MCP](docs/REVIEW.md).

- [Compare haul cost and fill across 108 route and profile combinations](docs/JOINT_CORRIDOR.md).
- [Reconcile formation, staged haul and coupled crossing costs](docs/ARCHITECTURE_REGISTER.md#ver-05-construction-and-crossing-replay-8-13-14-105).

- [Check hydraulic clearance against the full embankment footprint](docs/CATCHMENT_CORRIDOR.md).

- [Compare editable profiles on a 4 km staged corridor](docs/CORRIDOR_CONTROL.md).
- [Refine uncertain footprint checks](docs/REFINEMENT.md) and [assess formation transitions and retaining walls](docs/TRANSITIONS.md).
- [Archive a reproducible quantity and GeoPackage bundle](docs/EXPORT.md).
- [Prepare rail and conveyor inputs for specialist review](docs/SPECIALIST.md).
- [Compare road grades, culvert sizes and installed costs](docs/CROSSING_SEARCH.md) for a routed catchment.
- [Route catchments and check external cover across multiple streams](docs/INTEGRATED_DRAINAGE.md).
- [Measure compound transitions](docs/COMPOUND_QUANTITIES.md) and [classify stripping and replacement](docs/STRIPPING.md).
- [Refine selected sections of a 6 km road and check survey effects](docs/SECTION_REFINEMENT_CONTROL.md).
- [Check curved earthworks](docs/CURVED_QUANTITIES.md) across independent treatment seams.

## Verify the foundation

From a checkout containing the package and tooling, use a clean Python 3.14
virtual environment. The following commands work on Windows and Linux.

```sh
python -m pip install -e ".[dev]"
python -m ruff check .
python -m ruff format --check .
python -m pyright
python -m pytest
python -m build --wheel
```

## Resolve a repeated station label

A 100 m synthetic road has an equation at 50 m. The display changes from
50 m back to 40 m ahead. A survey label of 45 m can therefore refer to
two different points. Keep both results until the branch is known.

```python
from alignment_checker.contracts import RevisionRef
from alignment_checker.project import AlignmentDomain, DistanceBasis, ProjectSnapshot, SpatialContext
from alignment_checker.stationing import StationBranch, StationMap

road = RevisionRef("P", "road", "1")
frame = RevisionRef("P", "frame", "2")
context = SpatialContext(frame, "synthetic EN", "local Z", "m", "m", DistanceBasis.GROUND)
project = ProjectSnapshot(RevisionRef("P", "snapshot", "1"), (context,), (AlignmentDomain(road, frame, 100),))
stations = StationMap(road, frame, (StationBranch("A", 0, 50, 0), StationBranch("B", 50, 100, 40)))
project.validate_station_map(stations)
print([(m.branch_id, m.location.s_m) for m in stations.inverse(45)])
# [('A', 45.0), ('B', 55.0)]
point = stations.inverse_one(45, branch_id="B").location
domain, assigned_frame = project.resolve(point)
```

An unqualified `inverse_one(45)` raises `StationError`. A map with the wrong
length or frame revision fails before evaluation. `project.sample(provider, query)`
also checks the vertical datum and endpoint approach. A supplied provider
must evaluate the requested physical level and handle internal discontinuities.
The package does not perform a datum transformation or infer missing levels.

Formation records describe components, transitions and evidence. A section
trace alone cannot establish the swept footprint of a corridor. See the
[formation guide](docs/FORMATION.md) and [verification controls](docs/adr/0006-verification-controls.md)
before using these contracts in an assessment.

### Station precision

Display stationing is a presentation and lookup interface. Retain the original
canonical location for calculations. If a translation would lose station identity,
the map raises `StationError` with `UNREPRESENTABLE_STATION` instead of silently
snapping to a nearby point. For example, a branch with origin 100 m can
represent a supplied 0.3 m as 100.3 m, but the neighbouring binary64 value
produced by `0.1 + 0.2` may not round-trip. Apply any approved input resolution
when importing the source data. The library supplies no default rounding rule.

## Evaluate a plan and profile together

Install with `python -m pip install ".[plan,gis]"` for all current kernels.
The base wheel includes the [criteria register](docs/CRITERIA.md) and
[vertical geometry](docs/VERTICAL.md). The `plan` extra supplies SciPy for
[clothoids and projection](docs/HORIZONTAL.md). The `gis` extra supplies
NumPy and Shapely for [raster and polygon checks](docs/TERRAIN.md).

For editable waterway crossing options, see [culvert parameters](docs/CULVERT_PARAMETERS.md)
and [floodway parameters](docs/FLOODWAY_PARAMETERS.md).

Continuing the station example, a tangent heading east and a grade of 2%
give different levels at the two points labelled 45. The plan and profile
may have different element boundaries. Their complete domains must agree.

```python
from alignment_checker.geometry import Approach, ReferenceKind, SampleQuery
from alignment_checker.horizontal import HorizontalAlignment, HorizontalElement, HorizontalKind
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.vertical import GradeLine, VerticalProfile

plan = HorizontalAlignment(domain, (HorizontalElement("T", HorizontalKind.TANGENT, 0, 100, 0, 0, 0),), 0, 0)
level = RevisionRef("P", "levels", "1")
kind = ReferenceKind.FINISHED_SURFACE
profile = VerticalProfile(road, frame, 100, "local Z", level, kind, "axis", (GradeLine("G", 0, 100, 10, 0.02),))
geometry = AlignmentGeometry(project, plan, profile)
for match in stations.inverse(45):
    request = SampleQuery(match.location, level, kind, "axis", "local Z", Approach.FROM_LOWER_S)
    sample = geometry.sample(request)
    print(match.branch_id, sample.east_m, sample.elevation_m)
# A 45.0 10.9
# B 55.0 11.1
```

These synthetic checks use the same ground frame and datum throughout.
No terrain transformation, design approval or native handover is implied.

## Screen a synthetic corridor

[The corridor test](tests/test_corridor.py) connects the editable LandXML
prototype to formation selection, daylighting, separate material volumes,
waterway crossings and floodplain exposure. Use the development installation
above and run `python -m pytest tests/test_corridor.py`.

The level example has two different crossings labelled 45. Over the intervening
10 m the 4 m platform and fill batters occupy an 8 m strip. Testing only the
platform would miss 2 m² of floodplain exposure on the left batter. The
60 m³ gross fill excludes 10 m³ of placed layer material.

- [Formation sections](docs/SECTIONS.md) and [volume integration](docs/EARTHWORKS.md)
- [Waterway screening](docs/WATERWAYS.md) using a supplied drainage graph
- [Exchange subsets and losses](docs/INTERCHANGE.md) and [native verification](docs/NATIVE_VALIDATION.md)

These examples use synthetic ground coordinates. Sampled envelopes require
independent coverage checks. Contributing area alone cannot size a crossing.

## Compare costed alternatives

Run `python -m pytest tests/test_costed_search.py` with development extras.
[The combined control](tests/test_costed_search.py) compares three editable
profiles on the same 10 m reach of the corridor. A 4 m platform and 2H:1V
batters over level ground give fill volume 10h(4 + 2h) m³ at height h in
metres. The fixture assumes 2 dry tonnes per compacted cubic metre, a 2 km
haul, AUD 2 per dry tonne-kilometre, 150 t available and a synthetic
minimum crossing level of 11 m.

| Level (m) | Gross fill (m³) | Dry mass (t) | Haul and placement (AUD) | Outcome |
|---:|---:|---:|---:|---|
| 10.5 | 25 | 50 | 450 | Fails crossing level |
| 11 | 60 | 120 | 940 | Eligible for this control |
| 11.5 | 105 | 210 | 1,570 | Exceeds supply |

Compaction costs AUD 6 per m³ and the separate 10 m³ layer costs AUD 10 per m³.
Missing haul coverage or a missing haul rate removes the middle profile from consideration.
At AUD 3 per dry tonne-kilometre the middle total becomes AUD 1,180.
Other costs are outside this synthetic scope.

- [Material balance](docs/MATERIALS.md) and [fixed-plan pricing](docs/PRICING.md)
- [Continuous footprint bounds](docs/SWEEP.md)
- [Profile enumeration](docs/PROFILE_SEARCH.md) and [route screening](docs/ROUTES.md)
- [Independent assessment and uncertainty](docs/ASSESSMENT.md)

The same control suite compares two refined plans. A zone widens the
preferred route on the left by 2 m. Its batter hits a narrow exclusion
between sampled sections. The alternative clears the exclusion, with
60 m³ gross fill instead of 80 m³. This test uses constant levels and
zone membership throughout each straight reach.

## Generate and check alternatives

- [Generate horizontal routes](docs/ROUTE_OPT.md) with explicit endpoints and offset families.
- [Optimise a profile](docs/VERTICAL_OPT.md) subject to declared limits and locks.
- [Allocate haul](docs/ALLOCATION.md) on a directed network with dry-mass and capacity checks.
- [Run the joint control](docs/JOINT.md) to see why the shortest route is excluded.

For a read-only check with the base install, follow the
[JSON profile guide](docs/PROFILE_IO.md). The offline schema, dry run
and sample commands use standard input and output.

Reproduce the [24.576 km mesh and ranking controls](docs/SCALE_CORRIDOR.md) with the development install.
