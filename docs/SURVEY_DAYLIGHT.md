# From a survey surface to batter contacts

Ground is stationary. As the section moves along the road, the offset
of a surveyed feature such as a drain bank may change. The intersection
of the batter with that ground is the daylight point.

Use `survey_daylight.survey_witnesses` with the fixed tangent and single
grade in a `WitnessScope`. Supply a `SurveyMesh` of explicit triangle faces.
Each vertex is a tuple of canonical plan station, signed left-positive
offset and absolute terrain elevation, all in metres. The caller must
transform survey points to these local coordinates on the alignment
frame and vertical datum, retaining breaklines, approved face connectivity
and holes. No automatic triangulation or interpolation across missing
faces occurs. A few disconnected sections cannot establish that surface.

Select constant treatments independently on each side after resolving
their applicability. Supply constant signed crossfall about the profile
axis and a distinct derivation revision for these inputs. Changes of
treatment, wall geometry, nonlinear profiles and curved plans need separate
support. The adapter cannot establish that the designer selected the right
treatment, or that the mesh itself is accurate.

The sweep partitions at triangle vertices and at all edge crossings of
the axis, platform edges and leg limits. Within each interval a planar
face intersects a transverse plane along a straight segment with affine
endpoint tracks. The signed heights are terrain minus design. At adjoining
panels and across station seams, common offsets must have consistent RLs.
Each span sorts its active panels in outward order. Cost depends on the
number of active faces and generated stations. Clip broad terrain models
to the study corridor before use.

Pass the returned witnesses to [moving daylight](MOVING_DAYLIGHT.md).
The exact rational limits are retained internally. Unrepresentable event
stations block the binary64 handoff. A gap remains a gap even when the
other side has survey coverage. At a discontinuity inspect both inward
limits. No swept quantity or continuous footprint approval is implied.

Run `python -m pytest tests/test_survey_daylight.py`. In the crest example
the left toe moves from offset 3 m to 5 m over 100 m while the independent
right toe remains 4 m from the axis. At station 25 m the two signed
offsets are +3.5 m and −4 m. The exact crest equation is u = 3 + s/50.
Tests also include a tilted plane, crossfall, missing swathes, contradictory
faces, overlapping triangles and a 100/3 m split.
