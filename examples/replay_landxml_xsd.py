"""Verify generated or captured LandXML controls against the recorded LandXML 1.2 XSD."""

import argparse
import json
import platform
from collections.abc import Iterable
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from hashlib import sha256
from importlib import import_module
from importlib.metadata import version
from math import pi
from pathlib import Path
from typing import Protocol, cast

from alignment_checker.contracts import RevisionRef
from alignment_checker.geometry import ReferenceKind
from alignment_checker.horizontal import HorizontalAlignment, HorizontalElement, HorizontalKind
from alignment_checker.interchange import EditableAlignment, ExchangeTolerance
from alignment_checker.interchange_landxml import LandXMLBinding, landxml_evidence, read_landxml, write_landxml
from alignment_checker.project import AlignmentDomain, DistanceBasis, ProjectSnapshot, SpatialContext
from alignment_checker.provider import AlignmentGeometry
from alignment_checker.stationing import StationBranch, StationMap
from alignment_checker.vertical import GradeLine, ParabolicCurve, VerticalProfile
from examples.native_control import control

SCHEMA_URL = "http://www.landxml.org/schema/LandXML-1.2/LandXML-1.2.xsd"
SCHEMA_SHA256 = "f4f732341970a923943f94592a3fde0838534515d564a699761e85420fad4d77"
HISTORICAL_CONTROL_REVISION = "9ad6b875089ae12117c13918d6eb06cf93601e61"
HISTORICAL_CONTROL_SHA256 = {
    "branch-collision-source": "e22a6ba31e7c7fcc78192ad55b544d8e1076f9fc5f975f411d8b951a5c3af8ca",
    "station-edit-export": "9a31fcb9e9a6d813e74bc989fbd140f0e0da15c0c4a3d031e8772b00a7c28bd5",
    "arc-parabola-export": "0aaa3a02d550a5cd30cbfc29daf57e8f95c7ad6bb52945a847d1ae2980dced4f",
    "clothoid-export": "d11deddb149ed85f859d4424f5fe72f4578a44ceb731e3164a2653aa90108e40",
    "level-native-control-export": "4837518c771524c238c1946a216a85f71a3540e992d10b0f134720021135bb5d",
}

# The negative fixtures are later mutations, distinct from the five historical exports.
_NEGATIVE_SHA256 = {
    "missing-required-date": "685f7ef2538c41230d34975282a86d9a68d0d2ad6c9261f39e7db9a19d62e6b2",
    "invalid-linear-unit": "9e17a36d1443bcb3ef5cf71091ff7323c1d61bded92242923465f0272868b42b",
    "undeclared-coordinate-geometry": "86f978557bdff140e93a66736d9b57445c366201a1c6462e23627e8165e541ae",
}

_SOURCE = Path(__file__).resolve().parents[1] / "tests" / "data" / "interchange" / "branch-collision.xml"
_TOLERANCE = ExchangeTolerance(1e-9, 1e-12, 1e-12)
_TIMESTAMP = datetime.fromisoformat("2027-01-01T00:00:00")
_FRAME = SpatialContext(RevisionRef("P", "frame", "1"), "local EN", "local Z", "m", "m", DistanceBasis.GROUND)
_LEVEL = RevisionRef("P", "level", "1")
_EXPECTED_ERRORS: dict[str, tuple[str, ...]] = {
    "branch-collision-source": (),
    "station-edit-export": (),
    "arc-parabola-export": (),
    "clothoid-export": (),
    "level-native-control-export": (),
    "missing-required-date": ("SCHEMAV_CVC_COMPLEX_TYPE_4",),
    "invalid-linear-unit": ("SCHEMAV_CVC_ENUMERATION_VALID",),
    "undeclared-coordinate-geometry": ("SCHEMAV_ELEMENT_CONTENT",),
}


@dataclass(frozen=True, slots=True)
class Control:
    """XML bytes and the expected XSD outcome."""

    name: str
    data: bytes
    expected_valid: bool


@dataclass(frozen=True, slots=True)
class Observation:
    """Hash and independent validator result for one control."""

    name: str
    sha256: str
    expected_valid: bool
    observed_valid: bool
    expected_error_types: tuple[str, ...]
    error_types: tuple[str, ...]
    expected_sha256: str | None = None

    @property
    def schema_matches_expectation(self) -> bool:
        """Compare the XSD validity and validator diagnostics."""
        return self.observed_valid == self.expected_valid and self.error_types == self.expected_error_types


