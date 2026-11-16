"""Onboarding checklists. Drive access is a simulation over the mock adapter."""

from __future__ import annotations

import sqlite3

from src.ops.audit import audit
from src.ops.db import one, rows, transaction
from src.ops.errors import NotFound, ValidationError
from src.ops.permissions import require
from src.ops.util import new_id, utcnow

DEFAULT_ITEMS = (
    ("required_doc", "Club policy packet"),
    ("form", "Emergency contact form"),
    ("orientation", "Officer orientation"),
    ("intro_task", "Intro task assigned"),
    ("drive_access_sim", "Simulated Drive access checklist"),
    ("policy_ack", "Policy acknowledgment"),
    ("checkin", "Two-week check-in"),
)


def list_onboardings(conn: sqlite3.Connection, role: str) -> list[dict]:
    require(role, "operations")
    found = rows(
        conn,
        """
        SELECT o.*, p.name AS person_name
        FROM onboardings o JOIN people p ON p.id = o.person_id
        ORDER BY o.created_at DESC
        """,
    )
    for item in found:
        item["checklist"] = rows(
            conn,
            "SELECT * FROM checklist_items WHERE onboarding_id = ? ORDER BY title",
            (item["id"],),
        )
    return found


def start_onboarding(
    conn, *, person_id: str, position_id: str | None, role_slug: str, accepted_on: str,
    actor: str, role: str,
) -> dict:
    require(role, "operations")
    existing = one(
        conn,
        "SELECT * FROM onboardings WHERE person_id = ? AND role_slug = ?",
        (person_id, role_slug),
    )
    if existing:
        return _one(conn, existing["id"])
    onboarding_id = new_id("onb")
    with transaction(conn):
        conn.execute(
            """
            INSERT INTO onboardings (
                id, person_id, position_id, role_slug, status, accepted_at, created_at
            ) VALUES (?, ?, ?, ?, 'accepted', ?, ?)
            """,
            (onboarding_id, person_id, position_id, role_slug, accepted_on, utcnow()),
        )
        for kind, title in DEFAULT_ITEMS:
            conn.execute(
                """
                INSERT INTO checklist_items (
                    id, onboarding_id, kind, title, status, detail, updated_at
                ) VALUES (?, ?, ?, ?, 'pending', NULL, ?)
                """,
                (new_id("chk"), onboarding_id, kind, title, utcnow()),
            )
        audit(
            conn, actor=actor, role=role, action="start_onboarding",
            entity_type="onboarding", entity_id=onboarding_id,
            after={"person_id": person_id, "role_slug": role_slug},
        )
    return _one(conn, onboarding_id)


def set_checklist(
    conn, item_id: str, status: str, *, actor: str, role: str, detail: str | None = None
) -> dict:
    require(role, "operations")
    if status not in {"pending", "submitted", "complete", "waived"}:
        raise ValidationError("Checklist status is pending, submitted, complete, or waived.")
    item = one(conn, "SELECT * FROM checklist_items WHERE id = ?", (item_id,))
    if item is None:
        raise NotFound("Checklist item not found.")
    with transaction(conn):
        conn.execute(
            "UPDATE checklist_items SET status = ?, detail = COALESCE(?, detail), updated_at = ? WHERE id = ?",
            (status, detail, utcnow(), item_id),
        )
        conn.execute(
            "UPDATE onboardings SET status = 'in_progress' WHERE id = ? AND status = 'accepted'",
            (item["onboarding_id"],),
        )
        audit(
            conn, actor=actor, role=role, action="update_checklist",
            entity_type="checklist_item", entity_id=item_id,
            before={"status": item["status"]}, after={"status": status},
        )
    return one(conn, "SELECT * FROM checklist_items WHERE id = ?", (item_id,))


def complete_onboarding(conn, onboarding_id: str, *, actor: str, role: str, confirmed: bool) -> dict:
    if not confirmed:
        raise ValidationError("Completing onboarding needs confirmation. Nothing was changed.")
    require(role, "operations")
    current = _one(conn, onboarding_id)
    open_items = [item for item in current["checklist"] if item["status"] not in {"complete", "waived"}]
    if open_items:
        raise ValidationError(
            "Some checklist items are still open. Finish or waive them first. Nothing was completed."
        )
    with transaction(conn):
        conn.execute(
            "UPDATE onboardings SET status = 'complete', completed_at = ? WHERE id = ?",
            (utcnow(), onboarding_id),
        )
        audit(
            conn, actor=actor, role=role, action="complete_onboarding",
            entity_type="onboarding", entity_id=onboarding_id, after={"status": "complete"},
        )
    return _one(conn, onboarding_id)


def refresh_simulated_drive(conn, onboarding_id: str, adapter, *, actor: str, role: str) -> dict:
    """Read the mock Drive adapter and write a checklist note. Does not call Google."""
    require(role, "operations")
    current = _one(conn, onboarding_id)
    records = adapter.list_records({"folder": "Workshop Materials"})
    titles = ", ".join(record.get("title", "untitled") for record in records) or "none"
    detail = (
        "Simulated Drive check only. Real Google Drive was not changed. "
        f"Mock folder listing: {titles}."
    )
    item = next(row for row in current["checklist"] if row["kind"] == "drive_access_sim")
    with transaction(conn):
        conn.execute(
            "UPDATE checklist_items SET detail = ?, updated_at = ? WHERE id = ?",
            (detail, utcnow(), item["id"]),
        )
        audit(
            conn, actor=actor, role=role, action="simulated_drive_check",
            entity_type="checklist_item", entity_id=item["id"],
            after={"detail": detail},
            note="Mock adapter only.",
        )
    return one(conn, "SELECT * FROM checklist_items WHERE id = ?", (item["id"],))


def person_context(conn: sqlite3.Connection, person_id: str, role: str) -> dict:
    """Approved records for conversational onboarding. Read only."""
    require(role, "operations")
    person = one(conn, "SELECT * FROM people WHERE id = ?", (person_id,))
    if person is None:
        raise NotFound("Person not found.")
    tasks = rows(
        conn,
        "SELECT id, title, status, deadline, role_slug FROM tasks WHERE assignee_id = ? ORDER BY title",
        (person_id,),
    )
    roles = rows(
        conn,
        "SELECT * FROM role_assignments WHERE person_id = ? ORDER BY semester",
        (person_id,),
    )
    docs = []
    for assignment in roles:
        docs.extend(
            rows(
                conn,
                """
                SELECT * FROM org_documents
                WHERE role_slug = ? AND status = 'approved'
                ORDER BY version DESC
                """,
                (assignment["role_slug"],),
            )
        )
    onboarding = one(conn, "SELECT * FROM onboardings WHERE person_id = ? ORDER BY created_at DESC LIMIT 1", (person_id,))
    checklist = []
    if onboarding:
        checklist = rows(conn, "SELECT * FROM checklist_items WHERE onboarding_id = ?", (onboarding["id"],))
    return {"person": person, "tasks": tasks, "roles": roles, "documents": docs, "checklist": checklist}


def _one(conn, onboarding_id: str) -> dict:
    row = one(
        conn,
        """
        SELECT o.*, p.name AS person_name
        FROM onboardings o JOIN people p ON p.id = o.person_id
        WHERE o.id = ?
        """,
        (onboarding_id,),
    )
    if row is None:
        raise NotFound("Onboarding record not found.")
    row["checklist"] = rows(conn, "SELECT * FROM checklist_items WHERE onboarding_id = ?", (onboarding_id,))
    return row
