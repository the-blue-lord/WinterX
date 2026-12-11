import os
from decimal import Decimal

import aiomysql


_pool = None


def _get_pool():
    if _pool is None or _pool.closed:
        raise RuntimeError("MariaDB is not initialized. Call init_db() first.")
    return _pool


async def _migrate_monitor_link_structure(cursor):
    migration_key = "monitor_link_structure_v2"
    await cursor.execute(
        "SELECT value FROM settings WHERE `key` = %s",
        (migration_key,),
    )
    if await cursor.fetchone() is not None:
        return

    await cursor.execute("DROP TABLE IF EXISTS links")
    await cursor.execute("DROP TABLE IF EXISTS seen_items")
    await cursor.execute("DROP TABLE IF EXISTS monitors")
    await cursor.execute("""
        CREATE TABLE monitors (
            id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
            name VARCHAR(100) NOT NULL,
            channel_id BIGINT NOT NULL UNIQUE,
            guild_id BIGINT NOT NULL,
            user_id BIGINT NOT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE KEY uq_monitors_user_name (user_id, name),
            KEY idx_monitors_user (user_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    await cursor.execute("""
        CREATE TABLE links (
            id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
            monitor_id BIGINT NOT NULL,
            name VARCHAR(100) NOT NULL,
            url TEXT NOT NULL,
            min_price DECIMAL(12, 2),
            max_price DECIMAL(12, 2),
            whitelisted_words TEXT,
            blacklisted_words TEXT,
            check_interval INT NOT NULL DEFAULT 20,
            is_active BOOLEAN NOT NULL DEFAULT 1,
            autocop_enabled BOOLEAN NOT NULL DEFAULT 0,
            dm_enabled BOOLEAN NOT NULL DEFAULT 0,
            last_seen_item_id BIGINT,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE KEY uq_links_monitor_name (monitor_id, name),
            KEY idx_links_active (is_active),
            CONSTRAINT fk_links_monitor
                FOREIGN KEY (monitor_id) REFERENCES monitors (id)
                ON DELETE CASCADE
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    await cursor.execute(
        "INSERT INTO settings (`key`, value) VALUES (%s, %s)",
        (migration_key, "1"),
    )


async def _create_autocop_user_tables(cursor):
    await cursor.execute("""
        CREATE TABLE IF NOT EXISTS autocop_user_credentials (
            user_id BIGINT NOT NULL PRIMARY KEY,
            encrypted_vinted_token TEXT NOT NULL,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                ON UPDATE CURRENT_TIMESTAMP
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    await cursor.execute("""
        CREATE TABLE IF NOT EXISTS autocop_user_daily_usage (
            user_id BIGINT NOT NULL,
            usage_date DATE NOT NULL,
            attempted_value DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
            attempt_count INT NOT NULL DEFAULT 0,
            PRIMARY KEY (user_id, usage_date)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    await cursor.execute("""
        CREATE TABLE IF NOT EXISTS autocop_user_attempts (
            user_id BIGINT NOT NULL,
            item_id BIGINT NOT NULL,
            attempted_price DECIMAL(12, 2) NOT NULL,
            status VARCHAR(32) NOT NULL,
            http_status INT,
            attempted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (user_id, item_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)
    await cursor.execute("""
        CREATE TABLE IF NOT EXISTS autocop_user_plans (
            user_id BIGINT NOT NULL PRIMARY KEY,
            plan_key ENUM('base', 'medio', 'grande') NOT NULL,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                ON UPDATE CURRENT_TIMESTAMP
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """)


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
                    CREATE TABLE IF NOT EXISTS settings (
                        `key` VARCHAR(191) NOT NULL PRIMARY KEY,
                        value TEXT
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """)
                await _create_autocop_user_tables(cursor)
                await _migrate_monitor_link_structure(cursor)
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


async def link_autocop_allowed(link_id: int, user_id: int) -> bool:
    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute("""
                SELECT l.autocop_enabled
                FROM links AS l
                JOIN monitors AS m ON m.id = l.monitor_id
                WHERE l.id = %s AND m.user_id = %s
            """, (link_id, user_id))
            row = await cursor.fetchone()
            return bool(row and row[0])


async def get_user_autocop_token(user_id: int) -> str | None:
    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                """
                    SELECT encrypted_vinted_token
                    FROM autocop_user_credentials
                    WHERE user_id = %s
                """,
                (user_id,),
            )
            row = await cursor.fetchone()
            return row[0] if row else None


async def get_user_autocop_plan_key(user_id: int) -> str | None:
    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                """
                    SELECT plan_key
                    FROM autocop_user_plans
                    WHERE user_id = %s
                """,
                (user_id,),
            )
            row = await cursor.fetchone()
            return row[0] if row else None


async def save_user_autocop_token(user_id: int, encrypted_token: str):
    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                """
                    INSERT INTO autocop_user_credentials
                        (user_id, encrypted_vinted_token)
                    VALUES (%s, %s)
                    ON DUPLICATE KEY UPDATE
                        encrypted_vinted_token = VALUES(encrypted_vinted_token)
                """,
                (user_id, encrypted_token),
            )
        await connection.commit()

async def set_setting(key: str, value: str):
    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute("""
                INSERT INTO settings (`key`, value) VALUES (%s, %s)
                ON DUPLICATE KEY UPDATE value = VALUES(value)
            """, (key, str(value)))
        await connection.commit()


async def get_monitors_by_user(user_id: int, guild_id: int | None = None):
    async with _get_pool().acquire() as connection:
        async with connection.cursor(aiomysql.DictCursor) as cursor:
            guild_filter = " AND m.guild_id = %s" if guild_id is not None else ""
            parameters = (
                (user_id, guild_id)
                if guild_id is not None
                else (user_id,)
            )
            await cursor.execute(
                f"""
                    SELECT m.*, COUNT(l.id) AS link_count
                    FROM monitors AS m
                    LEFT JOIN links AS l ON l.monitor_id = m.id
                    WHERE m.user_id = %s{guild_filter}
                    GROUP BY m.id
                    ORDER BY m.id DESC
                """,
                parameters,
            )
            return await cursor.fetchall()


async def get_all_monitors():
    async with _get_pool().acquire() as connection:
        async with connection.cursor(aiomysql.DictCursor) as cursor:
            await cursor.execute("SELECT * FROM monitors ORDER BY id DESC")
            return await cursor.fetchall()


async def get_monitor_by_name(name: str, user_id: int):
    async with _get_pool().acquire() as connection:
        async with connection.cursor(aiomysql.DictCursor) as cursor:
            await cursor.execute(
                "SELECT * FROM monitors WHERE name = %s AND user_id = %s",
                (name, user_id),
            )
            return await cursor.fetchone()


async def get_monitor_by_id(monitor_id: int, user_id: int):
    async with _get_pool().acquire() as connection:
        async with connection.cursor(aiomysql.DictCursor) as cursor:
            await cursor.execute(
                "SELECT * FROM monitors WHERE id = %s AND user_id = %s",
                (monitor_id, user_id),
            )
            return await cursor.fetchone()


async def user_owns_monitor(monitor_id: int, user_id: int) -> bool:
    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                "SELECT 1 FROM monitors WHERE id = %s AND user_id = %s",
                (monitor_id, user_id),
            )
            return await cursor.fetchone() is not None


async def add_monitor(
    name: str,
    channel_id: int,
    guild_id: int,
    user_id: int,
) -> int:
    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            try:
                await cursor.execute(
                    """
                        INSERT INTO monitors (name, channel_id, guild_id, user_id)
                        VALUES (%s, %s, %s, %s)
                    """,
                    (name, channel_id, guild_id, user_id),
                )
            except aiomysql.IntegrityError as exc:
                await connection.rollback()
                raise ValueError("A monitor with this name already exists.") from exc
            monitor_id = cursor.lastrowid
        await connection.commit()
        return monitor_id


async def delete_monitor(monitor_id: int, user_id: int) -> bool:
    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                "DELETE FROM monitors WHERE id = %s AND user_id = %s",
                (monitor_id, user_id),
            )
            deleted = cursor.rowcount > 0
        await connection.commit()
        return deleted


