"""Analytic and failure controls for the alignment interchange prototypes."""

from dataclasses import replace
from datetime import datetime
from math import factorial, pi, sqrt
from pathlib import Path

import pytest

from alignment_checker.contracts import RevisionRef
from alignment_checker.geometry import Approach, ReferenceKind, SampleQuery
from alignment_checker.horizontal import HorizontalAlignment, HorizontalElement, HorizontalKind
from alignment_checker.interchange import EditableAlignment, ExchangeError, ExchangeStatus, ExchangeTolerance
from alignment_checker.interchange_landxml import LandXMLBinding, landxml_evidence, read_landxml, write_landxml
from alignment_checker.interchange_twelved import (
    TwelveDArtifact,
    TwelveDContext,
    read_twelved_parts,
    twelved_evidence,
    write_twelved_parts,
)
from alignment_checker.project import AlignmentDomain, DistanceBasis, ProjectSnapshot, SpatialContext
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.stationing import StationBranch, StationError, StationMap
from alignment_checker.vertical import GradeLine, ParabolicCurve, VerticalProfile

_DATA = Path(__file__).parent / "data" / "interchange"
_TOL = ExchangeTolerance(1e-9, 1e-12, 1e-12)
_TIMESTAMP = datetime.fromisoformat("2027-01-01T00:00:00")
_FRAME = RevisionRef("P", "frame", "1")
_LEVEL = RevisionRef("P", "level", "1")


def _project(length: float, revision: str = "1") -> tuple[ProjectSnapshot, AlignmentDomain]:
    frame = SpatialContext(_FRAME, "local EN", "local Z", "m", "m", DistanceBasis.GROUND)
    domain = AlignmentDomain(RevisionRef("P", "road", revision), _FRAME, length)
    return ProjectSnapshot(RevisionRef("P", "snapshot", revision), (frame,), (domain,)), domain


def _collision_binding(data: bytes) -> LandXMLBinding:
    project, domain = _project(100)
    return LandXMLBinding(
        landxml_evidence(data),
        project,
        domain.ref,
        _FRAME,
        _LEVEL,
        ReferenceKind.SUBGRADE,
        "centre",
        ("P1",),
        ("V-back", "V-ahead"),
        ("back", "ahead"),
        (),
        _TOL,
    )


def test_station_collision_and_scoped_profile_edit() -> None:
    """Verify both collision branches independently before and after a scoped edit."""
    data = (_DATA / "branch-collision.xml").read_bytes()
    decoded = read_landxml(data, _collision_binding(data))
    before = decoded.geometry
    assert [(branch.branch_id, branch.location.s_m) for branch in decoded.stations.inverse(45)] == [
        ("back", 45),
        ("ahead", 55),
    ]
    with pytest.raises(StationError):
        decoded.stations.inverse_one(45)

    project, domain = _project(100, "2")
    new_plan = replace(before.plan, domain=domain)
    new_profile = replace(
        before.profile,
        alignment=domain.ref,
        elements=(before.profile.elements[0], ParabolicCurve("V-ahead", 50, 100, 11, 0.02, 0.12)),
    )
    edited = EditableAlignment(
        AlignmentGeometry(project, new_plan, new_profile), replace(decoded.stations, alignment=domain.ref)
    )
    artifact = write_landxml(edited, timestamp=_TIMESTAMP, tolerance=_TOL)
    after = read_landxml(artifact.data, artifact.binding)
    assert not artifact.binding.evidence.native_qualified
    assert not artifact.binding.evidence.schema_validated
    assert after.geometry.plan.elements == before.plan.elements
    assert after.stations.branches == decoded.stations.branches
    assert after.geometry.profile.elements[0] == before.profile.elements[0]
    assert isinstance(after.geometry.profile.elements[1], ParabolicCurve)
    for road, expected in ((decoded, (10.9, 11.1)), (after, (10.9, 11.125))):
        for branch_id, expected_z in zip(("back", "ahead"), expected, strict=True):
            location = road.stations.inverse_one(45, branch_id=branch_id).location
            sample = road.geometry.sample(
                SampleQuery(location, _LEVEL, ReferenceKind.SUBGRADE, "centre", "local Z", Approach.FROM_HIGHER_S)
            )
            assert sample.east_m == location.s_m
            assert sample.elevation_m == pytest.approx(expected_z, abs=_TOL.position_m, rel=0)
            assert sample.profile_element_id == f"V-{branch_id}"
    ahead = after.geometry.profile.evaluate(55, Approach.FROM_HIGHER_S)
    assert ahead.grade_dz_ds == pytest.approx(0.03, abs=_TOL.grade, rel=0)


