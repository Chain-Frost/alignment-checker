"""Read project-issued culvert parameters for the existing crossing search."""

import tomllib
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import cast

from alignment_checker._toml import Table, field, ref, source, string, table
from alignment_checker._validation import finite_number
from alignment_checker.contracts import RevisionRef
from alignment_checker.criteria import Bound, Criterion, Severity, Source
from alignment_checker.crossing_search import CrossingStudy
from alignment_checker.culvert_catalogue import StockItem
from alignment_checker.culvert_geometry import ToeInvertPolicy
from alignment_checker.formation import Side
from alignment_checker.pricing import Ledger, MeasureUnit, Rate, ValueRange


def _array(value: object, path: str) -> list[object]:
    if type(value) is not list or not value:
        raise ValueError(f"{path} must be a nonempty array")
    return cast(list[object], value)


def _number(fields: Table, key: str, *, nonnegative: bool = False) -> float:
    value = fields[key]
    try:
        result = finite_number(float(value) if isinstance(value, Decimal) else value, key)
    except TypeError as exc:
        raise ValueError(str(exc)) from exc
    if isinstance(value, Decimal) and result == 0 and not value.is_zero():
        raise ValueError(f"{key} is outside the finite float range")
    if nonnegative and result < 0:
        raise ValueError(f"{key} must be nonnegative")
    return result


def _total(value: object) -> Decimal:
    if isinstance(value, Decimal):
        return value
    if type(value) is int:
        return Decimal(value)
    raise ValueError("Expected a TOML numeric rate amount")


def _value(value: object) -> ValueRange:
    if type(value) is dict:
        bounds = table(cast(Table, value), "rate value", "low central high")
        return ValueRange(_total(bounds["low"]), _total(bounds["central"]), _total(bounds["high"]))
    return ValueRange.exact(_total(value))


def _rate(stage: RevisionRef, raw: object) -> Rate:
    fields = table(raw, "rates", "scope unit source_id source_revision value components")
    unit = MeasureUnit(string(fields, "rates", "unit"))
    if unit not in (MeasureUnit.M, MeasureUnit.COUNT):
        raise ValueError("Culvert rates require unit m or count")
    components = _array(fields["components"], "components")
    if not all(isinstance(component, str) for component in components):
        raise ValueError("Rate inclusion components must be strings")
    return Rate(
        Ledger.CAPEX,
        stage,
        string(fields, "rates", "scope"),
        unit,
        None,
        None,
        _value(fields["value"]),
        tuple(cast(list[str], components)),
        ref(stage.project_id, fields, "rates", "source_"),
    )


def _stock(project: str, raw: object) -> tuple[StockItem, str]:
    fields = table(
        raw,
        "items",
        "id revision shape span_mm rise_mm roughness count installed_scope fixed_scope crown_rule",
    )
    shape = string(fields, "items", "shape")
    if shape not in ("pipe", "box"):
        raise ValueError("items.shape must be pipe or box")
    return StockItem(
        ref(project, fields, "items"),
        shape,
        field(fields, "items", "span_mm", int),
        field(fields, "items", "rise_mm", int),
        _number(fields, "roughness"),
        field(fields, "items", "count", int),
        string(fields, "items", "installed_scope"),
        string(fields, "items", "fixed_scope"),
    ), string(fields, "items", "crown_rule")


def _approved_source(fields: Table) -> Source:
    result = source(fields["source"], "source")
    if result.approval is None:
        raise ValueError("Expected an approved criterion source")
    return result


def _criterion(project: str, raw: object) -> Criterion:
    fields = table(raw, "crown_rules", "id revision minimum_gap_m source")
    return Criterion(
        ref(project, fields, "crown_rules"),
        _approved_source(fields),
        "road",
        "subgrade.internal_crown_gap",
        "m",
        Bound.MINIMUM,
        _number(fields, "minimum_gap_m", nonnegative=True),
        Severity.HARD,
    )


