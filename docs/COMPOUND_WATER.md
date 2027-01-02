# Compound hydraulic clearance screening

Use `screen_compound_peak_levels` in the independent assessment of an authored
compound plan. Supply the resolved geometry and drainage network in the same
ground-metre engineering frame. Supply the selected formation revision, an
applicable approved hard minimum and the required event revisions. The function
returns `CurvedPeakScreen` and uses the same review records and clearance
comparison as [the single-arc check](CURVED_PEAK.md).

Run once with empty evidence. Request reviewed absolute water levels in the
common vertical datum over the whole reported station bracket and bind them
with `ArcPeakLevel`. Each review is tied to the geometry, profile, network,
subdivision depth, contact and event. Revising the shape of an element or
stream with the same source identifiers still invalidates the old review.
Contacts are ordered by canonical station on each reach. An ambiguous
occurrence prevents binding a reliable ordinal on that reach. A known failure
on a determinate reach takes precedence over unresolved events and catalogue
coverage.

The search encloses each element's position and unit tangent using exact
rational arithmetic. Where the authored local length and canonical span agree
exactly, tangents and arcs use the circular-arc enclosure with zero or constant
curvature. Clothoids use the integral of the degree-16 sine and cosine Taylor
polynomials of their quadratic heading, with a component remainder of at most
`1/17!` over the entire normalised interval. The supported bound is element
length multiplied by maximum absolute endpoint curvature at most one radian.
Both the local heading change and the tangent variation follow from that
curvature bound. The method uses no additional engineering tolerance.

For traces outside those bounds, unit speed gives a conservative rectangle
based on the larger of the authored length and canonical span. Any mapped
segment that may intersect the rectangle marks the element unresolved.
A sign change with a strictly monotone signed distance and a projection
strictly inside one stream segment proves a transverse interior contact.
An exact join contact is counted once when both one-sided endpoints coincide
and the signed derivatives agree in sign. A positional gap allowed by the
horizontal geometry tolerance leaves nearby stream interactions ambiguous.
Stream vertices, tangencies, overlaps and exhausted subdivision or box budgets
can also leave ambiguous intervals.

Complete network coverage requires the catalogue mask to cover every
outward-rounded element and join envelope. The envelopes can extend beyond
the centreline. Every certified station bracket includes the profile extrema
and levels on both sides of any vertical join in that bracket.

Run `python -m pytest tests/test_curved_peak.py tests/test_compound_water.py`.
The controls cover two opposing circular arcs, a tangent, an exact join, a
clothoid with an independently integrated crossing and an unresolved join gap.
They also check stale review scope, incomplete coverage and a failure on a
separate determinate reach when another reach is ambiguous.

This is synthetic centreline peak-clearance screening. Full-footprint
floodplain exposure, skew, catchment area at the crossing, hydraulic model QA
and native 12d or TUFLOW validation require separate evidence.
