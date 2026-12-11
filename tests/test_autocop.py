import os
import unittest
from datetime import date
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

from core import database
from core.autocop import (
    AUTOCOP_PLANS,
    decrypt_vinted_token,
    encrypt_vinted_token,
    get_autocop_limits,
    get_user_autocop_plan,
)
from core.vinted_actions import VintedActions
from cryptography.fernet import Fernet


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
        self.parameter_sets = []
        self.fetch_result = None
        self.rowcount = 0

    async def execute(self, query, parameters=None):
        self.query = query
        self.parameters = parameters
        self.queries.append(query)
        self.parameter_sets.append(parameters)

    async def fetchone(self):
        return self.fetch_result


class FakeConnection:
    def __init__(self):
        self.fake_cursor = FakeCursor()
        self.committed = False
        self.rolled_back = False

    def cursor(self, *args):
        return AsyncContext(self.fake_cursor)

    async def begin(self):
        return None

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
        self.request_calls = []

    def get(self, *args, **kwargs):
        self.calls += 1
        self.request_calls.append((args, kwargs))
        if self.error:
            raise self.error
        return type("Response", (), {"status_code": self.status_code})()

    def close(self):
        return None


class QuotaCursor(FakeCursor):
    async def execute(self, query, parameters=None):
        await super().execute(query, parameters)
        if "SELECT UTC_DATE()" in query:
            self.fetch_result = (date(2026, 1, 1),)
        elif "SELECT attempted_value" in query:
            self.fetch_result = (Decimal("0.00"), 0)
        elif "INSERT IGNORE INTO autocop_user_attempts" in query:
            self.rowcount = 1


class AutocopCheckoutTests(unittest.IsolatedAsyncioTestCase):
    async def test_last_seen_cursor_update_uses_greatest_id(self):
        pool = FakePool()

        with patch("core.database._get_pool", return_value=pool):
            await database.update_link_last_seen_item_id(19, 500)

        cursor = pool.connection.fake_cursor
        self.assertIn("GREATEST(last_seen_item_id, %s)", cursor.query)
        self.assertEqual(cursor.parameters, (500, 500, 500, 19))
        self.assertTrue(pool.connection.committed)

    async def test_missing_cursor_update_does_not_clear_saved_cursor(self):
        pool = FakePool()

        with patch("core.database._get_pool", return_value=pool):
            await database.update_link_last_seen_item_id(19, None)

        cursor = pool.connection.fake_cursor
        self.assertIn("WHEN %s IS NULL THEN last_seen_item_id", cursor.query)
        self.assertEqual(cursor.parameters, (None, None, None, 19))

    async def test_edit_link_cursor_update_uses_greatest_id(self):
        pool = FakePool()
        pool.connection.fake_cursor.rowcount = 1

        with patch("core.database._get_pool", return_value=pool):
            updated = await database.update_link(
                link_id=19,
                monitor_id=7,
                user_id=42,
                name="link",
                url="https://www.vinted.it/catalog",
                min_price=None,
                max_price=None,
                blacklisted_words=None,
                last_seen_item_id=500,
            )

        cursor = pool.connection.fake_cursor
        self.assertTrue(updated)
        self.assertIn("GREATEST(l.last_seen_item_id, %s)", cursor.query)
        self.assertEqual(cursor.parameters[5:], (500, 500, 500, 19, 7, 42))

    def make_actions(self):
        actions = VintedActions()
        actions.fake_session = FakeSession()
        actions.session_factory = lambda **kwargs: actions.fake_session
        return actions

    def item(self):
        return {
            "id": 12345,
            "price": "25.00",
            "currency": "EUR",
            "url": "https://www.vinted.it/items/12345",
        }

    async def test_disabled_link_blocks_checkout(self):
        with patch(
            "core.vinted_actions.link_autocop_allowed",
            new_callable=AsyncMock,
            return_value=False,
        ):
            actions = self.make_actions()
            result = await actions.attempt_checkout(
                self.item(),
                link_id=1,
                user_id=42,
            )

        self.assertEqual(result.status, "disabled")
        self.assertEqual(actions.fake_session.calls, 0)

    async def test_http_response_is_not_reported_as_purchase(self):
        encryption_key = Fernet.generate_key().decode("ascii")
        config = {"AUTOCOP_ENCRYPTION_KEY": encryption_key}
        with patch.dict(os.environ, config, clear=True):
            encrypted_token = encrypt_vinted_token("test-token")
            with patch(
                "core.vinted_actions.link_autocop_allowed",
                new_callable=AsyncMock,
                return_value=True,
            ):
                with patch(
                    "core.vinted_actions.get_user_autocop_token",
                    new_callable=AsyncMock,
                    return_value=encrypted_token,
                ) as get_token:
                    with patch(
                        "core.vinted_actions.get_autocop_limits",
                        new_callable=AsyncMock,
                        return_value=(Decimal("250.00"), 10),
                    ) as get_limits:
                        with patch(
                            "core.vinted_actions.finish_autocop_attempt",
                            new_callable=AsyncMock,
                        ) as finish_attempt:
                            with patch(
                                "core.vinted_actions.reserve_autocop_attempt",
                                new_callable=AsyncMock,
                                return_value=(True, "reserved"),
                            ) as reserve_attempt:
                                actions = self.make_actions()
                                result = await actions.attempt_checkout(
                                    self.item(),
                                    link_id=1,
                                    user_id=42,
                                )

        self.assertEqual(result.status, "response_received")
        self.assertEqual(result.http_status, 200)
        self.assertIn("non ha confermato", result.message)
        get_token.assert_awaited_once_with(42)
        get_limits.assert_awaited_once_with(42)
        self.assertEqual(actions.fake_session.calls, 1)
        finish_attempt.assert_awaited_once_with(
            42,
            12345,
            "response_received",
            200,
        )
        reserve_attempt.assert_awaited_once_with(
            42,
            12345,
            Decimal("25.00"),
            Decimal("250.00"),
            10,
        )
        request_headers = actions.fake_session.request_calls[0][1]["headers"]
        self.assertEqual(request_headers["Authorization"], "Bearer test-token")
        self.assertEqual(
            request_headers["Cookie"],
            "access_token_web=test-token",
        )

    async def test_checkout_session_uses_the_user_token_without_sharing_sessions(self):
        actions = VintedActions()
        first_session = FakeSession()
        second_session = FakeSession()
        sessions = iter((first_session, second_session))
        actions.session_factory = lambda **kwargs: next(sessions)

        actions._send_checkout_request(
            "https://www.vinted.it/checkout?item_id=1",
            "token-one",
        )
        actions._send_checkout_request(
            "https://www.vinted.it/checkout?item_id=2",
            "token-two",
        )

        self.assertIsNot(first_session, second_session)
        self.assertEqual(first_session.calls, 1)
        self.assertEqual(second_session.calls, 1)
        self.assertEqual(
            first_session.request_calls[0][1]["headers"]["Authorization"],
            "Bearer token-one",
        )
        self.assertEqual(
            second_session.request_calls[0][1]["headers"]["Authorization"],
            "Bearer token-two",
        )

    async def test_missing_user_token_prevents_checkout_request(self):
        actions = self.make_actions()
        with patch.dict(
            os.environ,
            {"VINTED_TOKEN": "legacy-shared-token"},
            clear=True,
        ):
            with patch(
                "core.vinted_actions.link_autocop_allowed",
                new_callable=AsyncMock,
                return_value=True,
            ):
                with patch(
                    "core.vinted_actions.get_user_autocop_token",
                    new_callable=AsyncMock,
                    return_value=None,
                ):
                    result = await actions.attempt_checkout(
                        self.item(),
                        link_id=1,
                        user_id=42,
                    )

        self.assertEqual(result.status, "missing_token")
        self.assertEqual(actions.fake_session.calls, 0)