class _ErrorEntry(Protocol):
    @property
    def type_name(self) -> str: ...


class _Schema(Protocol):
    @property
    def error_log(self) -> Iterable[_ErrorEntry]: ...
    def validate(self, document: object, /) -> bool: ...


class _Etree(Protocol):
    LIBXML_VERSION: tuple[int, ...]

    def XMLParser(self, *, load_dtd: bool, no_network: bool, resolve_entities: bool) -> object: ...
    def fromstring(self, data: bytes, parser: object, /) -> object: ...
    def XMLSchema(self, document: object, /) -> _Schema: ...


def _project(length: float, revision: str = "1") -> tuple[ProjectSnapshot, AlignmentDomain]:
    domain = AlignmentDomain(RevisionRef("P", "road", revision), _FRAME.ref, length)
    return ProjectSnapshot(RevisionRef("P", "snapshot", revision), (_FRAME,), (domain,)), domain


def _station_edit(data: bytes) -> bytes:
    project, domain = _project(100)
    decoded = read_landxml(
        data,
        LandXMLBinding(
            landxml_evidence(data),
            project,
            domain.ref,
            _FRAME.ref,
            _LEVEL,
            ReferenceKind.SUBGRADE,
            "centre",
            ("P1",),
            ("V-back", "V-ahead"),
            ("back", "ahead"),
            (),
            _TOLERANCE,
        ),
    )
    project, domain = _project(100, "2")
    plan = replace(decoded.geometry.plan, domain=domain)
    profile = replace(
        decoded.geometry.profile,
        alignment=domain.ref,
        elements=(decoded.geometry.profile.elements[0], ParabolicCurve("V-ahead", 50, 100, 11, 0.02, 0.12)),
    )
    edited = EditableAlignment(
        AlignmentGeometry(project, plan, profile), replace(decoded.stations, alignment=domain.ref)
    )
    return write_landxml(edited, timestamp=_TIMESTAMP, tolerance=_TOLERANCE).data


def _geometry_export(
    project: ProjectSnapshot,
    domain: AlignmentDomain,
    elements: tuple[HorizontalElement, ...],
    vertical: GradeLine | ParabolicCurve,
    branches: tuple[StationBranch, ...],
) -> bytes:
    plan = HorizontalAlignment(domain, elements, _TOLERANCE.position_m, _TOLERANCE.heading_rad)
    profile = VerticalProfile(
        domain.ref,
        _FRAME.ref,
        domain.length_m,
        _FRAME.vertical_datum,
        _LEVEL,
        ReferenceKind.SUBGRADE,
        "centre",
        (vertical,),
    )
    stations = StationMap(domain.ref, _FRAME.ref, branches)
    editable = EditableAlignment(AlignmentGeometry(project, plan, profile), stations)
    return write_landxml(editable, timestamp=_TIMESTAMP, tolerance=_TOLERANCE).data


def controls() -> tuple[Control, ...]:
    """Construct the five recorded controls and three schema counterexamples."""
    source = _SOURCE.read_bytes()
    arc_length = 20 + 5 * pi
    project, domain = _project(arc_length)
    arc = _geometry_export(
        project,
        domain,
        (
            HorizontalElement("L", HorizontalKind.TANGENT, 0, 20, 0, 0, 0),
            HorizontalElement("A", HorizontalKind.ARC, 20, 5 * pi, 20, 0, 0, 0.1, 0.1),
        ),
        ParabolicCurve("V", 0, arc_length, 100, 0.02, 0.02 - 0.0002 * arc_length),
        (StationBranch("back", 0, 20, 0), StationBranch("ahead", 20, arc_length, 100)),
    )
    spiral_length = 20.0
    project, domain = _project(spiral_length)
    spiral = _geometry_export(
        project,
        domain,
        (HorizontalElement("T", HorizontalKind.CLOTHOID, 0, spiral_length, 0, 0, 0, 0, 0.01),),
        GradeLine("V", 0, spiral_length, 100, 0.02),
        (StationBranch("one", 0, spiral_length, 0),),
    )
    return (
        Control("branch-collision-source", source, True),
        Control("station-edit-export", _station_edit(source), True),
        Control("arc-parabola-export", arc, True),
        Control("clothoid-export", spiral, True),
        Control("level-native-control-export", control().data, True),
        Control("missing-required-date", source.replace(b' date="2027-01-01"', b"", 1), False),
        Control("invalid-linear-unit", source.replace(b'linearUnit="meter"', b'linearUnit="unknown"', 1), False),
        Control(
            "undeclared-coordinate-geometry", source.replace(b"<CoordGeom>", b"<CoordGeom><UnknownGeometry/>", 1), False
        ),
    )


