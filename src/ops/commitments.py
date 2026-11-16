"""External commitments and unsent follow-up drafts.

Reminder text is calculated for the screen. This module has no send path.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from src.ops.audit import audit
from src.ops.db import one, rows, transaction
from src.ops.errors import NotFound, ValidationError
from src.ops.permissions import assert_team_write, require
from src.ops.util import new_id, utcnow

OPEN = "open"
COMPLETED = "completed"
CANCELLED = "cancelled"


def list_commitments(
    conn: sqlite3.Connection,
    role: str,
    *,
    status: str | None = None,
    queue: str | None = None,
    today: date | None = None,
) -> list[dict]:
    require(role, "operations")
    today = today or date.today()
    found = rows(
        conn,
        """
        SELECT c.*, p.name AS owner_name, t.title AS task_title
        FROM commitments c
        LEFT JOIN people p ON p.id = c.owner_id
        LEFT JOIN tasks t ON t.id = c.related_task_id
        ORDER BY c.due_date IS NULL, c.due_date, c.created_at
        """,
    )
    for row in found:
        row["reminder"] = reminder_text(row.get("due_date"), row["status"], today)
        row["queue"] = _queue(row, today)
    if status:
        found = [row for row in found if row["status"] == status]
    if queue:
        found = [row for row in found if row["queue"] == queue]
    return found


def get_commitment(conn: sqlite3.Connection, commitment_id: str, role: str) -> dict:
    require(role, "operations")
    row = one(conn, "SELECT * FROM commitments WHERE id = ?", (commitment_id,))
    if row is None:
        raise NotFound("Commitment not found.")
    row["drafts"] = rows(
        conn,
        "SELECT * FROM followup_drafts WHERE commitment_id = ? ORDER BY created_at",
        (commitment_id,),
    )
    row["reminder"] = reminder_text(row.get("due_date"), row["status"], date.today())
    return row


def create_commitment(
    conn: sqlite3.Connection,
    *,
    contact_name: str,
    actor: str,
    role: str,
    acting_team_id: str | None,
    owner_team_id: str | None,
    contact_email: str | None = None,
    summary: str | None = None,
    related_task_id: str | None = None,
    related_meeting_id: str | None = None,
    owner_id: str | None = None,
    last_interaction: str | None = None,
    expected_response: str | None = None,
    next_action: str | None = None,
    due_date: str | None = None,
    waiting_on: str | None = None,
    support: str = "manual",
    evidence_id: str | None = None,
    proposal_id: str | None = None,
) -> dict:
    require(role, "operations")
    if owner_team_id:
        assert_team_write(role, acting_team_id or owner_team_id, owner_team_id)
    contact_name = (contact_name or "").strip()
    if not contact_name:
        raise ValidationError("A commitment needs a contact. Nothing was created.")
    if proposal_id:
        existing = one(conn, "SELECT id FROM commitments WHERE proposal_id = ?", (proposal_id,))
        if existing:
            return get_commitment(conn, existing["id"], role)
    now = utcnow()
    basis = "Due date is compared with today's date inside the app. No notification is delivered."
    commitment_id = new_id("cmt")
    with transaction(conn):
        conn.execute(
            """
            INSERT INTO commitments (
                id, contact_name, contact_email, summary, related_task_id,
                related_meeting_id, owner_id, last_interaction, expected_response,
                next_action, due_date, waiting_on, status, support, evidence_id,
                proposal_id, created_at, updated_at, reminder_basis
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, ?, ?, ?, ?, ?)
            """,
            (
                commitment_id,
                contact_name,
                contact_email,
                summary,
                related_task_id,
                related_meeting_id,
                owner_id,
                last_interaction,
                expected_response,
                next_action,
                due_date,
                waiting_on,
                support,
                evidence_id,
                proposal_id,
                now,
                now,
                basis,
            ),
        )
        audit(
            conn,
            actor=actor,
            role=role,
            action="create_commitment",
            entity_type="commitment",
            entity_id=commitment_id,
            after={"contact_name": contact_name, "due_date": due_date, "support": support},
        )
        from src.ops.sync import enqueue_entity

        enqueue_entity(conn, "commitment", commitment_id)
    return get_commitment(conn, commitment_id, role)


def set_commitment_status(
    conn: sqlite3.Connection,
    commitment_id: str,
    status: str,
    *,
    actor: str,
    role: str,
    acting_team_id: str | None,
    owner_team_id: str | None,
    confirmed: bool = False,
) -> dict:
    if status not in {OPEN, COMPLETED, CANCELLED}:
        raise ValidationError(f"Invalid commitment status '{status}'. Nothing was changed.")
    if status == CANCELLED and not confirmed:
        raise ValidationError("Cancelling a commitment needs confirmation. Nothing was changed.")
    current = get_commitment(conn, commitment_id, role)
    if owner_team_id:
        assert_team_write(role, acting_team_id, owner_team_id)
    if current["status"] == status:
        return current
    with transaction(conn):
        conn.execute(
            "UPDATE commitments SET status = ?, updated_at = ? WHERE id = ?",
            (status, utcnow(), commitment_id),
        )
        audit(
            conn,
            actor=actor,
            role=role,
            action="commitment_status",
            entity_type="commitment",
            entity_id=commitment_id,
            before={"status": current["status"]},
            after={"status": status},
            note="No message was sent.",
        )
        from src.ops.sync import enqueue_entity

        enqueue_entity(conn, "commitment", commitment_id)
    return get_commitment(conn, commitment_id, role)


def draft_followup(
    conn: sqlite3.Connection,
    commitment_id: str,
    provider,
    *,
    actor: str,
    role: str,
) -> dict:
    """Create a draft for an officer to review. The provider cannot send."""
    require(role, "operations")
    commitment = get_commitment(conn, commitment_id, role)
    prompt = (
        f"Write a short follow-up email to {commitment['contact_name']}. "
        f"Expected response: {commitment.get('expected_response') or 'not recorded'}. "
        f"Next action: {commitment.get('next_action') or 'not recorded'}. "
        "Do not claim the message was sent."
    )
    if provider is None:
        body = (
            f"Hello {commitment['contact_name']},\n\n"
            f"Following up about {commitment.get('expected_response') or 'your request'}. "
            f"{commitment.get('next_action') or ''}\n\n"
            "This draft has not been sent.\n"
        )
        provider_name = "template"
    else:
        body = provider.complete_text(
            "You draft club follow-ups for an officer to review. Never say the message was sent.",
            prompt,
        )
        if "not been sent" not in body.lower() and "has not been sent" not in body.lower():
            body += "\n\nThis draft has not been sent.\n"
        provider_name = "mock" if type(provider).__name__ == "MockProvider" else "local-model"
    draft_id = new_id("dft")
    with transaction(conn):
        conn.execute(
            """
            INSERT INTO followup_drafts (
                id, commitment_id, body, channel, status, provider, created_at
            ) VALUES (?, ?, ?, 'email', 'pending_review', ?, ?)
            """,
            (draft_id, commitment_id, body, provider_name, utcnow()),
        )
        audit(
            conn,
            actor=actor,
            role=role,
            action="draft_followup",
            entity_type="followup_draft",
            entity_id=draft_id,
            after={"commitment_id": commitment_id, "provider": provider_name},
            note="Draft only. Nothing was sent.",
        )
    return one(conn, "SELECT * FROM followup_drafts WHERE id = ?", (draft_id,))


def review_draft(
    conn: sqlite3.Connection,
    draft_id: str,
    decision: str,
    *,
    actor: str,
    role: str,
) -> dict:
    if decision not in {"approved", "discarded"}:
        raise ValidationError("Review a draft by approving or discarding it. Nothing was sent.")
    draft = one(conn, "SELECT * FROM followup_drafts WHERE id = ?", (draft_id,))
    if draft is None:
        raise NotFound("Draft not found.")
    require(role, "operations")
    with transaction(conn):
        conn.execute(
            """
            UPDATE followup_drafts
            SET status = ?, reviewer = ?, reviewed_at = ?
            WHERE id = ?
            """,
            (decision, actor, utcnow(), draft_id),
        )
        audit(
            conn,
            actor=actor,
            role=role,
            action="review_followup_draft",
            entity_type="followup_draft",
            entity_id=draft_id,
            before={"status": draft["status"]},
            after={"status": decision},
            note="Reviewing a draft does not send it.",
        )
    return one(conn, "SELECT * FROM followup_drafts WHERE id = ?", (draft_id,))


def reminder_text(due: str | None, status: str, today: date) -> str:
    if status != OPEN:
        return f"Status is {status}. No reminder is scheduled, and nothing is sent externally."
    if not due:
        return "No due date is recorded. No external reminder was scheduled."
    try:
        due_day = date.fromisoformat(due[:10])
    except ValueError:
        return "The due date is not a usable date. No external reminder was scheduled."
    delta = (due_day - today).days
    if delta > 1:
        when = f"Due in {delta} days."
    elif delta == 1:
        when = "Due in 1 day."
    elif delta == 0:
        when = "Due today."
    elif delta == -1:
        when = "Overdue by 1 day."
    else:
        when = f"Overdue by {-delta} days."
    return f"{when} This reminder is shown in the app only. Nothing was sent."


def _queue(row: dict, today: date) -> str:
    if row["status"] != OPEN:
        return row["status"]
    due = row.get("due_date")
    if not due:
        return "pending"
    try:
        due_day = date.fromisoformat(due[:10])
    except ValueError:
        return "pending"
    if due_day < today:
        return "overdue"
    return "pending"


def import_thread_text(text: str) -> dict:
    """Parse an example thread that uses explicit headers. Does not send."""
    fields: dict[str, str] = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        fields[key.strip().lower()] = value.strip()
    contact = fields.get("contact")
    email = None
    sender = fields.get("from") or ""
    if "<" in sender and ">" in sender:
        contact = contact or sender.split("<", 1)[0].strip()
        email = sender.split("<", 1)[1].split(">", 1)[0].strip()
    elif not contact and sender:
        contact = sender
    return {
        "contact": contact,
        "contact_email": email or fields.get("email"),
        "owner": fields.get("owner"),
        "expected_response": fields.get("expected response") or fields.get("subject"),
        "next_action": fields.get("next action"),
        "due": fields.get("due") or fields.get("follow-up due"),
        "waiting_on": fields.get("waiting on"),
        "last_interaction": fields.get("date"),
        "summary": fields.get("subject"),
        "quote": text.strip(),
    }
