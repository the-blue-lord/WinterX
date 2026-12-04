import unittest

from core.database import (
    _migrate_monitor_dm_enabled,
    _migrate_monitor_last_seen_item_id,
    _migrate_monitor_price_precision,
)


class MigrationCursor:
    def __init__(self, existing_migration=None):
        self.existing_migration = existing_migration
        self.executed = []

    async def execute(self, query, parameters=None):
        self.executed.append((query, parameters))

    async def fetchone(self):
        return self.existing_migration


class LastSeenMigrationCursor:
    def __init__(self, column_exists=False, existing_migration=None):
        self.column_exists = column_exists
        self.existing_migration = existing_migration
        self.executed = []

    async def execute(self, query, parameters=None):
        self.executed.append((query, parameters))

    async def fetchone(self):
        if len(self.executed) == 1:
            return self.existing_migration
        return (int(self.column_exists),)


class DatabaseSchemaTests(unittest.IsolatedAsyncioTestCase):
    async def test_migrates_monitor_prices_to_two_decimal_columns(self):
        cursor = MigrationCursor()

        await _migrate_monitor_price_precision(cursor)

        self.assertEqual(len(cursor.executed), 3)
        alter_query, parameters = cursor.executed[1]
        self.assertIn("min_price DECIMAL(12, 2)", alter_query)
        self.assertIn("max_price DECIMAL(12, 2)", alter_query)
        self.assertIsNone(parameters)
        self.assertEqual(
            cursor.executed[2][1],
            ("monitor_price_decimal_v1", "1"),
        )

    async def test_skips_monitor_price_migration_after_it_is_recorded(self):
        cursor = MigrationCursor(existing_migration=("1",))

        await _migrate_monitor_price_precision(cursor)

        self.assertEqual(len(cursor.executed), 1)

    async def test_adds_and_backfills_per_monitor_last_seen_column(self):
        cursor = LastSeenMigrationCursor()

        await _migrate_monitor_last_seen_item_id(cursor)

        self.assertIn(
            "ALTER TABLE monitors ADD COLUMN last_seen_item_id BIGINT NULL",
            cursor.executed[2][0],
        )
        self.assertIn(
            "UPDATE monitors AS m",
            cursor.executed[3][0],
        )
        self.assertIn(
            "SELECT MAX(s.item_id)",
            cursor.executed[3][0],
        )
        self.assertEqual(
            cursor.executed[4][1],
            ("monitor_last_seen_item_id_v1", "1"),
        )

    async def test_last_seen_migration_does_not_add_existing_column(self):
        cursor = LastSeenMigrationCursor(column_exists=True)

        await _migrate_monitor_last_seen_item_id(cursor)

        self.assertFalse(
            any("ALTER TABLE monitors" in query for query, _ in cursor.executed)
        )

    async def test_adds_dm_setting_with_disabled_default_for_existing_monitors(self):
        cursor = LastSeenMigrationCursor()

        await _migrate_monitor_dm_enabled(cursor)

        self.assertIn(
            "ALTER TABLE monitors ADD COLUMN dm_enabled BOOLEAN NOT NULL DEFAULT 0",
            cursor.executed[2][0],
        )
        self.assertEqual(
            cursor.executed[3][1],
            ("monitor_dm_enabled_v1", "1"),
        )


if __name__ == "__main__":
    unittest.main()
