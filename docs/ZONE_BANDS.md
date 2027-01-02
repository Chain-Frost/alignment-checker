# Centreline zone bands

Use `zone_bands.partition_zones` on a single tangent whose declared direction
and length reproduce its world coordinates exactly. Supply the original
resolved rules, zone catalogue and coverage polygons. The partition includes
zone edges, survey boundaries, holes, profile joins and authored treatment
limits. Exact rational arithmetic on the supplied binary coordinates
separates each contact point from both open neighbours. A zone covering
only the vertex at 50 m can apply there without adding any length.

The active list retains spatially applicable rules. The existing section
evaluator still checks asset, height, priority and treatment geometry.
Unsupported spatial predicates or missing survey support remain unknown.
A nonrepresentable split blocks floating-point band issuance. Sampling an
adjacent point by an arbitrary epsilon would change applicability.

For each interval in `limits()`, obtain `band_model(index, rule_set=...,
policy=...)` using a new rule-set revision unique to that band and an
approved inward-limit policy. Source rule identities are retained for rate
mapping. Preserve the partition, source model, policy and selected band
alongside each result. Restrict this derived model to inward observations
at its two ends and interior observations. Rebind the request rule set
and assessment policy before calling `assess_reach`. Check the original
point rules separately. Inward applicability cannot authorise an abrupt
physical transition, clear a hard exclusion or establish daylight support.
Split further for terrain or height changes. Apply the project transition
and footprint policies before ranking.

In the synthetic 100 m test, a widening zone from 20 to 80 m has a hole
from 40 to 60 m. Automatic cuts give five 20 m bands with gross volumes
120, 160, 120, 160 and 120 m³. Boundary inclusions have zero longitudinal
measure. The full-width exclusion inventory remains independent.
