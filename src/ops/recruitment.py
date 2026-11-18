"""Recruitment records. Humans decide. Nothing is ranked or sent."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from src.ops.audit import audit
from src.ops.db import one, rows, transaction
from src.ops.errors import NotFound, ValidationError
from src.ops.permissions import require
from src.ops.util import new_id, utcnow

ELIGIBILITY = ("eligible", "ineligible", "not_reviewed")
SCHEDULING = ("not_scheduled", "scheduled", "complete")
DECISIONS = ("selected", "not_selected", "pending")


def _gate(role: str) -> str:
    return require(role, "recruitment")


def list_positions(conn: sqlite3.Connection, role: str) -> list[dict]:
    _gate(role)
    return rows(conn, "SELECT * FROM positions ORDER BY title")


def create_position(
    conn, *, title: str, description: str, team_id: str | None,
    period_start: str, period_end: str, actor: str, role: str,
) -> dict:
    _gate(role)
    existing = one(
        conn,
        "SELECT * FROM positions WHERE title = ? AND period_start = ?",
        (title, period_start),
    )
    if existing:
        return existing
    position_id = new_id("pos")
    with transaction(conn):
        conn.execute(
            """
            INSERT INTO positions (
                id, title, description, team_id, period_start, period_end, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'open', ?)
            """,
            (position_id, title, description, team_id, period_start, period_end, utcnow()),
        )
        audit(conn, actor=actor, role=role, action="create_position", entity_type="position", entity_id=position_id, after={"title": title})
    return one(conn, "SELECT * FROM positions WHERE id = ?", (position_id,))


def add_applicant(
    conn, *, position_id: str, name: str, email: str | None, actor: str, role: str
) -> dict:
    _gate(role)
    if email:
        existing = one(
            conn,
            "SELECT * FROM applicants WHERE position_id = ? AND email = ?",
            (position_id, email),
        )
        if existing:
            return existing
    applicant_id = new_id("apl")
    now = utcnow()
    with transaction(conn):
        conn.execute(
            """
            INSERT INTO applicants (
                id, position_id, name, email, completeness, missing_items,
                eligibility, scheduling_status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 'incomplete', 'resume, email' , 'not_reviewed', 'not_scheduled', ?, ?)
            """,
            (applicant_id, position_id, name, email, now, now),
        )
        _refresh_completeness(conn, applicant_id)
        audit(conn, actor=actor, role=role, action="add_applicant", entity_type="applicant", entity_id=applicant_id, after={"name": name})
    return get_applicant(conn, applicant_id, role)


def store_resume(
    conn, applicant_id: str, filename: str, data: bytes, *, actor: str, role: str, upload_dir: Path
) -> dict:
    _gate(role)
    applicant = get_applicant(conn, applicant_id, role)
    upload_dir.mkdir(parents=True, exist_ok=True)
    safe = Path(filename).name
    path = upload_dir / f"{applicant_id}_{safe}"
    path.write_bytes(data)
    text = ""
    if safe.lower().endswith((".txt", ".md")):
        text = data.decode("utf-8", errors="replace")
    with transaction(conn):
        conn.execute(
            "UPDATE applicants SET resume_path = ?, resume_text = ?, updated_at = ? WHERE id = ?",
            (str(path), text, utcnow(), applicant_id),
        )
        _refresh_completeness(conn, applicant_id)
        audit(
            conn, actor=actor, role=role, action="store_resume",
            entity_type="applicant", entity_id=applicant_id, after={"filename": safe},
        )
    return get_applicant(conn, applicant_id, role)


def set_eligibility(conn, applicant_id: str, eligibility: str, *, actor: str, role: str) -> dict:
    _gate(role)
    if eligibility not in ELIGIBILITY:
        raise ValidationError("Eligibility is separate from scheduling and from the decision.")
    with transaction(conn):
        conn.execute(
            "UPDATE applicants SET eligibility = ?, updated_at = ? WHERE id = ?",
            (eligibility, utcnow(), applicant_id),
        )
        audit(conn, actor=actor, role=role, action="set_eligibility", entity_type="applicant", entity_id=applicant_id, after={"eligibility": eligibility})
    return get_applicant(conn, applicant_id, role)


def set_scheduling(conn, applicant_id: str, scheduling_status: str, *, actor: str, role: str) -> dict:
    _gate(role)
    if scheduling_status not in SCHEDULING:
        raise ValidationError("Scheduling status is not a hiring decision.")
    with transaction(conn):
        conn.execute(
            "UPDATE applicants SET scheduling_status = ?, updated_at = ? WHERE id = ?",
            (scheduling_status, utcnow(), applicant_id),
        )
        audit(conn, actor=actor, role=role, action="set_scheduling", entity_type="applicant", entity_id=applicant_id, after={"scheduling_status": scheduling_status})
    return get_applicant(conn, applicant_id, role)


def add_interview(
    conn, *, applicant_id: str, interviewer: str, occurred_on: str | None,
    notes: str, rubric: dict, actor: str, role: str,
) -> dict:
    _gate(role)
    if not interviewer.strip():
        raise ValidationError("An interview record needs the human interviewer.")
    interview_id = new_id("int")
    with transaction(conn):
        conn.execute(
            """
            INSERT INTO interviews (
                id, applicant_id, interviewer, occurred_on, notes, rubric_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (interview_id, applicant_id, interviewer, occurred_on, notes, __import__("json").dumps(rubric), utcnow()),
        )
        conn.execute(
            "UPDATE applicants SET scheduling_status = 'complete', updated_at = ? WHERE id = ?",
            (utcnow(), applicant_id),
        )
        audit(conn, actor=actor, role=role, action="add_interview", entity_type="interview", entity_id=interview_id, after={"applicant_id": applicant_id})
    return one(conn, "SELECT * FROM interviews WHERE id = ?", (interview_id,))


