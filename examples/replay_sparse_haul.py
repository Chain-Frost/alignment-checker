"""Replay the reconstructed one-stage sparse haul diagnostic from PR #71."""

import argparse
import json
import platform
import shutil
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
from math import isfinite
from pathlib import Path
from time import perf_counter

from alignment_checker import allocation, materials, pricing
from alignment_checker.allocation import AllocationStatus, HaulAllocationRates, HaulAllocationResult, HaulArcRate
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.materials import (
    Capacity,
    HaulArc,
    HaulGraphRevision,
    HaulNode,
    HaulPlan,
    HaulStage,
    MaterialAccount,
    MaterialRef,
    MaterialState,
    NodeKind,
    NodeOperation,
)
from alignment_checker.pricing import FinancialBasis, Rounding, RoundingPolicy

_FULL_ARCS = 100_000
_MASS_T = 20
_ARC_LENGTH_M = 1
_RATE_AUD_PER_DRY_T_KM = 2
_MASS_TOL_T = 1e-9
_COST_TOL_AUD = 1e-9
_DISTANCE_TOL_M = 1e-9
_WORK_TOL_DRY_T_KM = 1e-9
_BACKEND_COST_TOL_AUD = 1e-8
_SOURCES = (
    "https://github.com/Chain-Frost/alignment-checker/pull/71",
    "https://github.com/Chain-Frost/alignment-checker/issues/14#issuecomment-8287736390",
    "https://github.com/Chain-Frost/alignment-checker/blob/b718ebce5ebd04ef3ff99a0554dd7489422f0ef5/docs/ALLOCATION.md",
)


def _ref(entity: str, revision: str = "1") -> RevisionRef:
    return RevisionRef("synthetic-sparse-haul", entity, revision)


def _node_id(index: int) -> str:
    return f"node-{index}"


def _arc_id(index: int) -> str:
    return f"arc-{index}"


def _fixture(arc_count: int, *, blocked: bool) -> tuple[HaulGraphRevision, HaulPlan, HaulAllocationRates]:
    scope = f"{arc_count}-{'blocked' if blocked else 'open'}"
    stage = _ref("stage", scope)
    evidence = _ref("reconstructed fixture evidence", scope)
    free = Capacity(None, evidence)
    nodes = (
        HaulNode(_node_id(0), NodeKind.EXCAVATION),
        *(HaulNode(_node_id(i), NodeKind.JUNCTION) for i in range(1, arc_count)),
        HaulNode(_node_id(arc_count), NodeKind.FILL),
    )
    arcs = tuple(
        HaulArc(
            stage,
            _arc_id(i),
            nodes[i].node_id,
            nodes[i + 1].node_id,
            _ARC_LENGTH_M,
            "synthetic ground path",
            evidence,
            RuleStatus.FAIL if blocked and i == arc_count // 2 else RuleStatus.PASS,
            free,
        )
        for i in range(arc_count)
    )
    operations = tuple(NodeOperation(stage, node.node_id, RuleStatus.PASS, free) for node in nodes)
    graph = HaulGraphRevision(_ref("graph", scope), _ref("synthetic local frame"), nodes, arcs, operations)
    material = MaterialRef(_ref("homogeneous dry material"), "suitable")
    accounts = (
        MaterialAccount(stage, nodes[0].node_id, material, MaterialState.LOOSE, evidence, production_t=_MASS_T),
        MaterialAccount(stage, nodes[-1].node_id, material, MaterialState.LOOSE, evidence, consumption_t=_MASS_T),
    )
    template = HaulPlan(
        _ref("plan", scope), _ref("scenario", scope), graph.revision, evidence, (HaulStage(stage),), accounts
    )
    financial = FinancialBasis("AUD", date(2027, 1, 1), "real", "synthetic", RoundingPolicy(2, Rounding.HALF_EVEN))
    rates = HaulAllocationRates(
        _ref("haul rates", scope),
        financial,
        tuple(HaulArcRate(arc.arc_id, _RATE_AUD_PER_DRY_T_KM, evidence) for arc in arcs),
        graph=graph.revision,
        stage=stage,
    )
    return graph, template, rates


