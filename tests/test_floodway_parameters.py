"""Synthetic floodway controls for user inputs and exact external evidence."""

from dataclasses import replace
from datetime import date
from math import inf, nextafter
from pathlib import Path

import pytest
from corridor_control import ref, round_trip

from alignment_checker.contracts import RuleStatus
from alignment_checker.floodway_parameters import (
    FloodwayDesign,
    FloodwayResult,
    FloodwayReview,
    assess_floodway,
    load_floodway_parameters,
    loads_floodway_parameters,
)

EXAMPLE = Path(__file__).parents[1] / "examples" / "floodway.toml"
OPTION = load_floodway_parameters(EXAMPLE)
GEOMETRY = round_trip().geometry
DESIGN = FloodwayDesign(OPTION, GEOMETRY, ref("formation"), ref("survey"), ref("scenario"), "opening", ref("model"))
DAY = date(2027, 1, 1)
SERVICE = FloodwayResult(DESIGN, OPTION.events[0].ref, ref("dry"), 0, afflux_m=-0.1)
MAJOR = FloodwayResult(DESIGN, OPTION.events[1].ref, ref("wet"), 0.25, 1.5, 0.3, 2, 0.15)


def _review(*records: FloodwayResult) -> tuple[FloodwayReview, ...]:
    return tuple(FloodwayReview(ref(f"approval-{i}"), record) for i, record in enumerate(records))


def test_event_inventory() -> None:
    """Require both events and accept exact inclusive limits, including zero overtopping."""
    results = (SERVICE, MAJOR)
    report = assess_floodway(GEOMETRY, DESIGN, DAY, results=results, reviews=_review(*results))
    assert report.status is RuleStatus.PASS
    assert all(item.effective.margins == (0, 0) for item in report.reports[1].results)
    assert OPTION.end_m - OPTION.start_m == 30
    assert OPTION.events[1].flow_m3_s == 30
    assert OPTION.crest_width_m == 8
    for partial in ((), (SERVICE,), (MAJOR,)):
        assert (
            assess_floodway(GEOMETRY, DESIGN, DAY, results=partial, reviews=_review(*partial)).status
            is RuleStatus.UNVERIFIED
        )


def test_review_binding() -> None:
    """Changed values need fresh review and missing metrics stay unresolved."""
    changed = replace(MAJOR, depth_m=nextafter(0.25, inf))
    result = assess_floodway(GEOMETRY, DESIGN, DAY, results=(SERVICE, changed), reviews=_review(SERVICE, MAJOR))
    assert result.status is RuleStatus.UNVERIFIED
    assert result.reports[1].results[0].observation is None
    assert (
        assess_floodway(GEOMETRY, DESIGN, DAY, results=(changed,), reviews=_review(changed)).status is RuleStatus.FAIL
    )
    missing = replace(MAJOR, depth_velocity_m2_s=None)
    result = assess_floodway(GEOMETRY, DESIGN, DAY, results=(SERVICE, missing), reviews=_review(SERVICE, missing))
    assert result.status is RuleStatus.UNVERIFIED


def test_stale_design() -> None:
    """An old model cannot support changed terrain, event, crest or profile inputs."""
    for current in (
        replace(DESIGN, terrain=ref("new")),
        replace(DESIGN, option=replace(OPTION, crest_rl_m=12)),
        replace(DESIGN, option=replace(OPTION, events=(replace(OPTION.events[0], flow_m3_s=9),))),
    ):
        with pytest.raises(ValueError, match="stale"):
            assess_floodway(GEOMETRY, current, DAY, results=(SERVICE,), reviews=_review(SERVICE))
    profile = GEOMETRY.profile
    changed = replace(GEOMETRY, profile=replace(profile, elements=(replace(profile.elements[0], z_start_m=30),)))
    with pytest.raises(ValueError, match="candidate"):
        assess_floodway(changed, DESIGN, DAY, results=(SERVICE,), reviews=_review(SERVICE))
    with pytest.raises(ValueError, match="Duplicate"):
        assess_floodway(GEOMETRY, DESIGN, DAY, results=(MAJOR, MAJOR), reviews=())
    with pytest.raises(ValueError, match="Duplicate"):
        assess_floodway(GEOMETRY, DESIGN, DAY, results=(MAJOR,), reviews=_review(MAJOR, MAJOR))


@pytest.mark.parametrize(
    ("before", "after", "message"),
    [
        ("schema = 1", "schema = true", "schema"),
        ("max_depth_m = 0\n", "max_depth_mm = 0\n", "missing"),
        ("roughness = 0.015", "roughness = nan", "finite"),
        ("crest_width_m = 8", "crest_width_m = -1", "positive"),
        ("end_m = 65", "end_m = 35", "station"),
        ("max_velocity_m_s = 1.5", "max_velocity_m_s = -1", "maximum"),
        ('id = "major"', 'id = "service"', "Duplicate"),
        ('approval = "fixture"', "", "approved"),
        ("max_afflux_m = 0.15", "unknown = 0.15", "unknown"),
    ],
)
def test_invalid_file(before: str, after: str, message: str) -> None:
    """Reject invalid TOML before relying on any proposed design."""
    with pytest.raises(ValueError, match=message):
        loads_floodway_parameters(EXAMPLE.read_text(encoding="utf-8").replace(before, after))
