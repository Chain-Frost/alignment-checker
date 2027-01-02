"""Independent completeness, obstruction, reference and overflow tests."""

from dataclasses import replace
from fractions import Fraction

import pytest
from corridor_control import ref
from test_culvert_screen import EDGE, FLOW, HIGH, OPTIONS, SITE

from alignment_checker.contracts import RuleStatus
from alignment_checker.criteria import Bound
from alignment_checker.crossing_cases import (
    HydraulicReview,
    ModelCase,
    ModelObservation,
    PairedLevels,
    RequiredCase,
    assess_cases,
)
from alignment_checker.formation import Coverage

SMALL = RequiredCase(FLOW.event, FLOW.case, FLOW.requirements)
LARGE = RequiredCase(HIGH.event, HIGH.case, HIGH.requirements)
AFFLUX = replace(EDGE, ref=ref("afflux"), metric="afflux", direction=Bound.MAXIMUM, limit=0.125)
ROAD = replace(AFFLUX, ref=ref("road-limit"), metric="roadway_discharge", unit="m3/s", limit=0.25)
PAIR = PairedLevels(ref("house"), ref("existing"), 10, 10.125)
BLOCK = replace(
    LARGE,
    obstruction=ref("blocked-inlet"),
    afflux=AFFLUX,
    receptor=PAIR.receptor,
    baseline_model=PAIR.baseline_model,
    roadway_flow=ROAD,
)
OBS = ModelObservation(
    SITE,
    OPTIONS[1],
    HIGH,
    BLOCK.obstruction,
    ref("run"),
    ref("output"),
    True,
    True,
    Coverage.COMPLETE,
    SITE.datum,
    11,
    0,
    PAIR,
)


def reviewed(obs: ModelObservation) -> ModelCase:
    """Represent an independent approval of this exact fixture."""
    return ModelCase(obs, HydraulicReview(ref("review"), obs))


MODEL = reviewed(OBS)


def test_inventory() -> None:
    """The manifest controls independent of row order or submitted evidence."""
    assert assess_cases(SITE, OPTIONS[1], (SMALL, LARGE), (HIGH, FLOW)).status is RuleStatus.PASS
    partial = assess_cases(SITE, OPTIONS[1], (SMALL, LARGE), (FLOW,))
    assert partial.status is RuleStatus.UNVERIFIED
    assert partial.rows[1].issues == ("MISSING_FLOW",)
    assert assess_cases(SITE, OPTIONS[0], (SMALL, LARGE), (HIGH,)).status is RuleStatus.FAIL
    for rows in ((SMALL, SMALL), (LARGE,)):
        with pytest.raises(ValueError, match="Duplicate"):
            assess_cases(SITE, OPTIONS[1], rows, (FLOW,))
    with pytest.raises(ValueError, match="mandatory"):
        assess_cases(SITE, OPTIONS[1], (SMALL,), (replace(FLOW, requirements=(EDGE,)),))


def test_matched_blockage_pair() -> None:
    """A conventional unblocked solver call cannot clear the obstruction case."""
    for models in ((), (replace(MODEL, review=None),), (reviewed(replace(OBS, paired=None)),)):
        assert assess_cases(SITE, OPTIONS[1], (BLOCK,), (HIGH,), models).status is RuleStatus.UNVERIFIED
    result = assess_cases(SITE, OPTIONS[1], (BLOCK,), (HIGH,), (MODEL,))
    assert result.status is RuleStatus.PASS
    assert result.rows[0].checks[-2].margin == 0
    assert result.rows[0].checks[-2].measured == Fraction(1, 8)
    raised = reviewed(replace(OBS, paired=replace(PAIR, proposed_m=10.25)))
    assert assess_cases(SITE, OPTIONS[1], (BLOCK,), (HIGH,), (raised,)).status is RuleStatus.FAIL


def test_overflow() -> None:
    """Check roadway flow separately from freeboard at an elevated reference."""
    levels = replace(SITE, levels_m=(("overflow_crest", 10.75), ("edge", 11.75), ("subgrade", 11.5)))
    for amount, expected in ((0.25, RuleStatus.PASS), (0.5, RuleStatus.FAIL)):
        case = reviewed(replace(OBS, levels=levels, roadway_m3_s=amount))
        row = assess_cases(levels, OPTIONS[1], (BLOCK,), (HIGH,), (case,))
        assert row.status is expected
        assert (
            assess_cases(levels, OPTIONS[1], (replace(BLOCK, roadway_flow=None),), (HIGH,), (case,)).status
            is RuleStatus.UNVERIFIED
        )


def test_foreign_evidence() -> None:
    """Decline stale option, site, receptor, obstruction and impossible flows."""
    for obs in (
        replace(OBS, option=OPTIONS[0]),
        replace(OBS, datum="other"),
        replace(OBS, obstruction=None),
        replace(OBS, paired=replace(PAIR, receptor=ref("neighbour"))),
        replace(OBS, roadway_m3_s=3),
        replace(OBS, roadway_m3_s=1),
    ):
        with pytest.raises(ValueError, match=r"Stale|receptor|Roadway"):
            assess_cases(SITE, OPTIONS[1], (BLOCK,), (HIGH,), (reviewed(obs),))


def test_stale_or_unsupported() -> None:
    """A fresh approval cannot repair failed QA and an old approval cannot cover a new RL."""
    for case in (
        replace(MODEL, observation=replace(OBS, headwater_m=10.75)),
        reviewed(replace(OBS, qa_passed=False)),
        reviewed(replace(OBS, completed=False)),
        reviewed(replace(OBS, coverage=Coverage.PARTIAL)),
    ):
        assert assess_cases(SITE, OPTIONS[1], (BLOCK,), (HIGH,), (case,)).status is RuleStatus.UNVERIFIED
    for crest, expected in ((10.75, RuleStatus.UNVERIFIED), (11, RuleStatus.PASS)):
        site = replace(SITE, levels_m=(("overflow_crest", crest), *SITE.levels_m[1:]))
        assert (
            assess_cases(site, OPTIONS[1], (BLOCK,), (HIGH,), (reviewed(replace(OBS, levels=site)),)).status is expected
        )
    with pytest.raises(ValueError, match="occurrence"):
        assess_cases(replace(SITE, key=replace(SITE.key, ordinal=-1)), OPTIONS[1], (BLOCK,), (HIGH,), (MODEL,))
    with pytest.raises(ValueError, match="Identifier"):
        assess_cases(replace(SITE, datum=""), OPTIONS[1], (BLOCK,), (HIGH,), (MODEL,))


def test_generated_profile_binding() -> None:
    """The external path also requires unchanged design levels."""
    stale = replace(OPTIONS[1], generated_for=replace(SITE, profile=ref("superseded")))
    with pytest.raises(ValueError, match="Conflicting"):
        assess_cases(SITE, stale, (BLOCK,), (HIGH,), (reviewed(replace(OBS, option=stale)),))
