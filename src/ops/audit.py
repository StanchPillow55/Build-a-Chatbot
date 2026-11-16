"""Audit events for critical mutations. Written inside the caller's transaction."""

from __future__ import annotations

import sqlite3

from src.ops.util import dumps, new_id, utcnow


def audit(
    conn: sqlite3.Connection,
    *,
    actor: str,
    role: str,
    action: str,
    entity_type: str,
    entity_id: str,
    before=None,
    after=None,
    note: str | None = None,
) -> str:
    if not actor or not str(actor).strip():
        raise ValueError("A reviewer name is required for this audit event.")
    event_id = new_id("aud")
    conn.execute(
        """
        INSERT INTO audit_events (
            id, occurred_at, actor, actor_role, action, entity_type, entity_id,
            before_json, after_json, note
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            event_id,
            utcnow(),
            actor.strip(),
            role,
            action,
            entity_type,
            entity_id,
            dumps(before) if before is not None else None,
            dumps(after) if after is not None else None,
            note,
        ),
    )
    return event_id


def list_audit(
    conn: sqlite3.Connection,
    *,
    entity_type: str | None = None,
    entity_id: str | None = None,
    limit: int = 200,
) -> list[dict]:
    sql = "SELECT * FROM audit_events"
    params: list = []
    where = []
    if entity_type:
        where.append("entity_type = ?")
        params.append(entity_type)
    if entity_id:
        where.append("entity_id = ?")
        params.append(entity_id)
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY occurred_at DESC, id DESC LIMIT ?"
    params.append(limit)
    return [dict(row) for row in conn.execute(sql, params).fetchall()]
