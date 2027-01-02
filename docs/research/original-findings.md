# Original feasibility research and pilot decisions

The [1 January 2027 feasibility report](archive/8km/Alignment-Screening.html)
contains six sections, including a build-or-buy assessment, a project design
basis and a proposal for a validation pilot. The report also contains both
numerical listings. Its [archive manifest](archive/8km/manifest.json) identifies
the unchanged source. This guide makes the engineering findings searchable and
connects them to existing work. It records proposals separately from project
requirements and engineering approvals.

## What was recovered

| Record | Evidence and use |
|---|---|
| Original numerical and feasibility report | All six sections survived in the HTML. [Replay details](historical-demo.md) cover the two original scripts and the 15 candidate records. The original report records NumPy 2.3.5 and SciPy 1.17.0. The later Linux replay used NumPy 2.6.0 and SciPy 1.18.1 under CPython 3.14.11. |
| Original commercial investigation | The [20-feature register as first committed](https://github.com/Chain-Frost/alignment-checker/blob/072a7258e36c3a935ad0b2c51c68a69ae33affec/docs/COMMERCIAL_FEATURES.md) survives unchanged in [the repository](../COMMERCIAL_FEATURES.md). Its Git blob at the original commit and at foundation b714b6d is `221f9b57958c4b81bcb14a25addb4fa0ecee5862`. Four of the six original report candidates overlap with this register. Infraspace and QGIS Forest Road Designer are the two additional candidates indexed below. |
| Architecture and project decisions | The same [original commit](https://github.com/Chain-Frost/alignment-checker/commit/072a7258e36c3a935ad0b2c51c68a69ae33affec) introduced ARC-01–20 and ARCH-A–L. Follow the [decision register](../ARCHITECTURE_REGISTER.md#decision-control), [formation contract](../FORMATION.md) and [verification matrix](../adr/0006-verification-controls.md) for accepted choices. |
| Later source review | [Commercial evidence](commercial.md), [literature](literature.md), [standards](standards.md) and [Ryan reuse](reuse.md) were consolidated on 2 January 2027. The original commercial register remains a historical record. Apply the later review's narrower evidence qualifications, for example on the basis of carbon reporting and advertised conveyor capabilities. |
| Limits of recovery | Searches of available project records, research artefacts and repository history located no separate complete set of the original investigators' working notes. The surviving report and register preserve primary outputs. No claim is made that every earlier message, source excerpt, intermediate calculation or test harness was recovered. Record any later discoveries with their own provenance. |

The [pre-replay recovery note](https://github.com/Chain-Frost/alignment-checker/blob/f15bf1d3e5cbef9e986554055e2ead528fd51169/docs/research/historical-demo.md)
reports 75 JavaScript/Python comparisons. The archived HTML supplies the
interactive model and four preset buttons. The historical input combinations, unit of comparison and test harness are
unknown. The [new browser check](browser-rankings.md) compares all 15 route
rows for each of five explicit scenarios. It cannot establish the precise
procedure used for the earlier count.

## Decision illustrated by the original 8 km study

The [new rate and buffer study](decision-study.md) evaluates every slider
setting and checks each worst-case cost penalty at the price corners.

The example asks whether a route should cross two tributaries upstream of a
confluence or one channel and a wider floodplain downstream. At the original
50 m buffer and AUD 18/m³ handling rate, both candidate families have summed synthetic catchment
proxies of 20 km². A score based only on this area cannot distinguish them.

| Difference using the original rounded results | Derivation | Effect |
|---|---|---|
| Extra gross earthworks on N350 | (17,101 + 27,246) − (10,718 + 15,017) | 18,612 m³ more handling, or AUD 335,016 |
| Extra channel allowance on N350 | One extra crossing, equal total catchment and route length | AUD 250,000 extra channel allowance. Combined with earthworks, the N350 base cost is AUD 585,016 higher |
| Floodplain exposure avoided on N350 | 514 − 220 | 294 m less exposure |
| Pairwise switching rate | 585,016 / 294 | AUD 1,989.85 per metre of additional floodplain works, approximately AUD 1,986.61/m on the finer mesh |

**Decision rule from the study.** If credible local allowances lie on both
sides of the switching rate, investigate hydraulics and structure options
at those crossings before spending more effort refining the centreline.
Report the uncertainty that changes the preferred option. The threshold is
specific to two precomputed profiles, fixed rounded quantities and synthetic
prices. Moving the price sliders does not reoptimise the profiles. A change in
the adopted crossing structure or required formation level needs a new
physical assessment. See the [original checks output](historical-8km-checks.txt).

### Waterway and terrain implications

- Keep the survey surface used for quantities separate from any hydrologically
  conditioned surface. Obtain full upstream coverage beyond the route corridor.
  Snap each outlet to the intended reach upstream of the crossing. Independently
  delineate shortlisted outlets, including confluences and repeated crossings.
  Keep point basins distinct from [incremental inflows](reuse.md#point-catchments-and-incremental-inflows).
- Preserve a crossing record per occurrence. Calibrate low, central and high
  allowances from comparable local structures, retaining region, valley width,
  fill, cover, skew, access, fish passage, source and confidence. Record separate
  floodplain and relief drainage quantities and remove overlap in cost ownership.
- Re-evaluate bridge displacement, culvert length, cover, profile and floodway
  service requirements. Check sheet flow, flow direction, water levels,
  upstream extent and consequences. A similar contributing area can conceal
  very different hydraulic impacts. Obtain specialist modelling where it can
  change the shortlist. See [waterways](../WATERWAYS.md), [structures](../STRUCTURES.md)
  and [ADR 0009](../adr/0009-hydraulic-interfaces.md).
- The report's [Inland Rail example](https://inlandrail.com.au/resources/northern-nsw-flood-impact-modelling/)
  is a project precedent. Inland Rail describes revising the Narrabri to North
  Star Phase 2 design after refining flood modelling, including approximately
  700 additional box culverts. No per-kilometre quantity, unit rate or design
  requirement is transferred from that case.

## Software comparison details preserved from section 02

These candidate-specific checks complement the [20-feature mapping](traceability.md).
Sources were revisited on 2 January 2027. They describe capabilities to investigate.
No vendor installation was operated. Use a common approved brief, identical
data revisions and an independent final assessment.

| Candidate and primary evidence | What to ask the operator to demonstrate |
|---|---|
| Trimble Quantm · [export formats](https://help.trimble.com/doc/quantm/quantm/results/export-alignments) and [warnings](https://help.trimble.com/doc/quantm/quantm/results/warnings) | The documented export list includes 12D Model and LandXML **v1.0**. This project's [portable adapter](../INTERCHANGE.md) targets **1.2**. Obtain real output and verify the schema, editable profile and spiral semantics. Try an impossible heritage pinch point. Record warnings, actual batter encroachment and eligibility separately. Check bulk export and data processing terms. |
| Autodesk InfraWorks · [watershed analysis](https://help.autodesk.com/cloudhelp/ENU/InfraWorks-DrainageDesign/files/Watershed-Analysis/GUID-EEAFD756-4301-47EF-AB8B-9526B9AF3580.html) and [culverts](https://help.autodesk.com/cloudhelp/ENU/InfraWorks-DrainageDesign/files/Culverts/GUID-6AC5BD53-D1F6-43A9-9CD8-5246420E40A5.html) | The watershed workflow uses ground before road grading. Automatic stream-crossing culvert placement is documented separately. Check catchment identity around a confluence and whether crossing costs feed the route search. Record the installed local analysis and optimisation builds independently. |
| RoadEng / Softree Optimal · [TIN watersheds](https://www.softree.com/help/roadeng11/hydrology_watersheds.htm) and [LandXML exchange](https://www.softree.com/help/roadeng11/loca0048.htm) | Test the effect of merging small watersheds on outlet identity. Compare profile controls, template transitions, material allocation and exported geometry against the same 12d project. Preserve the configured watershed threshold. |
| Infraspace · [product](https://infraspace.tech/product) and [FAQ](https://infraspace.tech/faq) | Additional early-planning comparator from the original study. Product material describes 3D alternatives, GIS, costs, earthworks and environmental comparisons. Distinguish accepted upload formats from editable exports. Check geometry, scripting, client rules, data residency and permitted use of restricted layers before any trial. |
| AC-Tek / Sidewinder · [services](https://actek.com/services/) and [software](https://conveyorsoftware.net/features/) | Separate consultancy deliverables from functions in the licensed edition. Check empty, partial and full loads, transitions, curve constraints, tensions, transfer geometry and operating energy with an engineer. See [specialist evidence](../SPECIALIST.md). |
| QGIS Forest Road Designer · [QGIS plugin record](https://plugins.qgis.org/plugins/forestroaddesigner/) | Additional reference for inexpensive preliminary paths from raster terrain and waypoints. Compare its polyline and terrain profile after fitting editable curves and rerunning the civil assessment. Review licensing before any code reuse. |

OpenRoads/OpenRail, 12d Model, Belt Analyst and Helix are covered in the
[expanded investigation](commercial.md). The two additional comparators above
do not renumber the existing Q/S/A/B/D/C feature IDs. Neither introduces an
implementation dependency.

## Candidate design-basis references from section 03

The [standards register](standards.md) records the approval process and
edition conflicts. The following locators preserve where the early investigation
suggested looking. They carry no adopted numerical limit or authority approval.

| Candidate document | Review scope and evidence |
|---|---|
| [AGRD05-25](https://austroads.gov.au/publications/road-design/agrd05) | §§4.4–4.5 for flood immunity, §4.9 for waterway structures, §§6.3 and 6.6 for catchments and hydrological methods. Section topics checked against publisher contents. |
| [AGRD05A-24](https://austroads.gov.au/publications/road-design/agrd05a) | Original report cites printed pp. 30, 43 and 64–65 for drainage-path review, low points and crossfall changes. Retain these as historical pointers. Confirm printed pagination and actual clauses against the authorised project copy before adoption. |
| [AGRD05B-23](https://austroads.gov.au/publications/road-design/agrd05b) | §§3.3.1–3.3.2 for culvert alignment and profile, §§4.2.5–4.2.6 for floodway geometry. Section topics checked against publisher contents. |
| [ARTC ETS-05-00](https://extranet.artc.com.au/docs/eng/track-civil/procedures/track-geo/ETS-05-00.pdf) | Track geometry reference for the applicable network only. The linked cover is marked confidential and records version 1.1, reviewed 15 December 2025. Confirm authorised use, governing revision, asset scope and operator requirements. |
| [12d Model 15 XML manual](https://downloads.12dmodel.com/v15/12d_Model_15_C1r/12d_xml_File_Format.pdf) | §§1.3.16 and 1.6.11 are entry points for alignment construction records. Keep the MX approximation and natural clothoid distinct. See the [supported fragment and limitations](../INTERCHANGE.md). |

The original report also listed Austroads Part 2. Check the edition history
recorded in S01 before selecting a historical part. Resolve the authority's
Part 3 and drainage supplement pairings explicitly. For a required intersection
record its station scope, approach bearing, levels, grades, tangent length and
sight-distance evidence. A location match with missing sight-distance evidence
leaves that obligation unresolved.

## Proposed pilot and decision gates from sections 04–05

The original proposal pairs a completed, anonymised **5–15 km road** with a
second project reserved for independent validation. Select an approved survey,
a fixed tie-in, a significant waterway, a protected feature close to the works
and 12d section quantities by chainage. Establish tolerances with the designers
before comparison. Keep representative data in the authorised project store.
The following stages combine the historical pilot proposal with current
project controls for #14, including branch identity and material state. They
do not change the [current roadmap](../ROADMAP.md) or authorise procurement.

| Stage | Evidence to collect before expanding scope |
|---|---|
| Product and exchange trial | Run a hand-built reference and product outputs through a named 12d build. Edit one horizontal and one vertical IP separately. Regenerate and re-export. Compare critical and intermediate station coordinates, levels, bearings, branch identity, tangency and losses. Follow the [native runbook](../NATIVE_VALIDATION.md). |
| Fixed alignment | Apply the same assessor to supplied, sketched, commercial and internally generated geometry. Reconcile cut and fill by section, including asymmetric cut/fill, height bands, geographic treatments, transitions, material state, daylight and the actual swept footprint. Match every supplied exclusion, crossing ID and full upstream basin. |
| Screening pilot | Start with a fixed plan, then vary horizontal controls and structure choices within agreed limits. Recompute affected profiles, treatments, quantities, haul and feasibility. Compare plausible scenarios, identify rank reversals and keep spatially distinct eligible families visible. Record rejected and unresolved alternatives with reasons and margins. |
| New corridors and second project | Compare diversity, run time, memory and feasibility on constrained valleys, floods, steep terrain, missed tie-ins and no-path cases. Repeat on the held-out project before extending claims. Qualify rail and conveyor cases separately. |

Section 05 gave provisional **cumulative** effort ranges of 1–2 person-weeks,
6–12 person-weeks, 3–6 person-months and 9–18+ person-months respectively.
Those estimates assumed ready data, software and engineering support. They
exclude procurement, data collection, a full CAD interface, exhaustive
standards coverage and detailed hydraulic/mechanical design. They are
historical planning assumptions, not current targets.

**Scale check.** The early example of a 100 km by 10 km search band at
5 m spacing has 40 million cells. Sixteen heading bins and eleven elevation
bins give 7.04 billion combinations before any grade-history state. This
arithmetic motivates testing tiles, sparse frontiers, cached sections,
early rejection and parallel scenarios. It is not a measured run time.
Use [classical search and independent assessment](../adr/0012-independent-assessor.md).
Any surrogate should be benchmarked before it prioritises expensive candidates.
Recheck finalists with the declared engineering methods.

**Build or buy.** If a commercial generator repeatedly provides useful,
editable corridors on both projects, retain it as an optional candidate source.
Prioritise custom search where there is a measured shortfall in route diversity,
constraint handling, costs, interoperability or reproducibility. Use the same
Python assessor for every source and keep selection evidence reproducible
without the original conversation. Engineers approve limits, departures, rates
and the shortlist.