def test_exact_arc_and_parabola() -> None:
    """Check arc and parabola geometry against closed-form values."""
    length = 20 + 5 * pi
    project, domain = _project(length)
    plan = HorizontalAlignment(
        domain,
        (
            HorizontalElement("L", HorizontalKind.TANGENT, 0, 20, 0, 0, 0),
            HorizontalElement("A", HorizontalKind.ARC, 20, 5 * pi, 20, 0, 0, 0.1, 0.1),
        ),
        _TOL.position_m,
        _TOL.heading_rad,
    )
    profile = VerticalProfile(
        domain.ref,
        _FRAME,
        length,
        "local Z",
        _LEVEL,
        ReferenceKind.SUBGRADE,
        "centre",
        (ParabolicCurve("V", 0, length, 100, 0.02, 0.02 - 0.0002 * length),),
    )
    stations = StationMap(
        domain.ref, _FRAME, (StationBranch("back", 0, 20, 0), StationBranch("ahead", 20, length, 100))
    )
    artifact = write_landxml(
        EditableAlignment(AlignmentGeometry(project, plan, profile), stations), timestamp=_TIMESTAMP, tolerance=_TOL
    )
    read = read_landxml(artifact.data, artifact.binding)
    mid = read.geometry.plan.evaluate(read.stations.location(20 + 2.5 * pi))
    assert mid.east_m == pytest.approx(20 + 5 * sqrt(2), abs=_TOL.position_m, rel=0)
    assert mid.north_m == pytest.approx(10 - 5 * sqrt(2), abs=_TOL.position_m, rel=0)
    assert mid.heading_rad == pytest.approx(pi / 4, abs=_TOL.heading_rad, rel=0)
    assert read.stations.inverse_one(105).location.s_m == 25
    after = read.geometry.profile.evaluate(25, Approach.FROM_HIGHER_S)
    assert after.elevation_m == pytest.approx(100.4375, abs=_TOL.position_m, rel=0)


def test_clothoid_definitions_survive() -> None:
    """Preserve finite curvature and the analytic Euler transition endpoint."""
    length = 20.0
    project, domain = _project(length)
    plan = HorizontalAlignment(
        domain,
        (HorizontalElement("T", HorizontalKind.CLOTHOID, 0, length, 0, 0, 0, 0, 0.01),),
        _TOL.position_m,
        _TOL.heading_rad,
    )
    profile = VerticalProfile(
        domain.ref,
        _FRAME,
        length,
        "local Z",
        _LEVEL,
        ReferenceKind.SUBGRADE,
        "centre",
        (GradeLine("V", 0, length, 100, 0.02),),
    )
    stations = StationMap(domain.ref, _FRAME, (StationBranch("one", 0, length, 0),))
    artifact = write_landxml(
        EditableAlignment(AlignmentGeometry(project, plan, profile), stations), timestamp=_TIMESTAMP, tolerance=_TOL
    )
    read = read_landxml(artifact.data, artifact.binding)
    end = read.geometry.plan.evaluate(stations.location(length), approach=Approach.FROM_LOWER_S)
    # Integrate cos(0.1 u²), sin(0.1 u²) by their convergent power series, 0 <= u <= 1.
    east = 20 * sum((-1) ** n * 0.1 ** (2 * n) / (factorial(2 * n) * (4 * n + 1)) for n in range(7))
    north = 20 * sum((-1) ** n * 0.1 ** (2 * n + 1) / (factorial(2 * n + 1) * (4 * n + 3)) for n in range(7))
    assert end.east_m == pytest.approx(east, abs=_TOL.position_m, rel=0)
    assert end.north_m == pytest.approx(north, abs=_TOL.position_m, rel=0)
    assert end.curvature_per_m == 0.01
    assert read.geometry.plan.elements[0].kind == HorizontalKind.CLOTHOID


