"""Guard the reconstructed browser matrix and failure reporting without Chromium."""

from pathlib import Path

import pytest

from examples import replay_browser_rankings as browser_replay


def test_expected_winners_and_buffer_filter() -> None:
    """Archived rates switch the winning side, and a wider buffer removes options."""
    browser_replay.verify_archive()
    routes = browser_replay._archived_routes()  # pyright: ignore[reportPrivateUsage]
    results = [
        browser_replay._python_ranking(routes, scenario)  # pyright: ignore[reportPrivateUsage]
        for scenario in browser_replay._SCENARIOS  # pyright: ignore[reportPrivateUsage]
    ]
    assert len(routes) == 15
    assert [result["winner"] for result in results] == ["S350", "S350", "N350", "S600", "N750"]
    assert [sum(row["eligible"] for row in result["ranks"]) for result in results] == [10, 10, 10, 6, 4]
    assert results[0]["north_south_displayed_break_even"] == "A$1,990/m"
    assert (
        next(row for row in results[0]["ranks"] if row["route"] == "Direct")["displayed_cost_aud_millions"]
        == "Excluded"
    )


def test_unsupported_browser_stops_before_loading_archive(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """An unrecognised version response fails before executing archived JavaScript."""
    browser = tmp_path / "browser"
    calls: list[tuple[Path, tuple[str, ...]]] = []

    def run(executable: Path, *arguments: str) -> str:
        calls.append((executable, arguments))
        return "Mozilla Firefox 154.0.1"

    monkeypatch.setattr(browser_replay, "_run_browser", run)
    with pytest.raises(RuntimeError, match="Unsupported Chromium version response"):
        browser_replay.replay(browser)
    assert calls == [(browser, ("--version",))]


def test_mismatched_ranking_fails_and_retains_comparison(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The receipt preserves both values and counts changed rows as mismatches."""
    routes = browser_replay._archived_routes()  # pyright: ignore[reportPrivateUsage]
    rankings = [
        browser_replay._python_ranking(routes, scenario)  # pyright: ignore[reportPrivateUsage]
        for scenario in browser_replay._SCENARIOS  # pyright: ignore[reportPrivateUsage]
    ]
    rankings[0]["ranks"][0]["displayed_cost_aud_millions"] = "19.999"

    def capture(*_arguments: object) -> tuple[str, str, object]:
        return "fixture browser", "fixture", rankings

    monkeypatch.setattr(browser_replay, "_browser_rankings", capture)

    report = browser_replay.replay(tmp_path / "browser")

    assert report["all_fields_match"] is False
    assert report["compared_rows"] == 75
    assert report["matched_rows"] == 74
    assert "19.999" in str(report["cases"])
