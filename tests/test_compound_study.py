"""Replay bounded hydraulic and cost decisions on a shared straight-and-arc plan."""

from dataclasses import replace
from hashlib import sha256
from math import asin

import pytest
from corridor_control import ASSET, model_for, ref, section_at
from shapely import Polygon
from test_hydraulic_screen import BASIS, NET, PEAK
from test_scenario import ENGINE
from test_study import study

from alignment_checker.assessment import Stop
from alignment_checker.compound_water import screen_compound_peak_levels
from alignment_checker.contracts import RuleStatus
from alignment_checker.curved_peak import ArcPeakLevel, CurvedPeakScreen
from alignment_checker.formation import Coverage
from alignment_checker.geometry import Approach
from alignment_checker.horizontal import HorizontalElement, HorizontalKind
from alignment_checker.profile_io import encode_report
from alignment_checker.scenario import encode_study, restore_study
from alignment_checker.study import Alternative, Study, screen_details
from alignment_checker.study_io import study_report
from alignment_checker.waterways import ContactType, DrainageNetwork, DrainageNode, DrainageReach

DEPTH = 24


def _compound() -> Study:
    source = study()
    vertices = ((70.0, 30.0), (70.0, -30.0))
    net = DrainageNetwork(
        replace(
            BASIS,
            stream_coverage=replace(
                BASIS.stream_coverage, geometry=Polygon([(-100, -100), (200, -100), (200, 200), (-100, 200)])
            ),
        ),
        (*NET.nodes, DrainageNode("c", vertices[0], (), ()), DrainageNode("d", vertices[1], (), ())),
        (*NET.reaches, DrainageReach(ref("arc-river"), vertices, ((0, "c"), (1, "d")))),
    )
    alternatives: list[Alternative] = []
    for alternative in source.alternatives:
        work = alternative.work
        geometry = work.record.geometry
        plan = replace(
            geometry.plan,
            elements=(
                HorizontalElement("east", HorizontalKind.TANGENT, 0, 40, 0, 0, 0),
                HorizontalElement("curve", HorizontalKind.ARC, 40, 60, 40, 0, 0, 1 / 128, 1 / 128),
            ),
        )
        geometry = replace(geometry, plan=plan)
        record = replace(work.record, geometry=geometry)
        bands = tuple(
            replace(
                band,
                inputs=tuple(
                    replace(section_at(record, s, side), trace_ref=ref(f"support-{start}-{s}"))
                    for s, side in ((start, Approach.FROM_HIGHER_S), (end, Approach.FROM_LOWER_S))
                ),
            )
            for band, (start, end) in zip(work.bands, ((0, 40), (40, 100)), strict=True)
        )
        model = model_for(geometry.profile.level_model)
        work = replace(work, record=record, model=model, bands=bands, zones=())
        alternatives.append(Alternative(work, ()))
    return replace(source, network=net, alternatives=tuple(alternatives), subdivision_depth=DEPTH)


def _review(source: Study) -> Study:
    alternatives: list[Alternative] = []
    for alternative in source.alternatives:
        work = alternative.work
        geometry = work.record.geometry
        inventory = screen_compound_peak_levels(
            geometry,
            source.network,
            asset=ASSET,
            formation=work.model.template.ref,
            criterion=source.clearance,
            events=source.events,
            evidence=(),
            subdivision_depth=DEPTH,
        )
        peaks = tuple(
            ArcPeakLevel(
                replace(PEAK, crossing=contact.key, event=event, profile=geometry.profile.level_model, low_m=10),
                contact,
                inventory.scope,
            )
            for contact in inventory.contacts
            for event in source.events
        )
        alternatives.append(replace(alternative, peaks=peaks))
    return replace(source, alternatives=tuple(alternatives))


