# Editing vertical intersections

Use `pvi.rebuild_profile` to create a complete replacement profile with
the same alignment, datum, end levels and reference. Supply a fresh level
revision, a tuple of `VerticalIntersection(s_m, elevation_m, curve_length_m)`
and explicit station and level reconstruction limits. Keep the original
intersections with the scenario. Changing a single intersection can affect
both neighbouring curves. Re-evaluate all constraints and quantities via
[profile search](PROFILE_SEARCH.md).

Distances are horizontal engineering metres. The intersection lies on
both extended tangents. Adjacent grades are elevation differences divided
by station differences. Set the begin and end stations half the authored
length either side. Integrating the linearly varying grade produces the
new curve. The evaluator checks both tangent extensions, the final level
and each represented half-length against the supplied limits. It rejects
overlap, collapsed curves and equal adjacent grades. Touching curves are
permitted. Remove redundant collinear intersections explicitly.

For example, between 10 m end levels 100 m apart, a 12 m tangent
intersection at 50 m with a 20 m curve gives grades +0.04 and −0.04.
The curve starts at 11.6 m and reaches 11.8 m at its crest. The synthetic
tests allow 1e-12 m for arithmetic on these small levels and exact
half-lengths on the integer station grid.

End grades can change. Check any grade tie separately. A baseline with
authorised grade breaks or linked level offsets needs explicit remapping
and is rejected. No asymmetric curves or general intersection optimiser
are implied. Search only ranks the supplied catalogue.
