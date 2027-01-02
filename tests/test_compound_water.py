"""Analytic and negative controls for full compound stream inventories."""

from dataclasses import replace
from math import cos, pi, sin

import pytest
from corridor_control import ASSET, ref, round_trip
from shapely import Polygon
from test_hydraulic_screen import BASIS, EVENTS, MASK, PEAK, RULE

from alignment_checker.compound_water import screen_compound_peak_levels
from alignment_checker.contracts import RuleStatus
from alignment_checker.curved_peak import ArcPeakLevel, CurvedPeakScreen
from alignment_checker.formation import Coverage
from alignment_checker.horizontal import HorizontalElement, HorizontalKind
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.vertical import GradeLine
from alignment_checker.waterways import XY, ContactType, DrainageNetwork, DrainageNode, DrainageReach


def _candidate(*elements: HorizontalElement) -> AlignmentGeometry:
    base = round_trip().geometry
    length = elements[-1].end_s_m
    domain = replace(base.plan.domain, length_m=length)
    return replace(
        base,
        project=replace(base.project, alignments=(domain,)),
        plan=replace(
            base.plan, domain=domain, elements=elements, position_tolerance_m=1e-12, heading_tolerance_rad=1e-12
        ),
        profile=replace(base.profile, plan_length_m=length, elements=(GradeLine("grade", 0, length, 11, 0),)),
    )


def _network(*segments: tuple[XY, ...], partial: bool = False) -> DrainageNetwork:
    extent = 40.0 if not partial else 1.0
    area = Polygon([(-extent, -extent), (extent, -extent), (extent, extent), (-extent, extent)])
    nodes: list[DrainageNode] = []
    reaches: list[DrainageReach] = []
    for index, points in enumerate(segments):
        nodes.extend(
            (
                DrainageNode(f"in-{index}", points[0], (), ()),
                DrainageNode(f"out-{index}", points[-1], (), ()),
            )
        )
        reaches.append(
            DrainageReach(ref(f"reach-{index}"), points, ((0, f"in-{index}"), (len(points) - 1, f"out-{index}")))
        )
    return DrainageNetwork(replace(BASIS, stream_coverage=replace(MASK, geometry=area)), tuple(nodes), tuple(reaches))


def _screen(
    geometry: AlignmentGeometry, net: DrainageNetwork, *rows: ArcPeakLevel, depth: int = 20
) -> CurvedPeakScreen:
    return screen_compound_peak_levels(
        geometry,
        net,
        asset=ASSET,
        formation=PEAK.formation,
        criterion=RULE,
        events=EVENTS,
        evidence=rows,
        subdivision_depth=depth,
    )


def _review(result: CurvedPeakScreen) -> tuple[ArcPeakLevel, ...]:
    return tuple(
        ArcPeakLevel(replace(PEAK, event=event, crossing=contact.key), contact, result.scope)
        for contact in result.contacts
        if contact.contact is ContactType.TRANSVERSE
        for event in EVENTS
    )


def test_repeated_crossings_across_two_arcs_and_tangent() -> None:
    """An eastbound tangent and opposing radius-eight arcs cross one reach three times."""
    east, north = 8 * sin(1), 8 * (1 - cos(1))
    geometry = _candidate(
        HorizontalElement("west", HorizontalKind.TANGENT, 0, 4, -4, 0, 0),
        HorizontalElement("left", HorizontalKind.ARC, 4, 8, 0, 0, 0, 0.125, 0.125),
        HorizontalElement("right", HorizontalKind.ARC, 12, 8, east, north, 1, -0.125, -0.125),
    )
    # A simple mapped reach links three vertical cuts outside the plan.
    net = _network(((-2.0, -1.0), (-2.0, 12.0), (4.0, 12.0), (4.0, -1.0), (2 * east - 4, -1.0), (2 * east - 4, 12.0)))
    result = _screen(geometry, net)
    assert result.coverage is Coverage.COMPLETE
    assert [row.key.ordinal for row in result.contacts] == [0, 1, 2]
    assert all(row.contact is ContactType.TRANSVERSE for row in result.contacts)
    for row, station in zip(result.contacts, (2, 4 + 4 * pi / 3, 20 - 4 * pi / 3), strict=True):
        assert row.start.s_m <= station <= row.end.s_m
        assert row.end.s_m - row.start.s_m <= 8 / 2**20
    approved = _screen(geometry, net, *_review(result))
    assert approved.status is RuleStatus.PASS
    assert all(check.levels_m == (11, 11) for check in approved.checks)


