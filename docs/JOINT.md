# Joint corridor screening

Use [route generation](ROUTE_OPT.md) to produce a catalogue. Pass the
resolved proposals to `joint.search_corridors` with one common comparison
basis. Keep the original generation record, including every unresolved
trial and the stop reason. Callers supply the following functions.

- Resolve controls for each actual horizontal plan. Rebuild its domain,
  snapshot and initial level revision. Resolve the waypoints, approved locks,
  vertical bounds and optional breakpoint seeds. A datum change or uncertain
  lock requires a new mapping before comparison.
- Provide a scalar proposal score for the [vertical solver](VERTICAL_OPT.md).
  Do not present this as the engineering result.
- In the independent evaluator, recompute full footprint, quantities,
  [haul allocation](ALLOCATION.md), other required rule outcomes and
  comparable objectives for the supplied candidate. Bind the report to
  its level revision. Keep candidate-specific source evidence, plans,
  financial basis and failed or missing inputs alongside the scan.

Plan and profile checks are supplied by the coordinator and vertical
assessor respectively. Include the footprint and haul rules, and any other
required checks, in the assessment scope. A missing required outcome or
absent valuation blocks ranking. A confirmed failure is decisive. Never
turn a solver timeout into an engineering failure or an infeasibility proof.
The allocator handles one material state in one stage. Retain the dry
mass conversion evidence outside that model.

The outer stop describes visits to supplied plans. Check generation status,
each vertical stop, and each independent scan separately. A complete
outer loop can contain capped inner searches. With n visited plans,
at most n times the proposal cap and n times the assessment cap apply
to the corresponding callbacks. The engine keeps completed results on
cooperative cancellation. Frontier comparison has quadratic worst-case
work in the number of completed assessments. No global optimum is asserted.

## Reproduce the control

Run `python -m pytest tests/test_joint.py` with development extras.
The [synthetic fixture](../tests/test_joint.py) uses fixed endpoints
100 m apart. It compares a tangent and two four-arc detours with midpoint
offsets −6 and +8 m. These are geometry controls that explicitly allow
curvature jumps. Each 2 m wide constant strip has vertical sides, a
horizontal level and a common flat ground at 10 m. Its transverse first
moment about the axis vanishes, so volume equals area times actual plan
length. At the selected 11 m level and 2 dry t/m³ this gives 4 dry t per
metre. The movement ledger carries those dry tonnes in loose state.
There is no assumption that loose and compacted volumes are equal.

The first 300 t can travel 1 km. Additional tonnes travel 2 km. Each
arc costs AUD 1 per dry t·km. At demand D above 300 t, independently
expect AUD 300 + 2(D − 300). Check the 1e-8 t synthetic audit limit and
1e-6 AUD comparison on the LP result. The AUD 500 tangent hits an
exclusion between the endpoints. Both detours clear it. The smaller
absolute offset has the lower audited cost. This example prices haul
alone. It is not a complete cost estimate.

## Finite catalogue claims

`verify_catalogue` requires an external ordered inventory, one submitted
complete scan and an independent evaluator. It reproduces the declared
seed and order and requires the same evidence and frontier, with no
unresolved candidates. An omitted rival invalidates the complete claim
even when the best incumbent is unchanged. The inventory itself must
be independently established. This test cannot establish completeness
of a continuous search or detect an error shared by two evaluators.
