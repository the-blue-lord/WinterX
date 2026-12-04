import unittest
from decimal import Decimal

from core.vinted_client import VintedClient


class VintedClientTests(unittest.TestCase):
    def test_decimal_price_at_filter_boundary_matches(self):
        client = VintedClient()
        item = {
            "price": 25.01,
            "title": "Ralph Lauren sweater",
            "brand": "Ralph Lauren",
        }

        self.assertTrue(
            client.matches_filters(item, max_price=Decimal("25.01"))
        )


if __name__ == "__main__":
    unittest.main()
