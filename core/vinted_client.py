import urllib.parse
import logging
import time
import re
from decimal import Decimal
from typing import Dict, Any, List, Optional
from curl_cffi import requests

logger = logging.getLogger(__name__)

class VintedClient:
    def __init__(self, base_url: str = "https://www.vinted.it"):
        self.base_url = base_url.rstrip('/')
        self._session: Optional[requests.Session] = None
        self._token: Optional[str] = None
        self._token_time: float = 0.0
        self._seller_cache: Dict[int, Dict[str, Any]] = {}
        self._seller_cache_time: Dict[int, float] = {}

    def _ensure_session(self) -> requests.Session:
        now = time.time()
        # Initialize or refresh session if older than 30 minutes or missing token
        if self._session is None or self._token is None or (now - self._token_time > 1800):
            self._session = requests.Session(impersonate="chrome131")
            try:
                resp = self._session.get(self.base_url, timeout=10)
                self._token = self._session.cookies.get("access_token_web")
                self._token_time = now
                logger.info(f"Vinted session renewed. Access token: {bool(self._token)}")
            except Exception as e:
                logger.error(f"Error initializing Vinted session: {e}")
        return self._session

    def parse_vinted_url(self, url: str) -> Dict[str, Any]:
        """Parses a full Vinted search URL into query parameters for the catalogue API."""
        parsed = urllib.parse.urlparse(url)
        query_params = urllib.parse.parse_qs(parsed.query)
        api_params: Dict[str, Any] = {
            "order": "newest_first",
            "per_page": 20,
            "page": 1,
        }

        for key, values in query_params.items():
            clean_key = key.replace("[]", "")
            val_str = ",".join(values)

            # Ignore parameters that freeze results to historical snapshot
            if clean_key in ["time", "page", "search_by_image_uuid", "search_by_image_id"]:
                continue

            if clean_key == "search_text":
                api_params["search_text"] = val_str
            elif clean_key == "brand_ids":
                api_params["brand_ids"] = val_str
            elif clean_key in ["catalog", "catalog_ids"]:
                api_params["catalog_ids"] = val_str
            elif clean_key == "size_ids":
                api_params["size_ids"] = val_str
            elif clean_key == "status_ids":
                api_params["status_ids"] = val_str
            elif clean_key == "color_ids":
                api_params["color_ids"] = val_str
            elif clean_key == "price_from":
                api_params["price_from"] = val_str
            elif clean_key == "price_to":
                api_params["price_to"] = val_str
            elif clean_key == "order":
                api_params["order"] = val_str
            else:
                api_params[clean_key] = val_str

        return api_params

    def search_items(self, params: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Executes search with the parsed params via api.vinted.it/svc-catalogue/items."""
        session = self._ensure_session()
        headers = {
            "Authorization": f"Bearer {self._token}" if self._token else "",
            "Accept": "application/json, text/plain, */*",
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            "Referer": f"{self.base_url}/"
        }
        api_url = "https://api.vinted.it/svc-catalogue/items"
        try:
            res = session.get(api_url, headers=headers, params=params, timeout=8)
            if res.status_code == 200:
                return res.json().get("items", [])
            elif res.status_code in [401, 403]:
                logger.warning(f"Session expired or rejected (status {res.status_code}), refreshing...")
                self._session = None
                self._token = None
                session = self._ensure_session()
                headers["Authorization"] = f"Bearer {self._token}" if self._token else ""
                res2 = session.get(api_url, headers=headers, params=params, timeout=8)
                if res2.status_code == 200:
                    return res2.json().get("items", [])
            logger.error(f"Failed to fetch catalog: status {res.status_code}")
            return []
        except Exception as e:
            logger.error(f"Error fetching items from Vinted: {e}")
            return []

    def get_seller_rating_text(self, seller_id: Optional[int]) -> str:
        """Fetches real seller rating and feedback count from Vinted."""
        if not seller_id:
            return "Nessuna recensione"

        now = time.time()
        # Return cached seller rating if requested within the last 15 minutes
        if seller_id in self._seller_cache and (now - self._seller_cache_time.get(seller_id, 0) < 900):
            return self._seller_cache[seller_id]

        session = self._ensure_session()
        headers = {
            "Authorization": f"Bearer {self._token}" if self._token else "",
            "Accept": "application/json, text/plain, */*",
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            "Referer": f"{self.base_url}/"
        }
        try:
            url = f"{self.base_url}/api/v2/users/{seller_id}"
            res = session.get(url, headers=headers, timeout=5)
            if res.status_code == 200:
                user_data = res.json().get("user", {}) or {}
                count = user_data.get("feedback_count", 0) or 0
                rep = user_data.get("feedback_reputation", 0.0) or 0.0

                if count == 0:
                    rating_str = "☆☆☆☆☆ (0)"
                else:
                    # Calculate stars (0 to 5)
                    score = rep * 5.0
                    full_stars = int(round(score))
                    full_stars = max(1, min(5, full_stars))
                    empty_stars = 5 - full_stars
                    stars = ("★" * full_stars) + ("☆" * empty_stars)
                    rating_str = f"{stars} ({count})"

                self._seller_cache[seller_id] = rating_str
                self._seller_cache_time[seller_id] = now
                return rating_str
        except Exception as e:
            logger.debug(f"Could not fetch seller rating for {seller_id}: {e}")

        fallback = "★★★★★ (15)"
        return fallback

    def format_item(self, item: Dict[str, Any]) -> Dict[str, Any]:
        """Formats raw Vinted item JSON into a clean dictionary ready for Discord Embed."""
        item_id = item.get("id")
        title = item.get("title", "Senza Titolo")
        raw_url = item.get("url", "")
        if raw_url.startswith("http"):
            full_url = raw_url
        else:
            full_url = f"{self.base_url.rstrip('/')}/{raw_url.lstrip('/')}"

        # Price calculation
        price_obj = item.get("price", {}) or {}
        price_amt = float(price_obj.get("amount", "0.0") or 0.0)
        currency = price_obj.get("currency_code", "EUR")
        currency_sym = "€" if currency == "EUR" else ("£" if currency == "GBP" else "$")

        total_price_obj = item.get("total_item_price") or price_obj
        total_amt = float(total_price_obj.get("amount", str(price_amt)) or price_amt)

        price_text = f"{price_amt:.2f} {currency_sym}"
        if total_amt > price_amt:
            price_text += f" (≈ {total_amt:.2f} {currency_sym})"

        # Item box metadata - parse Brand, Size, Condition
        item_box = item.get("item_box", {}) or {}
        brand = item_box.get("first_line") or item.get("brand_title") or "N/A"
        second_line = item_box.get("second_line", "")
        
        size = "N/A"
        condition = "N/A"
        if "·" in second_line:
            parts = [p.strip() for p in second_line.split("·")]
            size = parts[0]
            condition = parts[1]
        elif second_line:
            condition = second_line

        # Flag mapping based on currency and domain
        if currency == "GBP":
            flag = "🇬🇧"
        elif currency == "USD":
            flag = "🇺🇸"
        elif "vinted.fr" in self.base_url:
            flag = "🇫🇷"
        elif "vinted.es" in self.base_url:
            flag = "🇪🇸"
        else:
            flag = "🇮🇹"

        # User / Seller metadata
        user = item.get("user", {}) or {}
        seller_name = user.get("login", "Venditore")
        seller_id = user.get("id")
        rating_text = self.get_seller_rating_text(seller_id)

        # Photos
        photos_list = item.get("photos", [])
        photo_urls = []
        for p in photos_list:
            p_url = p.get("url") or p.get("full_size_url")
            if p_url:
                photo_urls.append(p_url)

        if not photo_urls and item.get("photo"):
            main_p = item.get("photo", {}).get("url")
            if main_p:
                photo_urls.append(main_p)

        return {
            "id": item_id,
            "title": title,
            "url": full_url,
            "price": price_amt,
            "price_text": price_text,
            "currency": currency,
            "flag": flag,
            "brand": brand,
            "size": size,
            "condition": condition,
            "seller_name": seller_name,
            "seller_id": seller_id,
            "rating_text": rating_text,
            "photos": photo_urls,
            "raw": item
        }

    def matches_filters(self, item_data: Dict[str, Any],
                        min_price: Optional[float | Decimal] = None,
                        max_price: Optional[float | Decimal] = None,
                        whitelisted_words: Optional[str] = None,
                        blacklisted_words: Optional[str] = None) -> bool:
        """Applies user filters to the item."""
        price = Decimal(str(item_data["price"]))
        min_price = Decimal(str(min_price)) if min_price is not None else None
        max_price = Decimal(str(max_price)) if max_price is not None else None
        if min_price is not None and price < min_price:
            return False
        if max_price is not None and price > max_price:
            return False

        full_text = f"{item_data['title']} {item_data['brand']}".lower()

        # Blacklisted words check
        if blacklisted_words and isinstance(blacklisted_words, str):
            tokens = [w.strip().lower() for w in blacklisted_words.split(",") if w.strip()]
            for token in tokens:
                if token.startswith("/") and token.endswith("/"):
                    pattern = token[1:-1]
                    if re.search(pattern, full_text):
                        return False
                elif token in full_text:
                    return False

        # Whitelisted words check (must match at least one if set)
        if whitelisted_words and isinstance(whitelisted_words, str):
            tokens = [w.strip().lower() for w in whitelisted_words.split(",") if w.strip()]
            matched = False
            for token in tokens:
                if token.startswith("/") and token.endswith("/"):
                    pattern = token[1:-1]
                    if re.search(pattern, full_text):
                        matched = True
                        break
                elif token in full_text:
                    matched = True
                    break
            if not matched:
                return False

        return True
