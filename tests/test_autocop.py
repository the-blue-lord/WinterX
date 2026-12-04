import os
import unittest
from unittest.mock import AsyncMock, patch

from core import database
from core.vinted_actions import VintedActions


class AsyncContext:
    def __init__(self, value):
        self.value = value

    async def __aenter__(self):
        return self.value

    async def __aexit__(self, exc_type, exc_value, traceback):
        return False


class FakeCursor:
    def __init__(self):
        self.query = None
        self.parameters = None
        self.queries = []
        self.fetch_result = None
        self.rowcount = 0

    async def execute(self, query, parameters=None):
        self.query = query
        self.parameters = parameters
        self.queries.append(query)

    async def fetchone(self):
        return self.fetch_result


class FakeConnection:
    def __init__(self):
        self.fake_cursor = FakeCursor()
        self.committed = False
        self.rolled_back = False

    def cursor(self, *args):
        return AsyncContext(self.fake_cursor)

    async def commit(self):
        self.committed = True

    async def rollback(self):
        self.rolled_back = True


class FakePool:
    def __init__(self):
        self.connection = FakeConnection()

    def acquire(self):
        return AsyncContext(self.connection)


class FakeSession:
    def __init__(self, status_code=200, error=None):
        self.status_code = status_code
        self.error = error
        self.calls = 0

    def get(self, *args, **kwargs):
        self.calls += 1
        if self.error:
            raise self.error
        return type("Response", (), {"status_code": self.status_code})()


class AutocopCheckoutTests(unittest.IsolatedAsyncioTestCase):
    async def test_last_seen_cursor_update_uses_greatest_id(self):
        pool = FakePool()

        with patch("core.database._get_pool", return_value=pool):
            await database.update_monitor_last_seen_item_id(19, 500)

        cursor = pool.connection.fake_cursor
        self.assertIn("GREATEST(last_seen_item_id, %s)", cursor.query)
        self.assertEqual(cursor.parameters, (500, 500, 500, 19))
        self.assertTrue(pool.connection.committed)

    async def test_missing_cursor_update_does_not_clear_saved_cursor(self):
        pool = FakePool()

        with patch("core.database._get_pool", return_value=pool):
            await database.update_monitor_last_seen_item_id(19, None)

        cursor = pool.connection.fake_cursor
        self.assertIn("WHEN %s IS NULL THEN last_seen_item_id", cursor.query)
        self.assertEqual(cursor.parameters, (None, None, None, 19))

    async def test_edit_monitor_cursor_update_uses_greatest_id(self):
        pool = FakePool()
        pool.connection.fake_cursor.rowcount = 1

        with patch("core.database._get_pool", return_value=pool):
            updated = await database.update_monitor(
                monitor_id=19,
                user_id=42,
                name="monitor",
                url="https://www.vinted.it/catalog",
                channel_id=123,
                last_seen_item_id=500,
            )

        cursor = pool.connection.fake_cursor
        self.assertTrue(updated)
        self.assertIn("GREATEST(last_seen_item_id, %s)", cursor.query)
        self.assertEqual(cursor.parameters[6:], (500, 500, 500, 19, 42))

    def make_actions(self):
        actions = VintedActions(token="test-token")
        actions.session = FakeSession()
        return actions

    def item(self):
        return {
            "id": 12345,
            "price": "25.00",
            "currency": "EUR",
            "url": "https://www.vinted.it/items/12345",
        }

    async def test_disabled_monitor_blocks_checkout(self):
        with patch.dict(os.environ, {}, clear=True):
            with patch(
                "core.vinted_actions.monitor_autocop_allowed",
                new_callable=AsyncMock,
                return_value=False,
            ):
                actions = self.make_actions()
                result = await actions.attempt_checkout(self.item(), monitor_id=1)

        self.assertEqual(result.status, "disabled")
        self.assertEqual(actions.session.calls, 0)

    async def test_http_response_is_not_reported_as_purchase(self):
        config = {"VINTED_TOKEN": "test-token"}
        with patch.dict(os.environ, config, clear=True):
            with patch(
                "core.vinted_actions.monitor_autocop_allowed",
                new_callable=AsyncMock,
                return_value=True,
            ):
                with patch(
                    "core.vinted_actions.reserve_autocop_attempt",
                    new_callable=AsyncMock,
                    return_value=(True, "reserved"),
                ):
                    with patch(
                        "core.vinted_actions.finish_autocop_attempt",
                        new_callable=AsyncMock,
                    ) as finish_attempt:
                        actions = self.make_actions()
                        result = await actions.attempt_checkout(
                            self.item(),
                            monitor_id=1,
                        )

        self.assertEqual(result.status, "response_received")
        self.assertEqual(result.http_status, 200)
        self.assertIn("non ha confermato", result.message)
        self.assertEqual(actions.session.calls, 1)
        finish_attempt.assert_awaited_once_with(12345, "response_received", 200)


class UserMonitorScopeTests(unittest.IsolatedAsyncioTestCase):
    async def test_old_autocop_flags_are_reset_once_for_user_opt_in(self):
        cursor = FakeCursor()
        await database._migrate_autocop_user_opt_in(cursor)

        self.assertIn("UPDATE monitors SET autocop_enabled = 0", cursor.queries)
        self.assertEqual(
            cursor.parameters,
            ("autocop_user_opt_in_v1", "1"),
        )

    async def test_user_opt_in_migration_does_not_reset_twice(self):
        cursor = FakeCursor()
        cursor.fetch_result = ("1",)
        await database._migrate_autocop_user_opt_in(cursor)

        self.assertEqual(len(cursor.queries), 1)

    async def test_selection_update_is_scoped_to_owner(self):
        pool = FakePool()
        with patch("core.database._get_pool", return_value=pool):
            await database.set_monitor_autocop_selection(
                user_id=42,
                monitor_ids=[10, 11, 12],
                selected_monitor_ids=[11],
            )

        cursor = pool.connection.fake_cursor
        self.assertIn("WHERE user_id = %s AND id IN", cursor.query)
        self.assertEqual(cursor.parameters, (11, 42, 10, 11, 12))
        self.assertTrue(pool.connection.committed)

    async def test_selection_rejects_ids_outside_visible_owned_monitors(self):
        pool = FakePool()
        with patch("core.database._get_pool", return_value=pool):
            with self.assertRaises(ValueError):
                await database.set_monitor_autocop_selection(
                    user_id=42,
                    monitor_ids=[10],
                    selected_monitor_ids=[99],
                )

        self.assertIsNone(pool.connection.fake_cursor.query)

    async def test_monitor_name_collision_cannot_transfer_ownership(self):
        pool = FakePool()
        pool.connection.fake_cursor.fetch_result = (10, 99)

        with patch("core.database._get_pool", return_value=pool):
            with self.assertRaises(ValueError):
                await database.add_monitor(
                    name="shared-name",
                    url="https://www.vinted.it/catalog",
                    channel_id=123,
                    user_id=42,
                )

        insert_sql = pool.connection.fake_cursor.queries[0]
        self.assertIn("user_id <=> VALUES(user_id)", insert_sql)
        self.assertIn("GREATEST(", insert_sql)
        self.assertNotIn("user_id = VALUES(user_id)", insert_sql)
        self.assertTrue(pool.connection.rolled_back)
        self.assertFalse(pool.connection.committed)


if __name__ == "__main__":
    unittest.main()
