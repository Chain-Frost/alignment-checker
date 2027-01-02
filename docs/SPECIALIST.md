# Specialist input checks

Use these calculations after [asset resolution](ASSETS.md). Bind decisions
to project-approved criteria and evidence. The calculations supply inputs
for specialist review and do not establish operational suitability.

## Linear rail cant

For one explicitly authored linear ramp, supply the inward observations
in increasing horizontal station order to `specialist.linear_cant_change`.
Both endpoints must share a pinned cant law, physical rails, pivot offsets,
span and reference system. Input speed is horizontal ground speed, not
speed along the sloping track. Preserve canonical left minus right as the
physical signed quantity during reversal. Report its change in travel
order, divided by horizontal distance for the gradient and multiplied by
horizontal speed for the rate. Missing geometry leaves the result absent.
No intermediate continuity is inferred from two unrelated sections.

A change from −20 to +80 mm over 50 m at 20 m/s gives +0.002 m/m and
+0.04 m/s. The signs reverse on the return trip. Use 1e-12 absolute
comparison for these small binary64 synthetic quantities. There is no
assumed allowable cant, twist, speed or acceleration.

## Conveyor movement

Supply both directed carry-belt observations to `specialist.review_transfer`.
East and north components run from ingress to egress. Drop is ingress
level minus egress level. A (−3, −4) m displacement with levels 10 m and
8 m gives exactly 5 m horizontal distance and 2 m drop in the control.
Neither the sign nor the distance alone establishes transfer feasibility.

Supply the complete case inventory for the stage including loaded and
empty cases, each with its own revision. Each case needs specialist
evidence on the movement and both flights. A closure or established failure
takes precedence over missing geometry or checks. Missing evidence cannot
pass. Inventory completeness beyond the two load states is the caller's
responsibility. Chute trajectory, drive sizing and belt dynamics require
separate specialist analysis.
