import os
import sqlite3
from decimal import Decimal

import aiomysql


_pool = None


def _get_pool():
    if _pool is None or _pool.closed:
        raise RuntimeError("MariaDB is not initialized. Call init_db() first.")
    return _pool


async def _migrate_autocop_user_opt_in(cursor):
    migration_key = "autocop_user_opt_in_v1"
    await cursor.execute(
        "SELECT value FROM settings WHERE `key` = %s",
        (migration_key,),
    )
    if await cursor.fetchone() is not None:
        return

    await cursor.execute("UPDATE monitors SET autocop_enabled = 0")
    await cursor.execute(
        "INSERT INTO settings (`key`, value) VALUES (%s, %s)",
        (migration_key, "1"),
    )


async def _migrate_monitor_price_precision(cursor):
    migration_key = "monitor_price_decimal_v1"
    await cursor.execute(
        "SELECT value FROM settings WHERE `key` = %s",
        (migration_key,),
    )
    if await cursor.fetchone() is not None:
        return

    await cursor.execute(
        """
            ALTER TABLE monitors
            MODIFY min_price DECIMAL(12, 2) NULL,
            MODIFY max_price DECIMAL(12, 2) NULL
        """
    )
    await cursor.execute(
        "INSERT INTO settings (`key`, value) VALUES (%s, %s)",
        (migration_key, "1"),
    )


async def _migrate_monitor_last_seen_item_id(cursor):
    migration_key = "monitor_last_seen_item_id_v1"
    await cursor.execute(
        "SELECT value FROM settings WHERE `key` = %s",
        (migration_key,),
    )
    if await cursor.fetchone() is not None:
        return

    await cursor.execute(
        """
            SELECT COUNT(*)
            FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = DATABASE()
                AND TABLE_NAME = 'monitors'
                AND COLUMN_NAME = 'last_seen_item_id'
        """
    )
    column_exists = (await cursor.fetchone())[0] > 0
    if not column_exists:
        await cursor.execute(
            "ALTER TABLE monitors ADD COLUMN last_seen_item_id BIGINT NULL"
        )

    await cursor.execute(
        """
            UPDATE monitors AS m
            SET last_seen_item_id = (
                SELECT MAX(s.item_id)
                FROM seen_items AS s
                WHERE s.monitor_id = m.id
            )
            WHERE m.last_seen_item_id IS NULL
                AND EXISTS (
                    SELECT 1
                    FROM seen_items AS s
                    WHERE s.monitor_id = m.id
                )
        """
    )
    await cursor.execute(
        "INSERT INTO settings (`key`, value) VALUES (%s, %s)",
        (migration_key, "1"),
    )


async def _migrate_monitor_dm_enabled(cursor):
    migration_key = "monitor_dm_enabled_v1"
    await cursor.execute(
        "SELECT value FROM settings WHERE `key` = %s",
        (migration_key,),
    )
    if await cursor.fetchone() is not None:
        return

    await cursor.execute(
        """
            SELECT COUNT(*)
            FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = DATABASE()
                AND TABLE_NAME = 'monitors'
                AND COLUMN_NAME = 'dm_enabled'
        """
    )
    column_exists = (await cursor.fetchone())[0] > 0
    if not column_exists:
        await cursor.execute(
            "ALTER TABLE monitors ADD COLUMN dm_enabled BOOLEAN NOT NULL DEFAULT 0"
        )
    else:
        await cursor.execute(
            "UPDATE monitors SET dm_enabled = 0 WHERE dm_enabled IS NULL"
        )

    await cursor.execute(
        "INSERT INTO settings (`key`, value) VALUES (%s, %s)",
        (migration_key, "1"),
    )