@dataclass(frozen=True, slots=True)
class _Oracle:
    # Only one path exists. Its endpoints impose 20 dry t on every arc.
    # Derive this expectation from the published fixture, without solver or audit output.
    arc_count: int

    @property
    def distance_m(self) -> int:
        return self.arc_count

    @property
    def work_dry_t_km(self) -> float:
        return 20 * self.distance_m / 1000

    @property
    def cost_aud(self) -> float:
        return 2 * self.work_dry_t_km


def _measure(
    value: float | None, expected: float, tolerance: float, label: str, errors: list[str]
) -> dict[str, float | None]:
    valid = value is not None and isfinite(value)
    delta = abs(value - expected) if value is not None and valid else None
    if not valid:
        errors.append(f"{label}: missing or nonfinite evidence")
    elif delta is not None and delta > tolerance:
        errors.append(f"{label}: absolute difference {delta} exceeds {tolerance}")
    return {
        "observed": value if valid else None,
        "expected": expected,
        "absolute_delta": delta,
        "absolute_tolerance": tolerance,
    }


def _check_open(result: HaulAllocationResult, oracle: _Oracle, errors: list[str]) -> dict[str, object]:
    observations: dict[str, object] = {
        "cost_aud": _measure(result.cost, oracle.cost_aud, _COST_TOL_AUD, "Cost (AUD)", errors),
        "backend_objective_aud": _measure(
            result.solver_objective, oracle.cost_aud, _BACKEND_COST_TOL_AUD, "Backend objective (AUD)", errors
        ),
        "planned_flow_count": len(result.plan.flows) if result.plan is not None else None,
        "audit_leg_count": len(result.audit.legs) if result.audit is not None else None,
        "audit_balance_count": len(result.audit.balances) if result.audit is not None else None,
        "audit_status": result.audit.status if result.audit is not None else None,
    }
    plan, audit = result.plan, result.audit
    if plan is None or audit is None:
        errors.append("Missing fixed plan or materials audit")
        return observations
    if (
        audit.status is not RuleStatus.PASS
        or audit.findings
        or (audit.plan, audit.graph, audit.scenario) != (plan.revision, plan.graph, plan.scenario)
    ):
        errors.append("Missing clean materials audit on the returned plan, graph and scenario revisions")
    if len(plan.flows) != 1 or len(audit.legs) != 1:
        errors.append("Expected one planned flow and one audited leg")
    else:
        (flow,) = plan.flows
        (leg,) = audit.legs
        path = flow.path
        observations["path_arc_count"] = len(path) if path is not None else None
        if path is None or len(path) != oracle.arc_count or any(arc != _arc_id(i) for i, arc in enumerate(path)):
            errors.append("Expected every directed chain arc exactly once in route order")
        if (
            (flow.origin, flow.destination) != (_node_id(0), _node_id(oracle.arc_count))
            or leg.flow != flow
            or leg.status is not RuleStatus.PASS
        ):
            errors.append("Expected a passing audit of the matching end-to-end flow")
        flow_scope = (flow.stage, flow.material, flow.state)
        if any(flow_scope != (account.stage, account.material, account.state) for account in plan.accounts):
            errors.append("Flow stage, material or state does not match the terminal accounts")
        observations["mass_dry_t"] = _measure(flow.dry_mass_t, 20, _MASS_TOL_T, "Moved mass (dry t)", errors)
        observations["path_distance_m"] = _measure(
            leg.distance_m, oracle.distance_m, _DISTANCE_TOL_M, "Audited path distance (m)", errors
        )
        observations["work_dry_t_km"] = _measure(
            leg.dry_t_km, oracle.work_dry_t_km, _WORK_TOL_DRY_T_KM, "Audited haul work (dry t·km)", errors
        )
    balances = {balance.account.node_id: balance for balance in audit.balances}
    expected_nodes = (_node_id(0), _node_id(oracle.arc_count))
    if (
        len(audit.balances) != 2
        or set(balances) != set(expected_nodes)
        or {b.account for b in audit.balances} != set(plan.accounts)
    ):
        errors.append("Expected one mass balance at each terminal")
    else:
        observations["balance_residuals_dry_t"] = {
            node_id: _measure(
                balances[node_id].residual_t, 0, _MASS_TOL_T, f"Mass residual at {node_id} (dry t)", errors
            )
            for node_id in expected_nodes
        }
    return observations


