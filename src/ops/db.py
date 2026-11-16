"""SQLite connection, migrations, and row helpers.

`data/ops/club.sqlite` is the system of record. Callers pass a connection
opened here. Foreign keys are on. Transactions are explicit.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from src import config
from src.ops.migrations import MIGRATIONS
from src.ops.util import utcnow

# Child tables first so a wipe does not depend on foreign-key order.
WIPE_TABLES = (
    "election_entries",
    "elections",
    "checklist_items",
    "onboardings",
    "draft_notifications",
    "recruitment_decisions",
    "interviews",
    "applicants",
    "positions",
    "knowledge_flags",
    "role_assignments",
    "artifacts",
    "objectives",
    "followup_drafts",
    "commitments",
    "open_questions",
    "decisions",
    "attendance",
    "task_events",
    "task_dependencies",
    "task_contributors",
    "deliverables",
    "tasks",
    "evidence",
    "proposals",
    "meetings",
    "index_sync",
    "people",
    "semesters",
    "teams",
    "audit_events",
)


def connect(path: Path | None = None) -> sqlite3.Connection:
    db_path = Path(path) if path is not None else config.OPS_DB_PATH
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def migrate(conn: sqlite3.Connection, until: int | None = None) -> list[int]:
    """Apply pending migrations. Returns the versions applied this call."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            applied_at TEXT NOT NULL
        )
        """
    )
    applied = {row["version"] for row in conn.execute("SELECT version FROM schema_migrations")}
    newly: list[int] = []
    for version, name, sql in MIGRATIONS:
        if until is not None and version > until:
            continue
        if version in applied:
            continue
        conn.executescript(sql)
        conn.execute(
            "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
            (version, name, utcnow()),
        )
        newly.append(version)
    return newly


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Commit or roll back. Nested calls join the transaction already open."""
    if conn.in_transaction:
        yield conn
        return
    conn.execute("BEGIN")
    try:
        yield conn
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def rows(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> list[dict]:
    return [dict(row) for row in conn.execute(sql, params).fetchall()]


def one(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> dict | None:
    row = conn.execute(sql, params).fetchone()
    return dict(row) if row else None


def wipe(conn: sqlite3.Connection) -> None:
    """Delete operational rows. Schema migrations stay applied."""
    conn.execute("PRAGMA foreign_keys=OFF")
    try:
        with transaction(conn):
            for table in WIPE_TABLES:
                conn.execute(f"DELETE FROM {table}")
    finally:
        conn.execute("PRAGMA foreign_keys=ON")


def table_names(conn: sqlite3.Connection) -> set[str]:
    found = rows(
        conn,
        "SELECT name FROM sqlite_master WHERE type='table'",
    )
    return {row["name"] for row in found}
