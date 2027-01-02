# Formation event discovery

Use `events.discover_formation_events` to split an alignment before
assessing conditional formation sections and integrating quantities under
[#8](https://github.com/Chain-Frost/alignment-checker/issues/8).
The kernel takes the resolved project snapshot, plan, vertical profile,
formation model and asset. Supply the pinned terrain and zone catalogue
revisions and the applicable zone polygons with affirmative survey coverage.

An `AffineWitness` identifies a span over which the caller has independently
established affine behaviour. Its start and end are canonical ground metres.
Each `ProbeTrack` names an exact model probe and may carry a pair of signed
heights in metres, defined as terrain minus the declared design reference
plane in the pinned datum. Supply a `PointTrack` for each required centreline
or side probe, with east and north in the pinned metre frame. Endpoint pairs
are inward limits. The witness revision must identify the source and basis
for the complete intervening support. Bind the witness to the original
`WitnessScope(geometry, model, asset, terrain, zone_catalogue)`. Discovery
rejects a stale binding when any of those inputs changes, including changes
to plan or profile elements that keep the same domain and level references.
For instance, a constant crossfall on
a tangent, a grade line and a single compatible planar terrain patch can
support an affine signed probe height. Two observed sections alone cannot
establish this evidence. Split evidence where the affine expressions change,
including terrain seams that the geometry alignment may omit.

The partition includes:

- Plan and profile element boundaries, authored rule span limits and
  transition endpoints, witness seams and caller-declared stations such as
  ownership boundaries.
- Zero and the signed lower and upper thresholds of each applicable height
  rule. The kernel solves the affine equation over the witness and clips
  potential roots to the rule's station limits. An identically satisfied
  threshold has no interior split.
- Polygon ring contact for centreline and side-probe predicates, including
  holes, disconnected areas, isolated vertex contact and the limits of a
  collinear boundary run. Survey boundaries also split the partition so it
  can identify open spans without affirmative coverage. The same candidate
  event locations support all declared point predicates.

Concurrent causes are retained at each distinct station. Root and intersection
arithmetic is exact for the supplied binary64 inputs. A mathematically exact
station that binary64 cannot represent remains in `exact_stations_m` and
carries an unresolved diagnostic. Reading `split_stations_m` then raises,
so downstream float consumers cannot silently snap or collapse a boundary.
There is no default engineering tolerance or rounding policy.

For an assessment, examine `unresolved` before using the partition and
evaluate the existing section rules at the required boundaries and interior
locations. `PASS` describes event discovery for the applicable authored
predicates and supplied affine evidence. It conveys no result about the
winning treatment, exact boundary eligibility, one-sided section compatibility
or feasible daylight. Candidate contacts may leave the winning treatment
unchanged. Preserve point-only contacts and both sides of authored abrupt
transitions when applying the relevant endpoint policy.

Missing heights, missing geographic support or catalogue records, and
incomplete survey coverage leave the affected spans unverified.
Component-envelope and swept-footprint predicates require separate evidence.
Caller-known daylight topology and replacement ownership events can be
included as declared stations. General topology discovery, continuous
footprint assessment, treatment-dependent recosting and convergence across
representative reaches remain follow-up work. The method traverses the supplied
polygon edges for each required rule and witness, and rechecks survey coverage
in each subspan. Dense catalogue performance has yet to be qualified.

## Synthetic checks

- Left and right witnesses `-2 + 0.08s` and `2 - 0.08s` meet zero
  simultaneously at 25 m. Independent cut and fill thresholds then give
  boundaries at 37.5, 50 and 75 m. The right-side upper threshold at 62.5 m
  falls outside that rule's station range.
- A ground level of 10 m and an alignment level of `11 + 0.02s` cross a
  2 m fill threshold at 50 m. Independent section evaluations at 49, 50
  and 51 m select the expected shallow or deep left rule and retain the
  right rule.
- An affine point track passes a polygon with a hole and a 0.125 m
  disconnected island. The six ring crossings remain visible when both
  endpoints are outside the zone. A separate survey gap from 45 to 60 m
  remains unverified. Additional controls cover point-only contact and
  travel along a polygon boundary.
- Replacing a flat terrain revision with one producing a signed probe
  height of `-1 - 0.02s` rejects the old witness. A witness bound to the new
  terrain identifies the previously absent 50 m threshold. Changes to the
  geometry, resolved rules and zone catalogue also reject the old witness.
- The threshold at `100/3` m is retained exactly and cannot be exported as
  an exact binary64 split.

Assert boundaries, ordering, diagnostic categories and section treatment IDs
exactly on these analytic controls. Run `python -m pytest tests/test_events.py`.
Native 12d and representative project comparisons remain under
[#14](https://github.com/Chain-Frost/alignment-checker/issues/14).
