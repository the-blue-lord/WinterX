import aiosqlite
import os

DB_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "vinted_bot.sqlite")

async def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS monitors (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT UNIQUE,
                url TEXT NOT NULL,
                channel_id INTEGER NOT NULL,
                category_name TEXT,
                user_id INTEGER,
                min_price REAL,
                max_price REAL,
                whitelisted_words TEXT,
                blacklisted_words TEXT,
                check_interval INTEGER DEFAULT 30,
                is_active BOOLEAN DEFAULT 1,
                autocop_enabled BOOLEAN DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        # Safe migrations
        try:
            await db.execute("ALTER TABLE monitors ADD COLUMN user_id INTEGER")
        except Exception:
            pass
        try:
            await db.execute("ALTER TABLE monitors ADD COLUMN autocop_enabled BOOLEAN DEFAULT 0")
        except Exception:
            pass

        await db.execute("""
            CREATE TABLE IF NOT EXISTS seen_items (
                item_id INTEGER PRIMARY KEY,
                monitor_id INTEGER,
                title TEXT,
                price REAL,
                seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT
            )
        """)
        await db.commit()

async def get_setting(key: str, default: str = None) -> str:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT value FROM settings WHERE key = ?", (key,)) as cursor:
            row = await cursor.fetchone()
            return row[0] if row else default

async def set_setting(key: str, value: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, str(value)))
        await db.commit()

async def set_monitor_autocop(name: str, enabled: bool):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE monitors SET autocop_enabled = ? WHERE name = ?", (1 if enabled else 0, name))
        await db.commit()

async def set_all_monitors_autocop(enabled: bool):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE monitors SET autocop_enabled = ?", (1 if enabled else 0,))
        await db.commit()

async def add_monitor(name: str, url: str, channel_id: int, user_id: int = None, category_name: str = None,
                      min_price: float = None, max_price: float = None,
                      whitelisted_words: str = None, blacklisted_words: str = None,
                      check_interval: int = 30, autocop_enabled: bool = False) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("""
            INSERT OR REPLACE INTO monitors 
            (name, url, channel_id, user_id, category_name, min_price, max_price, whitelisted_words, blacklisted_words, check_interval, is_active, autocop_enabled)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
        """, (name, url, channel_id, user_id, category_name, min_price, max_price, whitelisted_words, blacklisted_words, check_interval, 1 if autocop_enabled else 0))
        await db.commit()
        return cursor.lastrowid

async def get_active_monitors():
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM monitors WHERE is_active = 1") as cursor:
            return await cursor.fetchall()

async def get_all_monitors():
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM monitors ORDER BY id DESC") as cursor:
            return await cursor.fetchall()

async def get_monitor_by_name(name: str):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM monitors WHERE name = ?", (name,)) as cursor:
            return await cursor.fetchone()

async def delete_monitor(name: str) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute("DELETE FROM monitors WHERE name = ?", (name,))
        await db.commit()
        return cursor.rowcount > 0

async def mark_item_seen(item_id: int, monitor_id: int = None, title: str = "", price: float = 0.0):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            INSERT OR IGNORE INTO seen_items (item_id, monitor_id, title, price)
            VALUES (?, ?, ?, ?)
        """, (item_id, monitor_id, title, price))
        await db.commit()

async def is_item_seen(item_id: int) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT 1 FROM seen_items WHERE item_id = ?", (item_id,)) as cursor:
            return await cursor.fetchone() is not None

async def mark_existing_items_as_seen(item_ids: list[int], monitor_id: int = None):
    async with aiosqlite.connect(DB_PATH) as db:
        records = [(iid, monitor_id, "HISTORICAL", 0.0) for iid in item_ids]
        await db.executemany("INSERT OR IGNORE INTO seen_items (item_id, monitor_id, title, price) VALUES (?, ?, ?, ?)", records)
        await db.commit()