async def init_db():
    global _pool

    if _pool is not None and not _pool.closed:
        return

    required = ("MARIADB_USER", "MARIADB_PASSWORD", "MARIADB_DATABASE")
    missing = [key for key in required if os.getenv(key) is None]
    if missing:
        raise RuntimeError(
            "Missing MariaDB configuration: " + ", ".join(missing)
        )

    _pool = await aiomysql.create_pool(
        host=os.getenv("MARIADB_HOST", "127.0.0.1"),
        port=int(os.getenv("MARIADB_PORT", "3306")),
        user=os.environ["MARIADB_USER"],
        password=os.environ["MARIADB_PASSWORD"],
        db=os.environ["MARIADB_DATABASE"],
        charset="utf8mb4",
        minsize=1,
        maxsize=10,
    )

    try:
        async with _pool.acquire() as connection:
            async with connection.cursor() as cursor:
                await cursor.execute("""
                    CREATE TABLE IF NOT EXISTS monitors (
                        id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
                        name VARCHAR(191) NOT NULL UNIQUE,
                        url TEXT NOT NULL,
                        channel_id BIGINT NOT NULL,
                        category_name TEXT,
                        user_id BIGINT,
                        min_price DECIMAL(12, 2),
                        max_price DECIMAL(12, 2),
                        whitelisted_words TEXT,
                        blacklisted_words TEXT,
                        check_interval INT DEFAULT 30,
                        is_active BOOLEAN DEFAULT 1,
                        autocop_enabled BOOLEAN DEFAULT 0,
                        last_seen_item_id BIGINT,
                        dm_enabled BOOLEAN NOT NULL DEFAULT 0,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """)
                await cursor.execute("""
                    CREATE TABLE IF NOT EXISTS seen_items (
                        item_id BIGINT NOT NULL PRIMARY KEY,
                        monitor_id BIGINT,
                        title TEXT,
                        price DOUBLE,
                        seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """)
                await cursor.execute("""
                    CREATE TABLE IF NOT EXISTS settings (
                        `key` VARCHAR(191) NOT NULL PRIMARY KEY,
                        value TEXT
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """)
                await cursor.execute("""
                    CREATE TABLE IF NOT EXISTS autocop_daily_usage (
                        usage_date DATE NOT NULL PRIMARY KEY,
                        attempted_value DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
                        attempt_count INT NOT NULL DEFAULT 0
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """)
                await cursor.execute("""
                    CREATE TABLE IF NOT EXISTS autocop_attempts (
                        item_id BIGINT NOT NULL PRIMARY KEY,
                        attempted_price DECIMAL(12, 2) NOT NULL,
                        status VARCHAR(32) NOT NULL,
                        http_status INT,
                        attempted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """)
                await _migrate_monitor_price_precision(cursor)
                await _migrate_monitor_last_seen_item_id(cursor)
                await _migrate_monitor_dm_enabled(cursor)
                await _migrate_autocop_user_opt_in(cursor)
            await connection.commit()
    except Exception:
        _pool.close()
        await _pool.wait_closed()
        _pool = None
        raise


async def close_db():
    global _pool

    if _pool is not None:
        _pool.close()
        await _pool.wait_closed()
        _pool = None


async def get_setting(key: str, default: str = None) -> str:
    async with _get_pool().acquire() as connection:
        async with connection.cursor(aiomysql.DictCursor) as cursor:
            await cursor.execute(
                "SELECT value FROM settings WHERE `key` = %s", (key,)
            )
            row = await cursor.fetchone()
            return row["value"] if row else default


async def monitor_autocop_allowed(monitor_id: int) -> bool:
    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute("""
                SELECT autocop_enabled
                FROM monitors
                WHERE id = %s
            """, (monitor_id,))
            row = await cursor.fetchone()
            return bool(row and row[0])


async def set_setting(key: str, value: str):
    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute("""
                INSERT INTO settings (`key`, value) VALUES (%s, %s)
                ON DUPLICATE KEY UPDATE value = VALUES(value)
            """, (key, str(value)))
        await connection.commit()


async def get_monitors_by_user(user_id: int):
    async with _get_pool().acquire() as connection:
        async with connection.cursor(aiomysql.DictCursor) as cursor:
            await cursor.execute(
                "SELECT * FROM monitors WHERE user_id = %s ORDER BY id DESC",
                (user_id,),
            )
            return await cursor.fetchall()


async def set_monitor_autocop_selection(
    user_id: int,
    monitor_ids: list[int],
    selected_monitor_ids: list[int],
):
    monitor_ids = list(dict.fromkeys(monitor_ids))
    selected_ids = set(selected_monitor_ids)
    if not monitor_ids:
        return
    if not selected_ids.issubset(monitor_ids):
        raise ValueError("Selected monitors must be within the supplied monitor list.")

    all_placeholders = ", ".join(["%s"] * len(monitor_ids))
    if selected_ids:
        selected_list = sorted(selected_ids)
        selected_placeholders = ", ".join(["%s"] * len(selected_list))
        value_expression = (
            f"CASE WHEN id IN ({selected_placeholders}) THEN 1 ELSE 0 END"
        )
        parameters = (*selected_list, user_id, *monitor_ids)
    else:
        value_expression = "0"
        parameters = (user_id, *monitor_ids)

    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                f"""
                    UPDATE monitors
                    SET autocop_enabled = {value_expression}
                    WHERE user_id = %s AND id IN ({all_placeholders})
                """,
                parameters,
            )
        await connection.commit()


