"""LandXML 1.2 prototype for a single editable metre-based alignment."""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from itertools import pairwise
from math import atan2, cos, hypot, isfinite, pi, remainder, sin, tau
from re import split
from xml.etree import ElementTree as ET

from alignment_checker.contracts import EngineeringLocation, RevisionRef
from alignment_checker.geometry import ReferenceKind
from alignment_checker.horizontal import (
    HorizontalAlignment,
    HorizontalElement,
    HorizontalKind,
    _world,  # pyright: ignore[reportPrivateUsage]
)
from alignment_checker.interchange import (
    EditableAlignment,
    ExchangeError,
    ExchangeEvidence,
    ExchangeStatus,
    ExchangeTolerance,
    check_xml_fields,
    make_exchange_evidence,
    parse_exchange_xml,
    read_xml_number,
    read_xml_text,
    require_xml_element,
)
from alignment_checker.project import AlignmentDomain, DistanceBasis, ProjectSnapshot
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.stationing import StationBranch, StationMap
from alignment_checker.vertical import GradeLine, ParabolicCurve, VerticalElement, VerticalProfile

_NS = "http://www.landxml.org/schema/LandXML-1.2"
_PROFILE = "LandXML 1.2 / Alignment Checker metric single-alignment prototype 1"
_METRIC_UNITS = {
    "linearUnit": "meter",
    "areaUnit": "squareMeter",
    "volumeUnit": "cubicMeter",
    "temperatureUnit": "celsius",
    "pressureUnit": "milliBars",
}
_ANGULAR_UNITS = {"radians", "grads", "decimal degrees", "decimal dd.mm.ss"}


def _q(tag: str) -> str:
    return f"{{{_NS}}}{tag}"


def _fields(node: ET.Element, *children: str, attrs: tuple[str, ...] = ()) -> None:
    check_xml_fields(node, {_q(tag) for tag in children}, set(attrs))


def _one(node: ET.Element, tag: str) -> ET.Element:
    return require_xml_element(node, _q(tag))


def _attr(node: ET.Element, name: str) -> float:
    return read_xml_number(node.get(name), f"{node.tag}/@{name}")


def _pair(node: ET.Element, attributes: set[str] | None = None) -> tuple[float, float]:
    values = split(r"[ \t\r\n]+", read_xml_text(node, attributes))
    if len(values) != 2:
        raise ExchangeError(ExchangeStatus.UNSUPPORTED, node.tag, "Only two ordinates are supported")
    return read_xml_number(values[0], node.tag), read_xml_number(values[1], node.tag)


def _en(node: ET.Element) -> tuple[float, float]:
    north, east = _pair(node)
    return east, north


def _check(a: float, b: float, tolerance: float, field: str) -> None:
    if not isfinite(a) or not isfinite(b) or abs(a - b) > tolerance:
        raise ExchangeError(ExchangeStatus.INVALID, field, f"Inconsistent values {a!r} and {b!r}")


@dataclass(frozen=True, slots=True)
class LandXMLBinding:
    """Declare provenance and ordered identity mappings for a particular input.

    The digest binds this metadata to the exact bytes. The caller supplies the
    reviewed project, alignment and frame revision, level model, component and
    plan/profile/branch crosswalk. Units, CRS and datum in XML must agree.
    """

    evidence: ExchangeEvidence
    project: ProjectSnapshot
    alignment: RevisionRef
    frame: RevisionRef
    level_model: RevisionRef
    kind: ReferenceKind
    component_id: str
    plan_element_ids: tuple[str, ...]
    profile_element_ids: tuple[str, ...]
    branch_ids: tuple[str, ...]
    grade_breaks_m: tuple[float, ...]
    tolerance: ExchangeTolerance


@dataclass(frozen=True, slots=True)
class LandXMLArtifact:
    """LandXML bytes and the companion binding required for exact profile identity."""

    data: bytes
    binding: LandXMLBinding


@dataclass(frozen=True, slots=True)
class _PVI:
    s_m: float
    z_m: float
    length_m: float = 0.0


