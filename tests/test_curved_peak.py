"""Analytic controls for clearance over conservative circular-arc contacts."""

from dataclasses import replace
from math import acos, cos, pi, sin

import pytest
from corridor_control import ASSET, ref, round_trip
from shapely import LineString, Polygon
from test_hydraulic_screen import BASIS, EVENTS, MASK, PEAK, RULE, SECOND

from alignment_checker.contracts import RuleStatus
from alignment_checker.curved_peak import ArcPeakLevel, CurvedPeakScreen, screen_curved_peak_levels
from alignment_checker.formation import Coverage
from alignment_checker.horizontal import HorizontalElement, HorizontalKind
from alignment_checker.hydraulic_screen import PeakLevel
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.vertical import GradeLine, ParabolicCurve
from alignment_checker.waterways import XY, ContactType, DrainageNetwork, DrainageNode, DrainageReach

DEFAULT_STREAM = ((4.0, 0.75), (4.0, 1.25))


def _geometry(*, heading: float = 0, curvature: float = 0.125, north: float = 0) -> AlignmentGeometry:
    original = round_trip().geometry
    domain = replace(original.plan.domain, length_m=8)
    arc = HorizontalElement("arc", HorizontalKind.ARC, 0, 8, 0, north, heading, curvature, curvature)
    return replace(
        original,
        project=replace(original.project, alignments=(domain,)),
        plan=replace(original.plan, domain=domain, elements=(arc,)),
        profile=replace(original.profile, plan_length_m=8, elements=(GradeLine("grade", 0, 8, 11, 0),)),
    )


def _network(vertices: tuple[XY, ...] = DEFAULT_STREAM, *, partial: bool = False) -> DrainageNetwork:
    bounds = [(-5, -5), (20, -5), (20, 5), (-5, 5)] if not partial else [(-1, -1), (1, -1), (1, 1), (-1, 1)]
    return DrainageNetwork(
        replace(BASIS, stream_coverage=replace(MASK, geometry=Polygon(bounds))),
        (DrainageNode("a", vertices[0], (), ()), DrainageNode("b", vertices[-1], (), ())),
        (DrainageReach(PEAK.crossing.reach, vertices, ((0, "a"), (len(vertices) - 1, "b"))),),
    )


def _run(
    *evidence: PeakLevel | ArcPeakLevel,
    geometry: AlignmentGeometry | None = None,
    net: DrainageNetwork | None = None,
    depth: int = 20,
) -> CurvedPeakScreen:
    candidate = _geometry() if geometry is None else geometry
    network = _network() if net is None else net

    def screen(rows: tuple[ArcPeakLevel, ...]) -> CurvedPeakScreen:
        return screen_curved_peak_levels(
            candidate,
            network,
            asset=ASSET,
            formation=PEAK.formation,
            criterion=RULE,
            events=EVENTS,
            evidence=rows,
            subdivision_depth=depth,
        )

    if not evidence:
        return screen(())
    request = screen(())
    by_key = {contact.key: contact for contact in request.contacts}
    return screen(
        tuple(
            row if isinstance(row, ArcPeakLevel) else ArcPeakLevel(row, by_key[row.crossing], request.scope)
            for row in evidence
        )
    )


def test_arc_contact_missed_by_chord() -> None:
    """The radius-eight left arc reaches x=4 at 4π/3 m."""
    chord = LineString([(0, 0), (8 * sin(1), 8 * (1 - cos(1)))])
    assert not chord.intersects(LineString(DEFAULT_STREAM))
    result = _run(PEAK, SECOND)
    assert result.status is RuleStatus.PASS
    (occ,) = result.contacts
    assert occ.contact is ContactType.TRANSVERSE
    assert occ.start.s_m < 4 * pi / 3 < occ.end.s_m
    assert occ.end.s_m - occ.start.s_m <= 8 / 2**20
    assert result.checks[0].levels_m == (11, 11)


def test_two_rotated_contacts() -> None:
    """Opposite roots of a horizontal cut retain their distinct reach ordinals."""
    fixture = _geometry(heading=-0.5)
    net = _network(((0.0, -0.5), (8.0, -0.5)))
    result = _run(geometry=fixture, net=net)
    assert result.status is RuleStatus.UNVERIFIED
    turn = acos(cos(0.5) + 0.5 / 8)
    expected = ((0.5 - turn) * 8, (0.5 + turn) * 8)
    for ordinal, (contact, station) in enumerate(zip(result.contacts, expected, strict=True)):
        assert contact.contact is ContactType.TRANSVERSE
        assert contact.key.ordinal == ordinal
        assert contact.start.s_m < station < contact.end.s_m
    rows = (PEAK, SECOND, *(replace(p, crossing=replace(p.crossing, ordinal=1)) for p in (PEAK, SECOND)))
    assert _run(*rows, geometry=fixture, net=net).status is RuleStatus.PASS


