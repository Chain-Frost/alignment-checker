"""Offline versioned profile sampling over bounded JSON messages."""

import json
from dataclasses import dataclass
from hashlib import sha256
from typing import cast

from alignment_checker._validation import finite_number, validate_identifier
from alignment_checker.contracts import RevisionRef
from alignment_checker.geometry import Approach, ReferenceKind
from alignment_checker.vertical import GradeLine, ParabolicCurve, VerticalError, VerticalProfile

INPUT_BYTES = 1_048_576
OUTPUT_BYTES = 4_194_304
_MAX_ITEMS = 4096
_MAX_TEXT = 128
type Record = dict[str, object]

_VERSION = 1
_TEXT = {"type": "string", "minLength": 1, "maxLength": _MAX_TEXT}
_NUMBER = {"type": "number"}


def _record(**fields: object) -> Record:
    return {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}


def _array(items: Record) -> Record:
    return {"type": "array", "items": items, "minItems": 1, "maxItems": _MAX_ITEMS}


def profile_schema() -> Record:
    """Return standalone JSON Schema documents for the profile operation."""
    spec = "https://json-schema.org/draft/2020-12/schema"
    identity = _record(entity=_TEXT, revision=_TEXT)
    element = dict(id=_TEXT, start_m=_NUMBER, end_m=_NUMBER, z_m=_NUMBER, grade=_NUMBER)
    parts: Record = {"oneOf": [_record(**element), _record(**element, end_grade=_NUMBER)]}
    direction = {"enum": [item.value for item in Approach]}
    request = _record(
        schema_version={"const": _VERSION},
        project=_TEXT,
        snapshot=identity,
        scenario=identity,
        alignment=identity,
        frame=identity,
        level=identity,
        datum=_TEXT,
        kind={"enum": [item.value for item in ReferenceKind]},
        component=_TEXT,
        length_m=_NUMBER,
        elevation_tolerance_m=_NUMBER,
        grade_tolerance=_NUMBER,
        elements=_array(parts),
        queries=_array(_record(s_m=_NUMBER, approach=direction)),
    )
    sample = _record(
        s_m=_NUMBER, approach=direction, element=_TEXT, elevation_m=_NUMBER, grade=_NUMBER, grade_rate_per_m=_NUMBER
    )
    common = dict(
        schema_version={"const": _VERSION},
        request_sha256={"type": "string", "pattern": "^[0-9a-f]{64}$"},
        query_count={"type": "integer", "minimum": 1, "maximum": _MAX_ITEMS},
    )
    response = {
        "oneOf": [
            _record(**common, state={"const": "planned"}, writes={"const": []}, adapters={"const": []}),
            _record(**common, state={"const": "sampled"}, samples=_array(sample)),
            _record(schema_version={"const": _VERSION}, state={"const": "failed"}, code=_TEXT),
        ]
    }
    # Avoid returning aliases to internal schema definitions.
    return cast(
        Record,
        json.loads(json.dumps({"request": {"$schema": spec, **request}, "response": {"$schema": spec, **response}})),
    )


def _unique(pairs: list[tuple[str, object]]) -> Record:
    result: Record = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate field")
        result[key] = value
    return result


def _fields(value: object, names: str) -> Record:
    if type(value) is not dict or set(cast(Record, value)) != set(names.split()):
        raise ValueError("Invalid fields")
    return cast(Record, value)


def _text(value: object) -> str:
    validate_identifier(value)
    if not isinstance(value, str) or len(value) > _MAX_TEXT:
        raise ValueError("Invalid text")
    value.encode("utf-8")
    return value


def _items(value: object) -> list[object]:
    if type(value) is not list or not 1 <= len(cast(list[object], value)) <= _MAX_ITEMS:
        raise ValueError("Invalid array")
    return cast(list[object], value)


@dataclass(frozen=True, slots=True)
class ProfileRequest:
    """Validated inline source profile and canonical ground-distance queries."""

    snapshot: RevisionRef
    scenario: RevisionRef
    profile: VerticalProfile
    queries: tuple[tuple[float, Approach], ...]


