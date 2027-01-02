# Local vertical screening on a fixed plan

Use `search_local_profiles` to compare independently editable intervals
beside preserved alignment. Inputs pin an existing `AlignmentGeometry`,
ordered `LocalInterval` definitions, project-approved `ProfileLimits`, an
assessment `Scope`, and a candidate evaluator. Supply canonical horizontal
engineering stations in metres. Give midpoint elevation choices as signed
metre offsets from the source profile in its declared datum and physical
reference. Zero retains the original interval. Include zero in every choice
set to compare the unchanged source.

Interval endpoints must coincide with source element boundaries. Adjacent
intervals may touch. Use established geometry to prepare any needed
subdivision separately. Whole elements outside changed intervals are reused
exactly. Levels and grades at both ends of an edit come from the original
elements on its own side of each tie. A new profile uses the source's existing
absolute join tolerances. The start level and both boundary grades are
copied exactly, and the midpoint and end levels must agree within the source
elevation tolerance. Declared grade breaks at boundaries or in retained
geometry persist. A grade break inside an editable interval and profiles
with dependent reference offsets require a separate mapping policy.

Each nonzero choice sets the local midpoint level and assigns its grade the
mean of the two original endpoint grades. Two spans per half use linearly
changing grade. Their intermediate grades follow from the specified change
in height, the integral of grade across the half. A span with equal endpoint
grades becomes a tangent. For a flat source over length L and midpoint
change d, the quarter grades are 4d/L and −4d/L and the magnitude of the
grade rate in each span is 16|d|/L². Grade is m/m and grade rate is 1/m.

The Cartesian order follows the supplied choice order. Every materialised
trial has a stable level revision. The fixed-plan assessor rechecks the
whole profile for grade, grade rate, level and station locks. Its separate
callback checks applicable signed grade criteria, crossings, footprints and
other project requirements and recalculates comparable costs or objective
intervals from the candidate. Geometry failures skip the callback. A
reconstruction failure consumes budget, records a diagnostic, and yields
unverified evidence. Cancellation applies between attempts. The result
reports the full declared catalogue size, assessed trials, frontier and
stop status. The scan's order contains at most one candidate beyond the
budget so the scan can detect truncation.

Enumeration is exact over the declared choices and profile family, with
adequate candidate evidence. It accommodates discontinuous costs and
joint effects because every combination receives whole-candidate
assessment. The product can grow rapidly. This family fixes its internal
knot fractions and midpoint grade. An empty frontier does not establish
infeasibility over other choices or over continuous profiles.

## Synthetic comparison

The [32 m control](../tests/test_local_vertical.py) uses level 10 m and
8 m editable intervals on both sides of an untouched 8 m section. At each
crossing the allowed midpoint shifts are 0, 1 and 2 m. A unit-width strip
over the flat ground gives a fill volume of 4d m³ for change d in metres.
The fixture prices fill at AUD 2/m³, then charges AUD 50 at the first
crossing below 11 m and at the second crossing below 12 m. The nine
independently calculated totals give a minimum of AUD 24 at shifts 1 m and
2 m. The callback integrates the actual candidate parabolas with Simpson
quadrature, which is exact on these quadratic spans. The volume and charge
formula uses exact ties, grades and rates in this dyadic test and an
absolute cost tolerance of AUD 1e-12 for the quadrature comparison. Limits
and prices in the example are synthetic. Representative formation, terrain,
coupled crossings and native 12d qualification remain under #14.
