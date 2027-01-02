"""Exercise the full plan, production profile, footprint, allocation and ranking path."""

from dataclasses import replace
from pathlib import Path

import pytest

from alignment_checker.contracts import RuleStatus
from examples.refine_8km import Observation, Trial, assess_plan, winners
from examples.verify_joint_8km import compare, read_study

_CAPTURE = Path(__file__).resolve().parents[1] / "docs/research/refine-8km-linux.json"


@pytest.fixture(scope="module")
def south() -> tuple[Trial, ...]:
    """Five profiles on one plan close to the actual heritage boundary."""
    return assess_plan(-304)


def test_two_mesh_joint_decision(south: tuple[Trial, ...]) -> None:
    """Check that a costed profile edit can change the decision at fixed plan."""
    assert {r.label for r in south} == {"original", "gross", "less-cut", "less-fill", "balance"}
    assert all(r.coarse.eligible and r.fine.eligible for r in south)
    assert len({r.revision for r in south}) == 5
    (best,) = winners(south, 1000)
    assert best.label == "balance"
    original = next(r for r in south if r.label == "original")
    assert best.fine.cost.haul_cents < original.fine.cost.haul_cents
    assert best.fine.cost.earth_cents > original.fine.cost.earth_cents
    assert best.fine.reserve_m >= 50 > best.fine.uniform_reserve_m
    assert best.fine.cost.drainage_cents == 75_000_000


def test_inconsistent_eligibility_cannot_win(south: tuple[Trial, ...]) -> None:
    """Keep a change of footprint outcome unresolved, even with a cheaper price."""
    (row,) = winners(south, 1000)
    altered = replace(row, coarse=replace(row.coarse, eligible=False, reserve_m=49))
    assert RuleStatus.UNVERIFIED in dict(altered.evidence().checks).values()
    assert not winners((altered,), 1000)
    assert not winners((altered,), 1000, upper=True)


def test_fine_and_upper_decisions_are_distinct(south: tuple[Trial, ...]) -> None:
    """Preserve ties and distinguish nominal from higher two-mesh valuation."""
    row = south[0]

    def trial(label: str, coarse: int, fine: int) -> Trial:
        def at(amount: int) -> Observation:
            return replace(row.fine, cost=replace(row.fine.cost, haul_cents=amount))

        return replace(row, label=label, coarse=at(coarse), fine=at(fine))

    a, b, c = trial("a", 120, 100), trial("b", 110, 110), trial("c", 120, 100)
    assert winners((a, b, c), 1000) == (a, c)
    assert winners((a, b, c), 1000, upper=True) == (b,)


def test_stored_reference_and_platform_identity(tmp_path: Path) -> None:
    """Reconstruct the grid and reject an accidental same-platform comparison."""
    study = read_study(_CAPTURE)
    assert study["adaptive"] == study["joint"]
    assert study["upper_adaptive"] == study["upper_joint"]
    assert study["adaptive_pairs"] == 100
    assert sum(point["status"] == "pass" for point in study["grid"].values()) == 462
    copy = tmp_path / "copy.json"
    copy.write_bytes(_CAPTURE.read_bytes())
    with pytest.raises(ValueError, match="Linux reference and Windows"):
        compare(_CAPTURE, copy, cross_platform=True)


@pytest.mark.parametrize(
    ("key", "replacement", "message"),
    [
        ("wet_m", "NaN", "Non-finite JSON"),
        ("reuse_m3", "1e999", "Invalid physical"),
        ("alignment_cents", "1", "analytic alignment"),
        ("platform", '""', "Missing study environment"),
    ],
)
def test_incomplete_study_fails_closed(tmp_path: Path, key: str, replacement: str, message: str) -> None:
    """Ensure malformed serialized measurements cannot survive an audit."""
    raw = _CAPTURE.read_text(encoding="utf-8")
    prefix, separator, tail = raw.partition(f'"{key}": ')
    assert separator
    damaged = tmp_path / "invalid.json"
    damaged.write_text(prefix + separator + replacement + tail[tail.index(",") :], encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        read_study(damaged)