def _plan_part(node: ET.Element, part_id: str, s: float, tolerance: ExchangeTolerance) -> HorizontalElement:
    family = node.tag
    if family == _q("Line"):
        _fields(node, "Start", "End", attrs=("length", "name"))
    elif family == _q("Curve"):
        _fields(node, "Start", "Center", "PI", "End", attrs=("length", "name", "rot", "radius", "crvType"))
    elif family == _q("Spiral"):
        _fields(node, "Start", "PI", "End", attrs=("length", "name", "rot", "radiusStart", "radiusEnd", "spiType"))
    else:
        raise ExchangeError(ExchangeStatus.UNSUPPORTED, family, "Plan family has no mapping")
    if node.get("name", part_id) != part_id:
        raise ExchangeError(ExchangeStatus.BLOCKED, "CoordGeom/@name", "Segment name disagrees with binding")
    east, north = _en(_one(node, "Start"))
    end_e, end_n = _en(_one(node, "End"))
    length = _attr(node, "length")
    if family == _q("Line"):
        heading = atan2(end_n - north, end_e - east)
        element = HorizontalElement(part_id, HorizontalKind.TANGENT, s, length, east, north, heading)
    else:
        rotation = node.get("rot")
        if rotation not in ("cw", "ccw"):
            raise ExchangeError(ExchangeStatus.INVALID, f"{family}/@rot", "Expected cw or ccw")
        sign = 1 if rotation == "ccw" else -1
        if family == _q("Curve"):
            if node.get("crvType", "arc") != "arc":
                raise ExchangeError(ExchangeStatus.UNSUPPORTED, f"{family}/@crvType", "Expected circular arc")
            radius = _attr(node, "radius")
            if radius <= 0 or not 0 < length / radius < tau:
                raise ExchangeError(ExchangeStatus.UNSUPPORTED, family, "Expected a positive radius and sweep below 2π")
            cx, cy = _en(_one(node, "Center"))
            _check(hypot(east - cx, north - cy), radius, tolerance.position_m, "Curve/Center")
            heading = atan2(north - cy, east - cx) + sign * pi / 2
            element = HorizontalElement(
                part_id, HorizontalKind.ARC, s, length, east, north, heading, sign / radius, sign / radius
            )
        else:
            if node.get("spiType") != "clothoid":
                raise ExchangeError(ExchangeStatus.UNSUPPORTED, "Spiral/@spiType", "Only clothoid is mapped")
            ip_e, ip_n = _en(_one(node, "PI"))
            if (ip_e, ip_n) == (east, north):
                raise ExchangeError(ExchangeStatus.INVALID, "Spiral/PI", "Cannot resolve start tangent")
            element = HorizontalElement(
                part_id,
                HorizontalKind.CLOTHOID,
                s,
                length,
                east,
                north,
                atan2(ip_n - north, ip_e - east),
                _curvature(node, "radiusStart", sign),
                _curvature(node, "radiusEnd", sign),
            )
    computed_e, computed_n, _, _ = _world(element, length)
    _check(hypot(computed_e - end_e, computed_n - end_n), 0.0, tolerance.position_m, f"{family}/End")
    ips = node.findall(_q("PI"))
    if ips:
        actual = _en(_one(node, "PI"))
        predicted = _plan_ip(element, computed_e, computed_n)
        _check(hypot(actual[0] - predicted[0], actual[1] - predicted[1]), 0, tolerance.position_m, "CoordGeom/PI")
    return element


def _curvature(node: ET.Element, name: str, sign: int) -> float:
    if node.get(name) == "INF":
        return 0.0
    radius = _attr(node, name)
    if radius <= 0:
        raise ExchangeError(ExchangeStatus.INVALID, f"Spiral/@{name}", "Radius must be positive or INF")
    return sign / radius


def _plan_ip(element: HorizontalElement, end_e: float, end_n: float) -> tuple[float, float]:
    start = element.heading_rad
    turn = (element.start_curvature_per_m + element.end_curvature_per_m) / 2 * element.length_m
    if not 0 < abs(turn) < pi:
        raise ExchangeError(ExchangeStatus.UNSUPPORTED, "CoordGeom/PI", "Tangent intersection needs a turn below π")
    dx, dy = end_e - element.east_m, end_n - element.north_m
    end = start + turn
    along = (dx * sin(end) - dy * cos(end)) / sin(turn)
    if along <= 0:
        raise ExchangeError(ExchangeStatus.UNSUPPORTED, "CoordGeom/PI", "Forward tangent intersection unavailable")
    return element.east_m + along * cos(start), element.north_m + along * sin(start)