class UserCredentialAndPlanTests(unittest.IsolatedAsyncioTestCase):
    def test_encrypted_token_round_trips_without_plaintext_storage(self):
        key = Fernet.generate_key().decode("ascii")
        with patch.dict(os.environ, {"AUTOCOP_ENCRYPTION_KEY": key}, clear=True):
            encrypted = encrypt_vinted_token("private-vinted-token")
            decrypted = decrypt_vinted_token(encrypted)

        self.assertNotIn("private-vinted-token", encrypted)
        self.assertEqual(decrypted, "private-vinted-token")

    async def test_plan_resolver_uses_the_assigned_plan(self):
        for plan_key, expected_plan in AUTOCOP_PLANS.items():
            with self.subTest(plan_key=plan_key):
                with patch(
                    "core.autocop.get_user_autocop_plan_key",
                    new=AsyncMock(return_value=plan_key),
                ) as get_plan_key:
                    plan = await get_user_autocop_plan(42)

                self.assertEqual(plan, expected_plan)
                get_plan_key.assert_awaited_once_with(42)

    async def test_plan_resolver_defaults_unassigned_users_to_base(self):
        with patch(
            "core.autocop.get_user_autocop_plan_key",
            new=AsyncMock(return_value=None),
        ) as get_plan_key:
            plan = await get_user_autocop_plan(42)

        self.assertEqual(plan, AUTOCOP_PLANS["base"])
        self.assertEqual(plan.daily_budget, Decimal("50.00"))
        self.assertEqual(plan.daily_actions, 3)
        get_plan_key.assert_awaited_once_with(42)

    async def test_autocop_limits_match_the_assigned_plan(self):
        with patch(
            "core.autocop.get_user_autocop_plan_key",
            new=AsyncMock(return_value="medio"),
        ):
            limits = await get_autocop_limits(42)

        self.assertEqual(limits, (Decimal("100.00"), 5))

    def test_token_encryption_requires_an_external_key(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(ValueError, "AUTOCOP_ENCRYPTION_KEY"):
                encrypt_vinted_token("private-token")


class UserMonitorScopeTests(unittest.IsolatedAsyncioTestCase):
    async def test_token_storage_is_scoped_to_discord_user(self):
        pool = FakePool()
        pool.connection.fake_cursor.fetch_result = ("ciphertext",)

        with patch("core.database._get_pool", return_value=pool):
            stored_token = await database.get_user_autocop_token(42)
            await database.save_user_autocop_token(42, "new-ciphertext")

        cursor = pool.connection.fake_cursor
        self.assertEqual(stored_token, "ciphertext")
        self.assertEqual(cursor.queries[0].count("user_id = %s"), 1)
        self.assertEqual(cursor.parameter_sets[0], (42,))
        self.assertEqual(
            cursor.parameter_sets[1],
            (42, "new-ciphertext"),
        )
        self.assertTrue(pool.connection.committed)

    async def test_autocop_plan_lookup_uses_the_discord_user_id(self):
        pool = FakePool()
        pool.connection.fake_cursor.fetch_result = ("medio",)

        with patch("core.database._get_pool", return_value=pool):
            plan_key = await database.get_user_autocop_plan_key(42)

        cursor = pool.connection.fake_cursor
        self.assertEqual(plan_key, "medio")
        self.assertIn(
            "SELECT plan_key FROM autocop_user_plans",
            " ".join(cursor.query.split()),
        )
        self.assertEqual(cursor.parameters, (42,))

    async def test_link_autocop_permission_checks_owner(self):
        pool = FakePool()
        cursor = pool.connection.fake_cursor

        with patch("core.database._get_pool", return_value=pool):
            cursor.fetch_result = (1,)
            owner_allowed = await database.link_autocop_allowed(19, 42)
            self.assertEqual(cursor.parameters, (19, 42))
            cursor.fetch_result = None
            other_user_allowed = await database.link_autocop_allowed(19, 99)

        self.assertTrue(owner_allowed)
        self.assertFalse(other_user_allowed)
        self.assertEqual(cursor.parameters, (19, 99))

    async def test_checkout_budget_is_scoped_by_user_and_utc_date(self):
        pool = FakePool()
        pool.connection.fake_cursor = QuotaCursor()

        with patch("core.database._get_pool", return_value=pool):
            reserved, reason = await database.reserve_autocop_attempt(
                user_id=42,
                item_id=12345,
                price=Decimal("25.00"),
                max_daily_budget=Decimal("250.00"),
                max_daily_actions=10,
            )

        cursor = pool.connection.fake_cursor
        self.assertTrue(reserved)
        self.assertEqual(reason, "reserved")
        self.assertIn("WHERE user_id = %s AND usage_date = %s", cursor.queries[2])
        self.assertEqual(cursor.parameter_sets[2], (42, date(2026, 1, 1)))
        self.assertEqual(cursor.parameter_sets[3], (42, 12345, Decimal("25.00")))
        self.assertTrue(pool.connection.committed)

    async def test_checkout_result_update_is_scoped_to_user_and_listing(self):
        pool = FakePool()

        with patch("core.database._get_pool", return_value=pool):
            await database.finish_autocop_attempt(
                user_id=42,
                item_id=12345,
                status="response_received",
                http_status=200,
            )

        cursor = pool.connection.fake_cursor
        self.assertIn("WHERE user_id = %s AND item_id = %s", cursor.query)
        self.assertEqual(
            cursor.parameters,
            ("response_received", 200, 42, 12345),
        )

    async def test_autocop_selection_update_is_scoped_to_owner(self):
        pool = FakePool()
        with patch("core.database._get_pool", return_value=pool):
            await database.set_link_autocop_selection(
                user_id=42,
                link_ids=[10, 11, 12],
                selected_link_ids=[11],
            )

        cursor = pool.connection.fake_cursor
        self.assertIn("WHERE m.user_id = %s AND l.id IN", cursor.query)
        self.assertEqual(cursor.parameters, (11, 42, 10, 11, 12))
        self.assertTrue(pool.connection.committed)

    async def test_selection_rejects_ids_outside_visible_owned_links(self):
        pool = FakePool()
        with patch("core.database._get_pool", return_value=pool):
            with self.assertRaises(ValueError):
                await database.set_link_autocop_selection(
                    user_id=42,
                    link_ids=[10],
                    selected_link_ids=[99],
                )

        self.assertIsNone(pool.connection.fake_cursor.query)

    async def test_direct_autocop_toggle_is_scoped_to_link_owner(self):
        pool = FakePool()
        pool.connection.fake_cursor.rowcount = 1

        with patch("core.database._get_pool", return_value=pool):
            updated = await database.set_link_autocop_enabled(19, 42, True)

        cursor = pool.connection.fake_cursor
        self.assertTrue(updated)
        self.assertIn("WHERE l.id = %s AND m.user_id = %s", cursor.query)
        self.assertEqual(cursor.parameters, (1, 19, 42))
        self.assertTrue(pool.connection.committed)


if __name__ == "__main__":
    unittest.main()
