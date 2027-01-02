# Daylight topology on supported terrain spans

Use `daylight.discover_daylight_events` with the same `WitnessScope` as
[formation event discovery](EVENTS.md). The scope pins the alignment geometry,
section model, asset, terrain and zone catalogue. Each `DaylightWitness`
identifies the evidence source and its span in canonical ground metres.

Supply each side's independently established fixed treatment and covered
runs. Each `DaylightKnot` gives the horizontal offset measured outward from
the centreline in metres and the signed height, terrain minus design path,
at the two inward station limits. The signed height must be affine in
station at each fixed offset. The differences between adjacent knots must
interpolate linearly across the offset throughout that span. Include the
centreline and complete bounded treatment extent where covered. Include every
terrain kink and covered design breakpoint, including the platform edge.
Separate covered runs where data is missing. When both sides cover offset
zero, their signed centreline heights must agree at both station limits.
Both sides use increasing outward
offsets, including the right side where section coordinates are negative.

For example, planar terrain patches on opposite sides of a fixed longitudinal
breakline can provide these supports on a tangent with a grade line, fixed
crossfall and fixed side treatment. A terrain source can include additional
knots within planar patches. Split witnesses when interpolation or coverage
changes. Supply separate inward limits across discontinuities. Two surveyed
endpoint sections cannot establish the intervening supports by themselves.
Moving transverse kinks or changing widths require a different discovery
method. Linear treatment transitions that change these bounds are outside
this method. The caller derives the signed heights in the pinned section
frame and establishes continuing treatment applicability. Section and zone
checks still apply.

## Evidence and handoff

The candidate breakpoints are witness limits and zeros of the knot tracks.
Between consecutive zeros each knot's sign is constant. Between two adjacent
knots, this fixes whether the linear panel crosses zero, ends at a contact
or lies along the design path. The kernel traverses those panels in outward
order, using the treatment's daylight authorisation for each leg. It
records which panel or knot contains the first contact, both on open spans
and at candidate events. At a shared edge between authorised panels the
earlier leg retains ownership. Tangency counts as contact and coincidence
starts at the earliest authorised offset. Roots are retained even when they
only affect later intersections or cut/fill topology. A persistently zero
track adds no isolated split.

Inspect `cells` and `unrepresentable_stations_m` before using
`split_stations_m` as `declared_stations_m` for formation partitioning.
Missing witnesses, missing terrain, unsupported wall geometry and a fully
searched side without a hit leave the partition unverified. A gap before
contact prevents selection. A gap after a known first contact preserves
that contact and leaves the remaining inventory unverified. A split that
binary64 cannot represent remains available as an exact fraction. The float
accessor raises instead of snapping it. The calculations introduce no
engineering tolerance or rounding policy.

The partition reports contact topology for the supplied side treatments.
Use individual section checks at event stations and on each side of a
transition, then assess the full footprint and quantities using the
appropriate integration method. A first-contact panel does not provide
the swept geometry or an earthwork volume bound.

## Verification

A synthetic 100 m tangent uses a left fill batter and a right cut batter.
The moving ridge at left offset 3 m drops through the fill batter at station
50. The first hit starts at 2.5 m, reaches the ridge at 3 m and moves to the
farther crossing at 5 m. The right cut daylight stays at outward offset 3 m.
The test checks those values exactly against independently constructed
absolute terrain sections and checks the split through formation events.
Further controls cover persistent coincidence, discontinuous witness limits,
a gap before or after contact, unavailable or stale witness evidence,
incomplete transverse support and an exact non-binary station at 100/3 m.

Run `python -m pytest tests/test_daylight.py`. Representative terrain,
convergence, continuous footprints and native 12d comparisons remain open.
See [earthworks #8](https://github.com/Chain-Frost/alignment-checker/issues/8)
and [qualification #14](https://github.com/Chain-Frost/alignment-checker/issues/14).
