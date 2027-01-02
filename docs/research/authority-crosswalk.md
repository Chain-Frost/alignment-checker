# Western Australian road and drainage reference cross-check

Research for [#84](https://github.com/Chain-Frost/alignment-checker/issues/84)
on 2 January 2027. Use with [S02 and S04–S11](standards.md). The publisher
records establish document identities. The authority documents establish
their stated scope and precedence. Contractual adoption and approved departures
are separate project decisions. Only public metadata, headings and original
analysis are recorded here.

## Which reference does each supplement point to?

| MRWA supplement and purpose | Evidence for the historical citation | Later publisher record | Disposition |
|---|---|---|---|
| [Part 3, 4E, 4 June 2026, pp. 7–8](https://assets.mainroads.wa.gov.au/download/assets/MRWA%2BSupplement%2Bto%2BAustroads%2BGuide%2Bto%2BRoad%2BDesign%2B-%2BPart%2B3%2B-%2BGeometric%2BDesign/103fb902390f11f1aeedbe72683d0494#page=8) names a 2021 guide. | [AGRD03-16, ed. 3.4](https://austroads.gov.au/publications/road-design/agrd03-ed3.4) was published 26 February 2021. | [AGRD03-26, ed. 4.0](https://austroads.gov.au/publications/road-design/agrd03), 26 June 2026. | The supplement predates ed. 4.0. Verify the contracted starting edition and any subsequent direction before reusing a clause number. |
| [Part 5, 2C](https://www.mainroads.wa.gov.au/technical-commercial/technical-library/road-traffic-engineering/guide-to-road-design/mrwa-supplement-to-austroads-guide-to-road-design-part-5/) refers to 2013. | The [AGRD05-13 series, ed. 3.2](https://austroads.gov.au/publications/road-design/agrd05-13-Ed3.2) includes a revision published 18 February 2021. | [AGRD05-25, ed. 4.1](https://austroads.gov.au/publications/road-design/agrd05). | A publication number ending in 13 does not determine which later amendment was adopted. Bind event selection, climate and hydrology to explicit revisions. |
| [Part 5A, 1I, p. 5](https://assets.mainroads.wa.gov.au/download/assets/MRWA%2BSupplement%2Bto%2BAustroads%2BGuide%2Bto%2BRoad%2BDesign%2B-%2BPart%2B5A%2B-%2BDrainage%2B-%2BRoad%2BSurface%2C%2BNetworks%2C%2BBasins%2Band%2BSubsurface/0ffa1a00390f11f19930be72683d0494#page=5) refers to 2013. | [AGRD05A-13, ed. 1.2](https://austroads.gov.au/publications/road-design/agrd05a-13-ed1.2) records the road surface, network, basin and subsurface subject and a 2021 revision. | [AGRD05A-24, ed. 2.2](https://austroads.gov.au/publications/road-design/agrd05a). | Keep pavement and pipe-network drainage requirements separate from culvert and floodway rules. |
| [Part 5B, 1F, introduction and §§2–4](https://www.mainroads.wa.gov.au/technical-commercial/technical-library/road-traffic-engineering/guide-to-road-design/mrwa-supplement-to-austroads-guide-to-road-design-part-5b/) pairs the 5B identifier with the 5A subject in its introductory citation. | [AGRD05B-13, ed. 1.1](https://austroads.gov.au/publications/road-design/agrd05b-13), 22 May 2013, covers open channels, culverts and floodways. | [AGRD05B-23, ed. 1.2](https://austroads.gov.au/publications/road-design/agrd05b). | The publisher and the supplement's own heading and contents support 5B as the subject match. Preserve the conflicting citation. This interpretation is not an issued correction or adoption of ed. 1.2. |

The cited MRWA documents give Main Roads requirements precedence over
Austroads and Standards Australia in their stated application. The Part 3
supplement explains the effect of matching figure and table numbers.
Part 5B §4 explicitly prioritises the authority's 2006 floodway guide for
that section. Check the controlled guide and the [authority floodway page](https://www.mainroads.wa.gov.au/technical-commercial/technical-library/road-traffic-engineering/drainage-waterways/floodways/)
for the actual project. Do not transfer that section-specific statement
to culvert sizing or adopt a newer guide solely by publication date.

## Hydraulic consequences

| Reference in [MRWA Part 5B](https://www.mainroads.wa.gov.au/technical-commercial/technical-library/road-traffic-engineering/guide-to-road-design/mrwa-supplement-to-austroads-guide-to-road-design-part-5b/) | Implication for the assessor |
|---|---|
| §§2.7.1 and 2.13 | Distinguish freeboard at an open drain from a criterion against a road component. Preserve the metric and named level. |
| §§3.1–3.2 | Record inlet and barrel details, survey, channel observations, road and headwall offsets, and downstream condition. A drainage-area proxy cannot establish them. |
| §§3.7.2 and 3.13 | Outlet velocity needs receiving material and protection evidence. Hydraulic capacity alone leaves the scour question open. |
| §3.7.5 | The pavement consideration depends on time at or above the top of subgrade and the event. A peak headwater can flag this review. It cannot establish the duration or the pavement design basis. |
| §3.10 | Retain the discharge derivation, cases, model, control regime, headwater, outlet results, assumptions and installation evidence as a reproducible crossing record. |
| §3.14 and §4 | End treatment, roadside safety and floodway performance are separate obligations. |

A tailwater elevation is an input boundary. Headwater is an upstream result.
Freeboard is the relevant component level minus headwater. Afflux compares
proposed and existing levels at the **same receptor** under matching cases.
It cannot be obtained by subtracting tailwater from headwater. Cover is a
geometric quantity. For exposure duration obtain an event time series and
the approved interpretation of continuity, interpolation and exceedance.

## Worked check of the existing optional Ryan adapter

I ran the synthetic [catalogue fixture](https://github.com/Chain-Frost/alignment-checker/blob/1d1d2322277c0392631a0c3b459c26ae57587a5b/tests/test_culvert_screen.py)
against foundation `1d1d232` in a combined checkout, using Linux CPython
3.14.11, ryan-crossings 27.1.1.1 and ryan-culverts 26.12.31.3.
These observed versions identify the experiment. No dependency pin was added.
[Screening method](https://github.com/Chain-Frost/alignment-checker/blob/1d1d2322277c0392631a0c3b459c26ae57587a5b/docs/CULVERT_SCREEN.md)
and [event matrix](https://github.com/Chain-Frost/alignment-checker/blob/1d1d2322277c0392631a0c3b459c26ae57587a5b/docs/CROSSING_CASES.md)
are pinned because these modules landed after the research branch diverged.

One circular pipe, length 40 m, invert levels 10.0 and 9.5 m, Manning n
0.013, overflow crest 12.0 m. The example edge at RL 11.75 m with 0.50 m
clearance and subgrade at RL 11.50 m with 0.25 m clearance both give
allowable headwater RL 11.25 m. Changing just the second event's subgrade
clearance to 0.40 m gives RL 11.10 m. These are invented test inputs.
No authority limit is encoded.

| Diameter (mm) | HW RL at 1 m³/s | HW RL at 2 m³/s | 2 m³/s margin against 11.25 m | Margin against 11.10 m | HW RL at 2 m³/s with raised tailwater |
|---:|---:|---:|---:|---:|---:|
| 900 | 10.924736 | 11.887495 | −0.637495 | −0.787495 | 12.644094 |
| 1200 | 10.766878 | 11.209767 | +0.040233 | −0.109767 | 11.744427 |
| 1500 | 10.692509 | 11.041682 | +0.208318 | +0.058318 | 11.530678 |

Tailwater is RL 9.9 m except in the last column, where it is RL 11.4 m.
Check unrounded results. At the base boundary 1200 and 1500 mm satisfy
both original events. Only 1500 mm meets the tighter case. With raised
tailwater no option obtains a pass. The 900 mm result reaches the crest
and remains **unverified** in the screen. It requires reviewed overflow
evidence. The other two fail. These results exercise the adapter under
changed assumptions. They do not validate the hydraulic solver against
HY-8 or a surveyed site.

Reproduce from the pinned foundation development checkout with
`python -m pytest -q tests/test_culvert_screen.py tests/test_crossing_cases.py`.
For the tabulated variations run this additional script from the repository root.

```python
from dataclasses import replace
from runpy import run_path

fixture = run_path("tests/test_culvert_screen.py")
high, sub = fixture["HIGH"], fixture["SUB"]
tight = replace(sub, ref=fixture["ref"]("sub2"), limit=0.40)
for event in (
    fixture["FLOW"],
    high,
    replace(high, requirements=(fixture["EDGE"], tight)),
    replace(high, tailwater_rl_m=11.4),
):
    rows = fixture["screen_culverts"](fixture["SITE"], (event,), fixture["OPTIONS"])
    for row in rows:
        result = row.events[0].result
        print(row.status.value, None if result is None else result.hydraulic_result.headwater_elevation)
```

## Adoption record

For a real project the remaining decision is to name the contract revision,
applicable road and asset scope, controlled authority sources, approved
Austroads edition and amendments, matched clauses, event and receptor
definitions, approved values, responsible engineer and departures. Retain
both the original conflicting reference and its resolution. Missing adoption
evidence leaves the corresponding obligation unverified. The public-source
comparison is complete. No authority confirmation is represented here.
