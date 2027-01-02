"""Smoke and diagnostic tests for the opt-in reconstructed research controls."""

import json
from collections.abc import Iterable, Iterator
from dataclasses import replace
from itertools import islice
from math import nan
from typing import TypedDict, cast

import pytest
from shapely import Polygon

from alignment_checker.contracts import RevisionRef
from alignment_checker.corridor import CorridorAssessment
from alignment_checker.horizontal import HorizontalAlignment
from alignment_checker.project import ProjectSnapshot
from alignment_checker.spatial import FramedPolygon
from alignment_checker.sweep import SweepBounds, SweepSection, bound_sweep
from alignment_checker.vertical import ParabolicCurve
from examples import research_benchmarks


class _Comparison(TypedDict):
    comparisons: int
    failures: int
    max_absolute_delta: float | None
    absolute_tolerance: float
    worst_case: int | None


class _Numerical(TypedDict):
    status: str
    cases_requested: int
    full_case_count: int
    seed: int | None
    comparisons: dict[str, _Comparison]
    error: str | None


class _Report(TypedDict):
    status: str
    provenance: str
    metadata: dict[str, object]
    numerical: dict[str, _Numerical]
    performance: dict[str, object]


def _read(capsys: pytest.CaptureFixture[str]) -> _Report:
    return cast("_Report", json.loads(capsys.readouterr().out))


@pytest.mark.parametrize(
    ("control", "cases", "metric_counts"),
    [
        ("tangent", 1_002, {"station_mismatches": 1_002, "strip_gap": 1, "strip_mismatches": 5}),
        ("vertical", 4, {"elevation": 4, "grade": 4}),
        ("prism", 4, {"gross_fill": 4, "gross_cut": 4, "sampled_footprint": 4}),
        ("allocation", 4, {"objective": 4}),
        ("criteria", 68, {"interval_mismatches": 68}),
        ("circle", 4, {"projection_station": 4, "signed_left_offset": 4}),
        ("translated-arc", 4, {"projection_station": 4, "signed_left_offset": 4}),
        ("transition", 4, {"east": 4, "north": 4}),
        ("raster", 4, {"plane_elevation": 4}),
        ("polygon", 4, {"contact_mismatches": 8}),
    ],
)
def test_report_has_complete_comparisons(
    control: str, cases: int, metric_counts: dict[str, int], capsys: pytest.CaptureFixture[str]
) -> None:
    """Run small prefixes, including a tangent whose last tile has two stations."""
    assert research_benchmarks.main(["--control", control, "--cases", str(cases)]) == 0
    report = _read(capsys)
    assert report["status"] == "pass"
    assert report["provenance"] == "RECONSTRUCTED"
    assert {"python", "platform", "dependencies", "source", "runner_sha256"} <= report["metadata"].keys()
    assert set(report["performance"]) == ({"tangent"} if control == "tangent" else set())
    result = report["numerical"][control]
    assert result["status"] == "pass"
    assert result["cases_requested"] == cases < result["full_case_count"]
    comparisons = result["comparisons"]
    assert {key: metric["comparisons"] for key, metric in comparisons.items()} == metric_counts
    for metric in comparisons.values():
        assert metric["failures"] == 0
        delta = metric["max_absolute_delta"]
        assert delta is not None
        assert 0 <= delta <= metric["absolute_tolerance"]


