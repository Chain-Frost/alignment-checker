"""Check independent cost, eligibility, search and integrated 8 km controls."""

import json
from collections.abc import Callable
from dataclasses import replace
from math import inf, nan
from pathlib import Path
from typing import TypedDict, cast
from unittest.mock import patch

import pytest

from alignment_checker.assessment import Scan, Stop
from examples import benchmark_decisions
from examples.benchmark_8km import audit
from examples.benchmark_decisions import Bill, Candidate, compare_grid, rankings, search, verify_prices
from examples.benchmark_geometry import build_route
from examples.compare_engine_receipts import REFERENCE, compare, read_receipt, verify_pair
from examples.replay_historical_8km import ARCHIVE, verify_archive


class _Original(TypedDict):
    name: str
    offset: int
    length: float
    cut: int
    fill: int
    crossings: list[dict[str, float]]
    wet: float
    reserve: float


@pytest.fixture(scope="module")
def original() -> tuple[Candidate, ...]:
    """Use published observations with fresh plans to isolate ledger and scan behaviour."""
    verify_archive()
    records = cast(list[_Original], json.loads((ARCHIVE / "original-options.json").read_bytes()))
    return tuple(
        Candidate(
            build_route(r["offset"]).geometry.plan,
            Bill(
                r["name"],
                "test-published",
                r["length"],
                r["cut"],
                r["fill"],
                tuple(c["area"] for c in r["crossings"]),
                r["wet"],
                r["reserve"],
            ),
            True,
        )
        for r in records
    )


def test_original_ledger_and_prices(original: tuple[Candidate, ...]) -> None:
    """Reconcile all intercepts, slopes and masks and both historical winners."""
    bills = tuple(r.bill for r in original)
    verify_prices(bills)
    assert rankings(bills)["break_even_aud_per_m"] == pytest.approx(585016 / 294, abs=1e-10, rel=0)
    assert compare_grid(bills, bills) == {"settings": 696681, "changed_buffers": 0, "changed_winner_sets": 0}
    altered = (*bills[:4], replace(bills[4], reserve_m=49.99), *bills[5:])
    assert compare_grid(bills, altered)["changed_winner_sets"] > 0
    with pytest.raises(ValueError, match="clearance discrepancy"):
        verify_prices(altered)
    with pytest.raises(ValueError, match="Incomplete"):
        verify_prices(bills[1:])


def test_stopping_and_incumbent(original: tuple[Candidate, ...]) -> None:
    """Separate an empty capped scan, early incumbent and complete best."""
    first, six, seven, finish = search(original, 1000, (5, 6, 7, 15))
    assert first["best"] == []
    assert first["stop"] == "capped"
    assert six["best"] == ["N350"]
    assert seven["best"] == ["S350"]
    assert seven["stop"] == "capped"
    assert finish["eligible"] == 10
    assert finish["stop"] == "complete"
    assert finish["best"] == ["S350"]
    assert finish["cost_cents"] == 1952428400
    reverse = search(original[::-1], 4000, (15,))[0]
    assert reverse["best"] == ["N350"]
    assert reverse["cost_cents"] == 2047530000


def test_hard_boundary_and_tie(original: tuple[Candidate, ...]) -> None:
    """A one-cent advantage cannot override the reserve or profile gate."""
    s, n = original[4], original[10]
    boundary = replace(s, bill=replace(s.bill, reserve_m=50.0))
    same = replace(n, bill=replace(boundary.bill, name="N350"))
    assert set(cast(list[str], search((boundary, same), 1000, (2,))[0]["best"])) == {"S350", "N350"}
    cheap = replace(boundary, bill=replace(boundary.bill, wet_m=boundary.bill.wet_m - 0.00001))
    assert cheap.bill.price_cents(1000) == same.bill.price_cents(1000) - 1
    for bad in (replace(cheap, design_ok=False), replace(cheap, bill=replace(cheap.bill, reserve_m=49.999))):
        assert search((bad, same), 1000, (2,))[0]["best"] == ["N350"]
    with pytest.raises(ValueError, match="Repeated plan"):
        search((boundary, replace(same, plan=boundary.plan)), 1000, (1,))