def _decode_plan(coord: ET.Element, domain: AlignmentDomain, binding: LandXMLBinding) -> HorizontalAlignment:
    _fields(coord, "Line", "Curve", "Spiral")
    elements: list[HorizontalElement] = []
    s = 0.0
    tol = binding.tolerance
    if len(coord) != len(binding.plan_element_ids):
        raise ExchangeError(ExchangeStatus.BLOCKED, "CoordGeom", "Plan crosswalk must account for every segment")
    for part, part_id in zip(coord, binding.plan_element_ids, strict=True):
        element = _plan_part(part, part_id, s, tol)
        elements.append(element)
        s = element.end_s_m
    return HorizontalAlignment(domain, tuple(elements), tol.position_m, tol.heading_rad)


def _decode_stations(
    node: ET.Element, domain: AlignmentDomain, ids: tuple[str, ...], origin: float, tol: ExchangeTolerance
) -> StationMap:
    equations = node.findall(_q("StaEquation"))
    if len(ids) != len(equations) + 1:
        raise ExchangeError(ExchangeStatus.BLOCKED, "StaEquation", "Branch crosswalk must account for every branch")
    branches: list[StationBranch] = []
    start, label = 0.0, origin
    for part, branch_id in zip(equations, ids[:-1], strict=True):
        _fields(part, attrs=("staInternal", "staBack", "staAhead", "staIncrement"))
        if part.get("staIncrement", "increasing") != "increasing":
            raise ExchangeError(
                ExchangeStatus.UNSUPPORTED, "StaEquation/@staIncrement", "Decreasing labels are unmapped"
            )
        end = _attr(part, "staInternal") - origin
        branch = StationBranch(branch_id, start, end, label)
        if part.get("staBack") is not None:
            _check(_attr(part, "staBack"), branch.station_end_m, tol.position_m, "StaEquation/@staBack")
        branches.append(branch)
        start, label = end, _attr(part, "staAhead")
    branches.append(StationBranch(ids[-1], start, domain.length_m, label))
    return StationMap(domain.ref, domain.spatial_context, tuple(branches))


def _profile_id(ids: Iterator[str]) -> str:
    try:
        return next(ids)
    except StopIteration as exc:
        raise ExchangeError(ExchangeStatus.BLOCKED, "ProfAlign", "Missing profile element identity") from exc


def _profile_elements(points: tuple[_PVI, ...], ids: tuple[str, ...], length: float) -> tuple[VerticalElement, ...]:
    if len(points) < 2 or points[0].s_m != 0 or points[-1].s_m != length:
        raise ExchangeError(ExchangeStatus.INVALID, "ProfAlign", "PVI endpoints must cover the plan")
    if points[0].length_m or points[-1].length_m:
        raise ExchangeError(ExchangeStatus.UNSUPPORTED, "ProfAlign/ParaCurve", "Terminal PVI must be plain")

    grades: list[float] = []
    for a, b in pairwise(points):
        if b.s_m <= a.s_m:
            raise ExchangeError(ExchangeStatus.INVALID, "ProfAlign", "PVI abscissae must increase")
        grades.append((b.z_m - a.z_m) / (b.s_m - a.s_m))

    if not ids:
        raise ExchangeError(ExchangeStatus.BLOCKED, "ProfAlign", "Profile element crosswalk is absent")
    identities = iter(ids)
    elements: list[VerticalElement] = []
    s, z = 0.0, points[0].z_m
    for index, point in enumerate(points[1:], 1):
        incoming = grades[index - 1]
        half = point.length_m / 2
        start = point.s_m - half
        if start < s:
            raise ExchangeError(ExchangeStatus.INVALID, "ProfAlign/ParaCurve", "Curve extents overlap")
        if start > s:
            elements.append(GradeLine(_profile_id(identities), s, start, z, incoming))
        s, z = start, point.z_m - incoming * half
        if half:
            end = point.s_m + half
            outgoing = grades[index]
            curve = ParabolicCurve(_profile_id(identities), s, end, z, incoming, outgoing)
            elements.append(curve)
            s, z = end, curve.z_end_m
    if next(identities, None) is not None:
        raise ExchangeError(ExchangeStatus.BLOCKED, "ProfAlign", "Unused profile identities")
    return tuple(elements)


