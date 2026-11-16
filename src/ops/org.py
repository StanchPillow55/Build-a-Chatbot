"""Versioned organization knowledge. Prior versions are never overwritten."""

from __future__ import annotations

import difflib
import sqlite3

from src.ops.audit import audit
from src.ops.db import one, rows, transaction
from src.ops.errors import NotFound, ValidationError
from src.ops.permissions import can, require
from src.ops.util import new_id, utcnow

DOC_TYPES = ("structure", "role", "policy", "expectation", "handoff", "semester")
STATUSES = ("approved", "notes", "ai_interpretation")


def list_documents(conn: sqlite3.Connection, role: str, slug: str | None = None) -> list[dict]:
    if role == "public":
        sql = """
            SELECT * FROM org_documents
            WHERE status = 'approved'
              AND doc_type IN ('policy', 'role', 'structure', 'expectation', 'handoff', 'semester')
        """
        params: tuple = ()
        if slug:
            sql += " AND slug = ?"
            params = (slug,)
        sql += " ORDER BY slug, version"
        return rows(conn, sql, params)
    require(role, "operations")
    if slug:
        return rows(conn, "SELECT * FROM org_documents WHERE slug = ? ORDER BY version", (slug,))
    return rows(conn, "SELECT * FROM org_documents ORDER BY slug, version")


def get_document(conn: sqlite3.Connection, document_id: str, role: str) -> dict:
    row = one(conn, "SELECT * FROM org_documents WHERE id = ?", (document_id,))
    if row is None:
        raise NotFound("Organization record not found.")
    visible = list_documents(conn, role, slug=row["slug"])
    if not any(item["id"] == document_id for item in visible):
        from src.ops.errors import PermissionDenied

        raise PermissionDenied("This organization record is not visible to the demo role.")
    return row


