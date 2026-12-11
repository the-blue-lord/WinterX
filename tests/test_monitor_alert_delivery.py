import unittest
from unittest.mock import AsyncMock, MagicMock

from core.autocop import AutocopResult
from cogs.monitor import MonitorCog


class MonitorAlertDeliveryTests(unittest.IsolatedAsyncioTestCase):
    def make_alert(self, dm_enabled):
        cog = MonitorCog.__new__(MonitorCog)
        cog.bot = MagicMock()
        user = MagicMock()
        user.send = AsyncMock()
        cog.bot.get_user.return_value = user
        channel = MagicMock()
        channel.send = AsyncMock()
        monitor = {"name": "monitor", "user_id": 123}
        if dm_enabled is not None:
            monitor["dm_enabled"] = dm_enabled
        item = {
            "id": 789,
            "title": "Test listing",
            "price_text": "10.00 €",
            "url": "https://www.vinted.it/items/789",
            "brand": "Brand",
            "seller_name": "Seller",
            "size": "M",
            "condition": "Nuovo",
            "photos": [],
        }
        return cog, channel, user, monitor, item

    async def test_dm_is_not_sent_when_setting_is_missing_or_disabled(self):
        for dm_enabled in (None, False):
            with self.subTest(dm_enabled=dm_enabled):
                cog, channel, user, monitor, item = self.make_alert(dm_enabled)

                await cog.send_alert(channel, monitor, item)

                cog.bot.get_user.assert_not_called()
                user.send.assert_not_awaited()
                channel.send.assert_awaited_once()

    async def test_dm_is_sent_when_monitor_setting_is_enabled(self):
        cog, channel, user, monitor, item = self.make_alert(True)

        await cog.send_alert(channel, monitor, item)

        user.send.assert_awaited_once()
        channel.send.assert_awaited_once()

    async def test_autocop_result_is_in_the_listing_embed(self):
        cog, channel, _, monitor, item = self.make_alert(False)
        result = AutocopResult(
            "disabled",
            "Non avviato: Autocop è disattivato per questo monitor.",
        )

        await cog.send_alert(channel, monitor, item, autocop_result=result)

        channel.send.assert_awaited_once()
        embed = channel.send.await_args.kwargs["embeds"][0]
        autocop_field = next(
            field for field in embed.fields if field.name == "⚡ Autocop"
        )
        self.assertEqual(autocop_field.value, result.message)


if __name__ == "__main__":
    unittest.main()