def record_decision(
    conn, *, applicant_id: str, position_id: str, decision: str, rationale: str, decider: str, actor: str, role: str
) -> dict:
    """Store a human decision. This does not rank anyone and does not notify them."""
    _gate(role)
    if decision not in DECISIONS:
        raise ValidationError("Decision must be selected, not_selected, or pending.")
    if not decider.strip():
        raise ValidationError("A human decider is required.")
    existing = one(
        conn,
        "SELECT * FROM recruitment_decisions WHERE applicant_id = ? AND position_id = ?",
        (applicant_id, position_id),
    )
    if existing:
        new_rationale = (rationale or "").strip()
        stored = (existing.get("rationale") or "").strip()
        if existing["decision"] == decision and (not new_rationale or new_rationale == stored):
            return existing
        rationale_to_store = new_rationale or stored
        with transaction(conn):
            conn.execute(
                """
                UPDATE recruitment_decisions
                SET decision = ?, rationale = ?, decider = ?
                WHERE id = ?
                """,
                (decision, rationale_to_store, decider, existing["id"]),
            )
            audit(
                conn, actor=actor, role=role, action="recruitment_decision",
                entity_type="recruitment_decision", entity_id=existing["id"],
                before={"decision": existing["decision"], "rationale": stored},
                after={"decision": decision, "rationale": rationale_to_store, "decider": decider},
                note="Human decision updated. No automated rejection and no message was sent.",
            )
        return one(conn, "SELECT * FROM recruitment_decisions WHERE id = ?", (existing["id"],))
    decision_id = new_id("rdec")
    with transaction(conn):
        conn.execute(
            """
            INSERT INTO recruitment_decisions (
                id, applicant_id, position_id, decision, rationale, decider, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (decision_id, applicant_id, position_id, decision, rationale, decider, utcnow()),
        )
        audit(
            conn, actor=actor, role=role, action="recruitment_decision",
            entity_type="recruitment_decision", entity_id=decision_id,
            after={"decision": decision, "decider": decider},
            note="Human decision. No automated rejection and no message was sent.",
        )
    return one(conn, "SELECT * FROM recruitment_decisions WHERE id = ?", (decision_id,))


def draft_notification(conn, applicant_id: str, *, actor: str, role: str) -> dict:
    _gate(role)
    applicant = get_applicant(conn, applicant_id, role)
    decision = one(
        conn,
        "SELECT * FROM recruitment_decisions WHERE applicant_id = ? ORDER BY created_at DESC LIMIT 1",
        (applicant_id,),
    )
    outcome = decision["decision"] if decision else "pending"
    body = (
        f"Hello {applicant['name']},\n\n"
        f"This is an unsent draft about the position. The recorded human decision is '{outcome}'. "
        "An officer must review this before anyone is contacted. It has not been sent.\n"
    )
    draft_id = new_id("ndft")
    with transaction(conn):
        conn.execute(
            """
            INSERT INTO draft_notifications (id, applicant_id, body, status, created_at)
            VALUES (?, ?, ?, 'draft', ?)
            """,
            (draft_id, applicant_id, body, utcnow()),
        )
        audit(
            conn, actor=actor, role=role, action="draft_notification",
            entity_type="draft_notification", entity_id=draft_id,
            note="Draft only. Nothing was sent.",
        )
    return one(conn, "SELECT * FROM draft_notifications WHERE id = ?", (draft_id,))


def review_notification(conn, draft_id: str, status: str, *, actor: str, role: str) -> dict:
    _gate(role)
    if status not in {"reviewed", "discarded"}:
        raise ValidationError("Mark the draft reviewed or discarded. Sending is not available.")
    with transaction(conn):
        conn.execute("UPDATE draft_notifications SET status = ? WHERE id = ?", (status, draft_id))
        audit(
            conn, actor=actor, role=role, action="review_notification",
            entity_type="draft_notification", entity_id=draft_id, after={"status": status},
            note="Still not sent.",
        )
    return one(conn, "SELECT * FROM draft_notifications WHERE id = ?", (draft_id,))


def record_election(
    conn, *, title: str, semester: str, note: str, recorded_by: str, entries: list[dict], actor: str, role: str
) -> dict:
    _gate(role)
    existing = one(conn, "SELECT * FROM elections WHERE title = ? AND semester = ?", (title, semester))
    if existing:
        return existing
    if "production-secure" not in note and "not a production-secure" not in note:
        note = note.rstrip() + " This is a local audit record, not a production-secure voting system."
    election_id = new_id("elc")
    with transaction(conn):
        conn.execute(
            """
            INSERT INTO elections (id, title, semester, note, recorded_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (election_id, title, semester, note, recorded_by, utcnow()),
        )
        for entry in entries:
            conn.execute(
                """
                INSERT INTO election_entries (id, election_id, candidate_name, recorded_tally, note)
                VALUES (?, ?, ?, ?, ?)
                """,
                (new_id("ele"), election_id, entry["candidate_name"], entry.get("recorded_tally"), entry.get("note")),
            )
        audit(
            conn, actor=actor, role=role, action="record_election",
            entity_type="election", entity_id=election_id,
            note="Local audit record only.",
        )
    return one(conn, "SELECT * FROM elections WHERE id = ?", (election_id,))


def list_applicants(conn: sqlite3.Connection, role: str, position_id: str | None = None) -> list[dict]:
    _gate(role)
    if position_id:
        found = rows(conn, "SELECT * FROM applicants WHERE position_id = ? ORDER BY name", (position_id,))
    else:
        found = rows(conn, "SELECT * FROM applicants ORDER BY name")
    for applicant in found:
        applicant["interviews"] = rows(conn, "SELECT * FROM interviews WHERE applicant_id = ?", (applicant["id"],))
        applicant["decisions"] = rows(conn, "SELECT * FROM recruitment_decisions WHERE applicant_id = ?", (applicant["id"],))
        applicant["drafts"] = rows(conn, "SELECT * FROM draft_notifications WHERE applicant_id = ?", (applicant["id"],))
    return found


def get_applicant(conn: sqlite3.Connection, applicant_id: str, role: str) -> dict:
    _gate(role)
    row = one(conn, "SELECT * FROM applicants WHERE id = ?", (applicant_id,))
    if row is None:
        raise NotFound("Applicant not found.")
    return row


def _refresh_completeness(conn, applicant_id: str) -> None:
    row = one(conn, "SELECT * FROM applicants WHERE id = ?", (applicant_id,))
    missing = []
    if not row.get("name"):
        missing.append("name")
    if not row.get("email"):
        missing.append("email")
    if not row.get("resume_path") and not row.get("resume_text"):
        missing.append("resume")
    completeness = "complete" if not missing else "incomplete"
    conn.execute(
        "UPDATE applicants SET completeness = ?, missing_items = ?, updated_at = ? WHERE id = ?",
        (completeness, ", ".join(missing), utcnow(), applicant_id),
    )