def _decode_profile(
    node: ET.Element, domain: AlignmentDomain, datum: str, binding: LandXMLBinding, origin: float
) -> VerticalProfile:
    _fields(node, "ProfAlign", attrs=("name",))
    profile = _one(node, "ProfAlign")
    _fields(profile, "PVI", "ParaCurve", attrs=("name",))
    if profile.get("name") != binding.component_id:
        raise ExchangeError(ExchangeStatus.BLOCKED, "ProfAlign/@name", "Profile name disagrees with component binding")
    points: list[_PVI] = []
    for part in profile:
        curved = part.tag == _q("ParaCurve")
        s, z = _pair(part, {"length"} if curved else set())
        length = _attr(part, "length") if curved else 0.0
        if curved and length <= 0:
            raise ExchangeError(ExchangeStatus.INVALID, "ParaCurve/@length", "Length must be positive")
        points.append(_PVI(s - origin, z, length))
    tol = binding.tolerance
    return VerticalProfile(
        domain.ref,
        domain.spatial_context,
        domain.length_m,
        datum,
        binding.level_model,
        binding.kind,
        binding.component_id,
        _profile_elements(tuple(points), binding.profile_element_ids, domain.length_m),
        tol.position_m,
        tol.grade,
        binding.grade_breaks_m,
    )


def read_landxml(data: bytes, binding: LandXMLBinding) -> EditableAlignment:
    """Read the bounded metric LandXML 1.2 prototype using a reviewed binding.

    Profile abscissae are continuous internal station (start plus engineering
    distance). Coordinates are north/east. The binding must match these exact
    bytes and the station, level and geometry mappings.
    """
    actual = make_exchange_evidence(_PROFILE, data)
    if binding.evidence.profile != actual.profile or binding.evidence.sha256 != actual.sha256:
        raise ExchangeError(ExchangeStatus.BLOCKED, "binding", "Profile or source digest mismatch")
    root = parse_exchange_xml(data)
    if root.tag != _q("LandXML") or root.get("version") != "1.2":
        raise ExchangeError(ExchangeStatus.UNSUPPORTED, "LandXML", "Expected LandXML 1.2")
    try:
        return _read_geometry(root, binding)
    except ExchangeError:
        raise
    except (ValueError, TypeError, OverflowError) as exc:
        raise ExchangeError(ExchangeStatus.INVALID, "Alignment", str(exc)) from exc


def _read_geometry(root: ET.Element, binding: LandXMLBinding) -> EditableAlignment:
    domain, frame = binding.project.resolve(EngineeringLocation(binding.alignment, binding.frame, 0))
    if (frame.horizontal_unit, frame.vertical_unit, frame.distance_basis) != ("m", "m", DistanceBasis.GROUND):
        raise ExchangeError(ExchangeStatus.UNSUPPORTED, "Units", "Expected ground distances and metre coordinates")
    if frame.coordinate_epoch is not None:
        raise ExchangeError(ExchangeStatus.BLOCKED, "CoordinateSystem", "Coordinate epoch mapping is unavailable")
    _fields(
        root,
        "Units",
        "CoordinateSystem",
        "Alignments",
        attrs=(
            "version",
            "date",
            "time",
            "language",
            "readOnly",
            "{http://www.w3.org/2001/XMLSchema-instance}schemaLocation",
        ),
    )
    read_only = root.get("readOnly", "false")
    if read_only in ("true", "1"):
        raise ExchangeError(ExchangeStatus.BLOCKED, "LandXML/@readOnly", "Source is marked read-only")
    if read_only not in ("false", "0"):
        raise ExchangeError(ExchangeStatus.INVALID, "LandXML/@readOnly", "Expected an XML boolean")
    units = _one(root, "Units")
    _fields(units, "Metric")
    metric = _one(units, "Metric")
    _fields(metric, attrs=(*_METRIC_UNITS, "angularUnit", "directionUnit", "elevationUnit"))
    for field, expected in _METRIC_UNITS.items():
        if metric.get(field) != expected:
            raise ExchangeError(ExchangeStatus.UNSUPPORTED, f"Metric/@{field}", f"Expected {expected}")
    if metric.get("elevationUnit", "meter") != "meter":
        raise ExchangeError(ExchangeStatus.UNSUPPORTED, "Metric/@elevationUnit", "Expected meter")
    for field in ("angularUnit", "directionUnit"):
        if metric.get(field, "radians") not in _ANGULAR_UNITS:
            raise ExchangeError(ExchangeStatus.INVALID, f"Metric/@{field}", "Unrecognised angular unit")
    coord = _one(root, "CoordinateSystem")
    _fields(coord, attrs=("name", "horizontalCoordinateSystemName", "verticalDatum"))
    if (coord.get("horizontalCoordinateSystemName"), coord.get("verticalDatum")) != (
        frame.horizontal_crs,
        frame.vertical_datum,
    ):
        raise ExchangeError(ExchangeStatus.BLOCKED, "CoordinateSystem", "CRS or vertical datum disagrees with binding")
    aligns = _one(root, "Alignments")
    _fields(aligns, "Alignment")
    alignment = _one(aligns, "Alignment")
    _fields(alignment, "CoordGeom", "StaEquation", "Profile", attrs=("name", "length", "staStart"))
    if alignment.get("name") != binding.alignment.entity_id:
        raise ExchangeError(ExchangeStatus.BLOCKED, "Alignment/@name", "Object name disagrees with binding")
    _check(_attr(alignment, "length"), domain.length_m, 0, "Alignment/@length")
    origin = _attr(alignment, "staStart")
    plan = _decode_plan(_one(alignment, "CoordGeom"), domain, binding)
    stations = _decode_stations(alignment, domain, binding.branch_ids, origin, binding.tolerance)
    profile = _decode_profile(_one(alignment, "Profile"), domain, frame.vertical_datum, binding, origin)
    return EditableAlignment(AlignmentGeometry(binding.project, plan, profile), stations)


