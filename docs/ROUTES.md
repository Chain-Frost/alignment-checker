# Horizontal route shortlist

For a supplied catalogue of constructed alternatives, use `screen_routes`.
The input generator owns the construction of refined editable geometry and
the comparable lower-is-better scores at each resolution. Pin the family
method, join tolerances, grid scales, modelling assumptions and score units
in the scope's comparison basis. Group by actual corridor alternatives
before calling. Family labels alone cannot establish physical diversity.

Rank families by their lowest coarse estimate. Within a family, rank by
finest estimate, breaking ties with successively coarser estimates and stable
revision IDs. Visit one member per family per round. A limited budget can
omit better candidates. No coarse result eliminates a family or grants
feasibility. Ordering costs O(n log n) for fixed resolution count.
[Independent assessment](ASSESSMENT.md) evaluates the constructed plans.

Use ground metres, radians from the positive east axis and signed curvature
per metre. Require an explicit station approach at every pinned waypoint.
Both curvature endpoints bound each affine-curvature element. Waypoints
are tested on their specified side with circular heading difference. Supply
any intervening heading limits or grade checks as separate hard rules.
The assessor must resolve the candidate frame, construction policy and
full selected footprint against actual coverage, including thin features.
Missing required footprint evidence leaves a route unverified.

The [four-path test](../tests/test_routes.py) visits b, c, a, d. Actual
strips a and b hit an exclusion between integer samples. After two visits
c leads at 3 units. At exhaustion d scores 2. The result is finite and
specific to that input family. Continuous route generation, automated
refinement and representative resource qualification remain separate.