async def update_monitor_channel_id(
    monitor_id: int,
    current_channel_id: int,
    channel_id: int,
) -> bool:
    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                """
                    UPDATE monitors
                    SET channel_id = %s
                    WHERE id = %s AND channel_id = %s
                """,
                (channel_id, monitor_id, current_channel_id),
            )
            updated = cursor.rowcount == 1
        await connection.commit()
        return updated


async def get_links_by_user(user_id: int):
    async with _get_pool().acquire() as connection:
        async with connection.cursor(aiomysql.DictCursor) as cursor:
            await cursor.execute(
                """
                    SELECT l.*, m.name AS monitor_name, m.channel_id,
                        m.guild_id, m.user_id
                    FROM links AS l
                    JOIN monitors AS m ON m.id = l.monitor_id
                    WHERE m.user_id = %s
                    ORDER BY m.name, l.name
                """,
                (user_id,),
            )
            return await cursor.fetchall()


async def get_all_links():
    async with _get_pool().acquire() as connection:
        async with connection.cursor(aiomysql.DictCursor) as cursor:
            await cursor.execute(
                """
                    SELECT l.*, m.name AS monitor_name, m.channel_id,
                        m.guild_id, m.user_id
                    FROM links AS l
                    JOIN monitors AS m ON m.id = l.monitor_id
                    WHERE l.is_active = 1
                    ORDER BY l.id
                """
            )
            return await cursor.fetchall()


