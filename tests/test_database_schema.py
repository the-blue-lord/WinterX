import unittest

from core.database import (
    _create_autocop_user_tables,
    _migrate_monitor_link_structure,
)


class MigrationCursor:
    def __init__(self, existing_migration=None):
        self.existing_migration = existing_migration
        self.executed = []

    async def execute(self, query, parameters=None):
        self.executed.append((query, parameters))

    async def fetchone(self):
        return self.existing_migration


class DatabaseSchemaTests(unittest.IsolatedAsyncioTestCase):
    async def test_creates_user_scoped_autocop_credential_and_usage_tables(self):
        cursor = MigrationCursor()

        await _create_autocop_user_tables(cursor)

        statements = [query for query, _parameters in cursor.executed]
        self.assertIn("autocop_user_credentials", statements[0])
        self.assertIn("encrypted_vinted_token", statements[0])
        self.assertIn("PRIMARY KEY (user_id, usage_date)", statements[1])
        self.assertIn("PRIMARY KEY (user_id, item_id)", statements[2])
        self.assertIn("autocop_user_plans", statements[3])
        self.assertIn(
            "plan_key ENUM('base', 'medio', 'grande') NOT NULL",
            statements[3],
        )

    async def test_rebuilds_empty_monitor_link_schema_and_records_migration(self):
        cursor = MigrationCursor()

        await _migrate_monitor_link_structure(cursor)

        statements = [query for query, _parameters in cursor.executed]
        self.assertEqual(
            statements[0],
            "SELECT value FROM settings WHERE `key` = %s",
        )
        self.assertIn("DROP TABLE IF EXISTS links", statements)
        self.assertIn("DROP TABLE IF EXISTS seen_items", statements)
        self.assertIn("DROP TABLE IF EXISTS monitors", statements)
        monitor_schema = next(
            statement for statement in statements if "CREATE TABLE monitors" in statement
        )
        self.assertIn("channel_id BIGINT NOT NULL UNIQUE", monitor_schema)
        self.assertIn("guild_id BIGINT NOT NULL", monitor_schema)
        self.assertIn("user_id BIGINT NOT NULL", monitor_schema)
        link_schema = next(
            statement for statement in statements if "CREATE TABLE links" in statement
        )
        self.assertIn("monitor_id BIGINT NOT NULL", link_schema)
        self.assertIn("autocop_enabled BOOLEAN NOT NULL DEFAULT 0", link_schema)
        self.assertIn("dm_enabled BOOLEAN NOT NULL DEFAULT 0", link_schema)
        self.assertIn("ON DELETE CASCADE", link_schema)
        self.assertEqual(
            cursor.executed[-1][1],
            ("monitor_link_structure_v2", "1"),
        )

    async def test_skips_destructive_migration_after_it_is_recorded(self):
        cursor = MigrationCursor(existing_migration=("1",))

        await _migrate_monitor_link_structure(cursor)

        self.assertEqual(len(cursor.executed), 1)


if __name__ == "__main__":
    unittest.main()
