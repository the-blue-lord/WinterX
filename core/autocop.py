import os
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Optional


@dataclass(frozen=True)
class AutocopResult:
    status: str
    message: str
    checkout_url: Optional[str] = None
    http_status: Optional[int] = None


def get_autocop_admin_ids() -> set[int]:
    raw_ids = os.getenv("AUTOCOP_ADMIN_IDS", "")
    admin_ids = set()
    for raw_id in raw_ids.split(","):
        value = raw_id.strip()
        if not value:
            continue
        if not value.isdecimal():
            raise ValueError("AUTOCOP_ADMIN_IDS must contain comma-separated Discord IDs.")
        admin_ids.add(int(value))
    return admin_ids


def is_autocop_admin(user_id: int) -> bool:
    return user_id in get_autocop_admin_ids()


def get_autocop_limits() -> tuple[Decimal, int]:
    try:
        max_daily_budget = Decimal(os.getenv("MAX_DAILY_BUDGET", "100.00"))
        max_daily_actions = int(os.getenv("MAX_DAILY_ACTIONS", "5"))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(
            "MAX_DAILY_BUDGET and MAX_DAILY_ACTIONS must be valid numbers."
        ) from exc

    if not max_daily_budget.is_finite() or max_daily_budget < 0:
        raise ValueError("MAX_DAILY_BUDGET must be a finite non-negative amount.")
    if max_daily_actions < 1:
        raise ValueError("MAX_DAILY_ACTIONS must be a positive integer.")
    return max_daily_budget, max_daily_actions


def validate_autocop_config():
    get_autocop_admin_ids()
    get_autocop_limits()
