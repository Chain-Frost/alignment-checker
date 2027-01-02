# Fixed-plan vertical catalogue

Use `search_profiles` for a finite list of editable grade-line or parabolic
profiles on one fixed alignment. This exhaustive baseline can compare
proposals from any generator. It handles discontinuous crossing costs
without derivatives or a continuous interpolation assumption. No solver
dependency is required. The [assessment rules](ASSESSMENT.md) govern
frontier, uncertainty, resource limits and proof scope.

Use distinct level model revisions. Domain, frame, source kind, component,
offset mappings, grade-break permissions and continuity tolerances stay
fixed. Use `mapped_revisions(source, candidate_level_model)` from
`profile_search` for the candidate’s `reference_offsets`. The target IDs
retain their physical mapping and receive candidate-specific revisions.
A lock refers to a specific canonical station and approach on that
source plane. Grade is dz/ds and grade rate is its derivative per metre.
Check both element ends and isolated interior elevation extrema. A permitted
grade break is a point discontinuity outside the element rate check.
Declare any plan, construction, protected-window or stage requirements as
additional hard checks. Source limits alone cannot qualify a corridor.

The independent callback receives the complete candidate geometry. Recompute
the changed ground intersection, formation, material balance, crossing
allowances and costs. Return required rule evidence and comparable intervals
under one valuation basis. Missing engineering evidence blocks ranking.
When a geometric hard limit already fails the callback is skipped.

[The level example](../tests/test_profile_search.py) uses a 10 m by 1 m
strip, 1 m ground elevation, AUD 2 per cubic metre and a synthetic AUD 30
crossing premium below 2 m. For elevations 0 to 3 m the four totals are
AUD 50, 30, 20 and 40. The example demonstrates cost discontinuity only.
Real drainage, unit rates, constraints and treatment geometry need separate
evidence. Complexity is linear in the total elements tested plus lock
queries, downstream evaluation and frontier maintenance. Keep large search
spaces outside this small reference enumerator.

The scan retains the aggregate geometry outcome. Archive the exact input
profiles, limits and independent residuals separately. Detailed per-element
residual reports remain outstanding. Cancellation is checked between profiles.