def _captured_controls(directory: Path) -> tuple[Control, ...]:
    expected = {f"{name}.xml" for name in _EXPECTED_ERRORS}
    observed = {p.name for p in directory.iterdir() if p.suffix.lower() == ".xml"}
    if observed != expected:
        raise ValueError(
            f"Capture file mismatch. Missing {sorted(expected - observed)}, extra {sorted(observed - expected)}."
        )
    return tuple(
        Control(name, (directory / f"{name}.xml").read_bytes(), not errors) for name, errors in _EXPECTED_ERRORS.items()
    )


def _replay(schema_path: Path, controls_dir: Path | None = None) -> tuple[dict[str, object], bool]:
    schema_bytes = schema_path.read_bytes()
    digest = sha256(schema_bytes).hexdigest()
    if digest != SCHEMA_SHA256:
        raise ValueError(f"LandXML 1.2 XSD SHA-256 mismatch. Expected {SCHEMA_SHA256}, got {digest}.")

    cases = controls() if controls_dir is None else _captured_controls(controls_dir)
    expected_cases = tuple((name, not errors) for name, errors in _EXPECTED_ERRORS.items())
    observed_cases = tuple((case.name, case.expected_valid) for case in cases)
    if observed_cases != expected_cases:
        raise ValueError(
            f"LandXML XSD control manifest mismatch. Expected these ordered identities and validity flags: "
            f"{expected_cases}. Got {observed_cases}."
        )

    try:
        etree = cast("_Etree", import_module("lxml.etree"))
    except ImportError as exc:
        raise RuntimeError("The replay requires lxml in the Python 3.14 environment.") from exc

    parser = etree.XMLParser(load_dtd=False, no_network=True, resolve_entities=False)
    schema = etree.XMLSchema(etree.fromstring(schema_bytes, parser))
    observations: list[Observation] = []
    for case in cases:
        observed_valid = schema.validate(etree.fromstring(case.data, parser))
        observations.append(
            Observation(
                case.name,
                sha256(case.data).hexdigest(),
                case.expected_valid,
                observed_valid,
                _EXPECTED_ERRORS[case.name],
                tuple(error.type_name for error in schema.error_log),
                (HISTORICAL_CONTROL_SHA256 if case.expected_valid else _NEGATIVE_SHA256)[case.name],
            )
        )
    schema_checks_match = all(result.schema_matches_expectation for result in observations)
    historical_hashes_match = all(
        result.sha256 == result.expected_sha256 for result in observations if result.expected_valid
    )
    negative_hashes_match = all(
        result.sha256 == result.expected_sha256 for result in observations if not result.expected_valid
    )
    passed = schema_checks_match and historical_hashes_match and negative_hashes_match
    receipt: dict[str, object] = {
        "receipt_version": 4,
        "input_mode": "generated" if controls_dir is None else "captured",
        "negative_hashes_match": negative_hashes_match,
        "schema_url": SCHEMA_URL,
        "schema_sha256": digest,
        "schema_bytes": len(schema_bytes),
        "runner_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
        "environment": {
            "platform": platform.system(),
            "machine": platform.machine(),
            "python_implementation": platform.python_implementation(),
            "python": platform.python_version(),
            "numpy": version("numpy"),
            "scipy": version("scipy"),
            "lxml": version("lxml"),
            "libxml2": ".".join(map(str, etree.LIBXML_VERSION)),
        },
        "historical_control_revision": HISTORICAL_CONTROL_REVISION,
        "historical_hashes_match": historical_hashes_match,
        "schema_checks_match": schema_checks_match,
        "passed": passed,
        "controls": [asdict(result) for result in observations],
    }
    return receipt, passed


def main(argv: list[str] | None = None) -> int:
    """Print a JSON receipt and return nonzero on missing or mismatched evidence."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schema", type=Path, required=True, help="Local copy of the recorded LandXML 1.2 XSD")
    parser.add_argument(
        "--controls-dir", type=Path, help="Validate the eight captured XML files instead of generating them"
    )
    args = parser.parse_args(argv)
    schema_path = cast("Path", args.schema)
    try:
        receipt, passed = _replay(schema_path, cast("Path | None", args.controls_dir))
    except (OSError, RuntimeError, SyntaxError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(receipt, indent=2))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
