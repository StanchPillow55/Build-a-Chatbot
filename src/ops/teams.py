"""Teams, people, objectives, and artifact records."""

from __future__ import annotations

import sqlite3
from datetime import date

from src.ops.audit import audit
from src.ops.db import one, rows, transaction
from src.ops.errors import NotFound, ValidationError
from src.ops.permissions import require
from src.ops.tasks import list_tasks
from src.ops.util import new_id, utcnow


def list_teams(conn: sqlite3.Connection, role: str) -> list[dict]:
    require(role, "operations") if role != "public" else None
    if role == "public":
        return rows(conn, "SELECT id, slug, name, mission FROM teams ORDER BY name")
    require(role, "operations")
    return rows(conn, "SELECT * FROM teams ORDER BY name")


def ensure_team(
    conn: sqlite3.Connection,
    *,
    slug: str,
    name: str,
    mission: str,
    actor: str,
    role: str,
) -> dict:
    require(role, "admin")
    existing = one(conn, "SELECT * FROM teams WHERE slug = ?", (slug,))
    if existing:
        return existing
    team_id = new_id("team")
    now = utcnow()
    with transaction(conn):
        conn.execute(
            "INSERT INTO teams (id, slug, name, mission, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            (team_id, slug, name, mission, now, now),
        )
        audit(conn, actor=actor, role=role, action="create_team", entity_type="team", entity_id=team_id, after={"name": name})
    return one(conn, "SELECT * FROM teams WHERE id = ?", (team_id,))


def list_people(conn: sqlite3.Connection, role: str, team_id: str | None = None) -> list[dict]:
    require(role, "operations")
    if team_id:
        return rows(conn, "SELECT * FROM people WHERE team_id = ? ORDER BY name", (team_id,))
    return rows(conn, "SELECT * FROM people ORDER BY name")


def ensure_person(
    conn: sqlite3.Connection,
    *,
    name: str,
    email: str | None,
    directory_role: str | None,
    team_id: str | None,
    reports_to_id: str | None,
    availability: str | None,
    interests: str | None,
    goals: str | None,
    actor: str,
    role: str,
) -> dict:
    require(role, "admin")
    existing = one(conn, "SELECT * FROM people WHERE lower(name) = lower(?)", (name,))
    if existing:
        return existing
    if reports_to_id == "self":
        raise ValidationError("A person cannot report to themselves.")
    person_id = new_id("per")
    now = utcnow()
    with transaction(conn):
        conn.execute(
            """
            INSERT INTO people (
                id, name, email, directory_role, team_id, reports_to_id,
                availability, interests, goals, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                person_id, name, email, directory_role, team_id, reports_to_id,
                availability, interests, goals, now, now,
            ),
        )
        audit(
            conn, actor=actor, role=role, action="create_person",
            entity_type="person", entity_id=person_id, after={"name": name},
        )
    return one(conn, "SELECT * FROM people WHERE id = ?", (person_id,))


def add_objective(
    conn: sqlite3.Connection, *, team_id: str, title: str, detail: str, semester: str, actor: str, role: str
) -> dict:
    require(role, "leadership")
    existing = one(
        conn, "SELECT * FROM objectives WHERE team_id = ? AND title = ?", (team_id, title)
    )
    if existing:
        return existing
    objective_id = new_id("obj")
    with transaction(conn):
        conn.execute(
            """
            INSERT INTO objectives (id, team_id, title, detail, semester, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (objective_id, team_id, title, detail, semester, utcnow()),
        )
        audit(
            conn, actor=actor, role=role, action="add_objective",
            entity_type="objective", entity_id=objective_id, after={"title": title},
        )
    return one(conn, "SELECT * FROM objectives WHERE id = ?", (objective_id,))


def add_artifact(
    conn: sqlite3.Connection,
    *,
    team_id: str | None,
    task_id: str | None,
    kind: str,
    title: str,
    ref: str,
    note: str | None,
    actor: str,
    role: str,
) -> dict:
    require(role, "operations")
    if kind not in {"slides", "notebook", "doc", "repo", "other"}:
        raise ValidationError("Artifact kind must be slides, notebook, doc, repo, or other.")
    existing = one(conn, "SELECT * FROM artifacts WHERE ref = ?", (ref,))
    if existing:
        return existing
    artifact_id = new_id("art")
    with transaction(conn):
        conn.execute(
            """
            INSERT INTO artifacts (id, team_id, task_id, kind, title, ref, note, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (artifact_id, team_id, task_id, kind, title, ref, note, utcnow()),
        )
        audit(
            conn, actor=actor, role=role, action="add_artifact",
            entity_type="artifact", entity_id=artifact_id,
            after={"title": title, "ref": ref, "kind": kind},
            note="Recorded link only. No live document was edited.",
        )
        from src.ops.sync import enqueue_entity

        enqueue_entity(conn, "artifact", artifact_id)
    return one(conn, "SELECT * FROM artifacts WHERE id = ?", (artifact_id,))


def team_dashboard(conn: sqlite3.Connection, team_id: str, role: str, today: date | None = None) -> dict:
    require(role, "operations")
    today = today or date.today()
    team = one(conn, "SELECT * FROM teams WHERE id = ?", (team_id,))
    if team is None:
        raise NotFound("Team not found.")
    tasks = list_tasks(conn, role, team_id=team_id, sort="title", descending=False)
    today_s = today.isoformat()
    overdue = [
        task for task in tasks
        if task.get("deadline") and task["deadline"] < today_s and task["status"] != "complete"
    ]
    blocked = [task for task in tasks if task["blocker"]]
    deliverables = rows(
        conn,
        """
        SELECT d.*, t.title AS task_title, t.status AS task_status
        FROM deliverables d JOIN tasks t ON t.id = d.task_id
        WHERE t.team_id = ?
        ORDER BY d.created_at
        """,
        (team_id,),
    )
    decisions = rows(
        conn,
        "SELECT * FROM decisions WHERE team_id = ? ORDER BY created_at",
        (team_id,),
    )
    cross = rows(
        conn,
        """
        SELECT d.task_id, t.title AS task_title, t.team_id AS task_team,
               d.depends_on_task_id, other.title AS depends_on_title,
               other.team_id AS other_team, ot.name AS other_team_name, other.status AS depends_on_status
        FROM task_dependencies d
        JOIN tasks t ON t.id = d.task_id
        JOIN tasks other ON other.id = d.depends_on_task_id
        JOIN teams ot ON ot.id = other.team_id
        WHERE t.team_id = ? OR other.team_id = ?
        """,
        (team_id, team_id),
    )
    return {
        "team": team,
        "objectives": rows(conn, "SELECT * FROM objectives WHERE team_id = ? ORDER BY title", (team_id,)),
        "tasks": tasks,
        "overdue": overdue,
        "blockers": blocked,
        "deliverables": deliverables,
        "decisions": decisions,
        "dependencies": cross,
        "artifacts": rows(conn, "SELECT * FROM artifacts WHERE team_id = ? ORDER BY title", (team_id,)),
        "people": rows(conn, "SELECT id, name, directory_role, availability FROM people WHERE team_id = ? ORDER BY name", (team_id,)),
    }
