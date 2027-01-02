# Editable interchange prototypes (#6)

The canonical editable object binds `AlignmentGeometry` and `StationMap` to
the same project, alignment and metre-ground frame revision. Plan segments,
grade lines, parabolic curves and the station map remain defining records.
Use the geometry provider with an explicit approach for observations at
boundaries. The adapters take XML bytes and return typed records or bytes with
companion metadata. The caller supplies storage and authorises the specific
input and target.

| Profile | Implemented scope | Qualification |
| --- | --- | --- |
| LandXML 1.2 metric single alignment | Read/write line, circular arc, single-rotation Euler clothoid, increasing station-equation branches, one PVI/symmetric-parabola profile and declared CRS/datum | Prototype field checks and synthetic numeric controls |
| 12d Model 15 C1r Super Alignment | Read/write an open, parts-only string fragment. HIP point, arc radius, arc length and leading/trailing transitions. VIP point and parabola by chainage length. | Exact construction field preservation on synthetic fragment. Native archive framing and solve pending |
| 12d Model 15 Snippet Components | Investigation and proposed mapping below | Authorised grammar, approved samples and native acceptance pending |

## LandXML metric prototype

Use `write_landxml(record, timestamp=..., tolerance=...)` and
`read_landxml(artifact.data, artifact.binding)`. External input needs an
independently reviewed `LandXMLBinding`. `landxml_evidence(data)` records the
mapping profile and SHA-256 without establishing trust or conformance. The
binding contains the project, alignment and frame references, level model,
reference kind, component, ordered element and branch crosswalks, declared grade
breaks, tolerances and exact source digest. A new native edit needs a new
digest and reviewed revision and part mapping. Reusing a stale binding blocks
import. Preserve the binding alongside the artifact. This prototype does
not define a serialised binding schema.

The profile uses north/east plan coordinates and ground metres. XML
`horizontalCoordinateSystemName` and `verticalDatum` must agree with the
project frame exactly. Coordinate epoch, datum conversions, grid scaling and
vertical reference offsets are outside the profile. The native profile name
binds to the component. Engineering station is `staInternal - staStart`.
The same rule applies to profile abscissae. `staAhead` defines the next
display origin and a supplied `staBack` is checked against the previous
branch. Canonical plan, profile and station partitions must be preserved
exactly on export. Redundant curve fields are checked against the defining
geometry within declared tolerances.

LandXML can carry individual curve and spiral tangent intersections. This
prototype verifies a supplied curve PI against its arc and uses a spiral PI
to recover the tangent intersection and start direction. It does not map an
independent `AlignPIs` construction hierarchy. An unsupported required
construct blocks the exchange. This includes multiple alignments and
profiles, cant, survey or surface collections, unsupported curve shapes,
reference offsets, read-only input and unknown extensions. Some valid
rounded producer output may also fail exact partition checks. The root date,
time, language and schema hint are descriptive input metadata. The adapter
does not load remote schema hints or use those fields to infer geometry.
Metric ancillary units are descriptive for this profile, which accepts no
angular, pressure, area, temperature or volume measurements.

