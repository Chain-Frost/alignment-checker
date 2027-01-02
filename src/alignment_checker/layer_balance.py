"""Reconcile installed formation layer occupancy against reviewed gross fill."""

from dataclasses import dataclass
from fractions import Fraction

from alignment_checker._validation import finite_number
from alignment_checker.contracts import RevisionRef
from alignment_checker.earthworks import QuantityKey, Volume
from alignment_checker.formation import HeightCondition


@dataclass(frozen=True, slots=True)
class LayerOverlap:
    """Geometric intersection in m³ assigned to one layer and gross fill pair.

    Each pair appears once and represents the union of its reviewed disjoint
    pieces. A layer wholly outside gross fill has one row with fill=None and
    zero volume.
    """

    layer: QuantityKey
    fill: QuantityKey | None
    volume_m3: float


@dataclass(frozen=True, slots=True)
class LayerOverlapApproval:
    """Reviewed ownership and measurements for one takeoff, stage and scenario.

    The evidence covers the exact ordered gross and overlap records, their
    source geometry, and the completeness and mutual exclusivity of the
    intersections. The compacted state is the reviewed in-place fill basis.
    """

    evidence: RevisionRef
    takeoff: RevisionRef
    stage: RevisionRef
    scenario: RevisionRef
    compacted_state: RevisionRef
    gross: tuple[Volume, ...]
    overlaps: tuple[LayerOverlap, ...]


@dataclass(frozen=True, slots=True)
class LayerBalance:
    """Exclusive volume ledger and displaced quantities on their original fill keys."""

    approval: LayerOverlapApproval
    volumes: tuple[Volume, ...]
    displaced: tuple[Volume, ...]


def _gross_inventory(
    volumes: tuple[Volume, ...], approval: LayerOverlapApproval
) -> tuple[dict[QuantityKey, Fraction], set[QuantityKey]]:
    gross: dict[QuantityKey, Fraction] = {}
    layers: set[QuantityKey] = set()
    items: set[str] = set()
    states: dict[str, RevisionRef] = {approval.compacted_state.entity_id: approval.compacted_state}
    for row in volumes:
        if type(row) is not Volume or type(row.key) is not QuantityKey:
            raise TypeError("Expected gross Volume records with QuantityKey keys")
        key = row.key
        _check_key(key, approval.takeoff.project_id)
        if key.item.entity_id in items:
            raise ValueError("Repeated quantity owner or mixed item states")
        items.add(key.item.entity_id)
        if states.setdefault(key.state.entity_id, key.state) != key.state:
            raise ValueError("Conflicting material state revisions")
        amount = finite_number(row.volume_m3, "gross volume")
        if amount < 0:
            raise ValueError("Gross volumes must be nonnegative")
        if key.layer:
            if key.condition is not HeightCondition.FILL:
                raise ValueError("Formation layers must use the installed fill condition")
            layers.add(key)
        elif key.condition is HeightCondition.FILL and key.state != approval.compacted_state:
            raise ValueError("Gross fill must use the approved compacted state")
        gross[key] = Fraction(amount)
    return gross, layers


def _check_key(key: QuantityKey, project_id: str) -> None:
    if (
        type(key) is not QuantityKey
        or type(key.item) is not RevisionRef
        or type(key.state) is not RevisionRef
        or type(key.condition) is not HeightCondition
        or type(key.layer) is not bool
    ):
        raise TypeError("Expected a quantity key with typed item, state, condition and layer flag")
    if key.item.project_id != project_id or key.state.project_id != project_id:
        raise ValueError("Quantity item and state must belong to the takeoff project")
    if key.condition not in (HeightCondition.CUT, HeightCondition.FILL):
        raise ValueError("Expected a cut or fill quantity condition")


