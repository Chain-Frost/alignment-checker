# Design discharges for culvert screening

The two paths below produce one `DesignFlow` for an exact crossing, event
and boundary case under [ADR 0009](adr/0009-hydraulic-interfaces.md).
Use the [known-flow screen](CULVERT_SCREEN.md) to compare culvert options.
Keep an independent inventory of required crossing, event and case
revisions. Process every required entry and treat absent or rejected
evidence as unresolved. A successful import or estimate supplies a
discharge input to the screen. Hydraulic acceptance requires the separate
criteria, level and applicability checks described in the screen guide.

Use `python -m pip install -e ".[gis,culverts]"` with Python 3.14. Parsing
model results and estimating rational peaks use `gis` and work without the
optional culvert solver. The two `DesignFlow` conversion functions also
require `culverts`.

## Portable model result version 1

Supply one UTF-8 JSON object per result, at most 1,048,576 bytes. All keys
are required and keys are unique at every level. Identifiers are
case-sensitive, nonempty, trimmed and at most 128 Unicode characters.
Revisions are objects with exactly `entity` and `revision` keys. Each
revision in this object belongs to the declared project. The ordinal is
the nonnegative integer from the pinned crossing inventory.

```json
{
  "schema_version": 1,
  "project": "synthetic",
  "crossing": {
    "graph": {"entity": "flow graph", "revision": "1"},
    "alignment": {"entity": "road", "revision": "1"},
    "reach": {"entity": "stream", "revision": "1"},
    "ordinal": 0
  },
  "case": {"entity": "boundary case", "revision": "1"},
  "event": {"entity": "storm-b", "revision": "1"},
  "stage": {"entity": "stage", "revision": "1"},
  "scenario": {"entity": "scenario", "revision": "1"},
  "frame": {"entity": "frame", "revision": "1"},
  "request": {"entity": "model request", "revision": "1"},
  "model": {"entity": "hydrology release", "revision": "1"},
  "run": {"entity": "run", "revision": "1"},
  "inputs_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "result": {"entity": "hydrology artifact", "revision": "1"},
  "state": "completed",
  "qa": "passed",
  "coverage": "complete",
  "variable": "discharge",
  "aggregation": "event_peak",
  "direction": "downstream",
  "unit": "m3/s",
  "discharge_m3_s": 2
}
```

| Field | Interpretation |
|---|---|
| `crossing`, `case`, `event`, `stage`, `scenario`, `frame` | Exact project revisions from the independent request. The event record resolves probability, storm duration/pattern where applicable and climate assumptions. The case binds the candidate and boundary assumptions. |
| `request`, `model`, `run`, `inputs_sha256` | Request manifest, versioned producer and configuration, resolved execution artifact, and lowercase SHA-256 of the input manifest. The project owns the manifest encoding and digest computation. The example digest is illustrative. |
| `result` | Immutable revision of this model result and retained provenance. |
| `state` | `completed`, `failed`, `cancelled` or `unsupported`. |
| `qa` | `passed`, `failed` or `unknown`. Retain the original QA log with the run. |
| `coverage` | `complete`, `partial` or `unknown`. Complete asserts validity at the requested occurrence and across the temporal and spatial support required for the event peak. The QA/review record must substantiate this assertion. |
| `variable`, `aggregation`, `direction`, `unit` | Exactly `discharge`, `event_peak`, `downstream` and `m3/s`. |
| `discharge_m3_s` | Positive finite binary64 peak. Supply a JSON number. Integers must be exactly representable as binary64. Values supplied as strings, booleans, NaN or infinities are invalid. |

Use `import_model_peak(payload)` for the typed record and digest.
The format requires a scalar even when the exporter declares failed
execution, failed QA or incomplete coverage. Cases without a scalar
stay in the project run inventory. The original bytes remain the
evidence reviewed for this adapter.