@pytest.mark.parametrize(
    ("find", "sub", "field", "status"),
    [
        (b"<LandXML ", b'<LandXML readOnly="1" ', "readOnly", ExchangeStatus.BLOCKED),
        (b'verticalDatum="local Z"', b'verticalDatum="unknown"', "CoordinateSystem", ExchangeStatus.BLOCKED),
        (b'staBack="50"', b'staBack="51"', "staBack", ExchangeStatus.INVALID),
        (b'linearUnit="meter"', b'linearUnit="foot"', "linearUnit", ExchangeStatus.UNSUPPORTED),
        (b' pressureUnit="milliBars"', b"", "pressureUnit", ExchangeStatus.UNSUPPORTED),
        (
            b'linearUnit="meter"',
            b'linearUnit="meter" elevationUnit="foot"',
            "elevationUnit",
            ExchangeStatus.UNSUPPORTED,
        ),
        (b"<CoordGeom>", b"<CrossSects/><CoordGeom>", "CrossSects", ExchangeStatus.UNSUPPORTED),
        (b"</CoordGeom>", b"</CoordGeom><CoordGeom/>", "CoordGeom", ExchangeStatus.INVALID),
        (b'length="100"><Start>', b'length="NaN"><Start>', "length", ExchangeStatus.INVALID),
        (b'length="100"><Start>', 'length="\u0661\u0660\u0660"><Start>'.encode(), "length", ExchangeStatus.INVALID),
        (b"<Start>0 0</Start>", "<Start>0\u00a00</Start>".encode(), "Start", ExchangeStatus.UNSUPPORTED),
        (b'staAhead="40"/>', b'staAhead="40">unmapped</StaEquation>', "StaEquation", ExchangeStatus.INVALID),
        (
            b"<LandXML ",
            b'<!DOCTYPE LandXML [<!ENTITY bad SYSTEM "file:///dev/null">]><LandXML ',
            "/",
            ExchangeStatus.BLOCKED,
        ),
        (b"<LandXML ", b'<?danger open="https://invalid.test" ?><LandXML ', "/", ExchangeStatus.BLOCKED),
    ],
)
def test_reject_invalid_or_unsupported_xml(find: bytes, sub: bytes, field: str, status: ExchangeStatus) -> None:
    """Reject unsupported or contradictory data before returning canonical geometry."""
    data = (_DATA / "branch-collision.xml").read_bytes().replace(find, sub)
    with pytest.raises(ExchangeError, match=field) as exc:
        read_landxml(data, _collision_binding(data))
    assert exc.value.status is status


def test_reject_changed_bytes_and_bounded_xml() -> None:
    """Reject stale metadata and enforce independent parser bounds."""
    data = (_DATA / "branch-collision.xml").read_bytes()
    with pytest.raises(ExchangeError, match="digest"):
        read_landxml(data + b"\n", _collision_binding(data))
    for bad in (b"<x>" * 40 + b"</x>" * 40, b" " * (4 * 1024 * 1024 + 1)):
        with pytest.raises(ExchangeError, match="limit"):
            read_landxml(bad, _collision_binding(bad))


def test_authorised_native_parts_preserve_typed_values_and_reject_station_loss() -> None:
    """Preserve typed HIP and VIP fields and refuse missing station semantics."""
    project, domain = _project(100)
    stations = StationMap(domain.ref, _FRAME, (StationBranch("normal", 0, 100, 0),))
    context = TwelveDContext("synthetic-fixture", project, stations, _LEVEL, ReferenceKind.SUBGRADE, "centre")
    data = (_DATA / "parts.12dxml").read_bytes()
    parts = read_twelved_parts(TwelveDArtifact(data, twelved_evidence(data), context))
    arc, spiral = parts.horizontal[1:3]
    assert (arc.part_id, arc.x, arc.y, arc.radius_m) == (200, 20, 0, 10)
    assert (spiral.part_id, spiral.radius_m, spiral.lead_m, spiral.trail_m) == (300, 30, 3, 5)
    assert spiral.transition_type == "natural clothoid"
    assert parts.vertical[1].length_m == 30
    artifact = write_twelved_parts(parts, context)
    assert read_twelved_parts(artifact) == parts
    assert not artifact.evidence.native_qualified
    blocked = replace(stations, branches=(StationBranch("back", 0, 50, 0), StationBranch("ahead", 50, 100, 40)))
    with pytest.raises(ExchangeError, match="station_equations") as exc:
        replace(context, stations=blocked)
    assert exc.value.status is ExchangeStatus.BLOCKED
    for modified in (
        data.replace(b"<id>500</id>", b"<id>100</id>"),
        data.replace(b"<x>100</x>", b"<x>101</x>"),
        data.replace(b"<r>30</r>", b"<r>NaN</r>"),
        data.replace(b"</string_super_alignment>", b"<geometry_modifiers/></string_super_alignment>"),
    ):
        with pytest.raises(ExchangeError):
            read_twelved_parts(TwelveDArtifact(modified, twelved_evidence(modified), context))