def test_compound_study_replay() -> None:
    """Confirm both intersections, independent price and fill, and deterministic replay."""
    source = _review(_compound())
    data = encode_study(source)
    pin = sha256(data).hexdigest()
    restored = restore_study(data, expected_sha256=pin, engine=ENGINE)
    assert restored == source
    assert encode_study(restored) == data
    scan, screens = screen_details(restored)
    assert scan.stop is Stop.COMPLETE
    assert [row.status(scan.scope) for row in scan.evaluated] == [RuleStatus.FAIL, RuleStatus.PASS]
    assert [[v.low for v in row.values] for row in scan.evaluated] == [[900, 250], [1600, 600]]
    assert scan.frontier == (source.alternatives[1].work.scenario,)
    high = screens[scan.frontier[0]]
    assert isinstance(high, CurvedPeakScreen)
    assert high.coverage is Coverage.COMPLETE
    straight, arc = high.contacts
    assert straight.start.s_m == straight.end.s_m == 35
    assert arc.contact is ContactType.TRANSVERSE
    expected = 40 + 128 * asin(30 / 128)
    assert arc.start.s_m - 1e-8 <= expected <= arc.end.s_m + 1e-8
    assert arc.end.s_m - arc.start.s_m <= 60 / 2**DEPTH + 1e-8
    assert all(check.levels_m == (11, 11) for check in high.checks)

    plan = study_report(data, operation="plan", engine=ENGINE, expected_sha256=pin)
    assert plan["schema_version"] == 2
    assert plan["hydraulic_subdivision_depth"] == DEPTH
    assert "evaluated" not in plan
    result = study_report(data, operation="run", engine=ENGINE, expected_sha256=pin)
    output = encode_report(result)
    assert b'"contacts":' in output
    assert b'"trace_exact":' not in output
    assert b'"entity_id":"review"' in output
    digest = sha256(output).hexdigest()
    verified = study_report(data, operation="verify", engine=ENGINE, expected_sha256=pin, result_sha256=digest)
    assert verified["state"] == "verified"
    assert verified["schema_version"] == 2


def test_missing_review_and_budget() -> None:
    """Omissions and an unevaluated candidate cannot populate the frontier."""
    source = _review(_compound())
    low, high = source.alternatives
    pending = replace(high, peaks=high.peaks[:-1])
    unknown, screens = screen_details(replace(source, alternatives=(low, pending)))
    assert not unknown.frontier
    assert not unknown.all_failed
    assert screens[high.work.scenario].checks[-1].peak is None
    assert unknown.evaluated[-1].status(unknown.scope) is RuleStatus.UNVERIFIED
    last = high.peaks[-1]
    assert isinstance(last, ArcPeakLevel)
    for peak in (replace(last.peak, high_m=10.25), replace(last.peak, review=None)):
        altered = replace(high, peaks=(*high.peaks[:-1], replace(last, peak=peak)))
        doubtful, _ = screen_details(replace(source, alternatives=(low, altered)))
        assert not doubtful.frontier
        assert doubtful.evaluated[-1].status(doubtful.scope) is RuleStatus.UNVERIFIED
    short, short_screens = screen_details(replace(source, budget=1))
    assert short.stop is Stop.CAPPED
    assert not short.frontier
    assert tuple(short_screens) == (low.work.scenario,)


def test_search_depth_and_stale_review() -> None:
    """Retain unresolved contacts and refuse evidence bound to different controls."""
    source = _compound()
    shallow, inventory = screen_details(replace(source, subdivision_depth=0))
    assert not shallow.frontier
    assert not shallow.all_failed
    ambiguous = inventory[source.alternatives[1].work.scenario]
    assert isinstance(ambiguous, CurvedPeakScreen)
    assert any(contact.contact is ContactType.AMBIGUOUS for contact in ambiguous.contacts)
    stale = encode_study(replace(_review(source), subdivision_depth=DEPTH - 1))
    report = study_report(stale, operation="run", engine=ENGINE, expected_sha256=sha256(stale).hexdigest())
    assert report["code"] == "ASSESSMENT_INPUT_CONFLICT"
    for depth in (None, -1, 25, True):
        with pytest.raises(ValueError, match=r"[Ss]ubdivision depth"):
            replace(source, subdivision_depth=depth)


def test_reject_mixed_plan_and_protocol() -> None:
    """Reject noncomparable plans and attempts to route compound evidence to mode 1."""
    source = _compound()
    first, second = source.alternatives
    other = study().alternatives[1].work
    with pytest.raises(ValueError, match="Incomparable"):
        replace(source, alternatives=(first, replace(second, work=other)))
    with pytest.raises(ValueError, match="Invalid peak"):
        replace(source, alternatives=(first, replace(second, peaks=(PEAK,))))
    legacy = encode_study(study())
    forged = legacy.replace(b"alignment-checker/study/1", b"alignment-checker/study/2")
    with pytest.raises(ValueError, match="Invalid scenario record"):
        restore_study(forged, expected_sha256=sha256(forged).hexdigest(), engine=ENGINE)
