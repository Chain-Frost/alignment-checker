"""Restore a digest-pinned engineering reach and recompute its section evidence."""

import json
from dataclasses import dataclass, fields, is_dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from functools import cache
from hashlib import sha256
from types import UnionType
from typing import TYPE_CHECKING, TypeAliasType, cast, get_args, get_origin, get_type_hints

from shapely import MultiPolygon, Polygon
from shapely.errors import GEOSException
from shapely.wkb import loads

from alignment_checker._validation import finite_number
from alignment_checker.contracts import RevisionRef
from alignment_checker.corridor import CorridorAssessment, SectionInput, assess_reach
from alignment_checker.interchange import EditableAlignment
from alignment_checker.pricing import RateBook
from alignment_checker.recost import Placement, Repriced, WorkBand, reprice_formation
from alignment_checker.sections import SectionModel, ZoneBinding
from alignment_checker.spatial import AreaGeometry

if TYPE_CHECKING:
    from alignment_checker.study import Study

_SCHEMA = "alignment-checker/reach/1"
_WORK_SCHEMA = "alignment-checker/formation-work/1"
_TANGENT_STUDY_SCHEMA = "alignment-checker/study/1"
_COMPOUND_STUDY_SCHEMA = "alignment-checker/study/2"
_MAX_BYTES = 16 * 1024 * 1024


def _validate_controls(engine: str, max_candidates: int, area_tolerance_m2: float) -> None:
    if type(engine) is not str or len(engine) != 40 or any(c not in "0123456789abcdef" for c in engine):
        raise ValueError("Expected lowercase engine commit SHA")
    if type(max_candidates) is not int or max_candidates < 1 or finite_number(area_tolerance_m2, "area") < 0:
        raise ValueError("Invalid evaluation controls")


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
        _validate_controls(self.engine, self.max_candidates, self.area_tolerance_m2)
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


@dataclass(frozen=True, slots=True)
class WorkScenario:
    """Archive the resolved construction work, including spatial coverage and rates."""

    scenario: RevisionRef
    engine: str
    record: EditableAlignment
    model: SectionModel
    bands: tuple[WorkBand, ...]
    zones: tuple[ZoneBinding, ...]
    owner: RevisionRef
    event: RevisionRef
    schedule: RevisionRef
    placements: tuple[Placement, ...]
    book: RateBook
    max_candidates: int
    area_tolerance_m2: float

    def __post_init__(self) -> None:
        """Require one project, complete spatial bindings and explicit controls."""
        _validate_controls(self.engine, self.max_candidates, self.area_tolerance_m2)
        if (
            type(self.bands) is not tuple
            or not self.bands
            or any(type(b) is not WorkBand or not b.inputs for b in self.bands)
        ):
            raise ValueError("Expected construction partitions")
        if type(self.zones) is not tuple or any(type(z) is not ZoneBinding for z in self.zones):
            raise TypeError("Expected zone bindings")
        frame = self.record.geometry.project.resolve(self.bands[0].inputs[0].request.location)[1]
        catalogue = self.bands[0].inputs[0].request.zone_context
        required = {r.zone.zone for r in self.model.rules if r.zone is not None}
        if (
            len(self.zones) != len(required)
            or {z.zone.ref for z in self.zones} != required
            or any(z.catalogue != catalogue or z.zone.frame != frame for z in self.zones)
        ):
            raise ValueError("Zone inventory conflict")
        project = self.record.geometry.project.project_id
        if any(
            type(r) is not RevisionRef or r.project_id != project
            for r in (self.scenario, self.owner, self.event, self.schedule, self.model.template.ref, self.book.revision)
        ):
            raise ValueError("Wrong scenario project")
        if type(self.placements) is not tuple or any(type(p) is not Placement for p in self.placements):
            raise TypeError("Expected placement bindings")
        for p in self.placements:
            if any(r.project_id != project for r in (*p.left, *p.right, p.quantity.item, p.quantity.state)):
                raise ValueError("Foreign placement schedule")

    def assess(self) -> Repriced:
        """Rebuild all sections and charges. No stored quantities are reused."""
        return reprice_formation(
            self.record.geometry,
            self.model,
            self.bands,
            zones=self.zones,
            owner=self.owner,
            event=self.event,
            scenario=self.scenario,
            schedule=self.schedule,
            placements=self.placements,
            book=self.book,
            max_candidates=self.max_candidates,
            area_tolerance_m2=self.area_tolerance_m2,
        )