def landxml_evidence(data: bytes) -> ExchangeEvidence:
    """Identify input bytes for an independently reviewed LandXML binding."""
    return make_exchange_evidence(_PROFILE, data)


def _put_point(node: ET.Element, tag: str, east: float, north: float) -> None:
    ET.SubElement(node, tag).text = f"{north!r} {east!r}"


def _put_plan(parent: ET.Element, elements: tuple[HorizontalElement, ...]) -> None:
    coord = ET.SubElement(parent, "CoordGeom")
    for part in elements:
        k0, k1 = part.start_curvature_per_m, part.end_curvature_per_m
        end_e, end_n, _, _ = _world(part, part.length_m)
        attrs = {"length": repr(part.length_m), "name": part.element_id}
        match part.kind:
            case HorizontalKind.TANGENT:
                node = ET.SubElement(coord, "Line", attrs)
            case HorizontalKind.ARC:
                attrs.update(radius=repr(abs(1 / k0)), rot="ccw" if k0 > 0 else "cw", crvType="arc")
                node = ET.SubElement(coord, "Curve", attrs)
            case HorizontalKind.CLOTHOID:
                if k0 * k1 < 0:
                    raise ExchangeError(ExchangeStatus.UNSUPPORTED, "Spiral/@rot", "Inflection needs two rotations")
                attrs.update(
                    radiusStart=repr(abs(1 / k0)) if k0 else "INF",
                    radiusEnd=repr(abs(1 / k1)) if k1 else "INF",
                    rot="ccw" if (k0 or k1) > 0 else "cw",
                    spiType="clothoid",
                )
                node = ET.SubElement(coord, "Spiral", attrs)
        _put_point(node, "Start", part.east_m, part.north_m)
        if part.kind == HorizontalKind.ARC:
            _put_point(
                node, "Center", part.east_m - sin(part.heading_rad) / k0, part.north_m + cos(part.heading_rad) / k0
            )
            if abs(k0 * part.length_m) < pi:
                _put_point(node, "PI", *_plan_ip(part, end_e, end_n))
        elif part.kind == HorizontalKind.CLOTHOID:
            _put_point(node, "PI", *_plan_ip(part, end_e, end_n))
        _put_point(node, "End", end_e, end_n)


def _encode_pvis(profile: VerticalProfile) -> tuple[_PVI, ...]:
    if profile.reference_offsets:
        raise ExchangeError(ExchangeStatus.BLOCKED, "reference_offsets", "No mapping for alternate level models")
    elements = profile.elements
    points = [_PVI(0, elements[0].z_start_m)]
    for index, part in enumerate(elements):
        if isinstance(part, ParabolicCurve):
            half = part.length_m / 2
            points.append(_PVI(part.s_start_m + half, part.z_start_m + part.grade_start_dz_ds * half, part.length_m))
        elif index < len(elements) - 1 and isinstance(elements[index + 1], GradeLine):
            points.append(_PVI(part.s_end_m, part.z_end_m))
    points.append(_PVI(profile.plan_length_m, elements[-1].z_end_m))
    return tuple(points)


