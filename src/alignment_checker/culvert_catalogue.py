"""Generate project-listed concrete culvert arrangements and installed CAPEX charges."""

from dataclasses import dataclass, replace
from decimal import Context, Decimal
from typing import Literal

from ryan_crossings.classes.culvert import (
    CircularBarrelDefinition,
    CrossingDefinition,
    CulvertGroupDefinition,
    RectangularBarrelDefinition,
)

from alignment_checker._validation import finite_number, validate_identifier
from alignment_checker.contracts import RevisionRef, RuleStatus
from alignment_checker.culvert_screen import CrossingLevels, CulvertOption
from alignment_checker.pricing import (
    Charge,
    ChargeKey,
    FixedPlan,
    Ledger,
    MeasureUnit,
    PricingResult,
    RateBook,
    ValueRange,
    price_plan,
)


@dataclass(frozen=True, slots=True)
class StockItem:
    """Project-listed internal dimensions in mm and hydraulic roughness.

    Use the diameter for both dimensions of a pipe. The two rate scopes
    cover installation per barrel metre and fixed works per arrangement.
    """

    ref: RevisionRef
    shape: Literal["pipe", "box"]
    span_mm: int
    rise_mm: int
    roughness: float
    count: int
    installed_scope: str
    fixed_scope: str

    def __post_init__(self) -> None:
        """Reject ambiguous dimensions, rates and multiplicity."""
        if self.shape not in ("pipe", "box") or any(
            type(v) is not int or v < 1 for v in (self.count, self.span_mm, self.rise_mm)
        ):
            raise ValueError("Expected positive whole dimensions and count for pipe or box")
        if self.shape == "pipe" and self.span_mm != self.rise_mm:
            raise ValueError("Pipe requires equal internal dimensions")
        if finite_number(self.roughness, "Manning roughness") <= 0:
            raise ValueError("Expected positive roughness")
        for name in (self.installed_scope, self.fixed_scope):
            validate_identifier(name)
        if self.fixed_scope == self.installed_scope:
            raise ValueError("Expected distinct rate scopes")


@dataclass(frozen=True, slots=True)
class Installation:
    """Retain the listed product, candidate geometry, quantities and scoped estimate."""

    item: StockItem
    option: CulvertOption
    pricing: PricingResult

    @property
    def cost(self) -> ValueRange | None:
        """Return the installed CAPEX range or no total for incomplete pricing."""
        return next(line.total for line in self.pricing.ledgers if line.ledger is Ledger.CAPEX)


def generate_installations(
    levels: CrossingLevels,
    items: tuple[StockItem, ...],
    *,
    layout: RevisionRef,
    stage: RevisionRef,
    book: RateBook,
    length_m: float,
    inlet_invert_m: float,
    outlet_invert_m: float,
) -> tuple[Installation, ...]:
    """Expand listed arrangements for a fixed crossing and value their installation.

    Parameters
    ----------
    levels, layout, stage
        Crossing, unique revision for this design and catalogue, and construction stage.
    items
        Approved project arrangements in preferred enumeration order.
    book
        Common rate basis including installed metre and fixed work rates.
    length_m, inlet_invert_m, outlet_invert_m
        Plan length along the barrel and invert RLs in metres on the site datum.

    Returns
    -------
    tuple of Installation
        Unscreened alternatives. Missing rates withhold cost. The cost-only
        fixed plan carries no hydraulic or engineering approval.
    """
    key = levels.key
    validate_identifier(levels.datum)
    if type(items) is not tuple or not items or len({item.ref.entity_id for item in items}) != len(items):
        raise ValueError("Expected distinct listed stock items")
    if any(
        r.project_id != layout.project_id
        for r in (
            levels.profile,
            levels.formation,
            key.graph,
            key.alignment,
            key.reach,
            stage,
            book.revision,
            *(item.ref for item in items),
        )
    ):
        raise ValueError("Mixed catalogue projects")
    length = finite_number(length_m, "barrel length")
    inlet = finite_number(inlet_invert_m, "inlet RL")
    outlet = finite_number(outlet_invert_m, "outlet RL")
    if length <= 0 or inlet < outlet:
        raise ValueError("Expected positive length and a level or descending barrel")
    rows: list[Installation] = []
    for item in items:
        ident = replace(layout, entity_id=f"{layout.entity_id}/item/{item.ref.entity_id}")
        barrel = (
            CircularBarrelDefinition(item.span_mm, length, inlet, outlet, item.roughness)
            if item.shape == "pipe"
            else RectangularBarrelDefinition(item.span_mm, item.rise_mm, length, inlet, outlet, item.roughness)
        )
        group = CulvertGroupDefinition(item.ref.entity_id, barrel, item.count)
        option = CulvertOption(ident, levels.datum, key, CrossingDefinition(ident.entity_id, (group,)), levels)
        quantity = Context(prec=len(str(item.count)) + 17).multiply(Decimal(str(length)), Decimal(item.count))
        charges = tuple(
            Charge(
                ChargeKey(layout, stage, ident, scope, Ledger.CAPEX, unit),
                ValueRange.exact(value),
                layout,
                RuleStatus.PASS,
            )
            for scope, unit, value in (
                (item.installed_scope, MeasureUnit.M, quantity),
                (item.fixed_scope, MeasureUnit.COUNT, Decimal(1)),
            )
        )
        plan = FixedPlan(ident, levels.profile, layout, (Ledger.CAPEX,), charges, (), ())
        rows.append(Installation(item, option, price_plan(plan, book)))
    return tuple(rows)
