import logging
import os
from dataclasses import dataclass
from decimal import Decimal
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken

from core.database import get_user_autocop_plan_key

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AutocopResult:
    status: str
    message: str
    checkout_url: Optional[str] = None
    http_status: Optional[int] = None


@dataclass(frozen=True)
class AutocopPlan:
    name: str
    daily_budget: Decimal
    daily_actions: int


AUTOCOP_PLANS = {
    "base": AutocopPlan("Base", Decimal("50.00"), 3),
    "medio": AutocopPlan("Medio", Decimal("100.00"), 5),
    "grande": AutocopPlan("Grande", Decimal("250.00"), 10),
}


async def get_user_autocop_plan(user_id: int) -> AutocopPlan:
    if user_id <= 0:
        raise ValueError("A valid Discord user ID is required for Autocop limits.")
    plan_key = await get_user_autocop_plan_key(user_id)
    if plan_key is None:
        return AUTOCOP_PLANS["base"]
    try:
        return AUTOCOP_PLANS[plan_key]
    except KeyError as exc:
        raise ValueError(f"Unknown Autocop plan: {plan_key}") from exc


async def get_autocop_limits(user_id: int) -> tuple[Decimal, int]:
    plan = await get_user_autocop_plan(user_id)
    return plan.daily_budget, plan.daily_actions


def _get_token_cipher() -> Fernet:
    key = os.getenv("AUTOCOP_ENCRYPTION_KEY")
    if not key:
        raise ValueError("AUTOCOP_ENCRYPTION_KEY is not configured.")
    try:
        return Fernet(key.encode("ascii"))
    except (UnicodeEncodeError, ValueError) as exc:
        raise ValueError("AUTOCOP_ENCRYPTION_KEY is invalid.") from exc


def encrypt_vinted_token(token: str) -> str:
    return _get_token_cipher().encrypt(token.encode("utf-8")).decode("ascii")


def decrypt_vinted_token(encrypted_token: str) -> str:
    try:
        return _get_token_cipher().decrypt(
            encrypted_token.encode("ascii")
        ).decode("utf-8")
    except (InvalidToken, UnicodeDecodeError, UnicodeEncodeError) as exc:
        raise ValueError(
            "The saved Vinted token cannot be decrypted with the configured key."
        ) from exc


def validate_autocop_config():
    if os.getenv("AUTOCOP_ENCRYPTION_KEY"):
        _get_token_cipher()
    else:
        logger.warning(
            "AUTOCOP_ENCRYPTION_KEY is not set; users cannot save Autocop tokens."
        )
    if os.getenv("VINTED_TOKEN"):
        logger.warning(
            "Legacy VINTED_TOKEN is ignored; each user must configure a personal token."
        )
    if os.getenv("MAX_DAILY_BUDGET") or os.getenv("MAX_DAILY_ACTIONS"):
        logger.warning(
            "Legacy global Autocop limits are ignored; per-user plan limits are used."
        )
