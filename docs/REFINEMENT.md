# Competitive footprint refinement

After [joint assessment](JOINT.md), flatten completed vertical scan evidence in
deterministic order. Supply the same assessment scope, explicit footprint rule,
survey and contact policy to `refinement.refine_footprints`. The caller must
bind each candidate revision to its selected plan, level, formation and survey.
Use only when refinement changes numerical clearance evidence alone. If the
selected treatment, cost interval, physical geometry or assessment basis can
change, submit a fresh assessment instead.

A footprint contains consecutive, positive-length reaches covering the plan.
Split at every element or treatment boundary and supply independent inward
offsets at jumps. Each strip uses [the sweep assumptions](SWEEP.md).
A definite impact anywhere fails the candidate even if another strip has
insufficient coverage. Every strip must pass to establish clearance.

The algorithm visits candidates in input order once per supplied resolution.
It skips known failures, unresolved non-footprint evidence, missing valuations,
and alternatives strictly dominated under interval bounds by verified
incumbents. Ties and overlaps remain competitive. The budget counts whole
candidate checks. Each resolution caps panels per strip. Preserve the input
schedule, survey revisions and budget alongside the returned attempts.
A completed schedule can leave unknowns. No result establishes continuous
optimality. Storage grows with the total panels retained across attempts.

## Boundary regression

Run `python -m pytest tests/test_refinement.py`. The synthetic [budget
study](https://github.com/Chain-Frost/alignment-checker/issues/13#issuecomment-8287723885)
has a 100 m chord, 2 m strip and an exclusion extending 1 m either side of
mid-chord. At offset magnitude d the radius is R = (2500 + d²)/(4d) in metre
coordinates. Check the inside edge at both exclusion ends. A 1.09375 m
detour intersects it. At 1.1015625 m, clearance is about 0.680 mm under
these exact synthetic assumptions. The refined strip replaces the earlier
1.1171875 m incumbent. The 1.10546875 m strip remains unverified and
unranked after its lower bound exceeds the new verified cost. The 1e-9 AUD
comparison covers binary64 evaluation of this small analytic example.
None of these values defines an engineering clearance or project tolerance.
