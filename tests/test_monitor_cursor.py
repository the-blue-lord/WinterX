import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from cogs.monitor import MonitorCog
from core.autocop import AutocopResult


class MonitorCursorTests(unittest.IsolatedAsyncioTestCase):
    def make_cog(self, items):
        cog = MonitorCog.__new__(MonitorCog)
        cog.bot = MagicMock()
        cog.vinted_actions = MagicMock()
        cog.vinted_client = MagicMock()
        cog.vinted_client.parse_vinted_url.return_value = {}
        cog.vinted_client.search_items.return_value = items
        cog.vinted_client.format_item.side_effect = lambda item: {
            "id": item["id"],
            "title": item.get("title", "item"),
            "brand": "brand",
            "price": item.get("price", 1),
        }
        cog.vinted_client.matches_filters.return_value = True
        cog.send_alert = AsyncMock()
        return cog

    def make_link(self, last_seen_item_id):
        return {
            "id": 19,
            "monitor_id": 7,
            "name": "link",
            "monitor_name": "monitor",
            "url": "https://www.vinted.it/catalog",
            "channel_id": 456,
            "user_id": 123,
            "autocop_enabled": 0,
            "last_seen_item_id": last_seen_item_id,
        }

    async def test_only_processes_results_newer_than_link_cursor(self):
        cog = self.make_cog([{"id": 30}, {"id": 20}, {"id": 10}])
        channel = MagicMock()

        with patch(
            "cogs.monitor.resolve_monitor_channel",
            new=AsyncMock(return_value=channel),
        ):
            with patch(
                "cogs.monitor.update_link_last_seen_item_id",
                new=AsyncMock(),
            ) as update_cursor:
                await cog.check_single_link(self.make_link(10))

        self.assertEqual(
            [call.args[2]["id"] for call in cog.send_alert.await_args_list],
            [20, 30],
        )
        self.assertEqual(
            [call.args for call in update_cursor.await_args_list],
            [(19, 20), (19, 30)],
        )

    async def test_disabled_autocop_is_reported_and_cursor_advances(self):
        cog = self.make_cog([{"id": 20}])

        with patch(
            "cogs.monitor.resolve_monitor_channel",
            new=AsyncMock(return_value=MagicMock()),
        ):
            with patch(
                "cogs.monitor.update_link_last_seen_item_id",
                new=AsyncMock(),
            ) as update_cursor:
                await cog.check_single_link(self.make_link(10))

        cog.send_alert.assert_awaited_once()
        self.assertEqual(
            cog.send_alert.await_args.kwargs["autocop_result"].status,
            "disabled",
        )
        update_cursor.assert_awaited_once_with(19, 20)
        cog.vinted_actions.attempt_checkout.assert_not_called()

    async def test_enabled_autocop_uses_link_id_and_does_not_block_alert(self):
        cog = self.make_cog([{"id": 20}])
        link = self.make_link(10)
        link["autocop_enabled"] = 1
        cog.vinted_actions.attempt_checkout = AsyncMock(
            return_value=AutocopResult("missing_token", "Token mancante.")
        )

        with patch(
            "cogs.monitor.resolve_monitor_channel",
            new=AsyncMock(return_value=MagicMock()),
        ):
            with patch(
                "cogs.monitor.update_link_last_seen_item_id",
                new=AsyncMock(),
            ):
                await cog.check_single_link(link)

        cog.vinted_actions.attempt_checkout.assert_awaited_once_with(
            {
                "id": 20,
                "title": "item",
                "brand": "brand",
                "price": 1,
            },
            link_id=19,
            user_id=123,
        )
        cog.send_alert.assert_awaited_once()
        self.assertEqual(
            cog.send_alert.await_args.kwargs["autocop_result"].status,
            "missing_token",
        )

    async def test_missing_cursor_is_initialized_without_alerting_existing_results(self):
        cog = self.make_cog([{"id": 30}, {"id": 40}, {"id": 20}])

        with patch(
            "cogs.monitor.update_link_last_seen_item_id",
            new=AsyncMock(),
        ) as update_cursor:
            await cog.check_single_link(self.make_link(None))

        update_cursor.assert_awaited_once_with(19, 40)
        cog.send_alert.assert_not_awaited()

    async def test_startup_advances_each_link_cursor_independently(self):
        cog = self.make_cog([])
        cog.vinted_client.search_items.side_effect = [
            [{"id": 30}, {"id": 50}, {"id": 40}],
            [],
        ]
        links = [
            {
                "id": 19,
                "url": "https://vinted.test/first",
                "last_seen_item_id": 60,
            },
            {
                "id": 20,
                "url": "https://vinted.test/second",
                "last_seen_item_id": 55,
            },
        ]

        with patch(
            "cogs.monitor.get_all_links",
            new=AsyncMock(return_value=links),
        ):
            with patch(
                "cogs.monitor.update_link_last_seen_item_id",
                new=AsyncMock(),
            ) as update_cursor:
                await cog.initialize_monitor_cursors()

        self.assertEqual(
            [call.args for call in update_cursor.await_args_list],
            [(19, 60), (20, 55)],
        )


if __name__ == "__main__":
    unittest.main()