def _displacement(
    gross: dict[QuantityKey, Fraction],
    layers: set[QuantityKey],
    overlaps: tuple[LayerOverlap, ...],
    project_id: str,
) -> dict[QuantityKey, Fraction]:
    by_fill: dict[QuantityKey, Fraction] = {}
    by_layer: dict[QuantityKey, Fraction] = {}
    pairs: set[tuple[QuantityKey, QuantityKey]] = set()
    disjoint: set[QuantityKey] = set()
    for row in overlaps:
        if type(row) is not LayerOverlap:
            raise TypeError("Expected LayerOverlap records")
        layer, fill = row.layer, row.fill
        _check_key(layer, project_id)
        amount = Fraction(finite_number(row.volume_m3, "overlap volume"))
        if layer not in layers:
            raise ValueError("Overlap layer is absent from the gross inventory")
        if fill is None:
            if amount != 0 or layer in disjoint:
                raise ValueError("A disjoint layer requires one zero overlap row")
            disjoint.add(layer)
            continue
        _check_key(fill, project_id)
        if fill not in gross or fill.layer or fill.condition is not HeightCondition.FILL or amount <= 0:
            raise ValueError("Overlap must debit a registered gross fill item by a positive volume")
        pair = (layer, fill)
        if pair in pairs:
            raise ValueError("Repeated overlap ownership for a layer and fill pair")
        pairs.add(pair)
        by_layer[layer] = by_layer.get(layer, Fraction(0)) + amount
        by_fill[fill] = by_fill.get(fill, Fraction(0)) + amount

    if disjoint.intersection(by_layer) or disjoint.union(by_layer) != layers:
        raise ValueError("Every layer needs one consistent overlap declaration")
    if any(amount > gross[layer] for layer, amount in by_layer.items()):
        raise ValueError("Overlap exceeds installed layer volume")
    if any(amount > gross[fill] for fill, amount in by_fill.items()):
        raise ValueError("Overlap exceeds gross fill volume")
    return by_fill


def reconcile_layers(
    volumes: tuple[Volume, ...],
    *,
    takeoff: RevisionRef,
    stage: RevisionRef,
    scenario: RevisionRef,
    approval: LayerOverlapApproval,
    overlaps: tuple[LayerOverlap, ...],
    tolerance_m3: float,
) -> LayerBalance:
    """Debit approved installed layer occupancy from gross formation fill.

    Parameters
    ----------
    volumes : tuple of Volume
        Current complete gross formation takeoff, with a distinct owner per
        item and separate cut, compacted fill and installed layer rows.
    takeoff, stage, scenario : RevisionRef
        Current takeoff and its construction and design scope.
    approval : LayerOverlapApproval
        Independent evidence of the measured disjoint intersections and
        their compatibility with the approved gross volume basis.
    overlaps : tuple of LayerOverlap
        Current ordered intersection declarations, including explicit zero
        rows for wholly disjoint layers.
    tolerance_m3 : float
        Maximum absolute binary64 conservation residual in m³ on each
        changed fill item. Physical overlap bounds are enforced exactly.

    Returns
    -------
    LayerBalance
        Exclusive volumes in source order, retaining all cut and layer
        rows and debiting each affected fill. The displaced entries report
        the corresponding debit by fill key.

    Raises
    ------
    TypeError
        If the inputs have incorrect record types.
    ValueError
        If the supplied evidence is incomplete, stale, inconsistent or
        unable to conserve quantities at the specified tolerance.
    """
    if type(approval) is not LayerOverlapApproval or type(volumes) is not tuple or type(overlaps) is not tuple:
        raise TypeError("Expected a layer overlap approval and immutable current inventories")
    references = (takeoff, stage, scenario, approval.evidence, approval.compacted_state)
    if any(type(ref) is not RevisionRef for ref in references):
        raise TypeError("Expected takeoff, stage, scenario, evidence and compacted state revisions")
    if any(ref.project_id != takeoff.project_id for ref in references):
        raise ValueError("Overlap approval and takeoff must belong to the same project")
    if (takeoff, stage, scenario) != (approval.takeoff, approval.stage, approval.scenario):
        raise ValueError("Overlap approval does not match the current takeoff, stage and scenario")
    tolerance = Fraction(finite_number(tolerance_m3, "volume tolerance"))
    if tolerance < 0:
        raise ValueError("Volume tolerance must be nonnegative")
    gross, layers = _gross_inventory(volumes, approval)
    displacement = _displacement(gross, layers, overlaps, takeoff.project_id)
    if (volumes, overlaps) != (approval.gross, approval.overlaps):
        raise ValueError("Current volume and overlap inventories differ from the approved records")

    net: list[Volume] = []
    displaced: list[Volume] = []
    for row in volumes:
        amount = displacement.get(row.key)
        if amount is None:
            net.append(row)
            continue
        remainder = float(gross[row.key] - amount)
        debit = float(amount)
        if abs(Fraction(remainder) + Fraction(debit) - gross[row.key]) > tolerance:
            raise ValueError("Published volumes exceed the fill conservation tolerance")
        net.append(Volume(row.key, remainder))
        displaced.append(Volume(row.key, debit))
    return LayerBalance(approval, tuple(net), tuple(displaced))
