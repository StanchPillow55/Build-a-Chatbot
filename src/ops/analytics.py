"""Leadership visibility. Counts and records only — no score and no recommendation."""

from __future__ import annotations

import sqlite3
from datetime import date

from src.ops.db import rows
from src.ops.errors import PermissionDenied
from src.ops.permissions import can, require


def dashboard(
    conn: sqlite3.Connection,
    role: str,
    *,
    today: date | None = None,
    focus_person_id: str | None = None,
) -> dict:
    role = require(role, "operations")
    today = today or date.today()
    full = can(role, "leadership")
    people = rows(conn, "SELECT * FROM people ORDER BY name")
    if not full:
        if focus_person_id:
            people = [person for person in people if person["id"] == focus_person_id]
        else:
            people = []
    tasks = rows(
        conn,
        """
        SELECT t.*, p.name AS assignee_name, tm.name AS team_name
        FROM tasks t
        LEFT JOIN people p ON p.id = t.assignee_id
        JOIN teams tm ON tm.id = t.team_id
        """,
    )
    commitments = rows(conn, "SELECT * FROM commitments")
    attendance = rows(
        conn,
        """
        SELECT a.*, m.title AS meeting_title, m.meeting_date, m.team_id
        FROM attendance a JOIN meetings m ON m.id = a.meeting_id
        """,
    )
    meetings = rows(conn, "SELECT id, title, meeting_date, team_id FROM meetings")
    deliverables = rows(
        conn,
        """
        SELECT d.*, t.title AS task_title, t.team_id, t.assignee_id
        FROM deliverables d JOIN tasks t ON t.id = d.task_id
        """,
    )
    today_s = today.isoformat()
    workload = []
    for person in people:
        own_tasks = [task for task in tasks if task.get("assignee_id") == person["id"]]
        own_commitments = [item for item in commitments if item.get("owner_id") == person["id"]]
        entry = {
            "person_id": person["id"],
            "name": person["name"],
            "open_tasks": sum(1 for task in own_tasks if task["status"] != "complete"),
            "complete_tasks": sum(1 for task in own_tasks if task["status"] == "complete"),
            "open_commitments": sum(1 for item in own_commitments if item["status"] == "open"),
            "records": [{"type": "task", "id": task["id"], "label": task["title"]} for task in own_tasks],
        }
        if full:
            entry["availability"] = person.get("availability")
            entry["interests"] = person.get("interests")
            entry["goals"] = person.get("goals")
            entry["goals_missing"] = not person.get("goals")
        workload.append(entry)
    missed = [
        {
            "type": "task",
            "id": task["id"],
            "label": task["title"],
            "deadline": task["deadline"],
            "status": task["status"],
            "assignee": task.get("assignee_name"),
        }
        for task in tasks
        if task.get("deadline") and task["deadline"] < today_s and task["status"] != "complete"
    ]
    if not full and focus_person_id:
        missed = [item for item in missed if _task_assignee(tasks, item["id"]) == focus_person_id]
    blocked = [
        {"type": "task", "id": task["id"], "label": task["title"], "note": task.get("blocker_note")}
        for task in tasks
        if task["blocker"] and (full or task.get("assignee_id") == focus_person_id)
    ]
    completed_deliverables = [
        {"type": "deliverable", "id": item["id"], "label": item["name"], "task_id": item["task_id"]}
        for item in deliverables
        if item["status"] == "complete"
    ]
    attendance_notes = _attendance_notes(people if full else rows(conn, "SELECT * FROM people"), meetings, attendance, full, focus_person_id)
    trends = _trends(tasks)
    bottlenecks = blocked + [
        {
            "type": "commitment",
            "id": item["id"],
            "label": item["contact_name"],
            "note": "Open commitment past its due date" if item.get("due_date") and item["due_date"] < today_s else "Open commitment",
        }
        for item in commitments
        if item["status"] == "open" and item.get("due_date") and item["due_date"] < today_s
    ]
    changes = rows(
        conn,
        """
        SELECT id, slug, title, version, status, rationale, semester
        FROM org_documents
        WHERE rationale IS NOT NULL AND rationale != ''
        ORDER BY slug, version
        """,
    )
    readiness = _handoff_readiness(conn)
    missing = []
    if any(not person.get("goals") for person in people):
        missing.append("Some people have no voluntary goals recorded.")
    if not attendance:
        missing.append("No attendance has been documented.")
    all_people = rows(conn, "SELECT id, name, team_id FROM people")
    undocumented_meetings = [
        meeting["title"]
        for meeting in meetings
        if not any(row["meeting_id"] == meeting["id"] for row in attendance)
    ]
    if undocumented_meetings:
        missing.append(
            "Attendance was not documented for: " + ", ".join(undocumented_meetings) + "."
        )
    for meeting in meetings:
        named = {
            row["person_name"].lower()
            for row in attendance
            if row["meeting_id"] == meeting["id"]
        }
        if not named:
            continue
        absent_from_notes = [
            person["name"]
            for person in all_people
            if person.get("team_id") == meeting.get("team_id") and person["name"].lower() not in named
        ]
        if absent_from_notes:
            missing.append(
                f"Attendance at {meeting['title']} does not document: "
                + ", ".join(absent_from_notes)
                + ". That is missing data, not an absence."
            )
    return {
        "disclaimer": (
            "These figures are workload and record counts. "
            "There is no officer score and no recommendation about discipline or promotion."
        ),
        "missing_data": missing,
        "workload": workload,
        "missed_deadlines": missed,
        "missed_deadline_definition": "Deadline is before today and the task is not complete. Completed work is not labeled late unless a completion date after the deadline was stored.",
        "blocked": blocked,
        "completed_deliverables": completed_deliverables,
        "attendance": attendance_notes,
        "unresolved_commitments": [
            {"type": "commitment", "id": item["id"], "label": item["contact_name"], "due_date": item.get("due_date")}
            for item in commitments
            if item["status"] == "open"
        ],
        "trends": trends,
        "bottlenecks": bottlenecks,
        "expectation_changes": [
            {"type": "org_document", "id": item["id"], "label": f"{item['title']} v{item['version']}", "rationale": item["rationale"]}
            for item in changes
        ],
        "handoff_readiness": readiness,
        "collaborative": _collaborative(conn),
    }