def _make_landxml(record: EditableAlignment, timestamp: datetime) -> bytes:
    geo = record.geometry
    domain, frame = geo.project.resolve(record.stations.location(0))
    branches = record.stations.branches
    origin = branches[0].station_start_m
    root = ET.Element(
        "LandXML",
        version="1.2",
        xmlns=_NS,
        date=timestamp.date().isoformat(),
        time=timestamp.time().isoformat(timespec="seconds"),
    )
    ET.SubElement(ET.SubElement(root, "Units"), "Metric", _METRIC_UNITS, elevationUnit="meter")
    ET.SubElement(
        root,
        "CoordinateSystem",
        name=frame.ref.entity_id,
        horizontalCoordinateSystemName=frame.horizontal_crs,
        verticalDatum=frame.vertical_datum,
    )
    node = ET.SubElement(
        ET.SubElement(root, "Alignments"),
        "Alignment",
        name=domain.ref.entity_id,
        length=repr(domain.length_m),
        staStart=repr(origin),
    )
    _put_plan(node, geo.plan.elements)
    for back, ahead in pairwise(branches):
        ET.SubElement(
            node,
            "StaEquation",
            staInternal=repr(origin + ahead.s_start_m),
            staBack=repr(back.station_end_m),
            staAhead=repr(ahead.station_start_m),
        )
    profile = ET.SubElement(
        ET.SubElement(node, "Profile", name=geo.profile.component_id), "ProfAlign", name=geo.profile.component_id
    )
    for pvi in _encode_pvis(geo.profile):
        curved = bool(pvi.length_m)
        attrs = {"length": repr(pvi.length_m)} if curved else {}
        ET.SubElement(profile, "ParaCurve" if curved else "PVI", attrs).text = f"{origin + pvi.s_m!r} {pvi.z_m!r}"
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def write_landxml(record: EditableAlignment, *, timestamp: datetime, tolerance: ExchangeTolerance) -> LandXMLArtifact:
    """Write the supported LandXML subset and return its digest-bound companion metadata.

    An internal decode checks preservation within the caller's declared
    tolerance. Native editability and schema conformance are unqualified.
    """
    data = _make_landxml(record, timestamp)
    geo = record.geometry
    profile = geo.profile
    binding = LandXMLBinding(
        landxml_evidence(data),
        geo.project,
        profile.alignment,
        profile.spatial_context,
        profile.level_model,
        profile.kind,
        profile.component_id,
        tuple(p.element_id for p in geo.plan.elements),
        tuple(p.element_id for p in profile.elements),
        tuple(b.branch_id for b in record.stations.branches),
        profile.grade_breaks_m,
        tolerance,
    )
    try:
        _compare(record, read_landxml(data, binding), tolerance)
    except ExchangeError as exc:
        raise ExchangeError(ExchangeStatus.BLOCKED, exc.field, f"Export would lose meaning: {exc.reason}") from exc
    return LandXMLArtifact(data, binding)


def _compare(source: EditableAlignment, result: EditableAlignment, tol: ExchangeTolerance) -> None:
    if source.stations != result.stations:
        raise ExchangeError(ExchangeStatus.BLOCKED, "StaEquation", "Canonical station partition changed")
    for a, b in zip(source.geometry.plan.elements, result.geometry.plan.elements, strict=True):
        if (a.element_id, a.kind, a.start_s_m, a.length_m) != (b.element_id, b.kind, b.start_s_m, b.length_m):
            raise ExchangeError(ExchangeStatus.BLOCKED, "CoordGeom", "Plan identity or canonical partition changed")
        _check(hypot(a.east_m - b.east_m, a.north_m - b.north_m), 0, tol.position_m, "CoordGeom/Start")
        _check(abs(remainder(a.heading_rad - b.heading_rad, tau)), 0, tol.heading_rad, "CoordGeom/Heading")
        for ca, cb in (
            (a.start_curvature_per_m, b.start_curvature_per_m),
            (a.end_curvature_per_m, b.end_curvature_per_m),
        ):
            # Compare curvature by its contribution to turn over the element.
            _check(ca * a.length_m, cb * b.length_m, tol.heading_rad, "CoordGeom/Curvature")
    for a, b in zip(source.geometry.profile.elements, result.geometry.profile.elements, strict=True):
        if (type(a), a.element_id, a.s_start_m, a.s_end_m) != (type(b), b.element_id, b.s_start_m, b.s_end_m):
            raise ExchangeError(ExchangeStatus.BLOCKED, "ProfAlign", "Profile identity or canonical partition changed")
        _check(a.z_start_m, b.z_start_m, tol.position_m, "ProfAlign/Elevation")
        _check(a.z_end_m, b.z_end_m, tol.position_m, "ProfAlign/Elevation")
        _check(a.grade_start_dz_ds, b.grade_start_dz_ds, tol.grade, "ProfAlign/Grade")
        _check(a.grade_end_dz_ds, b.grade_end_dz_ds, tol.grade, "ProfAlign/Grade")
