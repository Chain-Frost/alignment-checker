"""Portable handling of the documented 12dXML Super Alignment parts subset."""

from dataclasses import dataclass
from itertools import pairwise
from xml.etree import ElementTree as ET

from alignment_checker._validation import finite_number, validate_identifier
from alignment_checker.contracts import RevisionRef
from alignment_checker.geometry import Approach, ReferenceKind, SampleQuery
from alignment_checker.interchange import (
    ExchangeError,
    ExchangeEvidence,
    ExchangeStatus,
    check_xml_fields,
    make_exchange_evidence,
    parse_exchange_xml,
    read_xml_number,
    read_xml_text,
    require_xml_element,
)
from alignment_checker.project import DistanceBasis, ProjectSnapshot
from alignment_checker.stationing import StationMap

_PROFILE = "12d Model 15 C1r / Super Alignment HIP/VIP fragment prototype 1"
_TRANSITIONS = frozenset(
    {
        "clothoid",
        "cubic parabola",
        "westrail cubic spiral",
        "cubic spiral",
        "natural clothoid",
        "bloss",
        "sinusoidal",
        "cosinusoidal",
    }
)


@dataclass(frozen=True, slots=True)
class TwelveDPart:
    """An ordered HIP or VIP with its native part ID and defining values.

    Horizontal ordinates are east and north. Vertical ordinates are continuous
    chainage and elevation. Radius and lengths are in metres. The part tag
    determines which parameters carry meaning.
    """

    method: str
    part_id: int
    x: float
    y: float
    radius_m: float | None = None
    length_m: float | None = None
    lead_m: float | None = None
    trail_m: float | None = None
    transition_type: str | None = None

    def __post_init__(self) -> None:
        """Validate construction parameters and native ID syntax."""
        if type(self.part_id) is not int or self.part_id <= 0 or self.part_id % 100:
            raise ExchangeError(ExchangeStatus.INVALID, "id", "Part IDs must be positive multiples of 100")
        fields: dict[str, set[str]] = {
            "ip": set(),
            "arc": {"radius_m"},
            "length": {"length_m"},
            "spiral": {"radius_m", "lead_m", "trail_m"},
        }
        if self.method not in fields:
            raise ExchangeError(ExchangeStatus.UNSUPPORTED, self.method, "Unsupported IP construction method")
        for field in ("x", "y", "radius_m", "length_m", "lead_m", "trail_m"):
            value = getattr(self, field)
            if field not in ("x", "y") and (value is not None) != (field in fields[self.method]):
                raise ExchangeError(ExchangeStatus.INVALID, field, f"Field disagrees with method {self.method}")
            if value is not None:
                numeric = finite_number(value, field)
                if field in ("radius_m", "length_m") and numeric <= 0:
                    raise ExchangeError(ExchangeStatus.INVALID, field, "Value must be positive")
                if field in ("lead_m", "trail_m") and numeric < 0:
                    raise ExchangeError(ExchangeStatus.INVALID, field, "Value must be nonnegative")
                object.__setattr__(self, field, numeric)
        if self.transition_type is not None and (self.method != "spiral" or self.transition_type not in _TRANSITIONS):
            raise ExchangeError(ExchangeStatus.UNSUPPORTED, "transition_type", "Unknown transition name or context")


@dataclass(frozen=True, slots=True)
class TwelveDSuperAlignment:
    """A parts-only open Super Alignment with documented construction types."""

    name: str
    horizontal: tuple[TwelveDPart, ...]
    vertical: tuple[TwelveDPart, ...]
    spiral_type: str | None = None

    def __post_init__(self) -> None:
        """Validate editable structure, identity and explicit transition semantics."""
        validate_identifier(self.name)
        if self.spiral_type is not None and self.spiral_type not in _TRANSITIONS:
            raise ExchangeError(ExchangeStatus.UNSUPPORTED, "spiral_type", "Unknown default transition type")
        for parts, field in ((self.horizontal, "horizontal_parts"), (self.vertical, "vertical_parts")):
            if type(parts) is not tuple or len(parts) < 2:
                raise ExchangeError(ExchangeStatus.INVALID, field, "Expected at least two ordered IPs")
            if parts[0].method != "ip" or parts[-1].method != "ip":
                raise ExchangeError(ExchangeStatus.UNSUPPORTED, field, "Terminal construction must be plain IP")
        ids = [part.part_id for part in self.horizontal + self.vertical]
        if len(ids) != len(set(ids)):
            raise ExchangeError(ExchangeStatus.INVALID, "id", "Part IDs must be unique across the alignment")
        if any(p.method not in ("ip", "length") for p in self.vertical):
            raise ExchangeError(
                ExchangeStatus.UNSUPPORTED, "vertical_parts", "Only IP and parabola by length are mapped"
            )
        if any(b.x <= a.x for a, b in pairwise(self.vertical)):
            raise ExchangeError(ExchangeStatus.INVALID, "vertical_parts", "VIP chainages must increase")
        if any((b.x, b.y) == (a.x, a.y) for a, b in pairwise(self.horizontal)):
            raise ExchangeError(ExchangeStatus.INVALID, "horizontal_parts", "Adjacent HIPs must differ")
        if any(p.method == "spiral" and not (p.transition_type or self.spiral_type) for p in self.horizontal):
            raise ExchangeError(ExchangeStatus.BLOCKED, "transition_type", "Spiral type must be explicit")


