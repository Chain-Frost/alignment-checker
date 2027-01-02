# Commercial alignment software evidence

RES-02 under [#84](https://github.com/Chain-Frost/alignment-checker/issues/84)
is a fresh consolidation of public vendor evidence, accessed 2027-01-02.
The [original feasibility report and commercial register](original-findings.md)
survive. Separate detailed workstream notes were unavailable. The linked guide
preserves the two additional early comparators and the original project pilot. The
[commercial feature register](../COMMERCIAL_FEATURES.md#commercial-feature-register)
defines the 20 feature IDs used below. The findings inform benchmark selection
and the [architecture decision register](../ARCHITECTURE_REGISTER.md#decision-control).

- **Documented** identifies a workflow, input or output described in vendor help, technical documentation or training.
- **Marketing** identifies a product or service description, including edition tables where no operational help was examined.
- **Unverified** identifies an unanswered question or an outcome requiring actual execution. It is distinct from an engineering assessment status on any particular alignment.

All commercial comparisons are desk research. Build and licence availability,
numerical agreement, cross-product compatibility, search optimality and
engineering approval remain unverified. A version on a release note or training
page identifies the scope of that source. Other pages may omit a build number.

## Trimble Quantm

**Documented (Q01–Q02).** Trimble distinguishes a project template library,
default or locally assigned geometry, and road and rail template definitions.
The zone catalogue covers avoidance, design overrides, water or other
crossings, structure options and charge zones. High-priority avoidance and
the documented willingness to enter lower-priority areas have different
planning meanings. An area charge may include a margin and overlap another
charge area, so the sum of charge areas can exceed the reported footprint.
Capture one physical footprint and separately scoped cost quantities. Keep
left and right section selection, overlap precedence, clearance reference
and structure replacement explicit. Use project-approved hard constraints
and derive eligibility from the selected treatment's swept footprint.
[Templates][qt] · [Road templates][qr] · [Rail templates][ql] ·
[Zones][qz] · [Summary][qs]

**Documented (Q03, Q05).** Material types and geological layer stacks are
separate inputs. Mass-haul results expose excavation, placement, borrow and
waste. A barrier such as an unbridged river can split the haul network.
Usable and unusable materials may move in opposite directions at the same
station, so retain separate flows as well as totals.
Scenarios group terrain, geometry, costs and objects, and used datasets lock
after job creation. The help also describes creating copies of default types
when changed scenario datasets leave references unresolved. Cost comparison
can use a selected benchmark and edited alignments can be recosted explicitly
or automatically. The summary help describes construction quantities and costs.
Trimble also documents an option to display CO₂ values in reports. The
breakdown, emissions basis and build-specific behaviour need further evidence.
For comparisons, record material state, haul basis, rate revision and item
ownership. An unresolved project type requires an explicit diagnostic. Where a rate-only
change preserves the physical model, compare valuations on identical owned
quantities and keep the previous scenario replayable. Where a rate changes
the chosen haul or alignment, record the resulting candidate separately.
[Geotechnical costs][qg] · [Mass haul][qm] · [Structure costs][qc] ·
[Scenarios][qn] · [Alignment preferences and reporting][qp]

**Documented (Q04).** Endpoint edits may cause the desktop product to derive
grade from terrain in the endpoint bearing unless grade is explicitly set.
Seeded total search allows three-dimensional movement. Vertical search
preserves plan, and local search permits limited vertical movement beyond
the selected section for earthwork balancing. Record boundary locations,
approach bearings, grades, reference levels and an expressly permitted
transition extent. Compare a strictly locked reach separately from a local
run that allows spillover. Use an independent assessor on either result.
[Endpoints][qe] · [Total, vertical or local][qo]

**Version and gaps.** Trimble publishes Quantm 2025.1 release notes. The
workflow pages above do not all name a build. Zone interactions, conversion
and haul conventions, recost dependencies and alignment movement must be
observed in a named build before comparing implementation behaviour.
[Trimble release notes][qv]

## Softree Optimal and Path Explorer

**Documented (S01, S04).** RoadEng's version 11 reference distinguishes
feasibility processing from generating a vertical profile. Softree Optimal's
workflow supports designer-selected control stations and a fixed horizontal
alignment, grade and curvature restrictions by station range, and comparison
with an existing profile. The concepts guide describes derived volumes, haul,
footprint and section updates using ground and designer-controlled templates.
Compare feasible envelopes, exact control points and final vertical
geometry separately. Re-evaluate the section, footprint and quantity effects
of a changed profile, including possible variant selection.
[V11 vertical processing][sv] · [Creating an optimised alignment][so] · [Concepts][sc]

**Documented (S02).** External material movement distinguishes fixed pits
from variable borrow and waste facilities, including access distance and
capacity, and reports overflow or underflow. The long-alignment guide
describes splitting a difficult solve and considering mass balance at
the interfaces. Segment endpoints need both geometry continuity and explicit
material state or transfer. Retain a whole-reach reference on a small
enumerable problem and classify any difference between complete and
partitioned runs by constraints, quantities or search coverage.
[External movement][se] · [Long corridor guide][sl]

**Documented (S03).** Softree documents point-to-point and waypoint search,
with multiple-endpoint network generation from V12. The V12 workflow uses
a simplified section for routing and a designated root for a network.
Results are 3D polylines for further work in Location. The FAQ explicitly
warns that interactions below the horizontal search resolution may be missed.
Use these outputs as candidate routes, then construct exact curves, evaluate
the resolved section, and recheck the continuous risk footprint. Treat a
junction topology and its ownership as separate inputs to detailed analysis.
[Path Explorer modes][sp] · [V12 workflow][sw] · [Resolution FAQ][sf]

**Unverified.** The sources establish no complete route-search bound,
engineering-grade curvature or full-footprint feasibility for the polylines.
Native surface handoff and the cost and feasibility of a partitioned solution
need comparison on matched project settings.

## Autodesk InfraWorks

**Documented (A01).** The road guidance separates corridor exploration
from profile optimisation. Profile inputs include anchored PVIs, minimum PVI
spacing, a minimum tangent grade for drainage, road or structure choices,
unit rates and capacities for borrow and waste locations. Profiles may be
imported as proposals and compared with PDF reports. Retain the geometry and
input revisions behind each reported proposal, and compare structure and
earthwork quantities before comparing totals. A minimum tangent grade in
this workflow supplies no hydraulic evidence for the resulting alignment.
[Optimisation overview][ao] · [Profile procedure][ap]

**Version and service boundary.** Autodesk's overview states that the cloud
services for corridor and profile optimisation ended on 2027-01-01. It lists
embedded local tools in 2024.1 Hotfix 8, 2025 Hotfix 6, 2026.1 and 2027.0
and directs users to those or later versions. The separate 2025 release
notes also describe embedded tools. Record the actual build, installed patch
and execution mode when booking a comparison. The documented local delivery
does not establish equivalent cloud and local output or a programmatic API.
[Optimisation overview][ao] · [InfraWorks 2025 release notes][av]

## Bentley OpenRoads and OpenRail Designer

**Documented (B01).** The OpenRoads 2026.0.0 corridor workflow creates
civil plan/profile elements separately, binds terrain, applies templates
by station, and allows point controls, transitions, end-condition exceptions,
secondary alignments, parametric constraints, target aliasing and
superelevation. Bentley support describes point-control overrides followed
by dependent point recalculation before evaluating component display rules.
Use named target bindings, an explicit evaluation sequence and hard failure
or unresolved evidence when a required target has no coverage. Benchmark
both sides against changed target references and transitions.
[2026 corridor workflow][bc] · [Template processing order][bt]

**Documented (B02).** The OpenRoads 2025 geometry import lists XML and
12DXML among recognised formats. Its export help lists selectable LandXML
versions and a switch for exporting only active or all associated profiles.
Record the selected schema and profile scope. A recognised input or an
output option establishes an exchange path to investigate, with separate
checks for element types, reference levels, branch-qualified stations,
profile identity and editability. Neither workflow describes carrying 12d
MTF snippet behaviour through that path.
[2025 geometry import][bi] · [2025 geometry export][be]

**Documented and marketing (B03).** The OpenRail CONNECT Edition help
under the v11 path documents speed tables, calculated and applied cant,
assignment of cant to corridors, turnouts and rail topology. The OpenRail
product overview describes broader rail corridor, clearance and geology
capabilities at marketing level. Retain rail reference level, track identity,
junction direction and cant or speed scenario. Use explicit specialist
evidence for vehicle sweeps, operating cases and clearance. The CONNECT
help and OpenRoads 2025 or 2026 help are separate source versions.
[OpenRail tools][br] · [OpenRail product overview][bp]

## 12d Model and 12d Track

**Marketing with workflow detail (D01).** Product pages describe
super alignments with IP and element editing, linked reference strings and
dependent recalculation. Between-chainage modifiers can adjust width,
crossfall, height or hinge position. A delivered centreline and profile,
a linked native geometry model and the model's generated design strings
are three different objects to check. A native edit witness needs to
modify an element or reference, recalculate and inspect affected strings
and sections. Preserve source revision and invalidation links in the
portable model. General product pages omit a specific build.
[Alignment module][da] · [Roads][dr] · [Base module][db]

**Documented (D02).** 12d Model 15 training identifies reusable MTF snippets
with parameters, tokens, link variables and reference strings, conditional
logic, chainage scopes, project attributes, layer conflicts, logs, flattening
and encryption. Start with a permitted authored example whose parameters,
named targets and coverage map to a versioned declarative formation.
Compare original and mapped section semantics at boundaries and under a
changed parameter. Record unsupported expressions and unresolved references
explicitly. Treat protected components as opaque. Keep arbitrary native
macro execution outside portable evaluation.
[12d Model 15 snippet training][ds]

**Documented format description and marketing (D03).** The 12d I/O page
describes LandXML as exchanging some geometric data. The official
documentation index identifies native string data formats 12d XML and
12da, and the version 11 archive description gives fields for super alignments.
The rail page describes staged surfaces and mass haul, layered subgrade,
cant and turnout support. Chainage equalities are a training topic and
therefore a separate native exchange witness. Test LandXML, vendor-native
string formats and snippet mapping independently. Release-specific spiral
parameters, equations, reference strings and target relations remain open.
[Input/output][di] · [Documentation index][dd] · [Archive format][df] ·
[Rail][dt] · [Training modules][dm]

## Conveyor routing and mechanical evidence

**Marketing (C01).** AC-Tek's services description couples terrain and plan
and profile routing to belt geometry, earthworks and capital costs. It also
describes mechanical analysis and the effect of belt stresses or tensions
on feasible curves. The evidence is a service description, even where it
mentions Sidewinder. Use a separate specialist evaluator with feedback tied
to flight, station, geometry, equipment revision and load case. A mechanical
failure can make a lower-cost route ineligible. Request actual tool and
method versions for a service-based comparison.
[AC-Tek services][ca]

**Marketing with feature detail (C02, C03).** Sidewinder describes direct
or CAD profile input, individual flights, equipment on carry and return
sides, and combined horizontal and vertical curve effects. Operating cases
can vary loading, temperature or material. Belt Analyst's product matrix
distinguishes Standard, Pro, Suite and Dynamic Analyst capabilities, with
edition-specific drafting, curve, equipment and analysis features. The
Belt Analyst 25 announcement gives a release reference, and the Sidewinder
update history can help identify a test build. Capture profile direction,
belt travel versus plan station, component identity, units and case
definitions. CAD profile transfer needs a separate field-by-field and
editability comparison from mechanical calculations.
[Sidewinder features][cs] · [Sidewinder update history][cu] ·
[Belt Analyst edition matrix][cb] · [Belt Analyst 25][cv]

**Documented with product overview (C04).** Helix DeltaT Online describes
coordinate-based profile input and legacy DeltaT6 XML import, with selectable ISO,
CEMA or viscoelastic calculation methods and curve and banking outputs. The
calculation help cites CEMA manual version 5 for that option. Confirm the
method against the edition adopted by the project. The technical page
describes flexible-belt transient modelling for starting and stopping.
Preserve the actual calculation method, revision and shareable input evidence.
Compare steady and transient cases independently. Record offered inputs and outputs for the precise
service build and subscription, which the public help pages do not pin.
[Helix DeltaT overview][co] · [Helix DeltaT about][ch] · [Helix dynamic analysis][cd]

**Unverified.** Public pages establish no common exchange profile or
numerical equivalence between conveyor tools. Route-dependent horizontal
and vertical limits, lift-off, belt stress, traction and transient results
require licensed inputs and specialist interpretation. Carry a missing
required case as unresolved evidence. No universal road-style curvature
or grade limits are inferred for belts.

## Comparison fixtures

[Seven executable reference cases](comparison-controls.md) now cover the
portable parts of each comparison. Native trials remain proposed. Values below are fixture
inputs and analytic checks. Each run should identify supported fields and
semantic differences before comparing outputs.

| Fixture and feature IDs | Inputs and reference checks | Product evidence to collect |
|---|---|---|
| **Asymmetric formation and substitution** · Q01, Q02, Q03, B01, D01, D02 | Use a 4 m platform at 1 m fill above flat ground and constant 2H:1V batters. Its gross cross-section area is 6 m². On a straight reach from station 0–10 m, widen only the left platform by 2 m from station 4–6 m with abrupt zone boundaries. Section area there is 8 m² and gross fill is 64 m³. A rectangular exclusion at stations 4.5–5.5 m and left offsets 5–5.5 m overlaps the widened batter by 0.5 m² and clears the original footprint. Substitute a bridge from station 4–6 m as a separate variant. Gross fill becomes 48 m³ across the two earthwork reaches. Track deck and abutment quantities separately. Add a taper variant to compare transition handling. | Observe selected side, resolved width, material and structure ownership, terrain target, boundary approach and intersection classification. Document any product-added transition, deck margin or structure-end assumption before comparing numbers. [Formation witness](../adr/0008-conditional-formation.md#worked-examples-and-acceptance) |
| **Fixed plan, local scope and feasibility** · Q04, S01, A01 | Fix a 100 m tangent from reference elevations 10 m to 12 m. A synthetic maximum grade of 1% makes the pair infeasible. At a 2% limit a straight 2% profile with midpoint elevation 11 m is feasible under the stated grade and tie controls. For a separate local run, lock position, grade and geometry at both ends of a declared transition interval and check all geometry outside it against the seed. | Compare feasibility, fixed plan, anchored points and movement outside the requested interval. Observe whether the tool can express the same hard locks or uses a larger influence region. [Tie-in controls](../TIEINS.md) |
| **Constrained and staged haul** · Q03, Q05, S02, S04, A01, D03 | Start with 100 t of eligible cut and 120 t of placement demand in dry-mass units. Borrow capacity 20 t closes the balance when transport is available. If a stage barrier isolates the cut and no permitted waste or storage exists, there are both stranded cut and insufficient supply. Split the original feasible reach at a haul interface and account for transfers across the boundary. Increase only the haul rate in a fixed allocation and compare valuation at unchanged quantities. | Capture source and sink capacities, per-material conversion, reported shortfall or overflow, dry-mass balance at the partition and per-stage movement. Record whether changing a cost also triggers reallocation. [Staged haul controls](../STAGED_HAUL.md) |
| **Small exclusion near a branch** · Q02, S03, B01 | Use a fixed root and two exits with a shared initial reach. Place a 0.5 m-wide rectangle between coarse sample stations 10 m apart, in the widened batter of one branch. The independently constructed continuous footprint intersects it; a candidate on the other side can clear it. Count the shared initial reach's earthwork once. | Save the search polyline before exact geometry and assess the revised footprint independently. Compare coarse and refined exclusions, shared-link representation and ownership. [Independent assessment](../adr/0012-independent-assessor.md) · [Network ownership](../adr/0014-network-and-ownership.md) |
| **Editable interchange and losses** · B02, D01, D02, D03 | Use the agreed editable subset with tangent, circular curve, supported spiral and a grade/parabola profile. Add a second profile and a repeated station label of 45 m representing physical locations 45 m and 55 m. Include one linked geometry reference and an authorised simple snippet with a scoped width parameter where appropriate. Keep an unsupported or opaque item in a separate authorised test package. | Export active-only and all profiles where available. Preserve originals, inspect imported objects, edit one supported element and re-export. Compare geometry by physical distance and profile/reference identity, and record every unsupported or opaque item. Restore station branches only from evidence. [Interchange and loss contract](../adr/0005-interchange.md) · [Native procedure](../NATIVE_VALIDATION.md) |
| **Rail reference and topology** · B03, D03 | Model two tracks with a directed turnout, centreline and separate rail reference levels, linked to one selected stage and speed/cant case. Reverse the local travel direction for one comparison. Omit the required clearance envelope in a companion run. Independently check track identity, turnout connectivity and cant direction using the declared handedness and rail-level convention. | Inspect geometry, the applied cant case, which rail or reference the output elevation represents, turnout editability and the reason clearance remains unresolved in the incomplete case. [Stationing and reference levels](../adr/0001-stationing.md) · [Specialist handoff](../SPECIALIST.md) |
| **Coupled two-flight conveyor** · C01, C02, C03, C04 | Use two directed flights and one transfer, with carry/return references and an overlapping horizontal and vertical curve in flight 2. Define steady empty and partial-load cases and a loaded stop. Include a counterexample with no loaded-stop result to exercise the required-case gate. Preserve one equipment revision and one terrain geometry per candidate. | Compare coordinates and belt travel by flight, then evaluate power, tensions and curve-related metrics by method, units and load case. Capture component and transfer mapping separately from geometry export. A missing required transient result remains unresolved independently of the steady results. [Specialist case boundaries](../SPECIALIST.md) |

[The staged corridor control](../CORRIDOR_CONTROL.md) supplies an existing
portable starting dataset for the formation, cost and crossing cases.
[ADR 0006](../adr/0006-verification-controls.md) governs the acceptance
records. Before executing a vendor comparison, pin product, build, edition
and licensed modules. Assign the permitted input revisions, CRS and datum,
units, settings, sample spacing, reference definitions and independent
expected results. Predeclare comparison tolerances by measured quantity,
data accuracy and numerical method. Identity, units, loss categorisation
and the required pass/fail/unverified distinctions call for explicit
acceptance checks. Preserve source and exported files, changed fields,
execution logs and discrepancies under [the native validation runbook](../NATIVE_VALIDATION.md).

[ARCH-J #27](https://github.com/Chain-Frost/alignment-checker/issues/27)
owns the interchange profile investigation.
[ARCH-L #29](https://github.com/Chain-Frost/alignment-checker/issues/29)
tracks qualification evidence and
[#14](https://github.com/Chain-Frost/alignment-checker/issues/14)
tracks native comparison execution. The fixtures support the existing
boundaries for immutable scenarios, versioned and independently assessed
formation, owned quantities and isolated external adapters. Native results
remain deferred until the target software, approved data and operator are
available.

[qt]: https://quantmhelp.trimble.com/Manage-Data/Templates
[qr]: https://quantmhelp.trimble.com/Manage-Data/Templates/Define-Road-Templates
[ql]: https://quantmhelp.trimble.com/Manage-Data/Templates/Define-Rail-Templates
[qz]: https://quantmhelp.trimble.com/Manage-Data/Object-Data/Zones-Object-data
[qs]: https://quantmhelp.trimble.com/Review-Results/Alignment-summary
[qg]: https://quantmhelp.trimble.com/Manage-Data/Cost-Data/Geotechnical-costs
[qm]: https://quantmhelp.trimble.com/Review-Results/Interpret-Alignment-Patterns/Mass-Haul-diagram
[qc]: https://quantmhelp.trimble.com/Manage-Data/Cost-Data/Structure-costs
[qn]: https://quantmhelp.trimble.com/Quantm-Projects/Scenarios
[qp]: https://help.trimble.com/doc/quantm/quantm/get-started/get-familiar-with-the-user-interface/preference-settings/manage-alignment-settings
[qe]: https://quantmhelp.trimble.com/Manage-Data/Object-Data/End-Points-of-the-Route
[qo]: https://quantmhelp.trimble.com/Create-and-Submit-Jobs/Seeded-optimization/Total-vertical-or-local-optimization
[qv]: https://help.trimble.com/doc/quantm/quantm/whats-new/quantm-release-notes
[sv]: https://www.softree.com/help/location11/optconstraintsdlgctrl.htm
[so]: https://support.softree.com/knowledge-base/optimization/vertical-alignment-optimization/creating-new-optimized-alignment
[sc]: https://support.softree.com/knowledge-base/optimization/softree-optimal-concepts
[se]: https://support.softree.com/knowledge-base/optimization/design-time-cost-reporting/external-movement
[sl]: https://support.softree.com/knowledge-base/optimization/optimizing-long-roads
[sp]: https://support.softree.com/knowledge-base/optimization/path-explorer
[sw]: https://support.softree.com/knowledge-base/optimization/path-explorer/path-explorer-common-workflow
[sf]: https://support.softree.com/knowledge-base/optimization/path-explorer/path-explorer-ai-faqs
[ao]: https://help.autodesk.com/cloudhelp/ENU/InfraWorks-RoadsandHighways/files/GUID-4CDA03BB-E75F-463D-B925-0B35554B4C83.htm
[ap]: https://help.autodesk.com/cloudhelp/ENU/InfraWorks-RoadsandHighways/files/GUID-3187F97E-6654-4D04-B919-8CC7B450D120.htm
[av]: https://help.autodesk.com/cloudhelp/ENU/IWWhatsNew/files/ReleaseNotesLandingPage/ReleaseNotesInPreviousReleases/Release_Notes_2025.html
[bc]: https://prd-aws-docs.bentley.com/LiveContent/web/OpenRoads%20Designer-v2026.0.0/Help/en/topics/406410/GUID-C9861EEE-3420-ED01-1387-B5CC8F6E728A.html
[bt]: https://bentleysystems.service-now.com/community?id=kb_article&sysparm_article=KB0020075
[bi]: https://docs.bentley.com/LiveContent/web/OpenRoads%20Designer-v2025/Help/en/topics/405971/GUID-27296ADB-2AD5-BFA9-8F68-ACA684F45255.html
[be]: https://docs.bentley.com/LiveContent/web/OpenRoads%20Designer-v2025/Help/en/topics/405971/GUID-2594492C-C48C-4BF7-836A-E5D282D3A79A.html
[br]: https://docs.bentley.com/LiveContent/web/OpenRail%20Designer-v11/en/GUID-081EEE5E-293F-4813-9664-2665506680D5.html
[bp]: https://www.bentley.com/en/products/openrail-designer/
[da]: https://12d.com/product/12d_model_alignment.html
[dr]: https://www.12d.com/product/road-and-highways.html
[db]: https://www.12d.com/product/12d_model_base.html
[ds]: https://blog.12d.com/spot-training-snippet-components-using-12d-model-15/
[di]: https://12d.com/product/12d_model_Input_Output.html
[dd]: https://www.12d.com/learningtools/12d_Documentation.html
[df]: https://www.12d.com/downloads/pdf/12d_archive_file_format.pdf#page=42
[dt]: https://www.12d.com/product/rail.html
[dm]: https://www.12d.com/downloads/pdf/Training_Modules_In_House.pdf#page=16
[ca]: https://actek.com/services/
[cs]: https://conveyorsoftware.net/features/
[cu]: https://www.actek.com/updates/updates.pdf#page=3
[cb]: https://www.overlandconveyor.com/belt-analyst
[cv]: https://www.overlandconveyor.com/post/new-release-belt-analyst-25-brings-powerful-new-capabilities
[co]: https://helixconveyor.com/
[ch]: https://www.helixconveyor.com/App/AboutDeltaT
[cd]: https://helixconveyor.com/App/DynamicAnalysis
