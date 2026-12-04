import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from cogs.monitor import MonitorCog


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

    def make_monitor(self, last_seen_item_id):
        return {
            "id": 19,
            "name": "monitor",
            "url": "https://www.vinted.it/catalog",
            "channel_id": 456,
            "user_id": 123,
            "autocop_enabled": 0,
            "last_seen_item_id": last_seen_item_id,
        }

    async def test_only_processes_results_newer_than_saved_cursor(self):
        cog = self.make_cog([{"id": 30}, {"id": 20}, {"id": 10}])
        channel = MagicMock()
        with patch(
            "cogs.monitor.resolve_monitor_channel",
            new=AsyncMock(return_value=channel),
        ):
            with patch(
                "cogs.monitor.update_monitor_last_seen_item_id",
                new=AsyncMock(),
            ) as update_cursor:
                await cog.check_single_monitor(self.make_monitor(10))

        self.assertEqual(
            [call.args[2]["id"] for call in cog.send_alert.await_args_list],
            [20, 30],
        )
        self.assertEqual(
            [call.args for call in update_cursor.await_args_list],
            [(19, 20), (19, 30)],
        )

    async def test_initializes_missing_cursor_without_alerting_existing_results(self):
        cog = self.make_cog([{"id": 30}, {"id": 40}, {"id": 20}])

        with patch(
            "cogs.monitor.update_monitor_last_seen_item_id",
            new=AsyncMock(),
        ) as update_cursor:
            await cog.check_single_monitor(self.make_monitor(None))

        update_cursor.assert_awaited_once_with(19, 40)
        cog.send_alert.assert_not_awaited()

    async def test_startup_only_advances_cursors_to_maximum_current_id(self):
        cog = self.make_cog([])
        cog.vinted_client.search_items.side_effect = [
            [{"id": 30}, {"id": 50}, {"id": 40}],
            [],
        ]
        monitors = [
            {
                "id": 19,
                "name": "active",
                "url": "https://vinted.test/active",
                "last_seen_item_id": 60,
            },
            {
                "id": 20,
                "name": "paused",
                "url": "https://vinted.test/paused",
                "last_seen_item_id": 55,
            },
        ]

        with patch(
            "cogs.monitor.get_all_monitors",
            new=AsyncMock(return_value=monitors),
        ):
            with patch(
                "cogs.monitor.update_monitor_last_seen_item_id",
                new=AsyncMock(),
            ) as update_cursor:
                await cog.initialize_monitor_cursors()

        self.assertEqual(
            [call.args for call in update_cursor.await_args_list],
            [(19, 60), (20, 55)],
        )
        self.assertEqual(
            [
                call.args[0]
                for call in cog.vinted_client.search_items.call_args_list
            ],
            [
                {"order": "newest_first", "per_page": 15},
                {"order": "newest_first", "per_page": 15},
            ],
        )

    async def test_processes_current_page_when_saved_cursor_is_outside_page(self):
        cog = self.make_cog([{"id": 60}, {"id": 50}])
        channel = MagicMock()

        with patch(
            "cogs.monitor.resolve_monitor_channel",
            new=AsyncMock(return_value=channel),
        ):
            with patch(
                "cogs.monitor.update_monitor_last_seen_item_id",
                new=AsyncMock(),
            ):
                await cog.check_single_monitor(self.make_monitor(30))

        self.assertEqual(
            [call.args[2]["id"] for call in cog.send_alert.await_args_list],
            [50, 60],
        )

    async def test_filtered_results_still_advance_cursor(self):
        cog = self.make_cog([{"id": 30}, {"id": 20}, {"id": 10}])
        cog.vinted_client.matches_filters.side_effect = (
            lambda item, **kwargs: item["id"] != 20
        )
        channel = MagicMock()

        with patch(
            "cogs.monitor.resolve_monitor_channel",
            new=AsyncMock(return_value=channel),
        ):
            with patch(
                "cogs.monitor.update_monitor_last_seen_item_id",
                new=AsyncMock(),
            ) as update_cursor:
                await cog.check_single_monitor(self.make_monitor(10))

        self.assertEqual(
            [call.args for call in update_cursor.await_args_list],
            [(19, 20), (19, 30)],
        )
        self.assertEqual(
            [call.args[2]["id"] for call in cog.send_alert.await_args_list],
            [30],
        )


if __name__ == "__main__":
    unittest.main()
