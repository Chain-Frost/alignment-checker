# Bank excavation and compacted replacement

Use `classify_columns` with an independently approved disjoint partition of constant-height prisms. A geotechnical reviewer supplies contiguous layer bases from ground, project classifications, the survey revision and the bearing decision for the applied loads. A layer marked competent must already account for deeper weak layers. Do not infer competency from a material name. This model has vertical column sides and excludes lateral widening, trench overlap and batter changes. Split mixed columns before use. Equal area and gross totals cannot prove spatial coverage.

Cut through all material above design once. At the lower of design and ground, continue stripping or removing unsuitable material until a competent layer is exposed. Require positive investigation depth below that contact. Underfill to the lower of ground and design with compacted replacement. Gross design fill is separate. Each additional bank cubic metre creates a geometric cubic metre of replacement demand. Their dry masses can differ.

In the [control](../tests/test_stripping.py), 8 m² cut 0.5 m and 4 m² fill 1 m have equal gross cut and fill of 4 m³. With 0.25 m topsoil over 0.5 m unsuitable clay, excavation becomes 3 m³ topsoil and 6 m³ clay. Compacted replacement is 2 + 3 = 5 m³ in addition to 4 m³ design fill. Use the returned measures instead of charging gross volumes again. The first measures follow removal order, followed by nonzero design fill and replacement. Use approved state-specific densities and the existing haul audit before allocating material.

Exact totals use the rational values of supplied numbers. State measures round once to binary64. A mismatched partition or unproven bearing horizon raises ValueError. Work scales with layer count.
