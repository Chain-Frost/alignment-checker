"""Validate the reconstructed sparse haul receipt with bounded fixtures."""

import json
from dataclasses import replace
from math import nan
from typing import TypedDict, cast

import pytest

from alignment_checker.allocation import HaulAllocationRates, HaulAllocationResult, allocate_haul
from alignment_checker.materials import HaulGraphRevision, HaulPlan, MaterialState
from examples import replay_sparse_haul


class _Case(TypedDict):
    status: str
    observed: dict[str, object]
    errors: list[str]


class _Receipt(TypedDict):
    provenance: str
    status: str
    cases: dict[str, _Case]


def _read(capsys: pytest.CaptureFixture[str]) -> _Receipt:
    return cast("_Receipt", json.loads(capsys.readouterr().out))


def test_three_arc_chain_and_internal_closure(capsys: pytest.CaptureFixture[str]) -> None:
    """Compare both production outcomes to the small chain's analytic result."""
    assert replay_sparse_haul.main(["--arcs", "3"]) == 0
    receipt = _read(capsys)
    assert receipt["status"] == "pass"
    assert receipt["provenance"] == "RECONSTRUCTED"
    opened = receipt["cases"]["open"]["observed"]
    assert (opened["arc_count"], opened["node_count"], opened["path_arc_count"], opened["planned_flow_count"]) == (
        3,
        4,
        3,
        1,
    )
    assert opened["cost_aud"] == {
        "observed": 0.12,
        "expected": 0.12,
        "absolute_delta": 0,
        "absolute_tolerance": 1e-9,
    }
    assert opened["work_dry_t_km"] == {
        "observed": 0.06,
        "expected": 0.06,
        "absolute_delta": 0,
        "absolute_tolerance": 1e-9,
    }
    assert opened["highs_status"] == 0
    blocked = receipt["cases"]["blocked"]["observed"]
    assert blocked["closed_arc_ids"] == ["arc-1"]
    assert blocked["allocation_status"] == "solver_infeasible"
    assert blocked["highs_status"] == 2
    assert blocked["plan_returned"] is False


@pytest.mark.parametrize(
    ("defect", "message"),
    [
        ("missing plan", "Missing fixed plan"),
        ("missing leg", "Expected one planned flow and one audited leg"),
        ("missing balances", "Expected one mass balance at each terminal"),
        ("hidden imbalance", "Mass residual at node-0"),
        ("wrong units", "Audited haul work"),
        ("wrong route order", "Expected every directed chain arc"),
        ("wrong material state", "Flow stage, material or state does not match the terminal accounts"),
        ("wrong material revision", "Flow stage, material or state does not match the terminal accounts"),
        ("missing plan coverage", "Returned plan coverage does not match the fixture evidence"),
        ("wrong plan coverage", "Returned plan coverage does not match the fixture evidence"),
        ("nonfinite objective", "Backend objective (AUD): missing or nonfinite evidence"),
        ("missing solver proof", "Expected HiGHS status 0 and a termination message"),
        ("missing blocked termination", "Expected HiGHS status 2 and a termination message"),
    ],
)
def test_bad_evidence_fails_cli(
    defect: str, message: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Reject bad evidence even when the production allocation status appears valid."""

    def damaged_result(
        graph: HaulGraphRevision,
        template: HaulPlan,
        rates: HaulAllocationRates,
        *,
        tolerance_t: float,
        tolerance_cost: float,
    ) -> HaulAllocationResult:
        result = allocate_haul(graph, template, rates, tolerance_t=tolerance_t, tolerance_cost=tolerance_cost)
        if result.solver_status == 2 and defect == "missing blocked termination":
            return replace(result, solver_status=None)
        if result.solver_status != 0:
            return result
        assert result.plan is not None
        assert result.audit is not None
        if defect == "missing plan":
            return replace(result, plan=None)
        if defect == "missing leg":
            return replace(result, audit=replace(result.audit, legs=()))
        if defect == "missing balances":
            return replace(result, audit=replace(result.audit, balances=()))
        if defect == "hidden imbalance":
            initial, final = result.audit.balances
            return replace(result, audit=replace(result.audit, balances=(replace(initial, residual_t=0.01), final)))
        if defect == "wrong units":
            (leg,) = result.audit.legs
            return replace(result, audit=replace(result.audit, legs=(replace(leg, dry_t_km=60),)))
        if defect == "wrong route order":
            (flow,) = result.plan.flows
            assert flow.path is not None
            return replace(result, plan=replace(result.plan, flows=(replace(flow, path=flow.path[::-1]),)))
        if defect in ("wrong material state", "wrong material revision"):
            (flow,) = result.plan.flows
            (leg,) = result.audit.legs
            if defect == "wrong material state":
                changed_flow = replace(flow, state=MaterialState.COMPACTED)
            else:
                changed_revision = replace(flow.material.revision, revision_id="different-revision")
                changed_flow = replace(flow, material=replace(flow.material, revision=changed_revision))
            return replace(
                result,
                plan=replace(result.plan, flows=(changed_flow,)),
                audit=replace(result.audit, legs=(replace(leg, flow=changed_flow),)),
            )
        if defect == "missing plan coverage":
            return replace(result, plan=replace(result.plan, coverage=None))
        if defect == "wrong plan coverage":
            assert result.plan.coverage is not None
            changed_coverage = replace(result.plan.coverage, revision_id="different-revision")
            return replace(result, plan=replace(result.plan, coverage=changed_coverage))
        if defect == "nonfinite objective":
            return replace(result, solver_objective=nan)
        if defect == "missing solver proof":
            return replace(result, solver_message=None)
        return result

    monkeypatch.setattr(replay_sparse_haul.allocation, "allocate_haul", damaged_result)
    assert replay_sparse_haul.main(["--arcs", "3"]) == 1
    receipt = _read(capsys)
    assert receipt["status"] == "fail"
    case = receipt["cases"]["blocked" if defect == "missing blocked termination" else "open"]
    assert any(message in error for error in case["errors"])


@pytest.mark.parametrize("args", [[], ["--arcs", "2"], ["--arcs", "100001"], ["--full", "--arcs", "3"]])
def test_size_is_explicit_and_bounded(args: list[str]) -> None:
    """Require an explicit fixture size and keep the full run opt-in."""
    with pytest.raises(SystemExit) as exc:
        replay_sparse_haul.main(args)
    assert exc.value.code == 2