async def get_link_by_name(name: str, monitor_id: int, user_id: int):
    async with _get_pool().acquire() as connection:
        async with connection.cursor(aiomysql.DictCursor) as cursor:
            await cursor.execute(
                """
                    SELECT l.*, m.name AS monitor_name, m.channel_id,
                        m.guild_id, m.user_id
                    FROM links AS l
                    JOIN monitors AS m ON m.id = l.monitor_id
                    WHERE l.name = %s AND l.monitor_id = %s AND m.user_id = %s
                """,
                (name, monitor_id, user_id),
            )
            return await cursor.fetchone()


async def get_link_by_id(link_id: int, user_id: int):
    async with _get_pool().acquire() as connection:
        async with connection.cursor(aiomysql.DictCursor) as cursor:
            await cursor.execute(
                """
                    SELECT l.*, m.name AS monitor_name, m.channel_id,
                        m.guild_id, m.user_id
                    FROM links AS l
                    JOIN monitors AS m ON m.id = l.monitor_id
                    WHERE l.id = %s AND m.user_id = %s
                """,
                (link_id, user_id),
            )
            return await cursor.fetchone()


async def add_link(
    monitor_id: int,
    user_id: int,
    name: str,
    url: str,
    min_price: float | None = None,
    max_price: float | None = None,
    whitelisted_words: str | None = None,
    blacklisted_words: str | None = None,
    last_seen_item_id: int | None = None,
    check_interval: int = 20,
) -> int:
    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            try:
                await cursor.execute(
                    """
                        INSERT INTO links (
                            monitor_id, name, url, min_price, max_price,
                            whitelisted_words, blacklisted_words, last_seen_item_id, check_interval
                        )
                        SELECT id, %s, %s, %s, %s, %s, %s, %s, %s
                        FROM monitors
                        WHERE id = %s AND user_id = %s
                    """,
                    (
                        name,
                        url,
                        min_price,
                        max_price,
                        whitelisted_words,
                        blacklisted_words,
                        last_seen_item_id,
                        check_interval,
                        monitor_id,
                        user_id,
                    ),
                )
            except aiomysql.IntegrityError as exc:
                await connection.rollback()
                raise ValueError(
                    "A link with this name already exists in the monitor."
                ) from exc
            if cursor.rowcount == 0:
                await connection.rollback()
                raise ValueError("The monitor does not belong to this user.")
            link_id = cursor.lastrowid
        await connection.commit()
        return link_id


