# Joint local plan and profile screening

Use `search_joint_local` to compare a bounded catalogue of
[local plan splices](LOCAL_PLAN.md) and [local vertical edits](LOCAL_VERTICAL.md).
Each plan retains the parent's world-space end ties. The profile edit
intervals can be located independently of the horizontal window. Their
end levels, grades and retained elements come from that plan's rebound
source profile.

## Bind and assess each revised plan

1. Supply the parent plan, horizontal window, approved curvature and
   chainage-shift limits, and ordered connector options. The plan search
   checks splices and any supplied candidate-station waypoints.
2. In `bind(trial)`, resolve the candidate's project domain, frame, source
   level model, editable intervals and level lock stations. If a control
   attaches to a position on a retained element, derive its station from
   that element's revised boundary and the physical offset. Independently
   resolve controls inside a changed trace, including one-sided approaches
   where relevant. Return `JointLocalControls` with the rebound source
   geometry, approved limits and intervals. Return `None` when a required
   binding is unresolved. Preserve the evidence for the mapping and use
   distinct source level revisions for different plans.
3. Provide one [comparison scope](ASSESSMENT.md) and distinguish its
   mandatory plan, profile and footprint rules. The independent evaluator
   receives the whole candidate for every profile that passes its grade,
   grade-rate, elevation and lock checks. Reassess the full selected
   formation footprint and all other required project rules, including
   changes outside the edit windows, then value the candidate on the
   pinned comparison basis. Return the evidence keyed by its level
   revision. The coordinator contributes the two geometry outcomes and
   combines eligible objective intervals across all plans.

Use canonical horizontal ground metres, elevations in the pinned datum,
grade in m/m, and grade rate and curvature in reciprocal metres. Plans
must share the same frame definition and the same physical profile
reference. Record the run recipe, declared options, approved limits,
binding inputs and common valuation basis with the results. Rebound
profiles must fully cover their actual plan domain. The caller owns the
approved mapping for protected geometry, station equations and dependent
survey, crossing, footprint and stage inputs.

## Read the catalogue and stop reason

The two caps are global. A rejected plan uses one plan attempt. A failed
profile reconstruction or a hard profile failure uses one profile attempt.
The engine visits plans in the supplied order and runs each bound plan's
profile choices in Cartesian order. It stops before starting another plan
if either applicable cap has been exhausted. Cancellation is cooperative
between plan and profile attempts. A completed evaluation remains available
for comparison after a cap or cancellation.

The result retains plan trials, successful bindings, the declared profile
catalogue sizes for those bindings and each attempted profile's evidence.
A geometrically verified plan with no binding has unresolved vertical
coverage and contributes no candidate to the frontier. Inspect that
evidence, the per-plan scans and outer stop separately. Complete traversal
is limited to this declared catalogue and carries no proof about untried
edits. The engine does not infer station mappings, approve engineering
limits or optimise continuously.

## Reproduce the 6 km analytic control

Run `python -m pytest tests/test_joint_local.py` with development extras.
The [fixture](../tests/test_joint_local.py) uses an eastbound tangent, a
quarter turn, then a northbound tangent. The radii 80, 100 and 120 m shift
downstream stations by `(R − 100) × (π/2 − 2)` m. Every vertical window
covers 256 m of retained northbound tangent, starting 64 m past the revised
end tie. The crossing is fixed at world coordinates (3100, 492) m and
requires a level of at least 11 m. The world-fixed downstream lock holds
level 10 m. The independently projected clearance to a protected point
is zero for R=100 m and `20(√2 − 1)` m for both other radii. The fixture
excludes points within the 0.5 m footprint half-width along the plan.

A unit-width strip over flat ground with midpoint lift `d` integrates
to `128d` m³. Valuing fill at AUD 2/m³ gives AUD 0, 256 and 512 for the
three shifts. Four of nine pairs pass. Radius 120 m and lift 1 m have
the lowest fill cost and shortest eligible plan. Check station and length
against absolute 1e−9 m and cost against absolute AUD 1e−9, allowing for
binary64 round-off at the modelled scales. These are synthetic limits and
objectives. Representative site criteria, full treatment and hydraulic
models, runtime scale and native validation remain under #14.
