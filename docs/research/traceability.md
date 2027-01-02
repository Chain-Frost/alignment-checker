# Research, implementation and acceptance traceability

RES-08 under [#84](https://github.com/Chain-Frost/alignment-checker/issues/84).
This mapping describes the research snapshot identified in the [index](README.md).
Consult [foundation PR #17](https://github.com/Chain-Frost/alignment-checker/pull/17)
for later implementation.
A linked module or passing synthetic fixture is evidence for its declared subset,
not parity with a commercial product or acceptance of every ARC witness.
Existing implementation issues remain the owners; this register creates no competing work.

## Commercial features

The [original register](../COMMERCIAL_FEATURES.md) defines the IDs. The
[detailed review](commercial.md) supplies citations, access scope and comparison
fixtures. [Seven tested reference cases](comparison-controls.md) map to these IDs.
All native comparisons remain unverified under #14.

| ID and capability | Existing consumer and implementation | Portable acceptance evidence | Remaining gate |
|---|---|---|---|
| Q01: Quantm templates | #8; [sections](../SECTIONS.md), [formation](../FORMATION.md) | [Section tests](../../tests/test_sections.py): mixed cut/fill, height boundaries, layers and unknown daylight | Named-build comparison of supported templates and quantity conventions |
| Q02: Quantm zones | #8/#12; [transitions](../TRANSITIONS.md), [sweep](../SWEEP.md) | [Transitions](../../tests/test_transitions.py) and [sweep tests](../../tests/test_sweep.py): asymmetric zones and narrow exclusions | Representative overlapping zones, precedence, structure and charge-area comparison |
| Q03: Quantm materials/haul | #10/#13; [materials](../MATERIALS.md), [allocation](../ALLOCATION.md) | [Material](../../tests/test_materials.py) and [allocation tests](../../tests/test_allocation.py); 200-case independent LP oracle in [benchmarks](benchmarks.md) | Matched material states, conversions, barriers and quantity ownership in a native case |
| Q04: Quantm search/locks | #11/#12; [vertical optimisation](../VERTICAL_OPT.md), [route generation](../ROUTE_OPT.md), [tie-ins](../TIEINS.md) | [Vertical](../../tests/test_vertical_opt.py), [route](../../tests/test_route_opt.py) and [tie-in tests](../../tests/test_tieins.py) | Representative search coverage and explicitly allowed spillover around local edits; no global optimum claim |
| Q05: Quantm scenarios/recosting | #13/#15; [pricing](../PRICING.md), [assessment](../ASSESSMENT.md), [profile I/O](../PROFILE_IO.md) | [Pricing](../../tests/test_pricing.py), [joint](../../tests/test_joint.py) and [profile I/O tests](../../tests/test_profile_io.py) | Full durable scenario restoration, matched emissions basis and dependency invalidation |
| S01: Softree fixed-plan profile | #11; [vertical optimisation](../VERTICAL_OPT.md), [PVI controls](../PVI.md) | [PVI](../../tests/test_pvi.py), [vertical optimisation](../../tests/test_vertical_opt.py) and [costed search tests](../../tests/test_costed_search.py) | Compare exact geometry and reassessed formations with a named version |
| S02: Softree external movement/partition | #10/#13; [allocation](../ALLOCATION.md), [staged haul](../STAGED_HAUL.md) | [Allocation](../../tests/test_allocation.py) and [staged-haul tests](../../tests/test_staged_haul.py) | [100,000-arc case reconstructed](sparse-haul.md). Whole-corridor versus partitioned balance and optimisation need representative checks |
| S03: Path Explorer route/network | #12/#13; [routes](../ROUTES.md), [route optimisation](../ROUTE_OPT.md), [network ADR](../adr/0014-network-and-ownership.md) | [Route](../../tests/test_routes.py), [route optimisation](../../tests/test_route_opt.py) and [refinement tests](../../tests/test_refinement.py) | Network generation and exact-curve conversion at representative scale; coarse paths cannot prove continuous clearance |
| S04: Softree assessment/handoff | #6/#13/#14; [earthworks](../EARTHWORKS.md), [exports](../EXPORT.md) | [Earthwork](../../tests/test_earthworks.py) and [result export tests](../../tests/test_result_export.py) | Named native surfaces, quantities and editable handoff |
| A01: InfraWorks profile/corridor | #11/#13/#15; [PVI](../PVI.md), [structures](../STRUCTURES.md), [joint assessment](../JOINT.md) | [PVI](../../tests/test_pvi.py), [structure](../../tests/test_structures.py) and [joint tests](../../tests/test_joint.py) | Verify installed local-tool build and matched proposal settings; no cloud service/API assumption |
| B01: OpenRoads corridors | #8; [sections](../SECTIONS.md), [transitions](../TRANSITIONS.md) | [Section](../../tests/test_sections.py), [transition](../../tests/test_transitions.py) and [retaining tests](../../tests/test_retaining.py) | Native target/point-control binding, end conditions and general corridor transitions |
| B02: OpenRoads exchange | #6/#14; [interchange subsets](../INTERCHANGE.md) | [Interchange tests](../../tests/test_interchange.py): supported analytic round-trips and losses | Named-version editable exchange; round-trip within our own reader/writer is insufficient |
| B03: OpenRail asset rules | #16; [assets](../ASSETS.md), [specialist handoff](../SPECIALIST.md) | [Asset](../../tests/test_assets.py) and [specialist tests](../../tests/test_specialist.py) | Rail authority criteria, turnout/cant/vehicle-envelope and operational qualification |
| D01: 12d geometry/modifiers | #4/#5/#6/#8; [horizontal](../HORIZONTAL.md), [vertical](../VERTICAL.md), [interchange](../INTERCHANGE.md) | [Horizontal](../../tests/test_horizontal.py), [vertical](../../tests/test_vertical.py) and [interchange tests](../../tests/test_interchange.py) | Authorised native modifier dependencies, reference levels and editable geometry |
| D02: 12d snippets | #6/#8; [formation contract](../FORMATION.md), [conditional-formation ADR](../adr/0008-conditional-formation.md) | [Formation](../../tests/test_formation.py) and [section tests](../../tests/test_sections.py) | Authorised snippet samples and explicit supported/unmapped constructs; no general native snippet importer claimed |
| D03: 12d exchange/rail/stages | #6/#10/#16; [interchange](../INTERCHANGE.md), [staged haul](../STAGED_HAUL.md), [assets](../ASSETS.md) | [Interchange](../../tests/test_interchange.py), [staged-haul](../../tests/test_staged_haul.py) and [asset tests](../../tests/test_assets.py) | Native station equations, cant/reference-level and staged-surface fidelity |
| C01: AC-Tek coupled route design | #13/#16; [joint assessment](../JOINT.md), [specialist interface](../SPECIALIST.md) | [Joint](../../tests/test_joint.py) and [specialist tests](../../tests/test_specialist.py) | External mechanical constraints coupled to route alternatives and cost; no universal conveyor radius |
| C02: Sidewinder flights/cases | #16; [assets](../ASSETS.md), [specialist interface](../SPECIALIST.md) | [Asset](../../tests/test_assets.py) and [specialist tests](../../tests/test_specialist.py): case and evidence boundaries | Named-edition multiple-flight, load, drive/takeup and exchange comparison |
| C03: Belt Analyst methods/editions | #16; [specialist interface](../SPECIALIST.md) | [Specialist tests](../../tests/test_specialist.py): supplied evidence and missing-case handling | Licensed method/edition-specific geometry, power and dynamic acceptance |
| C04: Helix static/dynamic methods | #16/#14; [specialist interface](../SPECIALIST.md) | [Specialist tests](../../tests/test_specialist.py) | Method/version provenance and separate static/dynamic native comparisons; no undocumented API assumption |

## ARC-01–20 witnesses

The [architecture register](../ARCHITECTURE_REGISTER.md) and
[verification ADR](../adr/0006-verification-controls.md) define the actual
acceptance witnesses. The table below identifies current starting evidence and
the boundary still requiring work; it does not supersede those requirements.

| ARC / investigation | Current portable witness | Remaining acceptance boundary |
|---|---|---|
| ARC-01 / ARCH-A #18 | [Stationing](../../tests/test_stationing.py), [geometry](../../tests/test_geometry.py), [horizontal](../../tests/test_horizontal.py), [vertical](../../tests/test_vertical.py); analytic benchmark controls | All supported reference-level conversions, reversal and native editable geometry |
| ARC-02 / ARCH-B #19 | [Project](../../tests/test_project.py), [structures](../../tests/test_structures.py), [staged haul](../../tests/test_staged_haul.py) | Representative multi-alignment topology, shared ownership and coupled network search |
| ARC-03 / ARCH-C #20 | [Sections](../../tests/test_sections.py), [transitions](../../tests/test_transitions.py), [sweep](../../tests/test_sweep.py) | General transitions and authorised native snippet mapping; preserve independent sides and zoned height rules |
| ARC-04 / ARCH-D #21 | [Terrain](../../tests/test_terrain.py), [spatial](../../tests/test_spatial.py); rotated tiled-plane benchmark | Representative terrain/strata uncertainty, TIN/breakline and extrapolation coverage |
| ARC-05 / ARCH-D/A #21/#18 | [Project](../../tests/test_project.py), [provider](../../tests/test_provider.py), [terrain](../../tests/test_terrain.py) | Approved CRS/grid-ground/vertical transformations with independent known controls |
| ARC-06 / ARCH-C #20 | [Structures](../../tests/test_structures.py), [retaining](../../tests/test_retaining.py), [transitions](../../tests/test_transitions.py) | Representative bridge/tunnel/wall replacement and clearances; no structural design qualification |
| ARC-07 / ARCH-E #22 | [Criteria](../../tests/test_criteria.py), [assessment](../../tests/test_assessment.py); exhaustive interval benchmark | Approved project standards, authority edition pairing and reviewed departures under #3 |
| ARC-08 / ARCH-F #23 | [Materials](../../tests/test_materials.py), [allocation](../../tests/test_allocation.py), [staged haul](../../tests/test_staged_haul.py) | Representative suitability/conversion inputs and whole-corridor capacity/haul qualification |
| ARC-09 / ARCH-F #23 | [Pricing](../../tests/test_pricing.py), [costed search](../../tests/test_costed_search.py) | Reviewed CAPEX/OPEX/carbon/risk basis, horizons and uncertainty; synthetic rates are not estimates |
| ARC-10 / ARCH-G #24 | [Waterways](../../tests/test_waterways.py), [corridor](../../tests/test_corridor.py); [reuse boundaries](reuse.md) | Qualified external model/event/datum evidence and complete upstream coverage; coordinate ongoing #9/#13 work |
| ARC-11 / ARCH-H #25 | [Assessment](../../tests/test_assessment.py), [vertical optimiser](../../tests/test_vertical_opt.py), [route optimiser](../../tests/test_route_opt.py), independent allocation oracle | Representative convergence and independent recheck; bounded enumeration is not a global proof |
| ARC-12 / ARCH-H/D #25/#21 | [Refinement](../../tests/test_refinement.py), [sweep](../../tests/test_sweep.py), exact 100,000-station benchmark | [Sparse haul replay](sparse-haul.md) covers one chain. Representative budgets, cross-platform measurements and unresolved-coverage reporting remain separate |
| ARC-13 / ARCH-I #26 | [Joint assessment](../../tests/test_joint.py), [pricing](../../tests/test_pricing.py), [profile I/O](../../tests/test_profile_io.py) | Complete durable scenarios, selective invalidation and uncertainty workflow |
| ARC-14 / ARCH-J #27 | [Interchange](../../tests/test_interchange.py), [profile I/O](../../tests/test_profile_io.py), [result export](../../tests/test_result_export.py) | [LandXML XSD replay](landxml-xsd.md) verifies selected XML. Named-version native editing and loss evidence remain under #14 |
| ARC-15 / ARCH-I #26 | [Project](../../tests/test_project.py), [profile I/O](../../tests/test_profile_io.py), [result export](../../tests/test_result_export.py), [Windows study receipts](https://github.com/Chain-Frost/alignment-checker/issues/14#issuecomment-8299189148) | Full stored scenario migration/replay and atomic interruption |
| ARC-16 / ARCH-B/H/E #19/#25/#22 | [Tie-ins](../../tests/test_tieins.py), [PVI](../../tests/test_pvi.py), [vertical optimiser](../../tests/test_vertical_opt.py) | Representative lock combinations and scoped local edits with dependent-annotation revalidation |
| ARC-17 / ARCH-A/C/E/J #18/#20/#22/#27 | [Assets](../../tests/test_assets.py), [specialist](../../tests/test_specialist.py) | Rail/conveyor specialist acceptance for each declared method, case and geometry revision |
| ARC-18 / ARCH-B/F/I #19/#23/#26 | [Staged haul](../../tests/test_staged_haul.py), [staged corridor](../../tests/test_staged_corridor.py) | Representative temporary/permanent ownership, surfaces, access and sequencing |
| ARC-19 / ARCH-K #28 | [Packaging](../../tests/test_packaging.py), [profile I/O](../../tests/test_profile_io.py), [result export](../../tests/test_result_export.py) | Resumable/cancellable long runs, resource budgets and isolated optional adapters |
| ARC-20 / ARCH-L #29 | [Benchmark runner](../../examples/research_benchmarks.py), [archive replay](../../examples/replay_historical_8km.py), [4 km control](../CORRIDOR_CONTROL.md), normal CI | Representative/native qualification and discrepancy resolution under #14; preserve every unverified status |

## Research additions and reuse decisions

The [original report and source reconciliation](original-findings.md) cross-reference
the early pilot, drainage and build-or-buy findings, including Infraspace and
QGIS Forest Road Designer. [Browser ranking controls](browser-rankings.md)
exercise the archived interface. For the newer foundation's independent
joint-search control see [the 6 km example at b714b6d](https://github.com/Chain-Frost/alignment-checker/blob/b714b6d526db4f527bc735acce832469eba97fd9/docs/JOINT_CORRIDOR.md).


The [historical 8 km study](historical-demo.md) is preserved and replayed on its
own assumptions. It does not provide conditional-zone, mechanical, hydraulic or
native acceptance. The [ten reconstructed controls](benchmarks.md) add durable
numerical and failure-path evidence without replacing production tests or
altering engineering limits. Full runs remain optional.

The [Ryan reuse assessment](reuse.md) and [machine-readable inventory](reuse-inventory.json)
replace the earlier preliminary pointers with exact API and source inspection.
Implement only the required optional adapter in its existing owner issue. Keep
point catchments distinct from incremental AOI inflows, retain unit and datum
evidence, and qualify installed dependencies separately.
