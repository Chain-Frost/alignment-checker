# Candidate peak clearance

Use `hydraulic_screen.screen_peak_levels` inside the independent evaluation of
a fixed tangent candidate. Supply the actual selected formation revision,
asset, drainage graph and complete project design event list. This function
rebuilds the [stream inventory](WATERWAYS.md) on the current plan. The graph
revision identifies the stage, scenario, routing, terrain and survey. A change
to any input requires a new revision. The caller is responsible for the
currency and authority of the inputs and the applicability of the case.

Each `PeakLevel` refers to one exact graph, alignment, stream and occurrence,
profile, formation, event, model output and reviewer record. Supply reviewed
absolute peak water elevations in metres on the profile datum. The interval
includes the approved spatial and temporal uncertainty at this crossing.
Do not substitute depth, discharge or upstream area. The criterion must be
a hard inclusive minimum in metres named
`<reference kind>.<component>.peak_clearance`. Resolve any applicable
departures and conflicting criteria upstream. This is a single comparator.

For transverse contacts compare the lower of the two one-sided profile levels
against the peak interval and minimum clearance. Use exact comparisons of
the supplied binary64 ordinates. For example, 11 m above datum with a
synthetic minimum of 1 m passes at a 10 m upper bound. An interval from
9 to 10.1 m leaves the result unverified. A lower peak bound above 10 m
fails even if evidence on another event is absent.

An empty complete stream inventory clears this crossing rule alone.
Incomplete spatial support, non-transverse interactions or absent reviewed
levels prevent a pass. Missing contributing area is independent of reviewed
external model coverage. A rejected or missing formation must never be
ranked using this result. Check floodplain interactions with the full
selected footprint separately. Record the graph, case, model, QA and
criterion references alongside the candidate and its cost. No hydraulic
solver is executed. Curved plans need a separately qualified trace.

For this bounded implementation the world-coordinate chord must exactly
represent the declared tangent displacement using its binary64 direction.
A translated endpoint that loses distance leaves the entire trace unverified,
even when no mapped contact appears. The mapped station must reproduce
the contact point on that tangent. This conservative condition excludes
many oblique geometries until independently bounded trace errors are available.

The mapped point must also lie exactly on its source stream segment.
An intersection at one third of a metre can therefore remain unverified.
At a verified station we evaluate each incident line or parabola with rational
arithmetic on the supplied binary64 inputs. Display levels may round to the
threshold even when the exact comparison fails. Use the returned status.