def _check_rule_revision(old: Criterion, new: Criterion) -> None:
    if old != new and old.ref == new.ref:
        raise ValueError("Changed criterion reuses an existing revision")
    if old.limit != new.limit and old.source.approval == new.source.approval:
        raise ValueError("Changed criterion limit requires a new approval reference")


def _apply_freeboard(raw: object, study: CrossingStudy) -> CrossingStudy:
    hydraulic = table(raw, "hydraulics", "id revision freeboard_rules")
    project = study.ref.project_id
    hydraulic_ref = ref(project, hydraulic, "hydraulics")
    if hydraulic_ref == study.hydraulic_rule:
        raise ValueError("Changed freeboard basis requires a new hydraulic rule revision")
    bases = {(case.event, case.case): case.freeboard for case in study.cases}
    definitions = {rule.ref: rule for rules in bases.values() for rule in rules}
    edits: dict[tuple[RevisionRef, RevisionRef, RevisionRef], Criterion] = {}
    for row in _array(hydraulic["freeboard_rules"], "freeboard_rules"):
        path = "freeboard_rules"
        fields = table(
            row,
            path,
            "event_id event_revision case_id case_revision target_id target_revision id revision minimum_freeboard_m source",
        )
        event = ref(project, fields, path, "event_")
        case = ref(project, fields, path, "case_")
        target = ref(project, fields, path, "target_")
        key = event, case, target
        matching = tuple(rule for rule in bases.get((event, case), ()) if rule.ref == target)
        if key in edits or len(matching) != 1:
            raise ValueError("Freeboard edit must identify one existing rule in one required case")
        old = matching[0]
        rule = replace(
            old,
            ref=ref(project, fields, path),
            limit=_number(fields, "minimum_freeboard_m"),
            source=_approved_source(fields),
        )
        _check_rule_revision(old, rule)
        if definitions.setdefault(rule.ref, rule) != rule:
            raise ValueError("Freeboard rule revision refers to conflicting criterion definitions")
        edits[key] = rule
    revised = {
        (event, case): tuple(edits.get((event, case, rule.ref), rule) for rule in rules)
        for (event, case), rules in bases.items()
    }
    for flow in study.flows:
        key = flow.event, flow.case
        if key in revised and flow.requirements != bases[key]:
            raise ValueError("Base design flow does not match the required freeboard rules")
    return replace(
        study,
        hydraulic_rule=hydraulic_ref,
        cases=tuple(replace(case, freeboard=revised[case.event, case.case]) for case in study.cases),
        flows=tuple(
            replace(flow, requirements=revised.get((flow.event, flow.case), flow.requirements)) for flow in study.flows
        ),
    )