def test_coverage_review_and_evidence_binding() -> None:
    """Coverage and approved evidence are independent requirements."""
    assert _run(PEAK).status is RuleStatus.UNVERIFIED
    assert _run(PEAK, replace(SECOND, review=None)).status is RuleStatus.UNVERIFIED
    partial = _network(partial=True)
    result = _run(PEAK, SECOND, net=partial)
    assert result.coverage is Coverage.PARTIAL
    assert result.status is RuleStatus.UNVERIFIED
    assert _run(replace(PEAK, low_m=11, high_m=12), net=partial).status is RuleStatus.FAIL
    with pytest.raises(ValueError, match="Duplicate"):
        _run(PEAK, PEAK)
    with pytest.raises(ValueError, match="does not match"):
        _run(replace(PEAK, formation=ref("stale")))


def test_uncertain_contacts() -> None:
    """Unresolved, endpoint and tangential contacts cannot establish clearance."""
    shallow = _run(PEAK, SECOND, depth=0)
    assert shallow.status is RuleStatus.UNVERIFIED
    assert shallow.contacts[0].contact is ContactType.AMBIGUOUS
    tangent = _run(PEAK, SECOND, net=_network(((-1.0, 0.0), (1.0, 0.0))))
    assert tangent.contacts[0].contact is ContactType.AMBIGUOUS
    assert tangent.status is RuleStatus.UNVERIFIED
    endpoint = _run(PEAK, SECOND, net=_network(((0.0, -1.0), (0.0, 1.0))))
    assert endpoint.status is RuleStatus.UNVERIFIED
    assert endpoint.contacts[0].contact is ContactType.AMBIGUOUS
    with pytest.raises(ValueError, match="one radian"):
        _run(geometry=_geometry(curvature=0.25))


def test_profile_extremum_and_evidence_uncertainty() -> None:
    """Include an interior extremum when bounding the contact level."""
    fixture = _geometry()
    # Its minimum lies just before the analytic crossing station. The root
    # enclosure at this depth includes the extremum at s=4.1875.
    sag = ParabolicCurve("sag", 0, 8, 11, -67 / 64, 61 / 64)
    fixture = replace(fixture, profile=replace(fixture.profile, elements=(sag,)))
    result = _run(geometry=fixture, depth=8)
    assert result.contacts[0].contact is ContactType.TRANSVERSE
    levels = result.checks[0].levels_m
    assert levels is not None
    assert levels[0] == 11 - (4.1875**2) / 8
    assert levels[1] > levels[0]
    near = levels[0] - 1
    row = replace(PEAK, low_m=near, high_m=near + 0.001)
    assert _run(row, geometry=fixture, depth=8).checks[0].status is RuleStatus.UNVERIFIED
    row = replace(row, low_m=levels[1], high_m=levels[1])
    assert _run(row, geometry=fixture, depth=8).status is RuleStatus.FAIL


def test_review_binds_actual_scope_and_support() -> None:
    """Reject reviewed results after moving a contact or changing its provenance."""
    request = _run()
    contact = request.contacts[0]
    reviewed = ArcPeakLevel(PEAK, contact, request.scope)
    assert _run(reviewed, SECOND).status is RuleStatus.PASS
    moved = _geometry(north=-0.125)
    moved_contact = _run(geometry=moved).contacts[0]
    assert (moved_contact.key, moved_contact.start, moved_contact.end) == (contact.key, contact.start, contact.end)
    profile_case = _geometry()
    modified_profile = replace(
        profile_case, profile=replace(profile_case.profile, elements=(GradeLine("grade", 0, 8, 11.25, 0),))
    )
    for geometry, net, depth in (
        (moved, _network(), 20),
        (modified_profile, _network(), 20),
        (_geometry(), _network(((4.0, 0.75), (4.0, 1.5))), 20),
        (_geometry(), _network(), 5),
    ):
        with pytest.raises(ValueError, match="does not match"):
            _run(reviewed, geometry=geometry, net=net, depth=depth)
    wrong_contact = replace(contact, end=replace(contact.end, s_m=contact.end.s_m + 0.25))
    with pytest.raises(ValueError, match="does not match"):
        _run(replace(reviewed, contact=wrong_contact))
