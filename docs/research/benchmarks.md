# Benchmark evidence register

Existing executable controls: from a Python 3.14 development installation, run `python -m pytest tests/test_corridor.py tests/test_costed_search.py tests/test_joint.py tests/test_allocation.py tests/test_sweep.py`. See also [4 km control](../CORRIDOR_CONTROL.md). Commands not rerun during this consolidation pass.

Historical additional sweeps (reported, scripts not yet recovered):
- [Gate D](https://github.com/Chain-Frost/alignment-checker/issues/14#issuecomment-8285282518): 22,464 criteria comparisons; seed 702, 10,000 vertical polynomial cases, max error 1.14e-13 m; seeds 51/601 horizontal inverse and transition controls; seed 73 raster plane and polygon checks.
- [Prism and XML](https://github.com/Chain-Frost/alignment-checker/issues/14#issuecomment-8286563969): seed 83, 1,500 heights in [0.01,1.99] m; 10h(4+2h) m³ and 10(4+4h) m²; reported maximum errors 1.14e-13 in respective units.
- [100,000 stations](https://github.com/Chain-Frost/alignment-checker/issues/14#issuecomment-8287097651): 99,999 m tangent, one metre spacing, exact scalar/batch/partition equality; reported 0.340 s cold, 0.425 s repeat, 0.447 s scalar, 0.605 s tiled, 81,468 KiB peak RSS. Not a runtime acceptance limit.
- [Allocation](https://github.com/Chain-Frost/alignment-checker/issues/14#issuecomment-8287736390): seed 15, 200 cases, reported zero objective discrepancy against endpoint enumeration.
- [Joint refinement](https://github.com/Chain-Frost/alignment-checker/issues/13#issuecomment-8287723885): boundary refinement changes winner; retain unresolved competitive candidates.

Remaining: recover or implement opt-in scripts for each sweep, pin versions and expected results, execute independently on Windows/Linux. Preserve discrepancies; do not silently replace historical values.
