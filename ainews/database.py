import aiosqlite
from pathlib import Path
from datetime import datetime, timezone

from ainews.settings import ROOT_DIR


DB_PATH = ROOT_DIR / "data" / "ainews.db"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class Database:
    def __init__(self, path: Path = DB_PATH):
        self.path = path
        self.db = None

    async def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = await aiosqlite.connect(self.path)
        self.db.row_factory = aiosqlite.Row
        await self.db.execute("PRAGMA journal_mode=WAL")
        await self.db.execute("PRAGMA foreign_keys=ON")

    async def close(self):
        if self.db:
            await self.db.close()
            self.db = None

    async def initialize(self):
        await self.db.executescript("""
        CREATE TABLE IF NOT EXISTS posts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source TEXT NOT NULL,
            source_name TEXT,
            telegram_message_id INTEGER NOT NULL,
            message_date TEXT,
            text TEXT NOT NULL,
            url TEXT,
            content_hash TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(source, telegram_message_id)
        );

        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            summary TEXT,
            status TEXT NOT NULL DEFAULT 'active',
            category TEXT,
            importance REAL DEFAULT 0,
            confidence REAL DEFAULT 0,
            first_seen TEXT NOT NULL,
            last_updated TEXT NOT NULL,
            published_message_id INTEGER,
            published_at TEXT
        );

        CREATE TABLE IF NOT EXISTS event_posts (
            event_id INTEGER NOT NULL,
            post_id INTEGER NOT NULL,
            relation TEXT DEFAULT 'related',
            created_at TEXT NOT NULL,
            PRIMARY KEY(event_id, post_id),
            FOREIGN KEY(event_id) REFERENCES events(id),
            FOREIGN KEY(post_id) REFERENCES posts(id)
        );

        CREATE TABLE IF NOT EXISTS event_facts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id INTEGER NOT NULL,
            fact TEXT NOT NULL,
            source TEXT,
            post_id INTEGER,
            created_at TEXT NOT NULL,
            FOREIGN KEY(event_id) REFERENCES events(id),
            FOREIGN KEY(post_id) REFERENCES posts(id)
        );

        CREATE TABLE IF NOT EXISTS event_opinions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id INTEGER NOT NULL,
            author TEXT NOT NULL,
            opinion TEXT NOT NULL,
            source TEXT,
            post_id INTEGER,
            created_at TEXT NOT NULL,
            FOREIGN KEY(event_id) REFERENCES events(id),
            FOREIGN KEY(post_id) REFERENCES posts(id)
        );

        CREATE TABLE IF NOT EXISTS publications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id INTEGER NOT NULL,
            chat_id INTEGER NOT NULL,
            message_id INTEGER NOT NULL,
            publication_type TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY(event_id) REFERENCES events(id)
        );

        CREATE TABLE IF NOT EXISTS processing_queue (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            post_id INTEGER NOT NULL UNIQUE,
            status TEXT NOT NULL DEFAULT 'pending',
            attempts INTEGER DEFAULT 0,
            error TEXT,
            created_at TEXT NOT NULL,
            processed_at TEXT,
            FOREIGN KEY(post_id) REFERENCES posts(id)
        );

        CREATE INDEX IF NOT EXISTS idx_posts_source_date
        ON posts(source, message_date);

        CREATE INDEX IF NOT EXISTS idx_events_updated
        ON events(last_updated);

        CREATE INDEX IF NOT EXISTS idx_queue_status
        ON processing_queue(status);

        CREATE TABLE IF NOT EXISTS publication_queue (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            post_id INTEGER NOT NULL UNIQUE,
            event_id INTEGER NOT NULL,
            publication_type TEXT NOT NULL,
            text TEXT NOT NULL,
            reply_to_message_id INTEGER,
            status TEXT NOT NULL DEFAULT 'pending',
            attempts INTEGER NOT NULL DEFAULT 0,
            error TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY(post_id) REFERENCES posts(id),
            FOREIGN KEY(event_id) REFERENCES events(id)
        );

        CREATE INDEX IF NOT EXISTS idx_publication_queue_status
        ON publication_queue(status);
        """)
        await self.db.commit()

    async def add_post(
        self,
        source: str,
        source_name: str,
        message_id: int,
        message_date: str,
        text: str,
        url: str,
        content_hash: str,
    ):
        cursor = await self.db.execute("""
            INSERT OR IGNORE INTO posts (
                source, source_name, telegram_message_id,
                message_date, text, url, content_hash, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            source, source_name, message_id,
            message_date, text, url, content_hash, now_iso()
        ))
        await self.db.commit()

        if cursor.rowcount == 0:
            return None

        post_id = cursor.lastrowid

        await self.db.execute("""
            INSERT OR IGNORE INTO processing_queue (post_id, created_at)
            VALUES (?, ?)
        """, (post_id, now_iso()))

        await self.db.commit()
        return post_id

    async def get_pending_posts(self, limit: int = 20):
        cursor = await self.db.execute("""
            SELECT p.*, q.attempts
            FROM processing_queue q
            JOIN posts p ON p.id = q.post_id
            WHERE q.status = 'pending'
            ORDER BY q.id ASC
            LIMIT ?
        """, (limit,))
        return await cursor.fetchall()

    async def mark_processed(self, post_id: int):
        await self.db.execute("""
            UPDATE processing_queue
            SET status = 'processed', processed_at = ?
            WHERE post_id = ?
        """, (now_iso(), post_id))
        await self.db.commit()

    async def mark_failed(self, post_id: int, error: str):
        await self.db.execute("""
            UPDATE processing_queue
            SET status = 'pending',
                attempts = attempts + 1,
                error = ?
            WHERE post_id = ?
        """, (error[:2000], post_id))
        await self.db.commit()

    async def create_event(
        self,
        title: str,
        summary: str,
        category: str,
        importance: float,
        confidence: float,
    ):
        timestamp = now_iso()

        cursor = await self.db.execute("""
            INSERT INTO events (
                title, summary, category, importance,
                confidence, first_seen, last_updated
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            title, summary, category, importance,
            confidence, timestamp, timestamp
        ))

        await self.db.commit()
        return cursor.lastrowid

    async def attach_post_to_event(
        self,
        event_id: int,
        post_id: int,
        relation: str = "related",
    ):
        await self.db.execute("""
            INSERT OR IGNORE INTO event_posts (
                event_id, post_id, relation, created_at
            )
            VALUES (?, ?, ?, ?)
        """, (event_id, post_id, relation, now_iso()))

        await self.db.execute("""
            UPDATE events SET last_updated = ? WHERE id = ?
        """, (now_iso(), event_id))

        await self.db.commit()

    async def get_recent_events(self, limit: int = 30):
        cursor = await self.db.execute("""
            SELECT *
            FROM events
            WHERE status = 'active'
            ORDER BY last_updated DESC
            LIMIT ?
        """, (limit,))
        return await cursor.fetchall()

    async def add_fact(
        self,
        event_id: int,
        fact: str,
        source: str,
        post_id: int,
    ):
        await self.db.execute("""
            INSERT INTO event_facts (
                event_id, fact, source, post_id, created_at
            )
            VALUES (?, ?, ?, ?, ?)
        """, (event_id, fact, source, post_id, now_iso()))
        await self.db.commit()

    async def add_opinion(
        self,
        event_id: int,
        author: str,
        opinion: str,
        source: str,
        post_id: int,
    ):
        await self.db.execute("""
            INSERT INTO event_opinions (
                event_id, author, opinion, source, post_id, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            event_id, author, opinion, source, post_id, now_iso()
        ))
        await self.db.commit()

    async def get_event(self, event_id: int):
        cursor = await self.db.execute("""
            SELECT * FROM events WHERE id = ?
        """, (event_id,))
        return await cursor.fetchone()

    async def set_published(
        self,
        event_id: int,
        chat_id: int,
        message_id: int,
        publication_type: str = "new",
    ):
        await self.db.execute("""
            INSERT INTO publications (
                event_id, chat_id, message_id,
                publication_type, created_at
            )
            VALUES (?, ?, ?, ?, ?)
        """, (
            event_id, chat_id, message_id,
            publication_type, now_iso()
        ))

        if publication_type == "new":
            await self.db.execute("""
                UPDATE events
                SET published_message_id = ?, published_at = ?
                WHERE id = ?
            """, (message_id, now_iso(), event_id))

        await self.db.commit()


    async def enqueue_publication(
        self,
        post_id: int,
        event_id: int,
        publication_type: str,
        text: str,
        reply_to_message_id: int | None = None,
    ):
        await self.db.execute("""
            INSERT OR IGNORE INTO publication_queue (
                post_id, event_id, publication_type, text,
                reply_to_message_id, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            post_id,
            event_id,
            publication_type,
            text,
            reply_to_message_id,
            now_iso(),
        ))
        await self.db.commit()

    async def get_pending_publications(self, limit: int = 20):
        cursor = await self.db.execute("""
            SELECT *
            FROM publication_queue
            WHERE status = 'pending'
            ORDER BY id ASC
            LIMIT ?
        """, (limit,))
        return await cursor.fetchall()

    async def mark_publication_sent(
        self,
        queue_id: int,
        event_id: int,
        chat_id: int,
        message_id: int,
        publication_type: str,
    ):
        timestamp = now_iso()

        await self.db.execute("BEGIN")
        try:
            await self.db.execute("""
                INSERT INTO publications (
                    event_id, chat_id, message_id,
                    publication_type, created_at
                )
                VALUES (?, ?, ?, ?, ?)
            """, (
                event_id,
                chat_id,
                message_id,
                publication_type,
                timestamp,
            ))

            if publication_type == "new":
                await self.db.execute("""
                    UPDATE events
                    SET published_message_id = ?, published_at = ?
                    WHERE id = ?
                """, (message_id, timestamp, event_id))

            await self.db.execute("""
                UPDATE publication_queue
                SET status = 'sent', error = NULL
                WHERE id = ?
            """, (queue_id,))

            await self.db.commit()
        except Exception:
            await self.db.rollback()
            raise

    async def mark_publication_failed(self, queue_id: int, error: str):
        await self.db.execute("""
            UPDATE publication_queue
            SET attempts = attempts + 1, error = ?
            WHERE id = ?
        """, (error[:2000], queue_id))
        await self.db.commit()

    async def get_stats(self):
        result = {}

        for table in (
            "posts",
            "events",
            "event_facts",
            "event_opinions",
            "publications",
        ):
            cursor = await self.db.execute(
                f"SELECT COUNT(*) AS count FROM {table}"
            )
            row = await cursor.fetchone()
            result[table] = row["count"]

        cursor = await self.db.execute("""
            SELECT COUNT(*) AS count
            FROM processing_queue
            WHERE status = 'pending'
        """)
        result["pending"] = (await cursor.fetchone())["count"]

        return result

    async def update_event(
        self,
        event_id: int,
        title: str,
        summary: str,
        category: str,
        importance: float,
        confidence: float,
        status: str = "active",
    ):
        await self.db.execute("""
            UPDATE events
            SET
                title = ?,
                summary = ?,
                category = ?,
                importance = ?,
                confidence = ?,
                status = ?,
                last_updated = ?
            WHERE id = ?
        """, (
            title,
            summary,
            category,
            importance,
            confidence,
            status,
            now_iso(),
            event_id,
        ))
        await self.db.commit()

    async def get_original_publication(self, event_id: int):
        cursor = await self.db.execute("""
            SELECT *
            FROM publications
            WHERE event_id = ?
              AND publication_type = 'new'
            ORDER BY id ASC
            LIMIT 1
        """, (event_id,))
        return await cursor.fetchone()

    async def get_event_context(self, event_id: int):
        event = await self.get_event(event_id)

        if event is None:
            return None

        facts_cursor = await self.db.execute("""
            SELECT fact, source, created_at
            FROM event_facts
            WHERE event_id = ?
            ORDER BY id ASC
        """, (event_id,))
        facts = await facts_cursor.fetchall()

        opinions_cursor = await self.db.execute("""
            SELECT author, opinion, source, created_at
            FROM event_opinions
            WHERE event_id = ?
            ORDER BY id ASC
        """, (event_id,))
        opinions = await opinions_cursor.fetchall()

        return {
            "event": dict(event),
            "facts": [dict(row) for row in facts],
            "opinions": [dict(row) for row in opinions],
        }

    async def ensure_source_state(self):
        await self.db.execute("""
            CREATE TABLE IF NOT EXISTS source_state (
                source TEXT PRIMARY KEY,
                last_message_id INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL
            )
        """)
        await self.db.commit()

    async def get_source_last_message_id(self, source: str) -> int:
        cursor = await self.db.execute("""
            SELECT last_message_id
            FROM source_state
            WHERE source = ?
        """, (source,))
        row = await cursor.fetchone()
        return row["last_message_id"] if row else 0

    async def set_source_last_message_id(
        self,
        source: str,
        message_id: int,
    ):
        await self.db.execute("""
            INSERT INTO source_state (
                source, last_message_id, updated_at
            )
            VALUES (?, ?, ?)
            ON CONFLICT(source) DO UPDATE SET
                last_message_id = MAX(
                    source_state.last_message_id,
                    excluded.last_message_id
                ),
                updated_at = excluded.updated_at
        """, (source, message_id, now_iso()))
        await self.db.commit()