def _run_case(oracle: _Oracle, *, blocked: bool) -> tuple[dict[str, object], dict[str, float]]:
    start = perf_counter()
    graph, template, rates = _fixture(oracle.arc_count, blocked=blocked)
    built = perf_counter()
    result = allocation.allocate_haul(graph, template, rates, tolerance_t=_MASS_TOL_T, tolerance_cost=_COST_TOL_AUD)
    solved = perf_counter()
    errors: list[str] = []
    closed = [arc.arc_id for arc in graph.arcs if arc.access is RuleStatus.FAIL]
    open_count = sum(arc.access is RuleStatus.PASS for arc in graph.arcs)
    observations: dict[str, object] = {
        "arc_count": len(graph.arcs),
        "node_count": len(graph.nodes),
        "rate_count": len(rates.arcs),
        "open_arc_count": open_count,
        "closed_arc_ids": closed,
        "stage_count": len(template.stages),
        "currency": result.rates.financial.currency,
        "allocation_status": result.status,
        "allocation_message": result.message,
        "highs_status": result.solver_status,
        "highs_message": result.solver_message,
    }
    if (
        len(graph.arcs) != oracle.arc_count
        or len(graph.nodes) != oracle.arc_count + 1
        or len(rates.arcs) != oracle.arc_count
        or open_count != oracle.arc_count - blocked
        or closed != ([_arc_id(oracle.arc_count // 2)] if blocked else [])
        or len(template.stages) != 1
    ):
        errors.append("Fixture graph, stage, arc access or rate counts do not match the reconstructed chain")
    if result.rates.financial.currency != "AUD" or result.rates != rates or result.requested_plan != template.revision:
        errors.append("Returned financial basis or requested plan revision does not match the fixture")
    expected_status = AllocationStatus.SOLVER_INFEASIBLE if blocked else AllocationStatus.AUDITED
    if result.status is not expected_status:
        errors.append(f"Expected {expected_status}, got {result.status}")
    expected_highs_status = 2 if blocked else 0
    if result.solver_status != expected_highs_status or not result.solver_message or not result.solver_message.strip():
        errors.append(f"Expected HiGHS status {expected_highs_status} and a termination message")
    if blocked:
        observations["plan_returned"] = result.plan is not None
        observations["audit_returned"] = result.audit is not None
        observations["cost_returned"] = result.cost is not None
        observations["backend_objective_returned"] = result.solver_objective is not None
        if any(value is not None for value in (result.plan, result.audit, result.cost, result.solver_objective)):
            errors.append("Infeasible closed chain returned a plan, audit or objective")
    else:
        plan = result.plan
        if plan is not None and (
            plan.revision != template.revision
            or plan.graph != graph.revision
            or plan.scenario != template.scenario
            or plan.stages != template.stages
            or plan.accounts != template.accounts
            or plan.transformations
        ):
            errors.append("Returned plan changed the fixed scenario, accounts or stage inputs")
        if plan is not None and plan.coverage != template.coverage:
            errors.append("Returned plan coverage does not match the fixture evidence")
        observations.update(_check_open(result, oracle, errors))
    return {"status": "fail" if errors else "pass", "errors": errors, "observed": observations}, {
        "fixture_wall_s": built - start,
        "allocation_and_audit_wall_s": solved - built,
    }


def _source_metadata() -> dict[str, object]:
    paths = [Path(module.__file__).absolute() for module in (allocation, materials, pricing) if module.__file__]
    metadata: dict[str, object] = {
        "module_sha256": {path.name: sha256(path.read_bytes()).hexdigest() for path in paths},
        "commit": None,
        "checkout_dirty": None,
    }
    git = shutil.which("git")
    if git is None or not paths:
        return metadata
    command = [git, "-C", str(paths[0].parent)]
    try:
        for name, arguments in {
            "tracked": ["ls-files", "--error-unmatch", "--", *(path.name for path in paths)],
            "commit": ["rev-parse", "HEAD"],
            "checkout_dirty": ["status", "--porcelain"],
        }.items():
            result = subprocess.run(  # noqa: S603
                [*command, *arguments], check=True, capture_output=True, text=True, timeout=10
            )
            if name != "tracked":
                metadata[name] = bool(result.stdout) if name == "checkout_dirty" else result.stdout.strip()
    except OSError, subprocess.SubprocessError:
        pass
    return metadata


def _performance(cases: dict[str, dict[str, float]]) -> dict[str, object]:
    if sys.platform != "linux":
        rss = {"status": "unsupported", "value": None, "unit": "KiB"}
    else:
        import resource

        rss = {"status": "observed", "value": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, "unit": "KiB"}
    return {"cases": cases, "process_peak_rss": rss}


def _package_version(name: str) -> str | None:
    try:
        return version(name)
    except PackageNotFoundError:
        return None


def main(argv: Sequence[str] | None = None) -> int:
    """Write a JSON receipt for the open and closed chain cases to stdout.

    Returns
    -------
    int
        Zero for two passing cases and one for failed or missing evidence.
        Invalid command-line arguments produce an argparse exit code of two.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--full", action="store_true", help="run both 100,000-arc cases")
    mode.add_argument("--arcs", type=int, help="run a smaller chain for both cases")
    args = parser.parse_args(argv)
    arc_count: int = _FULL_ARCS if args.full else args.arcs
    if not 3 <= arc_count <= _FULL_ARCS:
        parser.error(f"--arcs must be between 3 and {_FULL_ARCS}")
    oracle = _Oracle(arc_count)
    cases: dict[str, dict[str, object]] = {}
    timings: dict[str, dict[str, float]] = {}
    for name, blocked in (("open", False), ("blocked", True)):
        try:
            cases[name], timings[name] = _run_case(oracle, blocked=blocked)
        except (ArithmeticError, ImportError, OSError, RuntimeError, TypeError, ValueError) as exc:
            cases[name] = {"status": "fail", "errors": [f"{type(exc).__name__}: {exc}"]}
    passed = all(case["status"] == "pass" for case in cases.values())
    receipt = {
        "schema_version": 1,
        "provenance": "RECONSTRUCTED",
        "status": "pass" if passed else "fail",
        "sources": _SOURCES,
        "fixture": {
            "arcs_per_case": arc_count,
            "arc_length_m": _ARC_LENGTH_M,
            "prescribed_mass_dry_t": _MASS_T,
            "rate_aud_per_dry_t_km": _RATE_AUD_PER_DRY_T_KM,
            "closed_arc_zero_based_index": arc_count // 2,
        },
        "environment": {
            "python": {"implementation": platform.python_implementation(), "version": platform.python_version()},
            "platform": {"system": platform.system(), "release": platform.release(), "machine": platform.machine()},
            "dependencies": {name: _package_version(name) for name in ("alignment-checker", "numpy", "scipy")},
            "source": _source_metadata(),
            "runner_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
        },
        "cases": cases,
        "performance": _performance(timings),
    }
    print(json.dumps(receipt, indent=2, sort_keys=True, allow_nan=False))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