async def update_link(
    link_id: int,
    monitor_id: int,
    user_id: int,
    name: str,
    url: str,
    min_price: float | None,
    max_price: float | None,
    whitelisted_words: str | None,
    blacklisted_words: str | None,
    last_seen_item_id: int | None,
) -> bool:
    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            try:
                await cursor.execute(
                    """
                        UPDATE links AS l
                        JOIN monitors AS m ON m.id = l.monitor_id
                        SET l.name = %s,
                            l.url = %s,
                            l.min_price = %s,
                            l.max_price = %s,
                            l.whitelisted_words = %s,
                            l.blacklisted_words = %s,
                            l.last_seen_item_id = CASE
                                WHEN %s IS NULL THEN l.last_seen_item_id
                                WHEN l.last_seen_item_id IS NULL THEN %s
                                ELSE GREATEST(l.last_seen_item_id, %s)
                            END
                        WHERE l.id = %s AND l.monitor_id = %s AND m.user_id = %s
                    """,
                    (
                        name,
                        url,
                        min_price,
                        max_price,
                        whitelisted_words,
                        blacklisted_words,
                        last_seen_item_id,
                        last_seen_item_id,
                        last_seen_item_id,
                        link_id,
                        monitor_id,
                        user_id,
                    ),
                )
            except aiomysql.IntegrityError as exc:
                await connection.rollback()
                raise ValueError(
                    "A link with this name already exists in the monitor."
                ) from exc
            if cursor.rowcount == 0:
                await cursor.execute(
                    """
                        SELECT 1 FROM links AS l
                        JOIN monitors AS m ON m.id = l.monitor_id
                        WHERE l.id = %s AND l.monitor_id = %s AND m.user_id = %s
                    """,
                    (link_id, monitor_id, user_id),
                )
                if await cursor.fetchone() is None:
                    await connection.rollback()
                    return False
        await connection.commit()
        return True

async def delete_link(link_id: int, user_id: int) -> bool:
    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                """
                    DELETE l FROM links AS l
                    JOIN monitors AS m ON m.id = l.monitor_id
                    WHERE l.id = %s AND m.user_id = %s
                """,
                (link_id, user_id),
            )
            deleted = cursor.rowcount > 0
        await connection.commit()
        return deleted


async def set_link_autocop_selection(
    user_id: int,
    link_ids: list[int],
    selected_link_ids: list[int],
):
    link_ids = list(dict.fromkeys(link_ids))
    selected_ids = set(selected_link_ids)
    if not link_ids:
        return
    if not selected_ids.issubset(link_ids):
        raise ValueError("Selected links must be within the supplied user link list.")

    all_placeholders = ", ".join(["%s"] * len(link_ids))
    if selected_ids:
        selected_list = sorted(selected_ids)
        selected_placeholders = ", ".join(["%s"] * len(selected_list))
        value_expression = (
            f"CASE WHEN l.id IN ({selected_placeholders}) THEN 1 ELSE 0 END"
        )
        parameters = (*selected_list, user_id, *link_ids)
    else:
        value_expression = "0"
        parameters = (user_id, *link_ids)

    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                f"""
                    UPDATE links AS l
                    JOIN monitors AS m ON m.id = l.monitor_id
                    SET l.autocop_enabled = {value_expression}
                    WHERE m.user_id = %s AND l.id IN ({all_placeholders})
                """,
                parameters,
            )
        await connection.commit()


