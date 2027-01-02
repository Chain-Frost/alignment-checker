# Curved centreline criteria maps

Pass a `CurveRefinement` as `CriteriaMap.curve_refinement` to enable circular
arcs and clothoids, including plans with tangent elements. Provide four project
numerical controls.

| Control | Meaning |
| --- | --- |
| `max_chord_error_m` | Maximum outward allowance per coordinate around the panel chord, in metres |
| `max_station_span_m` | Maximum canonical width of a curved panel, in metres |
| `evaluation_error_m` | Qualified upper bound on the absolute error in each coordinate returned by the horizontal evaluator |
| `max_panels` | Maximum number of curved panels across the plan |

The evaluation bound must be positive and smaller than the chord error limit.
The project must establish it for the coordinate magnitudes, station arithmetic,
curvatures and evaluation methods in use. It includes trigonometric and
quadrature errors, local station conversion and global coordinate rounding.
Record these controls with the project evidence. They govern numerical
screening and carry no engineering design limits or survey accuracy claims.

The map uses exact straight-line polygon contacts on tangent elements.
Plan elements must meet at their evaluated endpoints. At a curve's terminal
station the calculation uses the stored element length, consistent with the
horizontal evaluator's one-sided approach. Each map resolves the alignment's
pinned spatial frame before classifying the centreline.

## Continuous bands

For an arc-length parameter, the second derivative of each plan coordinate is
bounded by the maximum absolute curvature. Circular curvature is constant and
clothoid curvature is affine, so the bound comes from the panel endpoints.
The linear interpolation error is at most `max(abs(k)) * length² / 8` in
each coordinate. This error plus the qualified evaluator allowance is added
on both axes around each evaluated endpoint, with outward rounding. The
convex hull of the resulting coordinate boxes encloses the entire panel.
The method also bounds curves that cross the same polygon more than once.

Midpoint subdivision enforces the geometric and station limits with a
finite panel budget. Unrepresentable stations, an exhausted budget or an
enclosure exceeding the chord error limit at working precision raise an error.
The map uses the repository's GEOS polygon predicates for coverage, unions
and closed contacts.

`CriteriaMap.boundaries()` supplies the edges of every curved panel and the
exact events on tangent elements. Within a curved panel `CriteriaMap.at()`
returns every class that intersects the enclosure, in input order. At a
station shared with a curved panel it combines the adjacent band results.
The complete enclosure must be covered by both the survey coverage polygon
and the union of classes. A hole, unmapped gap, or uncertain enclosure
coverage makes the affected query unverified in corridor assessment. This
can occur even if the evaluated centreline lies inside coverage.

Corridor criteria check all returned classes. A narrow class or an isolated
touch between sample stations therefore reaches the screening logic. A class
can apply conservatively over a wider station range than its true contact.
A curved measurement is confirmed when the class covers its coordinate
error box. A hard breach in a possible class with `StationCheck.confirmed`
false blocks acceptance as unverified. A confirmed breach yields failure. The checks apply to sampled corridor
observations and the centreline. Continuous verification of the design
criteria and assessment of the full formation footprint require separate data
and methods.

## Verification

Synthetic controls locate 20 μm contacts on clockwise and counterclockwise
arcs using explicit circle coordinates, and on a clothoid using independent
Fresnel integrals. Additional controls cover adjacent class unions, a mixed
tangent and curve seam, unresolved survey and class holes, a panel budget
limit, and underresolved world coordinates. Representative project datasets
and native 12d comparisons remain unqualified.
