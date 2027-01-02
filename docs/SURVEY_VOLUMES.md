# Continuous gross quantities on a tangent

Use `survey_volumes.survey_quantities` with the same inputs as
[survey daylight](SURVEY_DAYLIGHT.md). The function rebuilds the
partition directly from the mesh. Arbitrary moving witnesses can produce
nonlinear first-contact tracks and are unsuitable for this calculation.

A gap, unresolved cell or missing first contact withholds the complete
result. With exact rational limits and complete evidence, `gross` gives
the occupied horizontal area in m² and separate geometric cut and fill
volumes in m³. Preserve `partition.status`. A non-representable split
still prevents binary64 handoff even when exact quantities exist.

## Integration basis

On a tangent, station and signed offset have unit area scale. Inside
each survey face and design leg the difference in levels is planar.
Its transverse slope is constant. A transverse zero therefore travels
affinely or the whole panel coincides at a particular station. The
partition includes all endpoint sign changes and panel order changes.
Between events the first contact and any earlier zero separating cut
and fill follow straight lines. Each signed subarea is the product of
an affine width and an affine mean height, hence at most quadratic.
Sum cut and fill separately across the platform and legs up to first
authorised contact.

Over a normalised open interval use nodes 1/6, 1/2 and 5/6 with weights
3/8, 1/4 and 3/8. Their first three moments are 1, 1/2 and 1/3.
Exact rational arithmetic therefore integrates area and volume without
requiring an endpoint convention at an isolated touch. Point cells
still require valid survey and contact evidence.

Run `python -m pytest tests/test_survey_volumes.py`. For a 4 m platform
with 2H:1V batters and level ground transversely, let height vary linearly
from 1.5 to 0.5 m over 100 m. Mean width is 8 m and mean area is
4 + 2 × 13/12 m². The exact volume is 1850/3 m³. Using only the two
end areas gives 650 m³, an overestimate of 100/3 m³.

The footprint measure is scalar. It cannot prove spatial exclusion
clearance. Do not combine these gross totals with overlapping sampled
quantities. Layer deductions, retaining structures, treatment changes,
material states, shrinkage, haul and native qualification remain separate.
