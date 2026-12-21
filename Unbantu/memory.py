import os
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

MODULE_DIR = Path(__file__).resolve().parent
LEGACY_DB = MODULE_DIR.parent / "conversation_memory.db"
DEFAULT_DB = LEGACY_DB if LEGACY_DB.is_file() else MODULE_DIR / "conversation_memory.db"
DB_PATH = Path(os.environ.get("PYAUTO_DB_PATH", DEFAULT_DB)).expanduser().resolve()


def initialize_memory():
    with closing(sqlite3.connect(DB_PATH)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS conversations_session_id_id
            ON conversations (session_id, id DESC)
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY,
                task_id TEXT NOT NULL UNIQUE,
                session_id TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'completed', 'failed')),
                prompt TEXT,
                full_prompt TEXT,
                answer TEXT,
                error TEXT,
                claim_token TEXT,
                lease_until REAL
            )
        """)
        columns = {row[1] for row in conn.execute("PRAGMA table_info(tasks)")}
        if "claim_token" not in columns:
            conn.execute("ALTER TABLE tasks ADD COLUMN claim_token TEXT")
        if "lease_until" not in columns:
            conn.execute("ALTER TABLE tasks ADD COLUMN lease_until REAL")
        conn.execute("CREATE INDEX IF NOT EXISTS tasks_status_id ON tasks (status, id)")


def insert_message(conn, session_id, role, content):
    conn.execute(
        """
        INSERT INTO conversations (session_id, role, content, created_at)
        VALUES (?, ?, ?, ?)
        """,
        (session_id, role, content, datetime.now().isoformat()),
    )


def save_message(session_id, role, content):
    with closing(sqlite3.connect(DB_PATH)) as conn, conn:
        insert_message(conn, session_id, role, content)


def get_history(session_id, limit=6, max_chars=6000):
    """Spend the budget on recent messages and return them in chronological order."""
    if limit <= 0 or max_chars <= 0:
        return []

    history = []
    remaining = max_chars
    with closing(sqlite3.connect(DB_PATH)) as conn:
        rows = conn.execute(
            """
            SELECT role, content FROM conversations
            WHERE session_id = ? ORDER BY id DESC LIMIT ?
            """,
            (session_id, limit),
        )
        for role, content in rows:
            if len(content) > remaining:
                if not history:
                    history.append({"role": role, "content": content[-remaining:]})
                break
            history.append({"role": role, "content": content})
            remaining -= len(content)
            if remaining == 0:
                break

    history.reverse()
    return history


initialize_memory()