def _task_assignee(tasks: list[dict], task_id: str) -> str | None:
    for task in tasks:
        if task["id"] == task_id:
            return task.get("assignee_id")
    return None


def _attendance_notes(people, meetings, attendance, full: bool, focus_person_id: str | None) -> list[dict]:
    notes = []
    for person in people:
        if not full and person["id"] != focus_person_id:
            continue
        documented = [
            {
                "type": "attendance",
                "id": row["id"],
                "label": f"{row['person_name']} at {row['meeting_title']}",
                "status": row["status"],
            }
            for row in attendance
            if row.get("person_id") == person["id"]
        ]
        notes.append(
            {
                "person_id": person["id"],
                "name": person["name"],
                "documented_present": len(documented),
                "records": documented,
                "missing": "No attendance rows for this person." if not documented else None,
            }
        )
    return notes


def _trends(tasks: list[dict]) -> list[dict]:
    counts: dict[str, int] = {}
    for task in tasks:
        if task["status"] != "complete":
            continue
        # Prefer an explicit deadline month only as a coarse bucket when no separate completion date exists.
        stamp = (task.get("updated_at") or "")[:7]
        if not stamp:
            continue
        counts[stamp] = counts.get(stamp, 0) + 1
    return [{"month": month, "completed_tasks": counts[month]} for month in sorted(counts)]


def _collaborative(conn) -> list[dict]:
    shared = rows(
        conn,
        """
        SELECT t.id AS task_id, t.title, p.name AS person_name, c.person_id
        FROM task_contributors c
        JOIN tasks t ON t.id = c.task_id
        JOIN people p ON p.id = c.person_id
        ORDER BY t.title, p.name
        """,
    )
    ambiguous = rows(
        conn,
        """
        SELECT id, text FROM open_questions
        WHERE lower(text) LIKE '%do not say who%'
           OR lower(text) LIKE '%notes do not say%'
        """,
    )
    return {
        "explicit_contributors": [
            {"type": "task", "id": row["task_id"], "label": f"{row['title']} — {row['person_name']}"}
            for row in shared
        ],
        "ambiguous_notes": [
            {"type": "question", "id": row["id"], "label": row["text"]}
            for row in ambiguous
        ],
    }


def _handoff_readiness(conn) -> list[dict]:
    roles = rows(
        conn,
        """
        SELECT DISTINCT role_slug FROM org_documents
        WHERE role_slug IS NOT NULL
        """,
    )
    ready = []
    for role in roles:
        slug = role["role_slug"]
        approved = rows(
            conn,
            "SELECT id, title, version FROM org_documents WHERE role_slug = ? AND status = 'approved'",
            (slug,),
        )
        drafts = rows(
            conn,
            "SELECT id FROM org_documents WHERE role_slug = ? AND status = 'ai_interpretation'",
            (slug,),
        )
        open_tasks = rows(
            conn,
            "SELECT id, title FROM tasks WHERE role_slug = ? AND status != 'complete'",
            (slug,),
        )
        ready.append(
            {
                "role_slug": slug,
                "approved_description": bool(approved),
                "approved_records": [{"type": "org_document", "id": doc["id"], "label": doc["title"]} for doc in approved],
                "unapproved_drafts": len(drafts),
                "open_tasks": [{"type": "task", "id": task["id"], "label": task["title"]} for task in open_tasks],
            }
        )
    return ready


def assert_no_score(payload: dict) -> None:
    """Used by tests. The dashboard must not grow an evaluation score."""
    banned = {"score", "rating", "promotion", "discipline", "good_officer", "bad_officer"}
    found = banned & set(_keys(payload))
    if found:
        raise PermissionDenied(f"Dashboard contained forbidden fields: {sorted(found)}")


def _keys(value) -> list[str]:
    found = []
    if isinstance(value, dict):
        for key, item in value.items():
            found.append(str(key))
            found.extend(_keys(item))
    elif isinstance(value, list):
        for item in value:
            found.extend(_keys(item))
    return found
