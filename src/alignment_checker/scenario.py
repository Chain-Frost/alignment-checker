"""Restore a digest-pinned engineering reach and recompute its section evidence."""

import json
from dataclasses import dataclass, fields, is_dataclass
from enum import StrEnum
from functools import cache
from hashlib import sha256
from types import UnionType
from typing import TypeAliasType, cast, get_args, get_origin, get_type_hints

from alignment_checker._validation import finite_number
from alignment_checker.contracts import RevisionRef
from alignment_checker.corridor import CorridorAssessment, SectionInput, assess_reach
from alignment_checker.interchange import EditableAlignment
from alignment_checker.sections import SectionModel

_SCHEMA = "alignment-checker/reach/1"
_MAX_BYTES = 16 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class ReachScenario:
    """Complete inputs for one homogeneous, unzoned earthworks assessment.

    Retain the scenario and engine revision with the independently stored
    digest. All distance and area inputs use metres and square metres.
    """

    scenario: RevisionRef
    engine: str
    record: EditableAlignment
    model: SectionModel
    inputs: tuple[SectionInput, ...]
    owner: RevisionRef
    envelope: RevisionRef
    max_candidates: int
    area_tolerance_m2: float

    def __post_init__(self) -> None:
        """Require explicit provenance and supported inputs."""
        if (
            type(self.engine) is not str
            or len(self.engine) != 40
            or any(c not in "0123456789abcdef" for c in self.engine)
        ):
            raise ValueError("Expected lowercase engine commit SHA")
        project = self.record.geometry.project.project_id
        if (
            type(self.inputs) is not tuple
            or len(self.inputs) < 2
            or any(type(item) is not SectionInput for item in self.inputs)
        ):
            raise ValueError("Expected at least two section inputs")
        if any(
            type(r) is not RevisionRef or r.project_id != project
            for r in (
                self.scenario,
                self.owner,
                self.envelope,
                self.model.template.ref,
                *(item.trace_ref for item in self.inputs),
                *(item.terrain.ref for item in self.inputs),
            )
        ):
            raise ValueError("Wrong scenario project")
        if any(rule.zone is not None for rule in self.model.rules):
            raise ValueError("Spatially zoned cases require the external zone inventory")
        if (
            type(self.max_candidates) is not int
            or self.max_candidates < 1
            or finite_number(self.area_tolerance_m2, "area") < 0
        ):
            raise ValueError("Invalid evaluation controls")

    def assess(self) -> CorridorAssessment:
        """Resample geometry, check transverse evidence and rebuild quantities."""
        return assess_reach(
            self.record.geometry,
            self.model,
            self.inputs,
            zones=(),
            owner=self.owner,
            envelope=self.envelope,
            max_candidates=self.max_candidates,
            area_tolerance_m2=self.area_tolerance_m2,
        )


def _encode(value: object) -> object:
    if is_dataclass(value) and not isinstance(value, type):
        return {"$": type(value).__name__, **{f.name: _encode(getattr(value, f.name)) for f in fields(value) if f.init}}
    if type(value) is tuple:
        return [_encode(i) for i in cast(tuple[object, ...], value)]
    if isinstance(value, StrEnum):
        return value.value
    if value is None or type(value) in (str, int, float, bool):
        return value
    raise TypeError("Unsupported scenario field")


@cache
def _schema(cls: type) -> dict[str, object]:
    hints = get_type_hints(cls)
    return {f.name: hints[f.name] for f in fields(cls) if f.init}


def _decode(value: object, expected: object) -> object:
    # Only follow the local input schema. Never resolve a type by name from JSON.
    kind_of_value = type(value)
    if isinstance(expected, TypeAliasType):
        return _decode(value, expected.__value__)
    args: tuple[object, ...] = get_args(expected)
    if get_origin(expected) is UnionType:
        if value is None and type(None) in args:
            return None
        choices = [a for a in args if a is not type(None)]
        if len(choices) == 1:
            return _decode(value, choices[0])
        if kind_of_value is dict:
            tag = cast(dict[str, object], value).get("$")
            for choice in choices:
                if isinstance(choice, type) and choice.__name__ == tag:
                    return _decode(value, choice)
    if get_origin(expected) is tuple and kind_of_value is list and len(args) == 2 and args[1] is Ellipsis:
        return tuple(_decode(item, args[0]) for item in cast(list[object], value))
    if isinstance(expected, type) and is_dataclass(expected) and kind_of_value is dict:
        data = cast(dict[str, object], value)
        schema = _schema(expected)
        if data.get("$") != expected.__name__ or data.keys() != set(schema) | {"$"}:
            raise ValueError("Invalid scenario record")
        return expected(**{key: _decode(data[key], kind) for key, kind in schema.items()})
    if isinstance(expected, type) and issubclass(expected, StrEnum) and kind_of_value is str:
        return expected(cast(str, value))
    if expected is float:
        finite_number(value, "scenario")
        return value
    if expected in (bool, str, int) and kind_of_value is expected:
        return value
    raise ValueError("Invalid scenario field")


def encode_scenario(case: ReachScenario) -> bytes:
    """Encode constructor inputs as canonical UTF-8 JSON without derived caches."""
    if type(case) is not ReachScenario:
        raise TypeError("Expected a reach scenario")
    data = json.dumps(
        {"schema": _SCHEMA, "case": _encode(case)}, allow_nan=False, sort_keys=True, separators=(",", ":")
    ).encode()
    if len(data) > _MAX_BYTES:
        raise ValueError("Scenario exceeds 16 MiB")
    return data


def replay_scenario(data: bytes, *, expected_sha256: str, engine: str) -> tuple[ReachScenario, CorridorAssessment]:
    """Restore canonical inputs and execute the pinned reach assessment.

    Parameters
    ----------
    data, expected_sha256
        Scenario bytes and a digest from an independent trusted catalogue.
    engine
        Actual deployed engine commit, supplied by the runner.

    Returns
    -------
    tuple
        Restored input case and fresh assessment, including unresolved sections.
    """
    if type(data) is not bytes or len(data) > _MAX_BYTES or sha256(data).hexdigest() != expected_sha256:
        raise ValueError("Scenario size or digest conflict")
    try:
        payload: object = json.loads(data.decode())
        if type(payload) is not dict or cast(dict[str, object], payload).get("schema") != _SCHEMA:
            raise ValueError("Unsupported scenario schema")
        case = _decode(cast(dict[str, object], payload).get("case"), ReachScenario)
        if type(case) is not ReachScenario or case.engine != engine or encode_scenario(case) != data:
            raise ValueError("Noncanonical scenario or engine conflict")
        return case, case.assess()
    except (RecursionError, TypeError, OverflowError) as exc:
        raise ValueError("Malformed scenario") from exc
