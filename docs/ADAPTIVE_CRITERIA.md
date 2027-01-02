# Adaptive sampling for corridor criteria

Use `AdaptiveCriteria` with a raster-backed formation plan to look for
criterion or treatment changes between its original stations. The project
supplies all four controls. Use the selected values and sampling method
revision in the comparison basis.

| Control | Meaning |
| --- | --- |
| `max_station_spacing_m` | Maximum horizontal ground distance between retained sections |
| `interpolation_tolerance_m` | Maximum observed departure from linear interpolation in vertical metres |
| `max_stations` | Maximum number of distinct chainages, counting original stations and checked midpoints |
| `max_depth` | Maximum further bisections of each original station interval after its first midpoint check |

Each original interval is checked at an actual raster-backed section on the
current alignment. The check bisects again if either half exceeds the
spacing limit, transverse terrain coverage changes, a ground elevation or
signed probe height exceeds the interpolation tolerance, or the sampled
heights indicate an unobserved band. Zero separates cut from fill. Positive
and negative boundaries come from both project criterion height selectors
and formation treatment bands. The algorithm retains every midpoint and
preserves existing stations, ownership seams and their one-sided sections.

A complete transverse profile comes from the chosen raster hierarchy with
its existing validity and resolution checks. If coverage changes persist,
the depth budget can be exhausted. Exhausting either budget or running out
of representable interior chainages leaves the refinement unresolved. The
caller receives an error for the candidate and no partial partition.

This screen establishes evidence at tested sections and authored
boundaries. A narrow terrain or coverage feature can fall between all
tested chainages. The interpolation tolerance is a test at a sampled
midpoint. Its value does not bound deviations everywhere in the interval.
Project acceptance of the sampling controls and independent footprint and
native validation remain separate engineering decisions.

Run the synthetic controls with
`python -m pytest tests/test_adaptive_criteria.py`. The fixtures cover a
depression between equal endpoint heights, an off-centre change, authored
formation bands, survey seams, raster gaps and exhausted budgets.