def test_exact_join_and_stream_vertex() -> None:
    """A through-crossing at a represented tangent join is counted once."""
    geometry = _candidate(
        HorizontalElement("west", HorizontalKind.TANGENT, 0, 4, 0, 0, 0),
        HorizontalElement("east", HorizontalKind.TANGENT, 4, 4, 4, 0, 0),
    )
    net = _network(((4.0, -1.0), (4.0, 1.0)))
    request = _screen(geometry, net)
    (contact,) = request.contacts
    assert contact.start.s_m == contact.end.s_m == 4
    assert contact.contact is ContactType.TRANSVERSE
    assert _screen(geometry, net, *_review(request)).status is RuleStatus.PASS

    vertex = _screen(geometry, _network(((4.0, -1.0), (4.0, 0.0), (4.0, 1.0))))
    assert vertex.contacts[0].contact is ContactType.AMBIGUOUS
    assert vertex.status is RuleStatus.UNVERIFIED


def test_clothoid_root_and_review_scope() -> None:
    """Enclose the independently integrated clothoid position at station 6 m."""
    # Integral to u=2 for theta=u²/64, from independent quadrature:
    # x=1.9992188912723488, y=0.04165504236748159.
    geometry = _candidate(
        HorizontalElement("west", HorizontalKind.TANGENT, 0, 4, -4, 0, 0),
        HorizontalElement("transition", HorizontalKind.CLOTHOID, 4, 4, 0, 0, 0, 0, 0.125),
    )
    x = 1.9992188912723488
    net = _network(((x, 0.03), (x, 0.05)))
    request = _screen(geometry, net)
    (contact,) = request.contacts
    assert contact.contact is ContactType.TRANSVERSE
    assert contact.start.s_m <= 6 <= contact.end.s_m
    assert contact.end.s_m - contact.start.s_m <= 4 / 2**19
    assert _screen(geometry, net, *_review(request)).status is RuleStatus.PASS
    with pytest.raises(ValueError, match="does not match"):
        _screen(geometry, net, *_review(request), depth=19)


def test_unsupported_transition_and_incomplete_coverage_preserve_a_failure() -> None:
    """A possible out-of-method contact cannot clear a known failed reach."""
    geometry = _candidate(
        HorizontalElement("west", HorizontalKind.TANGENT, 0, 8, -8, 0, 0),
        HorizontalElement("transition", HorizontalKind.CLOTHOID, 8, 4, 0, 0, 0, 0, 0.5),
    )
    net = _network(((-6.0, -1.0), (-6.0, 1.0)), ((2.0, -1.0), (2.0, 1.0)), partial=True)
    request = _screen(geometry, net)
    assert request.coverage is Coverage.PARTIAL
    assert request.status is RuleStatus.UNVERIFIED
    row = _review(request)[0]
    failure = replace(row, peak=replace(row.peak, low_m=11, high_m=12))
    result = _screen(geometry, net, failure)
    assert result.status is RuleStatus.FAIL
    assert {row.contact for row in result.contacts} == {ContactType.TRANSVERSE, ContactType.AMBIGUOUS}


def test_position_tolerance_does_not_clear_a_join_gap() -> None:
    """Retain a stream between distinct one-sided endpoints as unresolved."""
    offset = 2**-41
    geometry = _candidate(
        HorizontalElement("west", HorizontalKind.TANGENT, 0, 4, 0, 0, 0),
        HorizontalElement("east", HorizontalKind.TANGENT, 4, 4, 4 + offset, 0, 0),
    )
    x = 4 + offset / 2
    result = _screen(geometry, _network(((x, -1.0), (x, 1.0))))
    (contact,) = result.contacts
    assert contact.start.s_m == contact.end.s_m == 4
    assert contact.contact is ContactType.AMBIGUOUS
    assert result.status is RuleStatus.UNVERIFIED
