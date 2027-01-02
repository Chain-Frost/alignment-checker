# Circular-arc hydraulic clearance screening

`screen_curved_peak_levels` checks a single circular arc against the straight
segments of a versioned drainage catalogue. Supply the resolved candidate,
selected formation revision, applicable hard minimum clearance in metres,
required events, and reviewed `PeakLevel` intervals in the common datum.
Use a ground-metre spatial frame. Call first with empty evidence to issue
the contacts and review scope. Bind a reviewed `PeakLevel` to the issued
`ArcContact` and `CurvedPeakScope` with an `ArcPeakLevel`. Quote the station
interval when requesting model evidence, and supply peak bounds whose
reviewed spatial support contains the entire possible contact. The same
geometry, profile, drainage catalogue, subdivision depth and contact
bracket are required when applying a review, including changes made without
updating the input revisions.

The kernel supports left and right arcs with an absolute turn of at most
one radian. It encloses sine and cosine with alternating Taylor sums using
exact rational arithmetic and outward conversion of exported bounds. With
unit speed, each coordinate varies by at most half an interval's station
width from its midpoint. A coordinate of the unit tangent varies by at
most this distance times the absolute curvature. These inequalities bound
position, the signed side of a stream line and the derivative of that sign.

A strict sign change on a span whose signed side is strictly monotone
proves a single transverse contact on the supporting line. The stream
projection must place the contact strictly inside a segment, and the
station interval must be inside the arc. Disjoint intervals can preserve
repeated crossings on one reach. An endpoint, possible tangency, or
overlapping bracket may leave a reach ambiguous. All reviewed checks for
that reach then remain unverified because its ordinals may be unresolved.
Subdivision depth is an explicit numerical budget. A separate limit of
128 visited boxes per segment bounds difficult searches, with outstanding
boxes retained as ambiguous. Neither sets an engineering tolerance.

The drainage coverage polygon must cover the whole outward-rounded
enclosing rectangle to establish complete catalogue support. The rectangle
is centred on the bounded arc midpoint and extends by half the arc length
in each coordinate. It can extend beyond the catalogue even where the arc
itself lies inside it. Incomplete coverage prevents an overall pass.
Reviewed, independently proven failures on determinate reaches remain
visible alongside incomplete coverage.

For each certified contact, the entire station bracket is evaluated against
every overlapping grade line and parabola. Both sides of a join and
interior extrema are included. Clearance passes only if the lower profile
bound minus the required clearance reaches the upper peak. It fails if
the upper profile bound minus required clearance lies below the lower
peak. Missing review, missing events and comparisons that straddle the
threshold remain unverified.

The radius-eight synthetic arc has a contact at `s = 4π/3 m` with a short
stream segment at `x = 4 m`. Its endpoint chord misses that segment.
The focused suite also checks repeated crossings on a rotated arc,
ambiguous contacts, partial coverage, stale and duplicate evidence, and a
parabolic minimum within the station bracket.

Run `python -m pytest tests/test_curved_peak.py` with the development
dependencies. This is centreline peak-clearance screening. Full-footprint
floodplain effects, compound plans, curved waterways, catchment area at
the arc contact, hydraulic model QA and native tool validation require
separate evidence.
