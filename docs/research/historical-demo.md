# Original feasibility demonstration — recovery record

Historical conversation summary, not independently reproduced. Original artifact Alignment-Screening.html (created 2027-01-01 08:44 UTC) located in the owner's File Library. Both complete Python listings (corridor.py and checks.py) are embedded in its final section. Text extraction loses indentation; raw HTML bytes and original hash not yet recovered. Listings require faithful transcription and replay before acceptance.

Reported setup: 8 km nominal road, 15 offset alternatives, 1000 m circular radius, fixed tie-ins, heritage polygon, 15 vertical IPs, 240 m parabolas, maximum grade 3.5%, minimum K 40 m/%, crossing floor 2.5 m above ground, 12 m flat formation, 2.5H:1V slopes, 10 m stations and 0.5 m transverse spacing. These are synthetic assumptions, not approved standards.

| Alternative | Length km | Cut m³ | Fill m³ | Catchments km² | Floodplain m |
|---|---:|---:|---:|---|---:|
| S350 | 8.090 | 10718 | 15017 | 20 | 514 |
| N350 | 8.090 | 17101 | 27246 | 8 + 12 | 220 |

Reported ranking reversal near AUD 1990/m additional floodplain charge; halved sampling changed volumes by less than 0.27%; 75 JavaScript ranking comparisons reportedly agreed with Python. Full browser verification was unavailable. Do not use rounded quantities to infer an exact cost threshold.

Recovery acceptance: retrieve original HTML and generator, verify hashes and permissions, extract exact terrain and geometry inputs, reproduce all 15 candidates and sensitivity results. If originals cannot be recovered, label any replacement as a new reconstruction and retain this historical record separately. The newer 4 km control is not the same case.

## Recovered details

Original NumPy 2.3.5 / SciPy 1.17.0. Offset magnitudes 0, 250, 300, 350, 450, 600, 750, 900 m, both signs. IPs (0,0), (1200,0), (3000,offset), (6000,offset), (6900,0), (8000,0); direct route uses endpoints only. Gate at x=600 m. Heritage rectangle centred (4000,0), half widths 400 and 240 m. LP minimises absolute centreline residuals at 20 m intervals plus crossings. Rates: AUD 2200/m route, 18/m³ gross earthworks, 250000/channel and 25000/km²; variable floodplain charge. Reported base difference 585016 AUD, floodplain difference 294 m, switch 1989.85 AUD/m (rounded). Finer run reported approximately 1987 AUD/m. First daylight sampled to 65 m, reserve subtracts half station step, maximum sampled batter offset and 5 m access. No curvature correction or material/structure displacement.

Original checks: flat ground over 500 m with h=0, ±2.31, ±4 m; expected volume 500(12|h|+2.5h²). Mixed terrain z=0.1y gives 1200 m³ each cut and fill. Symmetric crest VIPs at 0,500,1000 m, levels 0,10,0 m; elevations at 0,380,500,620,1000 m are 0,7.6,8.8,7.6,0. Endpoints and heading zero at both ends; curvature bound 0.001/m. Refine to 5 m stations and 0.25 m transverse spacing. Historical results remain unverified until replay.
