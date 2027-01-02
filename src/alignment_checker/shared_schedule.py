"""Allocate multiple dry material classes over a fixed construction schedule."""

from alignment_checker.allocation import HaulAllocationRates
from alignment_checker.materials import HaulGraphRevision, HaulPlan
from alignment_checker.staged_haul import (
    StagedHaulResult,
    _allocate,  # pyright: ignore[reportPrivateUsage]
)


def allocate_shared_schedule(
    graph: HaulGraphRevision,
    template: HaulPlan,
    rates: tuple[HaulAllocationRates, ...],
    *,
    tolerance_t: float,
    tolerance_cost: float,
    time_limit_s: float | None = None,
) -> StagedHaulResult:
    """Propose and audit a minimum variable haul cost across ordered stages.

    Parameters
    ----------
    graph : HaulGraphRevision
        Pinned directed network with stage-dependent access and capacities in
        dry tonnes. Borrow and disposal rights apply over the whole horizon.
    template : HaulPlan
        Pinned scenario, coverage, ordered stages and material/state accounts.
        A terminal can handle a material/state only where its account is
        declared. Supply fixed excavation production, fill and disposal
        demand, opening stock in the first stage and closing stock in the last
        stage. Declare borrow and intermediate stocks as zero placeholders.
        Every stockpile/material/state combination needs an account in every
        stage. Supply ordering evidence for stockpile dispatch before receipt,
        leaving event orders, flows and transformations unset.
    rates : tuple of HaulAllocationRates
        One graph-bound rate book per stage on a common financial basis.
    tolerance_t, tolerance_cost : float
        Absolute physical replay tolerance in dry tonnes and cost replay
        tolerance in currency units. The model uses the declared capacities.
    time_limit_s : float or None, optional
        Positive HiGHS solve limit in seconds. Preparation and replay run
        outside this limit.

    Returns
    -------
    StagedHaulResult
        Verified variable arc cost and an audited plan when eligible.
        Solver and replay terminations are reported separately.
    """
    return _allocate(
        graph,
        template,
        rates,
        tolerance_t=tolerance_t,
        tolerance_cost=tolerance_cost,
        time_limit_s=time_limit_s,
        shared=True,
    )
