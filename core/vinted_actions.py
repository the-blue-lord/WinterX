import asyncio
import logging
from decimal import Decimal, InvalidOperation
from typing import Dict, Tuple

from curl_cffi import requests

from core.autocop import (
    AutocopResult,
    decrypt_vinted_token,
    get_autocop_limits,
)
from core.database import (
    finish_autocop_attempt,
    get_user_autocop_token,
    link_autocop_allowed,
    reserve_autocop_attempt,
)

logger = logging.getLogger(__name__)


class VintedActions:
    def __init__(self, base_url: str = "https://www.vinted.it"):
        self.base_url = base_url.rstrip("/")
        self.session_factory = requests.Session

    def _get_headers(self, token: str) -> Dict[str, str]:
        headers = {
            "Accept": "application/json, text/plain, */*",
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 "
                "Safari/537.36"
            ),
            "Referer": f"{self.base_url}/",
        }
        headers["Authorization"] = f"Bearer {token}"
        headers["Cookie"] = f"access_token_web={token}"
        return headers

    def _send_checkout_request(self, checkout_url: str, token: str):
        session = self.session_factory(impersonate="chrome131")
        try:
            return session.get(
                checkout_url,
                headers=self._get_headers(token),
                timeout=8,
            )
        finally:
            session.close()

    async def attempt_checkout(
        self,
        item: Dict[str, object],
        link_id: int,
        user_id: int | None,
    ) -> AutocopResult:
        if user_id is None:
            return AutocopResult(
                "missing_owner",
                "Checkout non avviato: il link non è associato a un proprietario.",
            )
        if not await link_autocop_allowed(link_id, user_id):
            return AutocopResult(
                "disabled",
                "Checkout non avviato: link non abilitato o non di tua proprietà.",
            )

        encrypted_token = await get_user_autocop_token(user_id)
        if not encrypted_token:
            return AutocopResult(
                "missing_token",
                "Checkout non avviato: non hai configurato il tuo token Vinted.",
            )
        try:
            token = decrypt_vinted_token(encrypted_token)
        except ValueError:
            logger.exception(
                "Could not decrypt the Vinted token for user %s", user_id
            )
            return AutocopResult(
                "token_error",
                "Checkout non avviato: impossibile leggere il token Vinted salvato. "
                "Controlla la chiave di cifratura e configura di nuovo il token.",
            )

        if item.get("currency") != "EUR":
            return AutocopResult(
                "unsupported_currency",
                "Checkout non avviato: il limite di spesa è configurato solo per EUR.",
            )

        item_id = item.get("id")
        try:
            numeric_item_id = int(item_id)
            price = Decimal(str(item.get("price")))
        except (TypeError, ValueError, InvalidOperation):
            return AutocopResult(
                "invalid_item",
                "Checkout non avviato: ID o prezzo dell'annuncio non valido.",
            )

        if numeric_item_id <= 0 or not price.is_finite() or price <= 0:
            return AutocopResult(
                "invalid_item",
                "Checkout non avviato: ID o prezzo dell'annuncio non valido.",
            )

        max_daily_budget, max_daily_actions = await get_autocop_limits(user_id)
        reserved, reason = await reserve_autocop_attempt(
            user_id,
            numeric_item_id,
            price,
            max_daily_budget,
            max_daily_actions,
        )
        if not reserved:
            if reason == "daily_action_limit":
                message = "Checkout non avviato: raggiunto il limite giornaliero di tentativi."
            elif reason == "daily_budget_limit":
                message = "Checkout non avviato: superato il limite giornaliero di valore."
            else:
                message = "Checkout non avviato: esiste già un tentativo registrato per questo annuncio."
            return AutocopResult("blocked", message)

        checkout_url = f"{self.base_url}/checkout?item_id={numeric_item_id}"
        try:
            response = await asyncio.to_thread(
                self._send_checkout_request,
                checkout_url,
                token,
            )
        except Exception:
            logger.exception(
                "Vinted checkout request failed for item %s", numeric_item_id
            )
            try:
                await finish_autocop_attempt(
                    user_id,
                    numeric_item_id,
                    "network_error",
                )
            except Exception:
                logger.exception(
                    "Could not record checkout failure for item %s",
                    numeric_item_id,
                )
            return AutocopResult(
                "network_error",
                "Richiesta checkout non riuscita. Prenotazione e acquisto non confermati.",
            )

        http_status = response.status_code
        if 200 <= http_status < 400:
            result = AutocopResult(
                "response_received",
                f"Richiesta checkout inviata (HTTP {http_status}). "
                "Vinted non ha confermato una prenotazione o un acquisto: "
                "verifica il checkout e completa manualmente il pagamento.",
                checkout_url=checkout_url,
                http_status=http_status,
            )
            recorded_status = "response_received"
        else:
            result = AutocopResult(
                "http_error",
                f"Vinted ha risposto HTTP {http_status}. "
                "Checkout, prenotazione e acquisto non confermati.",
                http_status=http_status,
            )
            recorded_status = "http_error"

        try:
            await finish_autocop_attempt(
                user_id,
                numeric_item_id,
                recorded_status,
                http_status,
            )
        except Exception:
            logger.exception(
                "Could not record checkout response for item %s",
                numeric_item_id,
            )
            return AutocopResult(
                "recording_error",
                f"Vinted ha risposto HTTP {http_status}, ma non è stato possibile "
                "registrare l'esito. Verifica manualmente e non ripetere il tentativo.",
                checkout_url=checkout_url if 200 <= http_status < 400 else None,
                http_status=http_status,
            )

        logger.info(
            "Checkout attempt for item %s returned HTTP %s",
            numeric_item_id,
            http_status,
        )
        return result

    async def favourite_item(self, item_id: int) -> Tuple[bool, str]:
        return False, "La funzione Preferiti non è ancora implementata."