async def set_user_links_autocop(user_id: int, enabled: bool):
    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                """
                    UPDATE links AS l
                    JOIN monitors AS m ON m.id = l.monitor_id
                    SET l.autocop_enabled = %s
                    WHERE m.user_id = %s
                """,
                (1 if enabled else 0, user_id),
            )
        await connection.commit()


async def set_link_dm_enabled(link_id: int, user_id: int, enabled: bool) -> bool:
    return await _set_link_flag(link_id, user_id, "dm_enabled", enabled)


async def set_link_autocop_enabled(
    link_id: int,
    user_id: int,
    enabled: bool,
) -> bool:
    return await _set_link_flag(link_id, user_id, "autocop_enabled", enabled)


async def _set_link_flag(
    link_id: int,
    user_id: int,
    column: str,
    enabled: bool,
) -> bool:
    if column not in {"dm_enabled", "autocop_enabled"}:
        raise ValueError("Unsupported link setting.")
    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                f"""
                    UPDATE links AS l
                    JOIN monitors AS m ON m.id = l.monitor_id
                    SET l.{column} = %s
                    WHERE l.id = %s AND m.user_id = %s
                """,
                (1 if enabled else 0, link_id, user_id),
            )
            updated = cursor.rowcount > 0
            if not updated:
                await cursor.execute(
                    """
                        SELECT 1 FROM links AS l
                        JOIN monitors AS m ON m.id = l.monitor_id
                        WHERE l.id = %s AND m.user_id = %s
                    """,
                    (link_id, user_id),
                )
                updated = await cursor.fetchone() is not None
        await connection.commit()
        return updated


async def update_link_last_seen_item_id(
    link_id: int,
    item_id: int | None,
) -> None:
    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute(
                """
                    UPDATE links
                    SET last_seen_item_id = CASE
                        WHEN %s IS NULL THEN last_seen_item_id
                        WHEN last_seen_item_id IS NULL THEN %s
                        ELSE GREATEST(last_seen_item_id, %s)
                    END
                    WHERE id = %s
                """,
                (item_id, item_id, item_id, link_id),
            )
        await connection.commit()


async def reserve_autocop_attempt(
    user_id: int,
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
                    INSERT INTO autocop_user_daily_usage (user_id, usage_date)
                    VALUES (%s, %s)
                    ON DUPLICATE KEY UPDATE usage_date = VALUES(usage_date)
                """, (user_id, usage_date))
                await cursor.execute("""
                    SELECT attempted_value, attempt_count
                    FROM autocop_user_daily_usage
                    WHERE user_id = %s AND usage_date = %s
                    FOR UPDATE
                """, (user_id, usage_date))
                attempted_value, attempt_count = await cursor.fetchone()

                if attempt_count >= max_daily_actions:
                    await connection.rollback()
                    return False, "daily_action_limit"
                if attempted_value + price > max_daily_budget:
                    await connection.rollback()
                    return False, "daily_budget_limit"

                await cursor.execute("""
                    INSERT IGNORE INTO autocop_user_attempts
                        (user_id, item_id, attempted_price, status)
                    VALUES (%s, %s, %s, 'pending')
                """, (user_id, item_id, price))
                if cursor.rowcount == 0:
                    await connection.rollback()
                    return False, "already_attempted"

                await cursor.execute("""
                    UPDATE autocop_user_daily_usage
                    SET attempted_value = attempted_value + %s,
                        attempt_count = attempt_count + 1
                    WHERE user_id = %s AND usage_date = %s
                """, (price, user_id, usage_date))
            await connection.commit()
        except Exception:
            await connection.rollback()
            raise

    return True, "reserved"


async def finish_autocop_attempt(
    user_id: int,
    item_id: int,
    status: str,
    http_status: int = None,
):
    async with _get_pool().acquire() as connection:
        async with connection.cursor() as cursor:
            await cursor.execute("""
                UPDATE autocop_user_attempts
                SET status = %s, http_status = %s
                WHERE user_id = %s AND item_id = %s
            """, (status, http_status, user_id, item_id))
        await connection.commit()
