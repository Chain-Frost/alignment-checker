# Automatic horizontal route generation

## Synthetic verification basis

Predeclared before implementation. Use absolute tolerances of 1e-9 m for
coordinates and lengths, 1e-12 rad for heading and 1e-12 m⁻¹ for curvature.
These binary64 tolerances cover well-conditioned metre-scale fixtures and
follow the horizontal kernel controls. Test status, counts and identities
exactly. The controls authorise no project engineering limits.

- A 100 m eastbound tangent has exact length and zero curvature. Signed
  offsets ±10 m reach (50, ±10), then return to (100, 0) with eastward
  heading. The starts, midpoints and ends have zero curvature and the joins
  have identical one-sided curvature by construction.
- On the offset grid {-8, -6, -4, -2, 0, 2, 4, 6, 8} m, an independently
  specified squared displacement cost from +2 m has exact optimum 0 at
  +2 m. Require that a full-width adaptive search at the matching depth
  visits the finite grid and that a capped or narrow beam reports only its
  evaluated evidence. Use known signed midpoint coordinates to assign the
  score, with score tolerance 1e-12 scaled units.
- Check alternate family scheduling, missing refinement measurements,
  missing final evidence, restrictive curvature, a failed mandatory
  waypoint and a thin hard exclusion against the selected footprint.

## Geometry and search

`generate_routes` searches signed lateral displacements at half the
canonical horizontal length. Ground-frame coordinates and all offsets are
in metres. Positive means left when looking toward the second endpoint.
Both endpoint headings must be along the chord. Each prescribed family is a
separate non-overlapping displacement interval. The caller supplies bands of
meaningful ground separation, a run revision, the pinned frame, a beam
width, a refinement depth, and an attempted-offset budget.

An offset of zero gives a tangent. A nonzero default `RouteShape.CLOTHOID`
offset combines two reflected four-clothoid transitions. Both halves start
and finish with the chord heading and zero curvature. On the first half,
the heading peaks at twice the angle from the chord to the desired
midpoint. Symmetry makes the half-route displacement parallel to that
angle. Scaling all lengths and inverse-scaling curvatures therefore
reaches the desired midpoint without moving the tie-ins. The second half
turns in the opposite sense. Position, tangent and curvature are continuous
throughout. `RouteShape.ARC` explicitly permits four circular arcs with
the same chord construction, position and tangent continuity, and curvature
jumps at the first and third joins. Assess project-specific jump restrictions
as hard rules. Each shape limits offset magnitude to below half the chord
to maintain forward progress. Use the `plan` extra for the clothoid kernel.

The first round constructs the endpoints of each offset band and interleaves
the families in identifier order. Later rounds bisect the best intervals in
each family according to the ranking of both endpoints, using the
better-scored endpoint first. Intervals with equal endpoint ranks use numeric
bounds for deterministic ties. Each trial recomputes both its coarse proxy and
its refined score on the constructed plan. Refined scores outrank
proxy-only evidence in selecting intervals. Construction and evidence gaps
consume attempt budget. The result retains each constructed plan and
score, missing refined evidence, and typed construction failures. Cancellation
is checked between trials. A complete stop means the configured search
ran to its resolution and beam limits. Finite-grid controls can exhaust
their declared grid. Beam pruning, untried subintervals, and treatment
discontinuities can all conceal a better route.

## Project evidence

Resolve terrain, formation, zone applicability, height and treatment
transitions and full selected footprint in the refinement evaluator. Cut
partitions at known applicability and geometry events. Costs may change
abruptly at those events. Each trial receives its own candidate reference
and a canonical length that can differ from the chord. Rebind plan,
profile, frame, stationing and external evidence to that candidate.
When refined evidence is unavailable, return `None` and retain the
diagnostic trial for resubmission when evidence is available. The
`RouteGeneration.routes` property contains candidates with two finite
search scores.

Use `screen_routes` for fresh independent checks of mandatory canonical
waypoints and peak curvature on the generated plans. Supply project
approved tolerances. In its evaluation callback, use
`RouteProblem.endpoint_waypoints(plan)` to recheck the fixed endpoint
controls for the candidate's actual length and record that outcome and
full-footprint clearance under required rules. Apply any additional lock,
treatment, coverage, or other hard rules under the pinned assessment scope.
The final evaluator must recompute the evidence independently of both
search scores. Scope the assessed eligibility and frontier to the actual
plans and required evidence. The built-in swept-footprint bound supports
tangents and qualifying arcs on supported partitions. A clothoid needs
another qualified footprint evaluator. Unavailable evidence leaves the
relevant outcome unverified.

The synthetic zoned fixture compares the tangent and a 6 m south arc route.
On flat terrain 1 m below formation, a 4:2 batter extends the footprint
2 m beyond the platform. The normal 2 m left platform therefore gives a
4 m left edge. Inside the tangent's zone, the selected 4 m platform moves
that edge to 6 m. A 0.1 m-wide exclusion between x=50.1 and x=50.2
intersects only the widened route. The fixture uses actual section
selection and swept footprints in search and fresh assessment.

This generator covers a forward two-endpoint corridor family with
chord-aligned headings and one adjustable midpoint offset per candidate.
Search across arbitrary barriers, intermediate mandatory control
construction, non-chord-aligned tie-ins, representative resource
qualification, and native 12d validation require further work. Waypoints
supplied to final assessment can disqualify a candidate at any supported
canonical station.