@dataclass(frozen=True, slots=True)
class TwelveDContext:
    """Engineer-supplied frame and level mapping for a permitted fragment.

    The format fragment carries no datum, unit, level model or branch IDs.
    The use reference identifies the authorised source or export approval.
    """

    authorisation_ref: str
    project: ProjectSnapshot
    stations: StationMap
    level_model: RevisionRef
    kind: ReferenceKind
    component_id: str

    def __post_init__(self) -> None:
        """Block equations and frame semantics outside the documented subset."""
        validate_identifier(self.authorisation_ref)
        self.project.validate_station_map(self.stations)
        if len(self.stations.branches) != 1:
            raise ExchangeError(
                ExchangeStatus.BLOCKED, "station_equations", "Super Alignment parts do not encode branches"
            )
        location = self.stations.location(0)
        _, frame = self.project.resolve(location)
        if (frame.horizontal_unit, frame.vertical_unit, frame.distance_basis, frame.coordinate_epoch) != (
            "m",
            "m",
            DistanceBasis.GROUND,
            None,
        ):
            raise ExchangeError(ExchangeStatus.BLOCKED, "spatial_context", "Expected a static metre ground frame")
        SampleQuery(
            location, self.level_model, self.kind, self.component_id, frame.vertical_datum, Approach.FROM_HIGHER_S
        )


@dataclass(frozen=True, slots=True)
class TwelveDArtifact:
    """Exact fragment bytes with evidence and the required spatial/level companion."""

    data: bytes
    evidence: ExchangeEvidence
    context: TwelveDContext


def _read_parts(container: ET.Element, methods: set[str]) -> tuple[TwelveDPart, ...]:
    check_xml_fields(container, methods)
    parts: list[TwelveDPart] = []
    for node in container:
        tags: dict[str, set[str]] = {
            "ip": set(),
            "arc": {"r"},
            "length": {"l"},
            "spiral": {"r", "l1", "l2", "transition_type"},
        }
        check_xml_fields(node, {"id", "x", "y"} | tags[node.tag])
        part_id = read_xml_text(require_xml_element(node, "id"))
        if not part_id.isascii() or not part_id.isdecimal() or len(part_id) > 19:
            raise ExchangeError(ExchangeStatus.INVALID, "id", "Expected a positive decimal part ID")
        radius = _leaf_number(node, "r") if node.tag in {"arc", "spiral"} else None
        length = _leaf_number(node, "l") if node.tag == "length" else None
        lead = _leaf_number(node, "l1") if node.tag == "spiral" else None
        trail = _leaf_number(node, "l2") if node.tag == "spiral" else None
        transition = (
            read_xml_text(require_xml_element(node, "transition_type"))
            if node.find("transition_type") is not None
            else None
        )
        parts.append(
            TwelveDPart(
                node.tag,
                int(part_id),
                _leaf_number(node, "x"),
                _leaf_number(node, "y"),
                radius,
                length,
                lead,
                trail,
                transition,
            )
        )
    return tuple(parts)


def _leaf_number(node: ET.Element, tag: str) -> float:
    return read_xml_number(read_xml_text(require_xml_element(node, tag)), tag)


def twelved_evidence(data: bytes) -> ExchangeEvidence:
    """Identify the exact authorised bytes of a supported source fragment."""
    return make_exchange_evidence(_PROFILE, data)