def test_nonfinite_result_invalidates_control(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Record a nonfinite engineering output as invalid JSON-safe evidence."""

    def bad_ordinates(_curve: ParabolicCurve, _station: float) -> tuple[float, float]:
        return nan, 0

    monkeypatch.setattr(ParabolicCurve, "ordinates_at", bad_ordinates)
    assert research_benchmarks.main(["--control", "vertical", "--cases", "1"]) == 1
    result = _read(capsys)["numerical"]["vertical"]
    assert result["status"] == "invalid"
    assert result["error"] is not None
    assert "invalid values" in result["error"]
    assert result["comparisons"]["elevation"]["max_absolute_delta"] is None


def test_finite_discrepancy_fails_and_records_worst_case(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Keep a finite regression and its case index in the report."""
    original = ParabolicCurve.ordinates_at

    def shifted(curve: ParabolicCurve, station: float) -> tuple[float, float]:
        elevation, grade = original(curve, station)
        return elevation + 0.125, grade

    monkeypatch.setattr(ParabolicCurve, "ordinates_at", shifted)
    assert research_benchmarks.main(["--control", "vertical", "--cases", "2"]) == 1
    result = _read(capsys)["numerical"]["vertical"]
    assert result["status"] == "fail"
    elevation = result["comparisons"]["elevation"]
    assert elevation["failures"] == 2
    assert elevation["max_absolute_delta"] == pytest.approx(0.125, rel=0, abs=1e-12)
    assert elevation["worst_case"] in (0, 1)


def test_missing_reach_is_invalid(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """Treat missing formation quantities as invalid evidence."""

    def incomplete(*_args: object, **_kwargs: object) -> CorridorAssessment:
        return CorridorAssessment((), None)

    monkeypatch.setattr(research_benchmarks, "assess_reach", incomplete)
    assert research_benchmarks.main(["--control", "prism", "--cases", "1"]) == 1
    result = _read(capsys)["numerical"]["prism"]
    assert result["status"] == "invalid"
    assert result["error"] is not None
    assert "no prism quantities" in result["error"]
    assert result["comparisons"]["sampled_footprint"]["comparisons"] == 0


def test_incomplete_comparison_count_is_invalid(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Reject partial criteria coverage even when all observed comparisons pass."""

    def incomplete(cases: Iterable[object], count: int) -> Iterator[object]:
        return islice(cases, count - 1)

    monkeypatch.setattr(research_benchmarks, "islice", incomplete)
    assert research_benchmarks.main(["--control", "criteria", "--cases", "4"]) == 1
    result = _read(capsys)["numerical"]["criteria"]
    assert result["status"] == "invalid"
    assert result["error"] == "interval_mismatches: expected 4 comparisons, recorded 3"
    assert result["comparisons"]["interval_mismatches"]["failures"] == 0


def test_shifted_strip_fails_even_with_zero_gap_and_exclusion_hit(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Check both sweep bounds against the analytic strip."""

    def shifted_bounds(
        project: ProjectSnapshot,
        plan: HorizontalAlignment,
        source: RevisionRef,
        start: SweepSection,
        end: SweepSection,
        *,
        area_gap_limit_m2: float,
        max_panels: int,
    ) -> SweepBounds:
        bounds = bound_sweep(
            project, plan, source, start, end, area_gap_limit_m2=area_gap_limit_m2, max_panels=max_panels
        )
        (panel,) = bounds.panels
        rectangle = Polygon(((start.s_m, 0.5), (end.s_m, 0.5), (end.s_m, 1.5), (start.s_m, 1.5)))
        shifted = FramedPolygon(panel.outer.ref, bounds.frame, rectangle)
        return replace(bounds, panels=(replace(panel, inner=shifted, outer=shifted),))

    monkeypatch.setattr(research_benchmarks, "bound_sweep", shifted_bounds)
    assert research_benchmarks.main(["--control", "tangent", "--cases", "4"]) == 1
    result = _read(capsys)["numerical"]["tangent"]
    assert result["status"] == "fail"
    assert result["comparisons"]["strip_mismatches"]["failures"] == 1
    assert result["comparisons"]["strip_mismatches"]["worst_case"] == 2
    assert result["comparisons"]["strip_gap"]["max_absolute_delta"] == 0


@pytest.mark.parametrize(
    "args",
    [
        ["--cases", "4"],
        ["--control", "tangent", "--cases", "1"],
        ["--control", "vertical", "--cases", "0"],
        ["--control", "criteria", "--cases", "22465"],
    ],
)
def test_reject_invalid_counts(args: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    """Reject empty controls and counts outside the predeclared input domain."""
    with pytest.raises(SystemExit) as error:
        research_benchmarks.main(args)
    assert error.value.code == 2
    assert capsys.readouterr().out == ""