def _parse(raw: Table, study: CrossingStudy) -> CrossingStudy:
    fields = table(
        raw,
        "culvert parameters",
        "schema project id revision base_id base_revision rate_book_id rate_book_revision geometry items crown_rules rates",
        "hydraulics",
    )
    if field(fields, "culvert parameters", "schema", int) != 1:
        raise ValueError("Unsupported culvert parameters schema version")
    project = string(fields, "culvert parameters", "project")
    if ref(project, fields, "culvert parameters", "base_") != study.ref:
        raise ValueError("Culvert parameters do not match the base study revision")
    study_ref = ref(project, fields, "culvert parameters")
    if study_ref == study.ref:
        raise ValueError("Culvert parameters require a new study reference")

    if "hydraulics" in fields:
        study = _apply_freeboard(fields["hydraulics"], study)

    geometry = table(
        fields["geometry"],
        "geometry",
        "invert_id invert_revision inlet_side inlet_recess_m outlet_recess_m skew_ds_du crossfall "
        "position_tolerance_m angle_tolerance_rad",
    )
    policy = ToeInvertPolicy(
        ref(project, geometry, "geometry", "invert_"),
        Side(string(geometry, "geometry", "inlet_side")),
        _number(geometry, "inlet_recess_m", nonnegative=True),
        _number(geometry, "outlet_recess_m", nonnegative=True),
    )
    if policy != study.invert_policy and policy.ref == study.invert_policy.ref:
        raise ValueError("Changed invert policy reuses an existing revision")

    items_with_rules = tuple(_stock(project, row) for row in _array(fields["items"], "items"))
    items = tuple(item for item, _ in items_with_rules)
    old_items = {item.ref: item for item in study.items}
    if len({item.ref.entity_id for item in items}) != len(items):
        raise ValueError("Expected distinct culvert item IDs")
    if any(item.ref in old_items and item != old_items[item.ref] for item in items):
        raise ValueError("Changed culvert item reuses an existing revision")
    rules = tuple(_criterion(project, row) for row in _array(fields["crown_rules"], "crown_rules"))
    by_id = {rule.ref.entity_id: rule for rule in rules}
    if len(by_id) != len(rules) or {rule_id for _, rule_id in items_with_rules} != by_id.keys():
        raise ValueError("Crown rules must have distinct IDs and match the item references")
    old_rules = {rule.ref.entity_id: rule for _, rule in study.crown_rules}
    for rule in rules:
        if (old := old_rules.get(rule.ref.entity_id)) is not None:
            _check_rule_revision(old, rule)
    crown_rules = tuple((item.ref, by_id[rule_id]) for item, rule_id in items_with_rules)
    previous_by_item = {item_ref.entity_id: rule for item_ref, rule in study.crown_rules}
    for item_ref, rule in crown_rules:
        if (old := previous_by_item.get(item_ref.entity_id)) is not None:
            _check_rule_revision(old, rule)

    stage = study.scope.model.stage
    rates = tuple(_rate(stage, row) for row in _array(fields["rates"], "rates"))
    by_scope = {rate.scope: rate for rate in rates}
    required = {(item.installed_scope, MeasureUnit.M) for item in items}
    required.update((item.fixed_scope, MeasureUnit.COUNT) for item in items)
    if (
        study.fill_scope in by_scope
        or len(by_scope) != len(rates)
        or {(rate.scope, rate.unit) for rate in rates} != required
    ):
        raise ValueError("Culvert rates must uniquely cover the installation and fixed work scopes")
    existing = {
        rate.scope: rate
        for rate in study.book.rates
        if rate.scope in by_scope
        and (rate.stage, rate.ledger, rate.material, rate.state) == (stage, Ledger.CAPEX, None, None)
    }
    for scope, rate in by_scope.items():
        if (previous := existing.get(scope)) is not None and rate != previous and rate.source == previous.source:
            raise ValueError("Changed culvert rate reuses its source revision")
    book_ref = ref(project, fields, "culvert parameters", "rate_book_")
    if book_ref == study.book.revision and existing != by_scope:
        raise ValueError("Changed culvert rates require a new rate book revision")
    retained = tuple(by_scope[rate.scope] if rate == existing.get(rate.scope) else rate for rate in study.book.rates)
    added = tuple(rate for rate in rates if rate.scope not in existing)
    return replace(
        study,
        ref=study_ref,
        invert_policy=policy,
        skew_ds_du=_number(geometry, "skew_ds_du"),
        crossfall=_number(geometry, "crossfall"),
        position_tolerance_m=_number(geometry, "position_tolerance_m", nonnegative=True),
        angle_tolerance_rad=_number(geometry, "angle_tolerance_rad", nonnegative=True),
        items=items,
        crown_rules=crown_rules,
        book=replace(study.book, rates=(*retained, *added), revision=book_ref),
    )


def loads_culvert_parameters(text: str, study: CrossingStudy) -> CrossingStudy:
    """Return a new study with version 1 culvert parameters applied from TOML.

    The document pins a specific base study and declares its replacement
    reference. Supply freshly revisioned layouts and matching site evidence to
    the search whenever the design basis changes.
    """
    return _parse(tomllib.loads(text, parse_float=Decimal), study)


def load_culvert_parameters(path: Path, study: CrossingStudy) -> CrossingStudy:
    """Read version 1 culvert parameters from a UTF-8 file for the base study."""
    with path.open("rb") as stream:
        return _parse(tomllib.load(stream, parse_float=Decimal), study)
