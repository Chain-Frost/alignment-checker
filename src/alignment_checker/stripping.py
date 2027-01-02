"""Classify a reviewed partition of constant-depth earthwork columns."""

from dataclasses import dataclass
from enum import StrEnum, auto
from fractions import Fraction as F

from alignment_checker._validation import finite_number
from alignment_checker.contracts import RevisionRef
from alignment_checker.materials import MaterialMeasure, MaterialRef, MaterialState
from alignment_checker.survey_volumes import GrossMeasures


class GroundClass(StrEnum):
    """Project disposition of each layer under the design loading."""

    STRIP = auto()
    UNSUITABLE = auto()
    COMPETENT = auto()


@dataclass(frozen=True, slots=True)
class Stratum:
    """Depth to layer base below existing ground, in metres."""

    bottom_m: float
    material: MaterialRef
    disposition: GroundClass


@dataclass(frozen=True, slots=True)
class Column:
    """One reviewed uniform prism with positive signed height for fill."""

    ref: RevisionRef
    area_m2: float
    height_m: float
    layers: tuple[Stratum, ...]


@dataclass(frozen=True, slots=True)
class Removal:
    """Bank quantity, with any excavation below design identified separately."""

    column: RevisionRef
    layer: Stratum
    bank_m3: F
    additional_m3: F


@dataclass(frozen=True, slots=True)
class EarthworkBalance:
    """Exact partition plus explicit state measures for the dry-mass workflow."""

    approval: RevisionRef
    gross: GrossMeasures
    removals: tuple[Removal, ...]
    replacement_m3: F
    measures: tuple[MaterialMeasure, ...]


def classify_columns(
    columns: tuple[Column, ...],
    *,
    inventory: tuple[RevisionRef, ...],
    gross: GrossMeasures,
    approval: RevisionRef,
    fill: MaterialRef,
    replacement: MaterialRef,
) -> EarthworkBalance:
    """Excavate to design then continue to the first competent bearing layer.

    Parameters
    ----------
    columns, inventory
        Ordered disjoint prisms and independent complete register.
    gross, approval
        Survey control totals and review of the partition, loading and classifications.
    fill, replacement
        Specified compacted materials for design fill and additional excavation.

    Returns
    -------
    EarthworkBalance
        Separate bank removals and compacted demand. No reuse or density is inferred.
    """
    if (
        type(columns) is not tuple
        or not columns
        or type(inventory) is not tuple
        or tuple(c.ref for c in columns) != inventory
        or len({r.entity_id for r in inventory}) != len(columns)
    ):
        raise ValueError("Missing, reordered or repeated column")
    if type(approval) is not RevisionRef or any(r.project_id != approval.project_id for r in inventory):
        raise ValueError("Invalid partition approval")
    if type(gross) is not GrossMeasures or any(
        type(x) is not F for x in (gross.cut_m3, gross.fill_m3, gross.footprint_m2)
    ):
        raise ValueError("Expected exact survey controls")
    registered: dict[str, MaterialRef] = {}

    def register(material: MaterialRef) -> None:
        if (
            type(material) is not MaterialRef
            or material.revision.project_id != approval.project_id
            or registered.setdefault(material.revision.entity_id, material) != material
        ):
            raise ValueError("Mixed or conflicting material revisions")

    register(fill)
    register(replacement)
    area = cut = placed = extra = F(0)
    rows: list[Removal] = []
    for c in columns:
        a = F(finite_number(c.area_m2, "area_m2"))
        h = F(finite_number(c.height_m, "height_m"))
        if a <= 0 or type(c.layers) is not tuple:
            raise ValueError("Invalid column")
        depth = max(-h, F(0))
        area += a
        cut += a * depth
        placed += a * max(h, F(0))
        top = F(0)
        bearing = False
        for layer in c.layers:
            register(layer.material)
            end = F(finite_number(layer.bottom_m, "bottom_m"))
            if end <= top or type(layer.disposition) is not GroundClass:
                raise ValueError("Invalid stratum")
            if not bearing:
                bearing = end > depth and layer.disposition is GroundClass.COMPETENT
                base = max(top, depth) if bearing else end
                if base > top:
                    additional = a * max(F(0), base - max(top, depth))
                    extra += additional
                    rows.append(Removal(c.ref, layer, a * (base - top), additional))
            top = end
        if not bearing:
            raise ValueError("Unproven bearing horizon")
    if GrossMeasures(area, cut, placed) != gross:
        raise ValueError("Partition differs from survey controls")

    def measure(material: MaterialRef, state: MaterialState, amount: F) -> MaterialMeasure:
        volume = float(amount)
        if volume <= 0:
            raise ValueError("Volume underflow")
        return MaterialMeasure(material, state, approval, volume_m3=volume)

    measures = [measure(r.layer.material, MaterialState.BANK, r.bank_m3) for r in rows]
    for product, quantity in ((fill, placed), (replacement, extra)):
        if quantity:
            measures.append(measure(product, MaterialState.COMPACTED, quantity))
    return EarthworkBalance(approval, gross, tuple(rows), extra, tuple(measures))
