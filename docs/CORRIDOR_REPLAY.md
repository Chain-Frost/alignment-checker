# VER-03 · Two crossings and one measured haul item

From a Python 3.14 development install with culvert and GIS extras run
`python -m pytest -q tests/test_corridor_replay.py`. All inputs are synthetic.
The two known flows are stipulated independently at 1.25 m³/s with tailwater
RL 9.9 m local Z. This exercise makes no catchment-transfer assumption.
The catalogue solver recomputes each headwater after each eligible profile
change. These are screening outputs without a native comparison.

## Independent control

On the 100 m road, the first 25 m are level at H. The next 50 m rise by
(s − 25)² / 6400 m. The final grade rises at 1/64 from H + 25/64 m.
The maximum fill over RL 10 m is H + 50/64 − 10 m. The fixture requires
3H:1V from 1.98 m fill. Elsewhere 2H:1V is sufficient. The platform extends
2 m on each side. Each toe lies 2 + 2 × fill metres from the axis.

| H (m) | End fill (m) | Governing outcome |
| --- | --- | --- |
| 10.75 | 1.53125 | Both catalogue options fail at 50 m |
| 11.1875 | 1.96875 | Both crossings admit a priced option |
| 11.21875 | 2 | Hard batter failure before pricing |

At the middle profile the subgrade RLs at stations 50 and 85 m are
11.28515625 and 11.734375 m. Normal lengths are 9.140625 and 10.9375 m.
The pipe headwater RLs observed with ryan-culverts 26.12.31.3 are about
10.97584 and 10.97685 m. Both subgrade clearances exceed the synthetic
0.25 m requirement. The installation amounts are AUD 1,414.06 and 1,593.75.

One separately measured rock fill item covers stations 0–4 m and offsets
0–2 m. Above competent ground it requires 8 × 1.1875 = 9.5 compacted m³.
At 0.75 dry t/m³ and 5 km, this is 35.625 dry t·km. The rate of AUD 2 per
dry t·km adds AUD 71.25. The expected **partial** comparison is AUD 3,079.06.
It excludes all remaining works. Mass and allocation checks use the synthetic
EW-07 absolute controls of 1e-9 t and 1e-9 AUD. Volumes and listed totals
are checked exactly. Reversing the unbounded group must preserve every
decision and the winner. No external engineering limits are implied.

## Related controls

- [Joint local edits](JOINT_LOCAL.md) rebind stations after a plan edit.
  This replay keeps the plan fixed and exercises a composite profile.
- [Formation selection](FORMATION_SEARCH.md) compares approved alternatives.
- [Survey comparison](SURVEY_CONVERGENCE.md) retains both incident levels.
- [Culvert reassessment](PROFILE_CULVERTS.md) records geometry limits.
- [Geological haul](GEOLOGICAL_HAUL.md) covers audited material charges.
- [Candidate reduction](CANDIDATE_REDUCTION.md) checks certified exclusions.

Keep representative survey, 12d, HY-8 and TUFLOW checks separate under
#14 and #129. The 8 km research study and section viewer have separate owners.
