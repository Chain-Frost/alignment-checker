# Commercial comparisons with independent reference cases

This is a second pass through the [vendor evidence](commercial.md), reviewed
2 January 2027. It turns the seven proposed fixtures into portable controls.
The [original feature IDs](../COMMERCIAL_FEATURES.md) identify the question
each fixture tests. No product was operated. A documented setting establishes
what to ask an operator to reproduce, without establishing contractual support,
engineering accuracy or equivalence between products.

Run the seven tests with Python 3.14 and the development extras.

```sh
python -m pytest -q tests/test_commercial_controls.py
```

[New tests](../../tests/test_commercial_controls.py) · [Detailed scenarios](commercial.md#comparison-fixtures)
· [Implementation mapping](traceability.md) · [Native comparison procedure](../NATIVE_VALIDATION.md)

## What a like-for-like comparison must preserve

### 1. Conditional formation, exclusions and structure ownership · Q01 Q02 Q03 B01 D01 D02

- [Quantm road templates](https://help.trimble.com/doc/quantm/quantm/data-management/templates/define-road-templates) place slope choices in the cost and
  ground settings. Its [zone help](https://help.trimble.com/doc/quantm/quantm/data-management/object-data/zones-for-object-data) distinguishes limits on
  excavation or embankment from crossing conditions. Its
  [bridge cost help](https://help.trimble.com/doc/quantm/quantm/data-management/cost-data/structure-costs) allows deck extent to depend on abutment
  geometry and rates to vary with height. Preserve the ground model, section,
  assigned zone, limits, structure extents and price basis separately.
- [OpenRoads 2026 end conditions](https://docs.bentley.com/LiveContent/web/OpenRoads%20Designer-v2026.0.0/Help/en/topics/406410/GUID-6ED8020C-C2C1-C16A-A403-ED78C98E0C96.html) use a priority order at a
  shared origin. For benching, the repeat count and a following condition
  affect whether a solution exists. Retain the ordered alternatives and
  actual target found. A priority number alone cannot establish which side
  reached daylight. Never assume the direction of priority is portable.
- [12d Model 15 snippet training](https://blog.12d.com/spot-training-snippet-components-using-12d-model-15/) distinguishes reference strings,
  parameters, chainage overrides, linked variables, conditional logic,
  layers and protection. Capture the actual values and dependency revisions
  alongside the generated section. Keep unrecognised or protected logic opaque.
  A flattened cross-section cannot establish how an edit propagates.

The test uses a level tangent, 1 m fill, a 4 m platform and 2H:1V batters.
The two triangular side areas sum to 2 m². Widen only the left by 2 m
between 4 and 6 m. The gross fill changes from 60 to 64 m³ and the new
overlap with the exclusion is 0.5 m². Omitting earthworks on that 2 m
interval leaves 48 m³. This is an ownership check only. Abutments, transitions,
structure cost and deck margins need defined extents. The test prescribes the
three one-sided regions explicitly. [Mixed side selection](../../tests/test_transitions.py)
and [height-band rules](../../tests/test_formation.py) exercise separate contracts.
For a native comparison, supply identical left/right cut and fill probes just
below, at and above a height breakpoint, at both edges of an overlapping
treatment zone and one increment outside. Record both approach limits, rule
identity, target, actual swept polygon and any automatic taper.

### 2. Locked plan, profile feasibility and downstream checks · Q04 S01 A01

The mean grade required for a rise of 2 m in 100 m is 2%. A 1% maximum
precludes it by integration. The straight line at 2% meets both locks and
has RL 11 m at the midpoint. Distinguish feasibility of this one profile
from an optimum and check any movement outside a locally unlocked interval.

The [Softree Optimal sampling study](https://support.softree.com/knowledge-base/optimization/design-time-cost-reporting/section-sampling-and-accurate-costing) explains why a nominal
cost can change with section spacing. Require identical geometry for a
mesh comparison. The [4 km verification](../CORRIDOR_CONTROL.md) separates
this effect from changing the profile. [InfraWorks culvert settings](https://help.autodesk.com/cloudhelp/ENU/InfraWorks-DrainageDesign/files/Culverts/GUID-3FD24770-349E-4612-A113-927913B8DE68.html)
also document a missing-flow fallback and a tailwater assumption. Compare
the actual flow source, units and downstream elevation before comparing
selected diameters. An undocumented default cannot replace an assessed
event. See [the drainage cross-check](authority-crosswalk.md#hydraulic-consequences).

### 3. Material access, rates and stages · Q03 Q05 S02 S04 A01 D03

The [Softree external movement model](https://support.softree.com/knowledge-base/optimization/design-time-cost-reporting/external-movement)
and [Quantm mass haul](https://quantmhelp.trimble.com/Review-Results/Interpret-Alignment-Patterns/Mass-Haul-diagram)
motivate an explicit source and capacity check. A fixed 100 dry t excavation
and at most 20 dry t borrow supply a 120 dry t fill through a junction.
Every flow travels two 1 km legs. The audited quantities are unchanged
when a common rate doubles from 1 to 2 AUD/(dry t·km). The objective changes
from AUD 240 to 480. Blocking the cut arc strands 100 t and leaves a 100 t
deficit with no feasible plan. Compare the separate [four-stage dispatch,
stock and pricing controls](additional-replays.md#three-additional-controls)
before inferring feasibility for a construction sequence. Distinguish ledger
revaluation from reallocation where more than one plan is possible.

### 4. Exclusions between sampled sections · Q02 S03 B01

[Path Explorer documentation](https://support.softree.com/knowledge-base/optimization/path-explorer/path-explorer-ai-faqs)
motivates a narrow-feature check after proposal generation. A protected
rectangle 0.5 m long and 0.5 m wide lies entirely between the two sample
stations. The narrow strip clears it. The widened strip intersects 0.25 m².
Including the same initial 10 m reach once per route gives 120 and 140 m³.
These are alternative downstream treatments on a straight alignment.
Topological ownership and diverging branch geometry need distinct checks
under [ADR 0014](../adr/0014-network-and-ownership.md).

### 5. Editable exchange and losses · B02 D01 D02 D03

The [OpenRoads export help](https://docs.bentley.com/LiveContent/web/OpenRoads%20Designer-v2025/Help/en/topics/405971/GUID-2594492C-C48C-4BF7-836A-E5D282D3A79A.html)
and [12d exchange catalogue](https://12d.com/product/12d_model_Input_Output.html)
identify formats. After a bound LandXML round trip, display station 45 m
must still resolve to canonical 45 and 55 m with distinct branches. The
restricted 12d parts context explicitly blocks this loss. Also run the
[profile edit, arc, spiral and unsupported content cases](../../tests/test_interchange.py).
Keep [XML schema results](landxml-xsd.md), source byte identity, geometry,
reference dependencies and a successful native edit as separate observations.

### 6. Rail levels and reversal · B03 D03

[OpenRail pivot choices](https://docs.bentley.com/LiveContent/web/OpenRail%20Designer%20Help-v19/en/GUID-ABB2F737-5761-4E7C-9AFB-A3286136D243.html) include fixation of a physical rail
and rotation about the centre. The same 120 mm left-minus-right cant and
100 m input RL give 100.06/99.94 m with a centre pivot, but 100.12/100.00 m
with the right rail fixed. The 1.5 m horizontal spacing produces a signed
crossfall of magnitude 0.08. Reversal flips its traversal sign while keeping
physical rail IDs and levels. Missing pivot evidence remains unverified.
A track pair, turnout connectivity and vehicle clearance require a separate
network and vehicle case. This test authorises none of them.

### 7. Conveyor transfer and operating states · C01 C02 C03 C04

[AC-Tek feasibility services](https://actek.com/services/),
[Sidewinder load cases](https://conveyorsoftware.net/features/),
[Belt Analyst curve overlap and dynamic add-on](https://www.overlandconveyor.com/belt-analyst) and
[Helix loaded start and stop examples](https://www.helixconveyor.com/App/DynamicAnalysis) motivate checking both
the installed modules and the individual operating cases. These are supplier
descriptions. No interoperability or solver performance is inferred.

Two flights and a transfer, each requiring empty, partially loaded and loaded
stop evidence, produce nine bindings. Removing any one leaves its case
unverified. Partial and stopping states have distinct case IDs although both
are loaded. The checks use synthetic status records only. A mechanical
comparison needs exact belt, drive, braking, take-up and terrain revisions,
time histories and signed travel references on carry and return. Preserve
the combined horizontal and vertical curve locations. Do not infer a safe
radius, dynamic tension, lift-off margin or transfer capacity from this test.

## Acceptance and discrepancies

Use local east/north metres, ground distances and a common local vertical
datum. The synthetic checks use absolute tolerances of 1e-9 m³, 1e-12 m²,
1e-9 dry t and 1e-9 AUD as applicable, plus 1e-12 m for rail levels and
1e-15 for crossfall. These accommodate arithmetic on small analytic
controls. Exact identity, classifications and prescribed integer decisions
remain exact. Native tolerances require an independent basis in data accuracy
and exchange precision. Keep the measured values when agreement fails.

For any product result, record build, edition, modules, source revisions,
units, settings, boundaries, native input and export hashes, observed
quantity, expected value, discrepancy, losses, and evidence of edit and
regeneration where applicable. Use [#14](https://github.com/Chain-Frost/alignment-checker/issues/14)
for qualification. Absence of an operated comparison stays explicit.