@pytest.mark.parametrize("fault", ["stop", "order", "assessments"])
def test_drop_or_premature_stop_is_detected(original: tuple[Candidate, ...], fault: str) -> None:
    """Inject an incomplete production response into a full-budget audit."""
    real = benchmark_decisions.screen_routes

    def incomplete(*args: object, **kwargs: object) -> Scan:
        baseline = cast(Callable[..., Scan], real)(*args, **kwargs)
        if fault == "stop":
            return replace(baseline, stop=Stop.CAPPED)
        if fault == "order":
            return replace(baseline, order=())
        return replace(baseline, evaluated=(), frontier=())

    with patch.object(benchmark_decisions, "screen_routes", side_effect=incomplete):
        with pytest.raises(ArithmeticError, match="inventory"):
            search((original[4],), 1000, (1,))


def test_billing_rejects_missing_evidence(original: tuple[Candidate, ...]) -> None:
    """Reject missing or nonphysical measures and mixed valuation bases."""
    bill = original[4].bill
    for invalid in ((), (0.0,), (inf,)):
        with pytest.raises(ValueError, match="upstream"):
            replace(bill, areas_km2=invalid)
    with pytest.raises(ValueError, match="measured quantity"):
        replace(bill, cut_m3=nan)
    with pytest.raises(ValueError, match="one basis"):
        rankings((bill, replace(original[10].bill, basis="another-mesh")))


def test_integrated_north_replay() -> None:
    """Run a complete two-stream assessment on the production kernels."""
    row = audit(350, 10)
    assert row.bill.published().cut_m3 == 17101
    assert row.bill.published().fill_m3 == 27246
    assert row.bill.areas_km2 == (8.0, 12.0)
    assert row.bill.wet_m == pytest.approx(220, rel=0, abs=1e-8)
    assert row.candidate().design_ok
    assert row.bill.published().price_cents(4000) == 2047530000
    assert json.loads(json.dumps(row.report(), allow_nan=False))["eligible_50m"]
    with pytest.raises(ValueError, match="study mesh"):
        audit(350, 8)


def test_receipt_acceptance() -> None:
    """Allow timing and arithmetic noise while retaining exact discrete decisions."""
    reference = {"elapsed_s": 1.0, "rows": [{"cut_m3": 8.0, "cents": 500}]}
    compare(reference, {"elapsed_s": 2.0, "rows": [{"cut_m3": 8.0000001, "cents": 500}]})
    for key, value in (("cut_m3", 8.00001), ("cents", 501), ("cents", 500.0)):
        with pytest.raises(ValueError, match=key):
            compare(reference, {"elapsed_s": 1.0, "rows": [{"cut_m3": 8.0, "cents": 500, key: value}]})
    with pytest.raises(ValueError, match="fields"):
        compare(reference, {"elapsed_s": 1.0})
    with pytest.raises(ValueError, match="shorter"):
        compare(reference, {"elapsed_s": 1.0, "rows": []})


@pytest.mark.parametrize("payload", ["null", "{}", '{"schema":"synthetic-8km-v1"}'])
def test_require_complete_receipt(tmp_path: Path, payload: str) -> None:
    """Identical incomplete JSON documents cannot substantiate a replay."""
    file = tmp_path / "incomplete.json"
    file.write_text(payload, encoding="utf-8")
    with pytest.raises(ValueError, match="receipt"):
        read_receipt(file)


def test_historical_control_and_revision_checks(tmp_path: Path) -> None:
    """Catch stale platform sources and independently check the fine price anchor."""
    verify_pair(REFERENCE, REFERENCE.with_name("engine-8km-windows.json"), same_source=True)
    row = read_receipt(REFERENCE)
    with pytest.raises(ValueError, match="independent replay"):
        verify_pair(REFERENCE, REFERENCE)
    other = tmp_path / "result.json"
    row["sources_sha256_lf"] = {"src/alignment_checker": "0" * 64}
    other.write_text(json.dumps(row), encoding="utf-8")
    verify_pair(REFERENCE, other)
    with pytest.raises(ValueError, match="different sources"):
        verify_pair(REFERENCE, other, same_source=True)
    changed = other.read_text(encoding="utf-8").replace("2047438200", "2047438201")
    other.write_text(changed, encoding="utf-8")
    with pytest.raises(ValueError, match="Historical ranking"):
        read_receipt(other)