Construct `ModelRun` from the independent expected request and run
records, and `ModelReview` from a trusted project approval and the
lowercase SHA-256 digest of the exact reviewed UTF-8 bytes. Call
`model_design_flow(payload, expected_run, review, tailwater, requirements)`.
The adapter verifies the matching run, payload digest, state, QA and
coverage before creating the screening input. The project verifies
reviewer authority, model input integrity, runtime logs and model
applicability. Re-exporting or reformatting changes the approved bytes.

## Catchment-based estimate

Resolve the routed occurrence from the [drainage inventory](WATERWAYS.md).
Use the trusted project network and alignment trace to run
`inventory = network.screen(trace)` independently of the approval record.
Supply an exact transverse crossing on registered stream coverage, complete
upstream area at that point and an empty unresolved frontier. The routing
basis, scenario, stage and frame must match the case. Mapped area to the
preceding routing control is insufficient.

The implemented method is the event-specific rational peak,
`Q = C × i × A / 3,600,000`. The factor converts intensity in mm/h to
m/s while area is in m². Here `C` is the dimensionless effective runoff
coefficient, `i` is the approved uniform intensity for the design event
and `A` is the routed contributory area. For the equation and physical
assumptions, see [FHWA HEC-22, fourth edition, §4.2.2, Equation 4.1](https://www.fhwa.dot.gov/engineering/hydraulics/pubs/hif24006.pdf#page=55).

1. Supply `RationalInputs` with the case scope, runoff, rainfall and
   time-of-concentration evidence revisions. Supply a positive coefficient
   up to one, positive rainfall intensity in mm/h and matching positive
   rainfall duration and time of concentration in seconds.
2. Supply `RationalApproval` with the calculation revision, method revision,
   applicability decision and approval for the actual occurrence and inputs.
   Read the approval and its unmodified occurrence from the trusted project
   records.
   The method revision resolves the adopted equation, edition and clause.
   The engineer checks uniform rainfall, whole-area contribution at peak,
   coefficient representativeness and suitability in light of storage,
   routing, backwater, other inflows and project requirements. Supply the
   approved inclusive area bounds in m². The library supplies no project
   applicability limits, rainfall, runoff or travel time.
3. Call `estimate_rational_peak(evidence, inventory=inventory)` to compute
   the peak or pass the same keyword argument to
   `catchment_design_flow(evidence, tailwater, requirements, inventory=inventory)`
   to prepare the existing screen input. The current inventory must contain
   exactly one record for the approved crossing key and the complete
   occurrence must match the approval, including its contributing area.
   A missing approval, unresolved catchment, mismatch or invalid
   calculation raises an exception.

For both paths, supply `Tailwater` for the identical `FlowScope` with the
revision of the downstream water-level evidence and its elevation in metres
on the culvert invert datum. The screen checks that datum against the
geometry and checks the applicable freeboard criteria. Archive the model
payload, expected run and review, or the complete rational calculation
record, along with the tailwater and criteria. The screen's flow source
revision points back to that evidence.

## Reproduction and limits

Run `python -m pytest -q tests/test_design_flows.py` with the development
extras. The synthetic graph routes independent supports of 50,000 m² and
30,000 m² to the crossing. At 90 mm/h over 80,000 m² the rainfall rate
is exactly 2 m³/s. The fixture's runoff coefficient of 0.5 produces
exactly 1 m³/s. The other event imports 2 m³/s independently. All fixture
inputs and peak flows are exactly representable. The test uses exact
equality and feeds the two events to the existing 900, 1,200 and 1,500 mm
catalogue, where the first fails and the others pass the fixture criteria.
The fixture has no engineering tolerance or prescribed design values.

This portable subset covers forward scalar event peaks. Hydrographs,
time-series reduction, model execution, storage routing, flow reversal,
uncertainty intervals and native-format conversions are outside the
subset. Representative and native model qualification remains open on
[#14](https://github.com/Chain-Frost/alignment-checker/issues/14).
