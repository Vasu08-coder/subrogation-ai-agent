"""Deterministic Python financial calculator for subrogation recovery and pursuit advice."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel

from agent.schemas import RecoveryCalculation


class WorthPursuingResult(BaseModel):
    """Advisory Python calculation comparing insurer recovery share against estimated pursuit cost."""

    insurer_recovery_share: float
    estimated_pursuit_cost: Optional[float] = None
    net_estimated_recovery: Optional[float] = None
    worth_pursuing: Optional[bool] = None
    status_label: Literal["Not calculated", "Worth pursuing", "Not worth pursuing"]


def calculate_worth_pursuing(
    insurer_recovery_share: float,
    estimated_pursuit_cost: Optional[float],
) -> WorthPursuingResult:
    """Compute net = insurer_recovery_share - estimated_pursuit_cost without assuming missing cost."""
    if insurer_recovery_share < 0:
        raise ValueError("insurer_recovery_share must be non-negative.")
    if estimated_pursuit_cost is None:
        return WorthPursuingResult(
            insurer_recovery_share=round(insurer_recovery_share, 2),
            estimated_pursuit_cost=None,
            net_estimated_recovery=None,
            worth_pursuing=None,
            status_label="Not calculated",
        )
    if estimated_pursuit_cost < 0:
        raise ValueError("estimated_pursuit_cost cannot be negative.")

    net = round(insurer_recovery_share - estimated_pursuit_cost, 2)
    is_worth = net > 0
    return WorthPursuingResult(
        insurer_recovery_share=round(insurer_recovery_share, 2),
        estimated_pursuit_cost=round(estimated_pursuit_cost, 2),
        net_estimated_recovery=net,
        worth_pursuing=is_worth,
        status_label="Worth pursuing" if is_worth else "Not worth pursuing",
    )


def calculate_recovery(
    insurer_paid: float,
    deductible: float,
    fault_percent: int,
) -> RecoveryCalculation:
    """Compute recoverable demand and insurer/customer split deterministically.

    Formula:
        total_recoverable = (insurer_paid + deductible) * (fault_percent / 100.0)
    """
    if insurer_paid < 0 or deductible < 0:
        raise ValueError("insurer_paid and deductible must be non-negative.")
    if not 0 <= fault_percent <= 100:
        raise ValueError("fault_percent must be between 0 and 100.")

    share = fault_percent / 100.0
    total_recoverable = round((insurer_paid + deductible) * share, 2)
    customer_deductible_refund = round(deductible * share, 2)
    # Reconcile any 1-paisa rounding difference onto insurer_recovery so parts sum exactly.
    insurer_recovery = round(total_recoverable - customer_deductible_refund, 2)

    return RecoveryCalculation(
        insurer_paid=round(insurer_paid, 2),
        deductible=round(deductible, 2),
        fault_percent=fault_percent,
        total_recoverable=total_recoverable,
        insurer_recovery=insurer_recovery,
        customer_deductible_refund=customer_deductible_refund,
    )