async def set_user_monitors_autocop(user_id: int, enabled: bool):
    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                "UPDATE monitors SET autocop_enabled = %s WHERE user_id = %s",
                (1 if enabled else 0, user_id),
            )
        await connection.commit()


async def user_owns_monitor(monitor_id: int, user_id: int) -> bool:
    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                "SELECT 1 FROM monitors WHERE id = %s AND user_id = %s",
                (monitor_id, user_id),
            )
            return await cursor.fetchone() is not None


async def update_monitor_channel_id(
    monitor_id: int,
    current_channel_id: int,
    thread_id: int,
) -> bool:
    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                """
                    UPDATE monitors
                    SET channel_id = %s
                    WHERE id = %s AND channel_id = %s
                """,
                (thread_id, monitor_id, current_channel_id),
            )
            updated = cursor.rowcount == 1
        await connection.commit()
        return updated


async def add_monitor(
    name: str,
    url: str,
    channel_id: int,
    user_id: int | None = None,
    category_name: str | None = None,
    min_price: float | None = None,
    max_price: float | None = None,
    whitelisted_words: str | None = None,
    blacklisted_words: str | None = None,
    check_interval: int = 30,
    autocop_enabled: bool = False,
    last_seen_item_id: int | None = None,
) -> int:
    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute("""
                INSERT INTO monitors
                    (name, url, channel_id, user_id, category_name, min_price,
                     max_price, whitelisted_words, blacklisted_words,
                     check_interval, is_active, autocop_enabled,
                     last_seen_item_id)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 1, %s, %s)
                ON DUPLICATE KEY UPDATE
                    url = IF(user_id <=> VALUES(user_id), VALUES(url), url),
                    channel_id = IF(user_id <=> VALUES(user_id), VALUES(channel_id), channel_id),
                    category_name = IF(user_id <=> VALUES(user_id), VALUES(category_name), category_name),
                    min_price = IF(user_id <=> VALUES(user_id), VALUES(min_price), min_price),
                    max_price = IF(user_id <=> VALUES(user_id), VALUES(max_price), max_price),
                    whitelisted_words = IF(user_id <=> VALUES(user_id), VALUES(whitelisted_words), whitelisted_words),
                    blacklisted_words = IF(user_id <=> VALUES(user_id), VALUES(blacklisted_words), blacklisted_words),
                    check_interval = IF(user_id <=> VALUES(user_id), VALUES(check_interval), check_interval),
                    is_active = IF(user_id <=> VALUES(user_id), 1, is_active),
                    autocop_enabled = IF(user_id <=> VALUES(user_id), VALUES(autocop_enabled), autocop_enabled),
                    last_seen_item_id = IF(
                        user_id <=> VALUES(user_id),
                        CASE
                            WHEN VALUES(last_seen_item_id) IS NULL
                                THEN last_seen_item_id
                            WHEN last_seen_item_id IS NULL
                                THEN VALUES(last_seen_item_id)
                            ELSE GREATEST(
                                last_seen_item_id,
                                VALUES(last_seen_item_id)
                            )
                        END,
                        last_seen_item_id
                    )
            """, (
                name,
                url,
                channel_id,
                user_id,
                category_name,
                min_price,
                max_price,
                whitelisted_words,
                blacklisted_words,
                check_interval,
                1 if autocop_enabled else 0,
                last_seen_item_id,
            ))
            await cursor.execute(
                "SELECT id, user_id FROM monitors WHERE name = %s", (name,)
            )
            row = await cursor.fetchone()
            if row[1] != user_id:
                await connection.rollback()
                raise ValueError(
                    "A monitor with this name already belongs to another user."
                )
        await connection.commit()
        return row[0]


async def get_active_monitors():
    async with _get_pool().acquire() as connection:
        async with connection.cursor(aiomysql.DictCursor) as cursor:
            await cursor.execute("SELECT * FROM monitors WHERE is_active = 1")
            return await cursor.fetchall()


