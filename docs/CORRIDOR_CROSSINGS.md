# One road across several independent streams

Use `corridor_crossings.search_corridor` with the **entire** ordered drainage inventory and one [site study](CROSSING_SEARCH.md) per occurrence. Keep the common profile choices, finished road, terrain, locks, rate book and fill basis identical. Give each site its own layout revisions and approved levels, hydraulic cases and stock. Keep the whole assessment under one immutable corridor revision. Change site and corridor revisions and renew the independence review when any inputs change.

The reviewer must establish disjoint installation works, no hydraulic interaction, unchanged routing and valid design flows and tailwater across alternatives. A reference binds that review to the complete ordered site inputs, including grade choices and external model evidence. Distinct reach IDs alone cannot establish independence. Use a joint model outside this search for coupled conditions such as backwater, diversions or shared storage. Repeated reaches or coincident stations are rejected.

On this one straight fill reach each grade is affine. Lock both ends of a fixed interval with approved station and level controls to constrain the intervening grade. A fixed interval can determine the entire line. This does not vary independent grades either side of a locked section. The footprint objective covers the road only. Include fixed structures in the installation rates once, with no extra trench or culvert material adjustments to bulk fill.

The search evaluates each site's full set once, joins only equal profiles and retains even locally dominated arrangements. It prices the original charges together with bulk fill and footprint once per road. A failure anywhere excludes the combination. Missing mandatory evidence or an unsupported grade prevents a conclusive comparison. Inspect each site's unsupported reasons and the complete flag. There is no optimum claim beyond the supplied set.

## Independent control

Run `python -m pytest tests/test_corridor_benchmark.py`. For five road choices and two products at each of two streams, there are 20 combinations. At quarter-metre index q above RL 10, each barrel is 4 + q metres long. The road requires 100(q + q²/8) m³ of fill. The independent check adds AUD 1,000 fixed and both lineal rates times length to the fill at AUD 1/m³. The non-dominated examples are two boxes at RL 11 for AUD 4,000 and 800 m² or two pipes at RL 11.25 for AUD 3,612.50 and 900 m². A lock at RL 11 over stations 20–40 m leaves the boxes. These are synthetic rates and criteria.

For G grades and nᵢ arrangements per stream, the trial count is G times the product of nᵢ. Supply an explicit ceiling. Oversize studies raise before hydraulic evaluation. All joined trials are retained and worst-case pairwise frontier comparison is quadratic. Use a bounded shortlist.
