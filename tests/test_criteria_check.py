"""Exercise criteria preflight against a synthetic project and invalid requests."""

import json
from pathlib import Path
from typing import cast

import pytest

from alignment_checker.criteria_check import main

_EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "criteria.toml"
_SCOPE = [
    "--subject",
    "axis",
    "--subject-revision",
    "1",
    "--scenario",
    "demo",
    "--scenario-revision",
    "1",
    "--asset",
    "road",
    "--case",
    "normal",
    "--stage",
    "concept",
]
_CONTEXT = [
    "--chainage-m",
    "120",
    "--design-speed-kmh",
    "80",
    "--height-m",
    "6",
    "--earthwork",
    "fill",
    "--side",
    "left",
    "--geology",
    "soil",
    "--zone",
    "floodplain",
    "--authority",
    "client",
]


def test_preflight_reports_limits_departure_and_weight(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Report each matching rule and the intersection of effective hard limits."""
    path = tmp_path / "criteria.toml"
    path.write_text(
        _EXAMPLE.read_text(encoding="utf-8")
        + """
[[departures]]
id = "approach-approval"
revision = "2"
target_id = "approach"
target_revision = "1"
authority = "client"
approval = "test-only"
rationale = "Synthetic control"
start = 2027-01-01
end = 2027-01-01
replacement = 0.06
[departures.scope]
subject_id = "axis"
subject_revision = "1"
scenario_id = "demo"
scenario_revision = "1"
stage = "concept"
case = "normal"
asset = "road"
""",
        encoding="utf-8",
    )
    required = ["--require-metric", "profile.grade.maximum", "--require-metric", "batter.fill.minimum"]
    assert main([str(path), *_SCOPE, "--as-of", "2027-01-01", *_CONTEXT, *required]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    report = cast(dict[str, object], json.loads(captured.out))
    assert set(report) == {"basis", "scope", "context", "as_of", "rules", "hard_bounds"}
    assert report["basis"] == {"project_id": "example-road", "entity_id": "criteria", "revision_id": "1"}
    assert report["as_of"] == "2027-01-01"
    rules = cast(list[dict[str, object]], report["rules"])
    assert [rule["rule_id"] for rule in rules] == ["downhill", "uphill", "approach", "preferred", "fill", "high-fill"]
    approach = rules[2]
    assert approach["direction"] == "maximum"
    assert approach["unit"] == "m/m"
    assert approach["original_limit"] == 0.05
    assert approach["effective_limit"] == 0.06
    assert approach["departure"] == {"project_id": "example-road", "entity_id": "approach-approval", "revision_id": "2"}
    assert rules[3]["weight"] == 100
    assert rules[5]["unit"] == "H:V"
    assert rules[5]["effective_limit"] == 4
    assert report["hard_bounds"] == {
        "profile.grade.maximum": {"unit": "m/m", "minimum": None, "maximum": 0.06},
        "profile.grade.minimum": {"unit": "m/m", "minimum": -0.06, "maximum": None},
        "batter.fill.minimum": {"unit": "H:V", "minimum": 4.0, "maximum": None},
    }


def test_preflight_handles_missing_context(capsys: pytest.CaptureFixture[str]) -> None:
    """Reject unknown applicability when a selector needs missing evidence."""
    assert main([str(_EXAMPLE), *_SCOPE, "--as-of", "2027-01-01"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    error = cast(dict[str, str], json.loads(captured.err))
    assert error["error"] == "invalid_criteria"
    assert "chainage_m" in error["message"]


def test_preflight_handles_file_io_error(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Describe inaccessible input without writing a partial report."""
    assert main([str(tmp_path / "missing.toml"), *_SCOPE, "--as-of", "2027-01-01", *_CONTEXT]) == 3
    captured = capsys.readouterr()
    assert captured.out == ""
    error = cast(dict[str, str], json.loads(captured.err))
    assert error["error"] == "input_io_error"


def test_preflight_requires_local_hard_metric(capsys: pytest.CaptureFixture[str]) -> None:
    """Reject a required metric whose rule is outside the chosen context."""
    assert (
        main([str(_EXAMPLE), *_SCOPE, "--as-of", "2027-01-01", *_CONTEXT, "--require-metric", "batter.cut.minimum"])
        == 2
    )
    captured = capsys.readouterr()
    assert captured.out == ""
    error = cast(dict[str, str], json.loads(captured.err))
    assert error["error"] == "invalid_criteria"
    assert "Missing required hard metric: batter.cut.minimum" in error["message"]


@pytest.mark.parametrize("value", ["20270101", "2027-02-29"])
def test_preflight_rejects_invalid_iso_date(value: str, capsys: pytest.CaptureFixture[str]) -> None:
    """Reject compact dates and impossible calendar dates during argument parsing."""
    with pytest.raises(SystemExit) as exc:
        main([str(_EXAMPLE), *_SCOPE, "--as-of", value, *_CONTEXT])
    assert exc.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    error = cast(dict[str, str], json.loads(captured.err))
    assert error["error"] == "invalid_arguments"
    assert "YYYY-MM-DD" in error["message"]