def _parse(raw: object) -> ProfileRequest:
    data = _fields(
        raw,
        "schema_version project snapshot scenario alignment frame level datum kind component length_m elevation_tolerance_m grade_tolerance elements queries",
    )
    project = _text(data["project"])

    def read_ref(name: str) -> RevisionRef:
        ref = _fields(data[name], "entity revision")
        return RevisionRef(project, _text(ref["entity"]), _text(ref["revision"]))

    snapshot, scenario, alignment, frame, level = map(read_ref, ("snapshot", "scenario", "alignment", "frame", "level"))
    if len({r.entity_id for r in (snapshot, scenario, alignment, frame, level)}) != 5:
        raise ValueError("Aliased role identities")
    parts: list[GradeLine | ParabolicCurve] = []
    for item in _items(data["elements"]):
        curve = type(item) is dict and "end_grade" in item
        part = _fields(cast(object, item), "id start_m end_m z_m grade" + (" end_grade" if curve else ""))
        args = (
            _text(part["id"]),
            finite_number(part["start_m"], "start"),
            finite_number(part["end_m"], "end"),
            finite_number(part["z_m"], "z"),
            finite_number(part["grade"], "grade"),
        )
        parts.append(
            ParabolicCurve(*args, finite_number(part["end_grade"], "end_grade")) if curve else GradeLine(*args)
        )
    profile = VerticalProfile(
        alignment,
        frame,
        finite_number(data["length_m"], "length_m"),
        _text(data["datum"]),
        level,
        ReferenceKind(_text(data["kind"])),
        _text(data["component"]),
        tuple(parts),
        finite_number(data["elevation_tolerance_m"], "elevation_tolerance_m"),
        finite_number(data["grade_tolerance"], "grade_tolerance"),
    )
    queries: list[tuple[float, Approach]] = []
    for item in _items(data["queries"]):
        query = _fields(item, "s_m approach")
        s = finite_number(query["s_m"], "s_m")
        approach = Approach(_text(query["approach"]))
        if (
            not 0 <= s <= profile.plan_length_m
            or (s == 0 and approach is Approach.FROM_LOWER_S)
            or (s == profile.plan_length_m and approach is Approach.FROM_HIGHER_S)
        ):
            raise ValueError("Invalid station or approach")
        queries.append((s, approach))
    return ProfileRequest(snapshot, scenario, profile, tuple(queries))


def parse_profile_request(payload: bytes) -> ProfileRequest:
    """Decode a bounded v1 request for callers that need the resolved profile.

    This validates the same request fields and canonical query domain as the
    profile service. It raises for invalid input and performs no file I/O.
    """
    if type(payload) is not bytes or len(payload) > INPUT_BYTES:
        raise ValueError("Expected a bounded profile request")
    raw: object = json.loads(payload.decode("utf-8"), object_pairs_hook=_unique)
    if type(raw) is not dict:
        raise ValueError("Expected a profile request object")
    data = cast(Record, raw)
    version = data.get("schema_version")
    if type(version) is not int or version != _VERSION:
        raise ValueError("Unsupported profile request version")
    return _parse(data)


def _error(code: str) -> Record:
    return {"state": "failed", "schema_version": _VERSION, "code": code}


def profile_report(payload: bytes, *, dry_run: bool) -> Record:
    """Validate or sample an inline profile without opening any paths.

    Parameters
    ----------
    payload : bytes
        Complete UTF-8 request. Its exact bytes determine the input digest.
    dry_run : bool
        Validate structure, continuity and query bounds only.

    Returns
    -------
    dict
        A deterministic plan, sampled ordinates or a redacted diagnostic.
    """
    if type(payload) is not bytes or type(dry_run) is not bool:
        raise TypeError("Expected bytes and explicit dry-run flag")
    if len(payload) > INPUT_BYTES:
        return _error("INPUT_LIMIT")
    try:
        raw: object = json.loads(payload.decode("utf-8"), object_pairs_hook=_unique)
        if type(raw) is not dict:
            return _error("INVALID_REQUEST")
        version = cast(Record, raw).get("schema_version")
        if type(version) is not int or version != _VERSION:
            return _error("UNSUPPORTED_SCHEMA")
        request = _parse(cast(Record, raw))
        common: Record = {
            "schema_version": _VERSION,
            "request_sha256": sha256(payload).hexdigest(),
            "query_count": len(request.queries),
        }
        if dry_run:
            return {**common, "state": "planned", "writes": [], "adapters": []}
        samples: list[Record] = []
        for station, side in request.queries:
            point = request.profile.evaluate(station, side)
            samples.append(
                {
                    "s_m": station,
                    "approach": side.value,
                    "element": point.profile_element_id,
                    "elevation_m": point.elevation_m,
                    "grade": point.grade_dz_ds,
                    "grade_rate_per_m": point.grade_rate_per_m,
                }
            )
        result: Record = {**common, "state": "sampled", "samples": samples}
        if len(encode_report(result)) > OUTPUT_BYTES:
            return _error("OUTPUT_LIMIT")
        return result
    except VerticalError as exc:
        return _error(exc.code.name)
    except ValueError, TypeError, ArithmeticError, RecursionError:
        return _error("INVALID_REQUEST")


def encode_report(report: Record) -> bytes:
    """Encode exactly one compact JSON line, escaping non-ASCII characters."""
    return (json.dumps(report, sort_keys=True, allow_nan=False, separators=(",", ":")) + "\n").encode("ascii")