async def get_all_monitors():
    async with _get_pool().acquire() as connection:
        async with connection.cursor(aiomysql.DictCursor) as cursor:
            await cursor.execute("SELECT * FROM monitors ORDER BY id DESC")
            return await cursor.fetchall()


async def get_monitor_by_name(name: str):
    async with _get_pool().acquire() as connection:
        async with connection.cursor(aiomysql.DictCursor) as cursor:
            await cursor.execute(
                "SELECT * FROM monitors WHERE name = %s", (name,)
            )
            return await cursor.fetchone()


async def update_monitor(
    monitor_id: int,
    user_id: int,
    name: str,
    url: str,
    channel_id: int,
    min_price: float | None = None,
    max_price: float | None = None,
    blacklisted_words: str | None = None,
    last_seen_item_id: int | None = None,
) -> bool:
    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            try:
                await cursor.execute(
                    """
                        UPDATE monitors
                        SET name = %s,
                            url = %s,
                            channel_id = %s,
                            min_price = %s,
                            max_price = %s,
                            blacklisted_words = %s,
                                last_seen_item_id = CASE
                                    WHEN %s IS NULL THEN last_seen_item_id
                                    WHEN last_seen_item_id IS NULL THEN %s
                                    ELSE GREATEST(last_seen_item_id, %s)
                                END
                        WHERE id = %s AND user_id = %s
                    """,
                    (
                        name,
                        url,
                        channel_id,
                        min_price,
                        max_price,
                        blacklisted_words,
                        last_seen_item_id,
                        last_seen_item_id,
                        last_seen_item_id,
                        monitor_id,
                        user_id,
                    ),
                )
            except aiomysql.IntegrityError as exc:
                await connection.rollback()
                raise ValueError(
                    "A monitor with this name already exists."
                ) from exc

            if cursor.rowcount == 0:
                await cursor.execute(
                    "SELECT id FROM monitors WHERE id = %s AND user_id = %s",
                    (monitor_id, user_id),
                )
                if await cursor.fetchone() is None:
                    await connection.rollback()
                    return False

        await connection.commit()
        return True


async def update_monitor_last_seen_item_id(
    monitor_id: int,
    item_id: int | None,
) -> None:
    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                """
                    UPDATE monitors
                    SET last_seen_item_id = CASE
                        WHEN %s IS NULL THEN last_seen_item_id
                        WHEN last_seen_item_id IS NULL THEN %s
                        ELSE GREATEST(last_seen_item_id, %s)
                    END
                    WHERE id = %s
                """,
                (item_id, item_id, item_id, monitor_id),
            )
        await connection.commit()


async def set_monitor_dm_enabled(
    monitor_id: int,
    user_id: int,
    enabled: bool,
) -> bool:
    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                """
                    UPDATE monitors
                    SET dm_enabled = %s
                    WHERE id = %s AND user_id = %s
                """,
                (1 if enabled else 0, monitor_id, user_id),
            )
            updated = cursor.rowcount > 0
            if not updated:
                await cursor.execute(
                    "SELECT 1 FROM monitors WHERE id = %s AND user_id = %s",
                    (monitor_id, user_id),
                )
                updated = await cursor.fetchone() is not None
        await connection.commit()
        return updated


async def delete_monitor(name: str) -> bool:
    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute("DELETE FROM monitors WHERE name = %s", (name,))
            deleted = cursor.rowcount > 0
        await connection.commit()
        return deleted


async def mark_item_seen(
    item_id: int,
    monitor_id: int = None,
    title: str = "",
    price: float = 0.0,
):
    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute("""
                INSERT IGNORE INTO seen_items (item_id, monitor_id, title, price)
                VALUES (%s, %s, %s, %s)
            """, (item_id, monitor_id, title, price))
        await connection.commit()


async def is_item_seen(item_id: int) -> bool:
    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                "SELECT 1 FROM seen_items WHERE item_id = %s", (item_id,)
            )
            return await cursor.fetchone() is not None


async def mark_existing_items_as_seen(
    item_ids: list[int],
    monitor_id: int = None,
):
    records = [(item_id, monitor_id, "HISTORICAL", 0.0) for item_id in item_ids]
    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.executemany("""
                INSERT IGNORE INTO seen_items (item_id, monitor_id, title, price)
                VALUES (%s, %s, %s, %s)
            """, records)
        await connection.commit()