def _encode(value: object) -> object:
    if type(value) is Decimal:
        return str(value)
    if type(value) is date:
        return value.isoformat()
    if isinstance(value, (Polygon, MultiPolygon)):
        return value.wkb_hex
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
    if expected is AreaGeometry and isinstance(value, str):
        area = loads(bytes.fromhex(value))
        if not isinstance(area, (Polygon, MultiPolygon)):
            raise ValueError("Expected polygonal zone")
        return area
    if expected is Decimal and isinstance(value, str):
        return Decimal(value)
    if expected is date and isinstance(value, str):
        return date.fromisoformat(value)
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
    if get_origin(expected) is tuple and kind_of_value is list and args and args[-1] is not Ellipsis:
        return tuple(_decode(v, t) for v, t in zip(cast(list[object], value), args, strict=True))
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


def encode_scenario(case: ReachScenario | WorkScenario) -> bytes:
    """Encode constructor inputs as canonical UTF-8 JSON without derived caches."""
    if type(case) not in (ReachScenario, WorkScenario):
        raise TypeError("Expected a supported scenario")
    data = json.dumps(
        {"schema": _SCHEMA if type(case) is ReachScenario else _WORK_SCHEMA, "case": _encode(case)},
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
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
    case = _restore(data, expected_sha256, engine, ReachScenario, _SCHEMA)
    return case, case.assess()


def replay_work(data: bytes, *, expected_sha256: str, engine: str) -> tuple[WorkScenario, Repriced]:
    """Verify a pinned work archive and recompute all formation charges."""
    case = _restore(data, expected_sha256, engine, WorkScenario, _WORK_SCHEMA)
    return case, case.assess()


def _restore[T: (ReachScenario, WorkScenario)](
    data: bytes, expected_sha256: str, engine: str, kind: type[T], schema: str
) -> T:
    if type(data) is not bytes or len(data) > _MAX_BYTES or sha256(data).hexdigest() != expected_sha256:
        raise ValueError("Scenario size or digest conflict")
    try:
        payload: object = json.loads(data.decode())
        if type(payload) is not dict or cast(dict[str, object], payload).get("schema") != schema:
            raise ValueError("Unsupported scenario schema")
        case = _decode(cast(dict[str, object], payload).get("case"), kind)
        if type(case) is not kind or case.engine != engine or encode_scenario(case) != data:
            raise ValueError("Noncanonical scenario or engine conflict")
        return case
    except (RecursionError, TypeError, OverflowError, InvalidOperation, GEOSException) as exc:
        raise ValueError("Malformed scenario") from exc


def encode_study(study: Study) -> bytes:
    """Archive all resolved study inputs, excluding cached geometry indexes."""
    from alignment_checker.study import Study

    if type(study) is not Study:
        raise TypeError("Expected a study")
    encoded = cast(dict[str, object], _encode(study))
    schema = _COMPOUND_STUDY_SCHEMA
    if study.subdivision_depth is None:
        schema = _TANGENT_STUDY_SCHEMA
        del encoded["subdivision_depth"]
    data = json.dumps(
        {"schema": schema, "study": encoded},
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    if len(data) > _MAX_BYTES:
        raise ValueError("Study exceeds 16 MiB")
    return data


def restore_study(data: bytes, *, expected_sha256: str, engine: str) -> Study:
    """Check the external digest and deployed engine before returning a study."""
    from alignment_checker.study import Study

    if type(data) is not bytes or len(data) > _MAX_BYTES or sha256(data).hexdigest() != expected_sha256:
        raise ValueError("Study size or digest conflict")
    try:
        obj: object = json.loads(data.decode())
        if type(obj) is not dict:
            raise ValueError("Invalid study archive")
        payload = cast(dict[str, object], obj)
        schema, encoded = payload.get("schema"), payload.get("study")
        if schema == _TANGENT_STUDY_SCHEMA and type(encoded) is dict:
            encoded = {**cast(dict[str, object], encoded), "subdivision_depth": None}
        elif schema != _COMPOUND_STUDY_SCHEMA:
            raise ValueError("Unsupported study schema")
        study = _decode(encoded, Study)
        if type(study) is not Study or study.alternatives[0].work.engine != engine or encode_study(study) != data:
            raise ValueError("Study canonical or engine conflict")
        return study
    except (RecursionError, TypeError, OverflowError, InvalidOperation, GEOSException) as exc:
        raise ValueError("Malformed study") from exc
