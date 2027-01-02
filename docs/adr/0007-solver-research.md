# Research note: Classical computation (#25)

Status: Superseded by [ADR 0012](0012-independent-assessor.md) for search boundaries. Solver selection remains deferred. Evaluate graph search, sparse LP/QP/MILP, nonlinear optimisation, minimum-cost flow and Pareto search. Benchmark known small optima and realistic corridor instances. Consider GPU or compiled kernels only after profiling. Keep solver adapters optional and independently recheck every candidate. No implementation or stored data requires migration.
