"""Verify that edited project parameters reach the installed crossing search."""

from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest
from test_crossing_search import CHOICES, STUDY

from alignment_checker.contracts import RuleStatus
from alignment_checker.crossing_search import GradeChoice, search_crossings
from alignment_checker.culvert_parameters import load_culvert_parameters, loads_culvert_parameters
from alignment_checker.pricing import ValueRange

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "culverts.toml"


def _choices(revision: str) -> tuple[GradeChoice, ...]:
    return tuple(
        replace(
            choice,
            layout=replace(choice.layout, revision_id=revision),
            levels=tuple(
                replace(level, geometry=replace(choice.layout, revision_id=revision)) for level in choice.levels
            ),
        )
        for choice in CHOICES
    )


def test_document_reproduces_control() -> None:
    """Load the file and rerun the known ten-option screening basis."""
    study = load_culvert_parameters(EXAMPLE, STUDY)
    assert study.ref == replace(STUDY.ref, revision_id="2")
    assert study.book.financial == STUDY.book.financial
    assert study.book == STUDY.book
    result = search_crossings(study, _choices("2"))
    assert result.complete
    assert len(result.trials) == 10
    assert {option.entity_id for option in result.frontier} == {"layout-4/item/B1200", "layout-5/item/P900"}


def test_edited_inputs_reach_search() -> None:
    """An edited box affects the derived invert, installed cost and hard crown check."""
    edited = (
        EXAMPLE.read_text(encoding="utf-8")
        .replace('rate_book_revision = "1"', 'rate_book_revision = "2"')
        .replace('invert_revision = "1"', 'invert_revision = "2"')
        .replace("inlet_recess_m = 0.125", "inlet_recess_m = 0.0625")
        .replace('id = "B1200"\nrevision = "1"', 'id = "B1200"\nrevision = "2"')
        .replace("span_mm = 1200", "span_mm = 1500")
        .replace('id = "crown"\nrevision = "1"', 'id = "crown"\nrevision = "2"')
        .replace('approval = "test"', 'approval = "test-revised"')
        .replace("minimum_gap_m = 0.125", "minimum_gap_m = 0.375")
        .replace('source_id = "box"\nsource_revision = "1"', 'source_id = "box"\nsource_revision = "2"')
        .replace("value = 150", "value = { low = 79.95, central = 80.05, high = 80.15 }")
    )
    study = loads_culvert_parameters(edited, STUDY)
    run = search_crossings(study, _choices("2"))
    trial = run.trials[3]
    assert trial.geometry.inlet_invert_m == 9.9375
    assert trial.installation.item.span_mm == 1500
    assert trial.installation.cost == ValueRange(Decimal("1139.60"), Decimal("1140.40"), Decimal("1141.20"))
    assert trial.evidence.status(run.scope) is RuleStatus.FAIL
    assert trial.crown_gap_m < trial.crown_rule.limit


def test_barrel_count_controls_installed_quantity() -> None:
    """Apply a reviewed twin-pipe product as a generated arrangement."""
    revised = EXAMPLE.read_text(encoding="utf-8").replace('id = "P900"\nrevision = "1"', 'id = "P900"\nrevision = "2"')
    revised = revised.replace("count = 1\nroughness = 0.013", "count = 2\nroughness = 0.015", 1)
    study = loads_culvert_parameters(revised, STUDY)
    trial = search_crossings(study, _choices("2")).trials[0]
    assert trial.installation.item.count == 2
    assert trial.installation.item.roughness == 0.015
    assert trial.installation.cost == ValueRange.exact(Decimal(1900))


def test_freeboard_applies_to_the_exact_case() -> None:
    """Rebind the criteria on both sides of the hydraulic assessment contract."""
    flow = STUDY.flows[0]
    rule = flow.requirements[0]
    edit = f"""
[hydraulics]
id = "hydraulics"
revision = "2"

[[hydraulics.freeboard_rules]]
event_id = "{flow.event.entity_id}"
event_revision = "{flow.event.revision_id}"
case_id = "{flow.case.entity_id}"
case_revision = "{flow.case.revision_id}"
target_id = "{rule.ref.entity_id}"
target_revision = "{rule.ref.revision_id}"
id = "{rule.ref.entity_id}"
revision = "2"
minimum_freeboard_m = 2.0
source = {{ authority = "Synthetic authority", document = "Fixture", edition = "2", clause = "B", derivation = "Control only", approval = "freeboard-2" }}
"""
    study = loads_culvert_parameters(EXAMPLE.read_text(encoding="utf-8") + edit, STUDY)
    assert study.hydraulic_rule == replace(STUDY.hydraulic_rule, revision_id="2")
    assert study.flows[0].requirements == study.cases[0].freeboard
    assert study.flows[0].discharge_m3_s == flow.discharge_m3_s
    run = search_crossings(study, _choices("2"))
    assert run.complete
    assert not run.frontier


@pytest.mark.parametrize(
    ("original", "edited", "message"),
    [
        ('base_revision = "1"', 'base_revision = "0"', "base study revision"),
        ("schema = 1", "schema = true", "must be int"),
        ("schema = 1", "schema = 1\nunknown = 0", "unknown fields"),
        ("count = 1", "count = true", "must be int"),
        ("roughness = 0.013", "roughness = nan", "finite"),
        ("angle_tolerance_rad = 1e-12", "angle_tolerance_rad = -1", "nonnegative"),
        ("outlet_recess_m = 0.25", "outlet_recess_m = 0.5", "invert policy reuses"),
        ("span_mm = 1200", "span_mm = 1500", "item reuses"),
        ("minimum_gap_m = 0.125", "minimum_gap_m = 0.25", "criterion reuses"),
        ('approval = "test"', 'approval_doc = "test"', "unknown fields"),
        ("value = 100", "value = 101", "rate reuses"),
        (
            'source_id = "pipe"\nsource_revision = "1"',
            'source_id = "pipe"\nsource_revision = "2"',
            "new rate book revision",
        ),
        ('unit = "count"', 'unit = "m"', "uniquely cover"),
    ],
)
def test_rejects_invalid_or_stale_input(original: str, edited: str, message: str) -> None:
    """Reject incomplete data, malformed values and reuse of versioned records."""
    with pytest.raises(ValueError, match=message):
        loads_culvert_parameters(EXAMPLE.read_text(encoding="utf-8").replace(original, edited, 1), STUDY)
