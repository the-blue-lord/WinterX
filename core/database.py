import os
import sqlite3

import aiomysql


_pool = None


def _get_pool():
    if _pool is None or _pool.closed:
        raise RuntimeError("MariaDB is not initialized. Call init_db() first.")
    return _pool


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
                        min_price DOUBLE,
                        max_price DOUBLE,
                        whitelisted_words TEXT,
                        blacklisted_words TEXT,
                        check_interval INT DEFAULT 30,
                        is_active BOOLEAN DEFAULT 1,
                        autocop_enabled BOOLEAN DEFAULT 0,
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


async def set_setting(key: str, value: str):
    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute("""
                INSERT INTO settings (`key`, value) VALUES (%s, %s)
                ON DUPLICATE KEY UPDATE value = VALUES(value)
            """, (key, str(value)))
        await connection.commit()


async def set_monitor_autocop(name: str, enabled: bool):
    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                "UPDATE monitors SET autocop_enabled = %s WHERE name = %s",
                (1 if enabled else 0, name),
            )
        await connection.commit()


async def set_all_monitors_autocop(enabled: bool):
    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                "UPDATE monitors SET autocop_enabled = %s",
                (1 if enabled else 0,),
            )
        await connection.commit()


async def add_monitor(
    name: str,
    url: str,
    channel_id: int,
    user_id: int = None,
    category_name: str = None,
    min_price: float = None,
    max_price: float = None,
    whitelisted_words: str = None,
    blacklisted_words: str = None,
    check_interval: int = 30,
    autocop_enabled: bool = False,
) -> int:
    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute("""
                INSERT INTO monitors
                    (name, url, channel_id, user_id, category_name, min_price,
                     max_price, whitelisted_words, blacklisted_words,
                     check_interval, is_active, autocop_enabled)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 1, %s)
                ON DUPLICATE KEY UPDATE
                    url = VALUES(url),
                    channel_id = VALUES(channel_id),
                    user_id = VALUES(user_id),
                    category_name = VALUES(category_name),
                    min_price = VALUES(min_price),
                    max_price = VALUES(max_price),
                    whitelisted_words = VALUES(whitelisted_words),
                    blacklisted_words = VALUES(blacklisted_words),
                    check_interval = VALUES(check_interval),
                    is_active = 1,
                    autocop_enabled = VALUES(autocop_enabled)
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
            ))
            await cursor.execute(
                "SELECT id FROM monitors WHERE name = %s", (name,)
            )
            row = await cursor.fetchone()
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
