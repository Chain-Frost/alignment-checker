# Project culvert catalogue

Install the culverts extra. Use `generate_installations` with a project-issued
tuple of `StockItem` arrangements, an explicit construction stage and a common
[rate book](PRICING.md). Give the layout a new revision for each variation
in crossing, profile, design inputs or catalogue. Keep project evidence for
procurement availability, design class, installation conditions and rates.

Each entry specifies pipe diameter (equal span and rise) or box clear
span and rise in whole mm, number of identical barrels and Manning n.
The project lists allowed counts individually. The adapter uses Ryan
Crossings concrete defaults including its standard inlet selection.
Check solver applicability for the actual inlet. No jurisdictional size
table or asset approval is built in.

Supply plan length along the barrel in metres. This length is the
denominator of the hydraulic grade and the pay basis for this schedule.
The installation charge covers that length times the barrel count.
One fixed charge covers the complete arrangement including its end works.
Supply separate fixed scopes for different arrangements where needed.
Use only rates on this measurement basis. Check rate components for
duplicate inclusions and separate bulk earthworks from trench costs.
Missing rates leave the total unavailable. A price confers no hydraulic
acceptance. Run [hydraulic screening](CULVERT_SCREEN.md) before ranking.

Run `python -m pytest tests/test_culvert_catalogue.py`. At synthetic rates
of AUD 100 per plan metre for pipe and AUD 150 for box, with AUD 500
per crossing, a 40 m pipe costs AUD 4,500, a box AUD 6,500 and twin pipes
AUD 8,500. At the specified higher flow the single pipe fails clearance,
the box passes and the twin retains the equal-flow advisory. Structural
cover, spacing, actual blockage, final quantities and supplier pricing
require separate evidence.

Generated options retain the complete `CrossingLevels` in `generated_for`.
The known-flow screen rejects reuse against another profile, formation
or set of elevations. Rebuild lengths and quantities after any geometry
change. Hand-authored options without a binding retain their original
site-key and datum checks and remain the author's responsibility.