async def reserve_autocop_attempt(
    item_id: int,
    price: Decimal,
    max_daily_budget: Decimal,
    max_daily_actions: int,
) -> tuple[bool, str]:
    async with _get_pool().acquire() as connection:
        await connection.begin()
        try:
            async with connection.cursor() as cursor:
                await cursor.execute("SELECT UTC_DATE()")
                usage_date = (await cursor.fetchone())[0]
                await cursor.execute("""
                    INSERT INTO autocop_daily_usage (usage_date)
                    VALUES (%s)
                    ON DUPLICATE KEY UPDATE usage_date = VALUES(usage_date)
                """, (usage_date,))
                await cursor.execute("""
                    SELECT attempted_value, attempt_count
                    FROM autocop_daily_usage
                    WHERE usage_date = %s
                    FOR UPDATE
                """, (usage_date,))
                attempted_value, attempt_count = await cursor.fetchone()

                if attempt_count >= max_daily_actions:
                    await connection.rollback()
                    return False, "daily_action_limit"
                if attempted_value + price > max_daily_budget:
                    await connection.rollback()
                    return False, "daily_budget_limit"

                await cursor.execute("""
                    INSERT IGNORE INTO autocop_attempts
                        (item_id, attempted_price, status)
                    VALUES (%s, %s, 'pending')
                """, (item_id, price))
                if cursor.rowcount == 0:
                    await connection.rollback()
                    return False, "already_attempted"

                await cursor.execute("""
                    UPDATE autocop_daily_usage
                    SET attempted_value = attempted_value + %s,
                        attempt_count = attempt_count + 1
                    WHERE usage_date = %s
                """, (price, usage_date))
            await connection.commit()
        except Exception:
            await connection.rollback()
            raise

    return True, "reserved"


async def finish_autocop_attempt(
    item_id: int,
    status: str,
    http_status: int = None,
):
    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute("""
                UPDATE autocop_attempts
                SET status = %s, http_status = %s
                WHERE item_id = %s
            """, (status, http_status, item_id))
        await connection.commit()


async def import_sqlite_data(sqlite_path: str) -> dict:
    defaults = {
        "category_name": None,
        "user_id": None,
        "min_price": None,
        "max_price": None,
        "whitelisted_words": None,
        "blacklisted_words": None,
        "check_interval": 30,
        "is_active": 1,
        "autocop_enabled": 0,
        "created_at": None,
    }

    with sqlite3.connect(sqlite_path) as source:
        source.row_factory = sqlite3.Row
        monitor_columns = {
            row["name"] for row in source.execute("PRAGMA table_info(monitors)")
        }
        monitors = [
            tuple(
                row[column] if column in monitor_columns else defaults.get(column)
                for column in (
                    "id",
                    "name",
                    "url",
                    "channel_id",
                    "category_name",
                    "user_id",
                    "min_price",
                    "max_price",
                    "whitelisted_words",
                    "blacklisted_words",
                    "check_interval",
                    "is_active",
                    "autocop_enabled",
                    "created_at",
                )
            )
            for row in source.execute("SELECT * FROM monitors")
        ]
        seen_items = [
            tuple(row[column] for column in (
                "item_id", "monitor_id", "title", "price", "seen_at"
            ))
            for row in source.execute("SELECT * FROM seen_items")
        ]
        settings = [
            tuple(row[column] for column in ("key", "value"))
            for row in source.execute("SELECT * FROM settings")
        ]

    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            if monitors:
                await cursor.executemany("""
                    INSERT IGNORE INTO monitors
                        (id, name, url, channel_id, category_name, user_id,
                         min_price, max_price, whitelisted_words,
                         blacklisted_words, check_interval, is_active,
                         autocop_enabled, created_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """, monitors)
                imported_monitors = cursor.rowcount
            else:
                imported_monitors = 0

            if seen_items:
                await cursor.executemany("""
                    INSERT IGNORE INTO seen_items
                        (item_id, monitor_id, title, price, seen_at)
                    VALUES (%s, %s, %s, %s, %s)
                """, seen_items)
                imported_seen_items = cursor.rowcount
            else:
                imported_seen_items = 0

            if settings:
                await cursor.executemany("""
                    INSERT IGNORE INTO settings (`key`, value)
                    VALUES (%s, %s)
                """, settings)
                imported_settings = cursor.rowcount
            else:
                imported_settings = 0
        await connection.commit()

    return {
        "monitors": imported_monitors,
        "seen_items": imported_seen_items,
        "settings": imported_settings,
    }
