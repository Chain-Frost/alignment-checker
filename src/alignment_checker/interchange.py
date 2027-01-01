"""Bounded interchange primitives for editable alignment prototypes."""

from dataclasses import dataclass
from enum import StrEnum, auto
from hashlib import sha256
from re import compile as compile_pattern
from xml.etree import ElementTree as ET

from alignment_checker._validation import finite_number
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.stationing import StationMap

_XML_DOUBLE = compile_pattern(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")


class ExchangeStatus(StrEnum):
    """Status of the requested exchange operation."""

    COMPLETE = auto()
    BLOCKED = auto()
    INVALID = auto()
    UNSUPPORTED = auto()


class ExchangeError(ValueError):
    """A field-specific failure with no output artifact."""

    def __init__(self, status: ExchangeStatus, field: str, reason: str) -> None:
        """Record the failed field and cause."""
        self.status = status
        self.field = field
        self.reason = reason
        super().__init__(f"{field}: {reason}")


@dataclass(frozen=True, slots=True)
class EditableAlignment:
    """Canonical editable plan, profile and station map of one project revision."""

    geometry: AlignmentGeometry
    stations: StationMap

    def __post_init__(self) -> None:
        """Validate stationing against the exact alignment and frame."""
        self.geometry.project.validate_station_map(self.stations)
        if self.stations.alignment != self.geometry.plan.domain.ref:
            raise ValueError("Stationing and geometry refer to different alignments")


@dataclass(frozen=True, slots=True)
class ExchangeTolerance:
    """Caller-declared absolute mapping tolerances in metres, radians and grade."""

    position_m: float
    heading_rad: float
    grade: float

    def __post_init__(self) -> None:
        """Require finite nonnegative tolerances."""
        for name in ("position_m", "heading_rad", "grade"):
            value = finite_number(getattr(self, name), name)
            if value < 0:
                raise ValueError(f"{name} must be nonnegative")
            object.__setattr__(self, name, value)


@dataclass(frozen=True, slots=True)
class ExchangeEvidence:
    """Identify the bytes and profile of a prototype operation.

    Format and native qualification are separate from checking the supported
    field mapping. Both qualification flags default to false.
    """

    profile: str
    sha256: str
    schema_validated: bool = False
    native_qualified: bool = False


def make_exchange_evidence(profile: str, source: bytes) -> ExchangeEvidence:
    """Digest XML bytes without qualifying their contents."""
    return ExchangeEvidence(profile, sha256(source).hexdigest())


class _BoundedTree(ET.TreeBuilder):
    def __init__(self) -> None:
        super().__init__()
        self.depth = 0
        self.elements = 0

    def start(self, tag: str, attrs: dict[str, str]) -> ET.Element:
        self.depth += 1
        self.elements += 1
        if self.depth > 32 or self.elements > 50_000:
            raise ExchangeError(ExchangeStatus.BLOCKED, "/", "XML structural limit exceeded")
        return super().start(tag, attrs)

    def end(self, tag: str) -> ET.Element:
        self.depth -= 1
        return super().end(tag)

    def doctype(self, name: str, pubid: str | None, system: str | None) -> None:
        raise ExchangeError(ExchangeStatus.BLOCKED, "/", "Document type declarations are prohibited")

    def pi(self, target: str, text: str | None = None) -> ET.Element:
        raise ExchangeError(ExchangeStatus.BLOCKED, "/", "Processing instructions are prohibited")


def parse_exchange_xml(data: bytes) -> ET.Element:
    """Parse bounded XML bytes without DTDs, processing instructions or loading external resources."""
    if len(data) > 4 * 1024 * 1024:
        raise ExchangeError(ExchangeStatus.BLOCKED, "/", "XML byte limit exceeded")
    try:
        # Doctype parsing is intercepted by _BoundedTree. No XInclude or XSD loader is invoked.
        parser = ET.XMLParser(target=_BoundedTree())  # noqa: S314
        parser.feed(data)
        return parser.close()
    except (ET.ParseError, LookupError) as exc:
        raise ExchangeError(ExchangeStatus.INVALID, "/", str(exc)) from exc


def check_xml_fields(
    node: ET.Element, allowed: set[str], attributes: set[str] | None = None, *, allow_text: bool = False
) -> None:
    """Reject XML fields outside the adapter-specific allowlist."""
    if attributes is None:
        attributes = set()
    for name in node.attrib.keys() - attributes:
        raise ExchangeError(ExchangeStatus.UNSUPPORTED, f"{node.tag}/@{name}", "Unmapped attribute")
    if (not allow_text and (node.text or "").strip(" \t\r\n")) or any(
        (child.tail or "").strip(" \t\r\n") for child in node
    ):
        raise ExchangeError(ExchangeStatus.INVALID, node.tag, "Unexpected text content")
    for child in node:
        if child.tag not in allowed:
            raise ExchangeError(ExchangeStatus.UNSUPPORTED, child.tag, "Unmapped element")


def require_xml_element(node: ET.Element, tag: str) -> ET.Element:
    """Require exactly one direct child with the given qualified tag."""
    matches = node.findall(tag)
    if len(matches) != 1:
        raise ExchangeError(ExchangeStatus.INVALID, f"{node.tag}/{tag}", "Expected exactly one element")
    return matches[0]


def read_xml_text(node: ET.Element, attributes: set[str] | None = None) -> str:
    """Read nonempty leaf text with an explicit attribute allowlist."""
    check_xml_fields(node, set(), attributes, allow_text=True)
    value = (node.text or "").strip(" \t\r\n")
    if not value:
        raise ExchangeError(ExchangeStatus.INVALID, node.tag, "Expected a nonempty value")
    return value


def read_xml_number(value: str | None, field: str) -> float:
    """Read a finite floating-point XML field."""
    lexical = value.strip(" \t\r\n") if value is not None else ""
    try:
        if _XML_DOUBLE.fullmatch(lexical) is None:
            raise ValueError
        return finite_number(float(lexical), field)
    except ValueError as exc:
        raise ExchangeError(ExchangeStatus.INVALID, field, "Expected a finite number") from exc
