# Reassess culverts after a profile revision

HYD-12 reruns the registered crossings for one revised road subgrade on a
fixed plan. Use `reassess_profile_culverts(previous, scope, inventory, sites)`
with the optional `culverts` dependencies. The result preserves inventory
order and identifies the revised profile, derived site geometry and each
catalogue installation with its mandatory hydraulic case checks.

The [vertical optimiser](VERTICAL_OPT.md) retains the physical offsets
and revises their target identities. Use the new finished-road mapping
and rebuild the witness scope and site evidence against that profile. An unchanged mapping ID cannot establish
current finished-road levels. Recheck the revised design before acceptance.

1. Keep the current crossing inventory, coordinate frame, vertical datum and
   stage. If the plan or drainage routing changes, [rescreen drainage](DRAINAGE_UPDATE.md)
   before reassessing the revised profile.
2. Supply the full revised `VerticalProfile` and candidate-bound formation
   in a `WitnessScope`. Register a fresh finished-road reference for the
   revised subgrade. Provide one `ProfileCulvertSite` per occurrence
   with survey triangles, supported formation, explicit invert policy,
   project-supplied tolerances and stock and rate records.
3. Supply the independent mandatory case inventory and applicable
   discharge and tailwater evidence. A changed profile may affect these
   boundary conditions. Confirm applicability before supplying the site's
   new profile revision. The site input revision covers inputs other than
   the candidate profile and must change whenever they change. Use
   `profile_culvert_geometry_ref(site.geometry_ref, site.profile)` when
   registering independently established site levels such as affected
   property RL and the overflow crest.
4. Check each supported option's `assessment` and retain unresolved site
   diagnostics and missing case rows. For externally modelled blockage,
   afflux or overflow cases, supply evidence matching the complete current
   installation, levels and case. Rerun the external model when changes
   invalidate that evidence. Apply structural cover, geotechnical,
   hydraulic interaction and other design checks separately.

The normal-axis derivation uses the exact transverse section of the supplied
station-offset survey triangles at a crossing strictly inside one horizontal
tangent. It samples the native grade line or vertical parabola at that station.
It requires contiguous survey coverage to both batter tips, matching two-sided
terrain limits and one bounded descending fill batter per side. Toe ground
levels come from the surveyed contact. Inverts use the explicit downward
recesses. Strongly skewed crossings, crossings on horizontal curves or plan
seams, and cases requiring stock arrangements outside the supplied catalogue
need separate evaluation. The existing single-tangent, single-grade skew
calculation remains available within its documented affine-daylight scope.
See [culvert geometry](CULVERT_GEOMETRY.md) and [mandatory cases](CROSSING_CASES.md).

## Reproduce the grade and parabola control

From a development install with the `culverts` extra, run
`python -m pytest -q tests/test_profile_culverts.py`. The 100 m synthetic road
crosses two streams at stations 50 m and 85 m. The first crossing lies in a
sag starting at 25 m. The second lies 10 m along the grade after the sag.
The two-slope profile revision raises the sag start by 0.375 m and increases its
end grade from 1/64 to 3/128. A fixed RL 10 m survey strip, a 2 m platform
half-width and 1V:2H batters give horizontal lengths
`4 + 4 * (subgrade_RL - 10)`. The crest evidence and finished-road reference
are registered separately. A 0.125 m inlet recess and 0.25 m outlet recess give
the respective inverts 9.875 and 9.75 m. The fixture checks exact analytic
binary fractions, recalculated option cost and freeboard, and a fail-to-pass
transition for the circular option. It also checks missing cases, conflicting
survey seams, stale evidence and unsupported horizontal curves.
The fixture's plan position and angle consistency tolerances are
`1e-9 m` and `1e-12 rad`.

These computations establish synthetic screening behaviour. Record
representative and native hydraulic discrepancies under #14.