The [MLIT J-LandXML Ver. 1.6 profile and appendix](
https://www.mlit.go.jp/tec/content/R6_J-LandXML_Ver1_6.pdf#page=151)
document the alignment, profile and equation field structure. A published
[LandXML 1.2 road example](
https://github.com/mac999/landxml_parser/blob/main/landxml_road_sample.xml)
illustrates the `ProfAlign`/ `ParaCurve` representation. The [ICSM ePlan
mapping](https://www.nswlrs.com.au/getattachment/db2951d6-3e27-4647-bdb2-85a29b7cff9b/ePlan-Protocol-LandXML-Mapping-v2.1.4#page=16)
provides unit names. Neither application profile defines the full adapter
scope. The [official LandXML 1.2 XSD](http://www.landxml.org/schema/LandXML-1.2/LandXML-1.2.xsd)
was used for independent schema validation of the synthetic fixture and
the tested writer outputs. The downloaded XSD had SHA-256
`f4f732341970a923943f94592a3fde0838534515d564a699761e85420fad4d77`.
XSD checks are offline and outside the adapter. The schema document is
not distributed with this repository. Pin producer/consumer builds and
approved inputs before claiming wider conformance or native compatibility.

## 12dXML Super Alignment construction fragment

Use an authorised documented `string_super_alignment` subtree and
`read_twelved_parts(TwelveDArtifact(data, twelved_evidence(data), context))`.
`write_twelved_parts(parts, context)` retains native part IDs, coordinates,
radius/length parameters and explicit/default transition names. The context
binds a revision, one station branch, metre ground frame, vertical datum,
level identity and authorised use reference. The file carries the initial
chainage, and the VIP extent must cover the declared domain exactly. The
companion preserves reference metadata that is outside the fragment fields.
The XML reader and writer do not evaluate the construction parts to produce a
canonical horizontal length or check agreement with native regenerated
geometry. This operation preserves editable definitions for examination.

The [12d XML File Format manual for 12d Model 15 C1r](
https://downloads.12dmodel.com/v15/12d_Model_15_C1r/12d_xml_File_Format.pdf#page=79)
documents the syntax in §§1.3.4, 1.3.16 and 1.6.11. The HIP methods are in
§1.6.11.2 and the VIP methods in §1.6.11.5. In particular, the manual
distinguishes the 12d label `clothoid` from `natural clothoid`. The latter
names a full Euler spiral. No equivalence is inferred for other transition
names. Permit only the documented names as construction parameters. The
prototype blocks equation branches, closed strings, solved data blocks,
geometry modifiers, undocumented references, unsupported methods, and
zero-radius/zero-length shorthand outside the listed subset. Designer
controls and the archive envelope must come from a permitted native
sample. A parts fragment alone is preparation for an independent native
edit gate.

## Defensive parsing and failure reporting

Both readers apply a 4 MiB byte limit, 32 levels of element depth and
50,000 elements. These are prototype resource bounds. Document type
declarations and processing instructions are rejected at parse time. XML
is processed locally without resolving entities, includes or schema
references. A required field with no mapping raises a field-specific
`ExchangeError` with `BLOCKED`, `INVALID` or `UNSUPPORTED` status. The
adapter emits no partial geometry. A successful artifact carries its
profile and digest. The `schema_validated` and `native_qualified` flags
remain false. Schema validation, field preservation and native editability
each need their own evidence.

## Independent controls and native acceptance

Portable test tolerances were declared on issue #6 before implementation
and apply only to the small synthetic examples. Coordinates, elevations,
distances and lengths use absolute 1e-9 m, angles 1e-12 rad and grades
1e-12. Plan/profile type and identity are exact. Check station label 45
independently on the back and ahead branches, at engineering 45 m and 55 m.
The back level stays at 10.900 m. The ahead level is 11.100 m originally
and 11.125 m after replacing only the ahead grade line with the specified
parabola. The grade at 55 m becomes 0.03. For the left arc of radius 10 m,
the midpoint is `(20 + 5√2, 10 − 5√2)`. The clothoid endpoint test
integrates independent power series. The 12d synthetic fixture exercises
construction fields only.

A local agent with the licensed target should record the exact 12d Model
version/build, archive version, authorised source references, units, CRS,
datum, level model, archive options and native numerical precision. Use an
isolated synthetic project and record a permitted native export with
Super Alignment parts and stable IDs. Confirm the native archive envelope,
metadata and flags against the pinned documentation. Determine how native
station equations are represented and confirm the level linkage before
attempting the branch-collision case. If the target cannot preserve the
equations or execute the prescribed edit, record the unsupported field and
keep the gate open. For a supported test case, inspect the imported
construction parts, then make one identified plan or profile edit, solve
and re-export. Compare source fields, native parts, regenerated geometry
and re-export independently using predeclared native tolerances. Record
both branches, part lineage, expected propagation and unrelated drift.
Keep licensed project material out of the public repository. Report
sanitised outcomes and reproducible synthetic controls in #6 and #14.

## Separate investigation of authorised 12d snippets

[12d Solutions' Model 15 Snippet Components training](
https://blog.12d.com/spot-training-snippet-components-using-12d-model-15/)
identifies MTF seed files, parameters, reference strings, parsing and
protected snippets. The [vendor training brochure](
https://www.12d.com/downloads/pdf/Training_Brochure_12d.pdf#page=35)
identifies modifier sets, custom dimensions, automatic parameters, flow
control and helpers. The documentation establishes a distinct Model 15
workflow. A native snippet file schema and build-specific grammar remain
unverified. Use only an authorised plain sample and vendor-approved
documentation. No snippet parser is installed by this prototype.

| Candidate source semantics | Portable mapping or diagnostic |
| --- | --- |
| Ordered modifiers with fixed offsets, widths, heights and grades | Named `ComponentSpec` and `ComponentPlacement` records with explicit order, engineering units, sides and parent attachments when independently established |
| Literal input parameters | Typed values after unit and parameter scope validation. A parameter with missing units or no fixed value blocks mapping |
| Explicit, supported zone or height selection | Reviewed typed selectors under the [formation contract](FORMATION.md), after confirming boundaries and ordering |
| Reference string or surface | Revision-bound project dependency. Missing or ambiguous targets block the relevant component |
| Native commands, runtime variables, arbitrary expressions, loops and helpers | Unsupported. Retain provenance and field-level diagnostics without evaluation |
| Locked, encrypted, license-restricted, or unknown-version content | Blocked pending authorised data and an approved mapping |

Obtain a permitted synthetic source with only the proposed portable
constructs and exact target build information. Record source file type,
version, invocation parameters, declared unit conversions and ordered
dependencies. Evaluate the same synthetic cross section independently
against the portable formation contract and the authorised native result,
including left/right offsets and boundaries. Test explicit failure for an
unavailable dependency and protected/unsupported content. Keep native
evaluation and portable parsing separate throughout.