def revise_document(
    conn: sqlite3.Connection,
    *,
    slug: str,
    doc_type: str,
    title: str,
    body: str,
    status: str,
    rationale: str | None,
    semester: str | None,
    role_slug: str | None,
    actor: str,
    role: str,
) -> dict:
    """Insert the next version. The previous row is left unchanged."""
    if doc_type not in DOC_TYPES:
        raise ValidationError(f"Unknown document type '{doc_type}'.")
    if status not in STATUSES:
        raise ValidationError("Status must be approved, notes, or ai_interpretation.")
    if status == "approved":
        require(role, "leadership")
    else:
        require(role, "operations")
    if status == "approved" and not (rationale or "").strip() and doc_type in {"role", "policy", "expectation"}:
        previous = one(
            conn,
            "SELECT id FROM org_documents WHERE slug = ? ORDER BY version DESC LIMIT 1",
            (slug,),
        )
        if previous:
            raise ValidationError(
                "Recording a new approved expectation needs a rationale. Nothing was written."
            )
    current = one(
        conn,
        "SELECT * FROM org_documents WHERE slug = ? ORDER BY version DESC LIMIT 1",
        (slug,),
    )
    version = 1 if current is None else int(current["version"]) + 1
    document_id = new_id("org")
    with transaction(conn):
        conn.execute(
            """
            INSERT INTO org_documents (
                id, doc_type, slug, title, version, body, status, rationale,
                semester, role_slug, supersedes_id, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                document_id, doc_type, slug, title, version, body, status, rationale,
                semester, role_slug, current["id"] if current else None, utcnow(),
            ),
        )
        audit(
            conn, actor=actor, role=role, action="revise_org_document",
            entity_type="org_document", entity_id=document_id,
            before={"id": current["id"], "version": current["version"]} if current else None,
            after={"version": version, "status": status, "slug": slug},
            note="Previous version was not overwritten.",
        )
        if status == "approved":
            from src.ops.sync import enqueue_entity

            enqueue_entity(conn, "org_document", document_id)
    stored = one(conn, "SELECT * FROM org_documents WHERE id = ?", (document_id,))
    if current:
        untouched = one(conn, "SELECT body FROM org_documents WHERE id = ?", (current["id"],))
        if untouched["body"] != current["body"]:
            raise RuntimeError("A prior organization version was overwritten.")
    return stored


def compare_versions(conn: sqlite3.Connection, slug: str, left_version: int, right_version: int, role: str) -> dict:
    documents = list_documents(conn, role, slug=slug)
    left = next((doc for doc in documents if doc["version"] == left_version), None)
    right = next((doc for doc in documents if doc["version"] == right_version), None)
    if left is None or right is None:
        raise NotFound("One of those versions is missing.")
    diff = "\n".join(
        difflib.unified_diff(
            left["body"].splitlines(),
            right["body"].splitlines(),
            fromfile=f"v{left_version}",
            tofile=f"v{right_version}",
            lineterm="",
        )
    )
    return {"left": left, "right": right, "diff": diff}


def link_task_to_role(
    conn: sqlite3.Connection, task_id: str, role_slug: str, *, actor: str, role: str, acting_team_id: str | None
) -> None:
    from src.ops.tasks import update_task

    update_task(
        conn,
        task_id,
        actor=actor,
        role=role,
        acting_team_id=acting_team_id,
        fields={"role_slug": role_slug},
    )


def flag_conflict(
    conn: sqlite3.Connection, left_id: str, right_id: str, note: str, *, actor: str, role: str
) -> dict:
    require(role, "operations")
    if not note.strip():
        raise ValidationError("A conflict flag needs a note.")
    flag_id = new_id("flg")
    with transaction(conn):
        conn.execute(
            """
            INSERT INTO knowledge_flags (id, left_id, right_id, note, status, created_by, created_at)
            VALUES (?, ?, ?, ?, 'open', ?, ?)
            """,
            (flag_id, left_id, right_id, note.strip(), actor, utcnow()),
        )
        audit(
            conn, actor=actor, role=role, action="flag_conflict",
            entity_type="knowledge_flag", entity_id=flag_id,
            after={"left_id": left_id, "right_id": right_id},
        )
    return one(conn, "SELECT * FROM knowledge_flags WHERE id = ?", (flag_id,))


def generate_handoff(conn: sqlite3.Connection, role_slug: str, *, actor: str, role: str) -> dict:
    """Draft a handoff as an AI interpretation. It is not approved policy."""
    require(role, "operations")
    approved = rows(
        conn,
        """
        SELECT * FROM org_documents
        WHERE role_slug = ? AND status = 'approved'
        ORDER BY version DESC
        """,
        (role_slug,),
    )
    tasks = rows(
        conn,
        "SELECT id, title, status, deadline FROM tasks WHERE role_slug = ? ORDER BY title",
        (role_slug,),
    )
    lines = [
        f"Handoff draft for {role_slug}. This is an AI interpretation, not approved policy.",
        "",
        "Approved role records:",
    ]
    if approved:
        latest = approved[0]
        lines.append(f"- {latest['title']} version {latest['version']}: {latest['body']}")
        if latest.get("rationale"):
            lines.append(f"- Recorded reason: {latest['rationale']}")
    else:
        lines.append("- No approved role description is on file.")
    lines.append("")
    lines.append("Related tasks:")
    if tasks:
        for task in tasks:
            lines.append(f"- {task['title']} ({task['status']}, deadline {task.get('deadline') or 'not recorded'}) [{task['id']}]")
    else:
        lines.append("- No tasks are linked to this role.")
    lines.append("")
    lines.append("The next officer should verify this draft before treating it as guidance.")
    return revise_document(
        conn,
        slug=f"handoff-{role_slug}",
        doc_type="handoff",
        title=f"Handoff draft for {role_slug}",
        body="\n".join(lines),
        status="ai_interpretation",
        rationale="Generated for officer review from approved records. Not approved by itself.",
        semester=None,
        role_slug=role_slug,
        actor=actor,
        role=role,
    )


def approve_handoff_copy(conn: sqlite3.Connection, document_id: str, *, actor: str, role: str) -> dict:
    """Approve by inserting a new version. The draft row stays an interpretation."""
    draft = one(conn, "SELECT * FROM org_documents WHERE id = ?", (document_id,))
    if draft is None:
        raise NotFound("Handoff draft not found.")
    if draft["status"] == "approved":
        raise ValidationError("That version is already approved. A new change needs a new version.")
    return revise_document(
        conn,
        slug=draft["slug"],
        doc_type=draft["doc_type"],
        title=draft["title"].replace("draft", "approved summary"),
        body=draft["body"].replace(
            "This is an AI interpretation, not approved policy.",
            "Approved handoff summary.",
        ),
        status="approved",
        rationale="An officer approved the handoff draft as a new version.",
        semester=draft.get("semester"),
        role_slug=draft.get("role_slug"),
        actor=actor,
        role=role,
    )


def structure(conn: sqlite3.Connection, role: str) -> dict:
    if not can(role, "operations") and role != "public":
        require(role, "public_docs")
    people = rows(
        conn,
        """
        SELECT p.*, t.name AS team_name, mgr.name AS reports_to_name
        FROM people p
        LEFT JOIN teams t ON t.id = p.team_id
        LEFT JOIN people mgr ON mgr.id = p.reports_to_id
        ORDER BY p.name
        """,
    )
    if role == "public":
        for person in people:
            person.pop("goals", None)
            person.pop("interests", None)
            person.pop("availability", None)
            person.pop("email", None)
    assignments = rows(
        conn,
        """
        SELECT a.*, p.name AS person_name
        FROM role_assignments a JOIN people p ON p.id = a.person_id
        ORDER BY a.semester, p.name
        """,
    ) if role != "public" else []
    return {
        "teams": rows(conn, "SELECT id, slug, name, mission FROM teams ORDER BY name"),
        "people": people,
        "assignments": assignments,
        "semesters": rows(conn, "SELECT * FROM semesters ORDER BY start_date"),
    }


def ensure_semester(conn, *, name: str, start_date: str, end_date: str, is_current: bool, actor: str, role: str) -> dict:
    require(role, "admin")
    existing = one(conn, "SELECT * FROM semesters WHERE name = ?", (name,))
    if existing:
        return existing
    semester_id = new_id("sem")
    with transaction(conn):
        if is_current:
            conn.execute("UPDATE semesters SET is_current = 0")
        conn.execute(
            """
            INSERT INTO semesters (id, name, start_date, end_date, is_current)
            VALUES (?, ?, ?, ?, ?)
            """,
            (semester_id, name, start_date, end_date, 1 if is_current else 0),
        )
        audit(
            conn, actor=actor, role=role, action="add_semester",
            entity_type="semester", entity_id=semester_id, after={"name": name},
        )
    return one(conn, "SELECT * FROM semesters WHERE id = ?", (semester_id,))


def assign_role(
    conn, *, person_id: str, role_slug: str, team_id: str | None, semester: str,
    started_on: str | None, ended_on: str | None, rationale: str | None, actor: str, role: str,
) -> dict:
    require(role, "leadership")
    existing = one(
        conn,
        """
        SELECT * FROM role_assignments
        WHERE person_id = ? AND role_slug = ? AND semester IS ?
        """,
        (person_id, role_slug, semester),
    )
    if existing:
        return existing
    assignment_id = new_id("ras")
    with transaction(conn):
        conn.execute(
            """
            INSERT INTO role_assignments (
                id, person_id, role_slug, team_id, semester, started_on, ended_on, rationale, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (assignment_id, person_id, role_slug, team_id, semester, started_on, ended_on, rationale, utcnow()),
        )
        audit(
            conn, actor=actor, role=role, action="assign_role",
            entity_type="role_assignment", entity_id=assignment_id,
            after={"role_slug": role_slug, "rationale": rationale},
        )
    return one(conn, "SELECT * FROM role_assignments WHERE id = ?", (assignment_id,))
