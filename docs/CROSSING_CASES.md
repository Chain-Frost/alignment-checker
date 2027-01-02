# Authority and event matrix

Use `crossing_cases.assess_cases` for one fixed option. Reproduce the
synthetic matrix with `python -m pytest tests/test_crossing_cases.py`.
Install the culverts extra to use this workflow.

Build the complete `RequiredCase` inventory independently of available
model results. Pin each design event and boundary case. The design
authority resolves applicability and conflicts before issuing this list.
Include each applicable client and authority minimum in metres as a
separate hard criterion with source, edition, clause, derivation and
approval. Use the metric names in [culvert screening](CULVERT_SCREEN.md).
The flow must reproduce that exact ordered set. Missing cases remain
unverified. A supported failure in another case is still a failure.

For a clear culvert with freeboard checks only, supply the corresponding
design flows to use the steady solver. For an obstruction, attach its
physical model revision to the required case. Changing a name or reducing
discharge does not represent obstruction. This case needs a reviewed
`ModelCase` for that exact obstruction, option, site, datum and boundary.
Use the same evidence path for either of the following hard maxima.

| Metric | Unit | Evidence |
|---|---|---|
| afflux | m | Proposed minus existing peak RL at the same specified receptor under matched event conditions, pinned baseline and common datum |
| roadway_discharge | m3/s | Reviewed steady road overflow for the case, bounded by the supplied total flow |

For example, at a synthetic receptor an existing RL of 10 m and proposed
RL of 10.125 m meet an inclusive 0.125 m afflux limit. RL 10.25 m fails.
This comparison does not subtract tailwater from headwater. In a separate
overflow case, a low road crest can spill while a higher component retains
freeboard. Evaluate both. A missing overflow criterion cannot clear a
case reaching the crest. Use a separate case per receptor when required.

Store external inputs, model versions, reviewer evidence and any
uncertainty assessment in the project record. An identifier does not
authenticate evidence. The interface is for reviewed steady scalar
controls only. It cannot establish a complete event list from the
available evidence, simulate debris transport, infer timing of peak
afflux or authorise road safety during inundation. Time-varying flow,
other receptors and full floodplain impact require separate assessment.

Attach a separately stored `HydraulicReview` with the approved observation
to the current `ModelObservation`. The result revision, model, input case,
site and values must match. Incomplete runs, failed QA, partial coverage or
stale review withhold a decision. Above-crest headwater with zero overflow
is unresolved for this connected spill model. At exact crest equality a
reviewed zero flow can satisfy an explicit road-flow criterion.