def read_twelved_parts(artifact: TwelveDArtifact) -> TwelveDSuperAlignment:
    """Decode an authorised parts-only fragment with exact companion provenance."""
    actual = twelved_evidence(artifact.data)
    if artifact.evidence.profile != actual.profile or artifact.evidence.sha256 != actual.sha256:
        raise ExchangeError(ExchangeStatus.BLOCKED, "binding", "Profile or source digest mismatch")
    node = parse_exchange_xml(artifact.data)
    if node.tag != "string_super_alignment":
        raise ExchangeError(ExchangeStatus.UNSUPPORTED, node.tag, "Expected the documented Super Alignment fragment")
    check_xml_fields(
        node,
        {
            "name",
            "chainage",
            "spiral_type",
            "closed",
            "horizontal_ips_only",
            "vertical_ips_only",
            "horizontal_parts",
            "vertical_parts",
        },
    )
    for tag, wanted in (("closed", "false"), ("horizontal_ips_only", "true"), ("vertical_ips_only", "true")):
        if read_xml_text(require_xml_element(node, tag)) != wanted:
            raise ExchangeError(ExchangeStatus.UNSUPPORTED, tag, f"Prototype requires {wanted}")
    origin = artifact.context.stations.branches[0].station_start_m
    if _leaf_number(node, "chainage") != origin:
        raise ExchangeError(ExchangeStatus.BLOCKED, "chainage", "Origin disagrees with companion")
    spiral_type = (
        read_xml_text(require_xml_element(node, "spiral_type")) if node.find("spiral_type") is not None else None
    )
    result = TwelveDSuperAlignment(
        read_xml_text(require_xml_element(node, "name")),
        _read_parts(require_xml_element(node, "horizontal_parts"), {"ip", "arc", "length", "spiral"}),
        _read_parts(require_xml_element(node, "vertical_parts"), {"ip", "length"}),
        spiral_type,
    )
    if result.name != artifact.context.stations.alignment.entity_id:
        raise ExchangeError(ExchangeStatus.BLOCKED, "name", "Alignment identity disagrees with companion")
    if result.vertical[0].x != origin or result.vertical[-1].x - origin != artifact.context.stations.length_m:
        raise ExchangeError(ExchangeStatus.BLOCKED, "vertical_parts", "VIP profile does not cover the bound domain")
    return result


def _put_parts(node: ET.Element, name: str, parts: tuple[TwelveDPart, ...]) -> None:
    parent = ET.SubElement(node, name)
    for part in parts:
        tag = ET.SubElement(parent, part.method)
        ET.SubElement(tag, "id").text = str(part.part_id)
        if part.transition_type is not None:
            ET.SubElement(tag, "transition_type").text = part.transition_type
        for key, value in (
            ("r", part.radius_m),
            ("l", part.length_m),
            ("l1", part.lead_m),
            ("l2", part.trail_m),
            ("x", part.x),
            ("y", part.y),
        ):
            if value is not None:
                ET.SubElement(tag, key).text = repr(value)


def write_twelved_parts(parts: TwelveDSuperAlignment, context: TwelveDContext) -> TwelveDArtifact:
    """Emit a documented Super Alignment fragment and mandatory companion.

    Geometry solving, complete archive framing and native qualification are
    separate operations. Unsupported station equations block construction of
    the context before any output is written.
    """
    node = ET.Element("string_super_alignment")
    ET.SubElement(node, "name").text = parts.name
    ET.SubElement(node, "chainage").text = repr(context.stations.branches[0].station_start_m)
    if parts.spiral_type is not None:
        ET.SubElement(node, "spiral_type").text = parts.spiral_type
    ET.SubElement(node, "closed").text = "false"
    ET.SubElement(node, "horizontal_ips_only").text = "true"
    ET.SubElement(node, "vertical_ips_only").text = "true"
    _put_parts(node, "horizontal_parts", parts.horizontal)
    _put_parts(node, "vertical_parts", parts.vertical)
    data = ET.tostring(node, encoding="utf-8", xml_declaration=True)
    artifact = TwelveDArtifact(data, twelved_evidence(data), context)
    if read_twelved_parts(artifact) != parts:
        raise ExchangeError(ExchangeStatus.BLOCKED, node.tag, "Construction part round trip differs")
    return artifact
