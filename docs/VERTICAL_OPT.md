# Bounded fixed-plan vertical optimisation

## Synthetic validation tolerances

Before implementing or running the controls, set an absolute comparison tolerance
of `5e-5 m` on the smooth optimum level, `5e-6` on its dimensionless grade and
`1e-7 AUD` on its independently recomputed smooth objective. These compare a
numerical search with an analytic optimum. The binary-exact discontinuity level,
exact lock and conflicting interval controls use exact assertions. Solver
convergence tolerances do not widen any engineering acceptance limit.

## Inputs and scope

`optimise_vertical` uses the optional SciPy dependency from the `plan` extra.
The caller supplies one immutable baseline plan and source profile, approved
`ProfileLimits`, the independent `Scope`, edit bounds, a scalar proposal
objective and an independent assessment callback. Level shifts and locks use
metres in the source vertical datum. Grade is dz/ds and grade rate is per
canonical horizontal metre. These controls supply no engineering limits.

Any editable grade-line/parabolic profile can shift vertically. Existing
element boundaries, grades, grade rates, grade-break permissions and
physical reference offsets are retained. Each changed candidate receives
new mapped level revisions via `profile_search.mapped_revisions`. Use its
finished-road reference for [culvert reassessment](PROFILE_CULVERTS.md). Exact elevation joins are reconstructed
from the upstream endpoint to maintain continuity in binary64. For a
single grade line, the start level and grade may vary independently.
Grade or topology edits to other profiles, movement of curve boundaries,
and local editing windows are outside this adapter's scope. Apply additional
engineering constraints in the independent assessor.

A changed profile receives a deterministic candidate level revision bound to
the project snapshot revision, actual fixed plan and baseline profile. The
unchanged source retains its caller-supplied revision. The caller owns source
revision identity and provenance, the comparison basis and all required rule
evidence. Re-evaluate changed earthworks, formation, haul, crossing evidence,
costs and applicable footprint constraints in the independent callback,
using the same approved basis across the shortlist. The callback may return
objective intervals. Missing hard evidence or values prevent eligibility.

## Search and assessment

COBYLA searches a unit box mapped to the supplied bounds using a finite scalar
proxy to minimise. Fixed dimensions are removed. The proxy receives actual
editable geometry and can receive proposals violating approved limits. Supply
a finite proxy throughout the materialisable edit domain. Explicit seeds help
capture known discontinuities, such as crossing level thresholds. COBYLA is
local and its smooth approximations can miss skips, steps, narrow feasible
intervals and isolated exact locks. Use authored probes and the
[finite catalogue](PROFILE_SEARCH.md) to compare discrete controls.

Each materialised proposal records lower and upper level slack (including any
interior crest or sag), grade and rate slack per element, and signed elevation
error and tolerance slack at each lock. Negative slack indicates a hard limit
violation. Assess only geometrically admissible proposals in proxy order and
deduplicate by candidate revision. `search_profiles` repeats geometric checks
and evaluates fresh hard and objective evidence. Its frontier reflects
independent evidence available within the assessment budget. A constrained
search can have an eligible incumbent even when the solver caps or fails.

The proposal cap counts distinct attempted edit pairs, including invalid
geometry. The independent budget counts shortlist checks, including
failures. Cancellation is cooperative between proposals and between
assessments. A completed assessment remains valid if a later check is stopped.
Consult the separate proposal and assessment termination fields. Only a
direct contradiction between a required lock at a checked element boundary
and the uniform allowed level interval yields `PROVEN_INFEASIBLE`. Failure or absence of proposals leaves
the feasibility of the continuous domain unresolved. The result provides no
global optimality certificate or bound on the continuous objective.

## Control comparisons

The smooth control has a 10 m tangent with synthetic objective
`(z(0) − 1.25)² + (z(10) − 2.5)²` in AUD using fixture-scaled elevation
errors. Its unique minimum is 0 AUD at start level 1.25 m and grade 0.125.
The independent callback evaluates the equivalent target in level and grade
coordinates. The four-profile discontinuity reference over levels 0, 1, 2
and 3 m has independent costs 50, 30, 20 and 40 AUD. A crossing-blind proxy
ranks level 1 first. Fresh evaluation rejects that candidate when its
crossing evidence is absent and retains level 2 at AUD 20, matching the
exhaustive minimum. Other controls compare a failed proposal budget with
the exact lock interval contradiction and check an interior crest at 5 m,
an exact lock, and preservation of completed evidence under cancellation.

These are synthetic comparisons. Representative project comparisons and
native 12d/TUFLOW acceptance (#14) require separate qualified evidence.
