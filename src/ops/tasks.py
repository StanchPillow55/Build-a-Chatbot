"""Task inventory. Status changes are explicit and audited.

Matching only proposes candidates. It never writes a merge.
"""

from __future__ import annotations

import sqlite3

from src.ops.audit import audit
from src.ops.db import one, rows, transaction
from src.ops.errors import NotFound, ValidationError
from src.ops.permissions import assert_team_write, require
from src.ops.util import content_tokens, new_id, norm_title, utcnow

STATUSES = ("looking_for_owner", "assigned", "in_progress", "complete")
_ORDER = {name: index for index, name in enumerate(STATUSES)}
SORTS = {
    "updated_at": "t.updated_at",
    "created_at": "t.created_at",
    "deadline": "t.deadline",
    "priority": "t.priority",
    "title": "t.title",
    "status": "t.status",
}
LEXICAL_MIN = 0.34
SHARED_MIN = 2
SEMANTIC_MIN = 0.80


def list_tasks(
    conn: sqlite3.Connection,
    role: str,
    *,
    team_id: str | None = None,
    status: str | None = None,
    assignee_id: str | None = None,
    blocker: int | None = None,
    query: str | None = None,
    sort: str = "updated_at",
    descending: bool = True,
) -> list[dict]:
    require(role, "operations")
    column = SORTS.get(sort)
    if column is None:
        raise ValidationError(f"Cannot sort by '{sort}'.")
    sql = f"""
        SELECT t.*, tm.name AS team_name, tm.slug AS team_slug, p.name AS assignee_name
        FROM tasks t
        JOIN teams tm ON tm.id = t.team_id
        LEFT JOIN people p ON p.id = t.assignee_id
        WHERE 1=1
    """
    params: list = []
    if team_id:
        sql += " AND t.team_id = ?"
        params.append(team_id)
    if status:
        if status not in STATUSES:
            raise ValidationError(f"Invalid status '{status}'.")
        sql += " AND t.status = ?"
        params.append(status)
    if assignee_id:
        sql += " AND t.assignee_id = ?"
        params.append(assignee_id)
    if blocker is not None:
        sql += " AND t.blocker = ?"
        params.append(1 if blocker else 0)
    if query:
        like = f"%{query.strip().lower()}%"
        sql += " AND (lower(t.title) LIKE ? OR lower(COALESCE(t.description, '')) LIKE ? OR lower(t.id) LIKE ?)"
        params.extend([like, like, like])
    direction = "DESC" if descending else "ASC"
    if sort == "deadline":
        sql += f" ORDER BY t.deadline IS NULL, t.deadline {direction}, t.title"
    else:
        sql += f" ORDER BY {column} {direction}, t.title"
    return rows(conn, sql, tuple(params))


def get_task(conn: sqlite3.Connection, task_id: str, role: str) -> dict:
    require(role, "operations")
    row = one(
        conn,
        """
        SELECT t.*, tm.name AS team_name, p.name AS assignee_name
        FROM tasks t
        JOIN teams tm ON tm.id = t.team_id
        LEFT JOIN people p ON p.id = t.assignee_id
        WHERE t.id = ?
        """,
        (task_id,),
    )
    if row is None:
        raise NotFound("Task not found.")
    row["deliverables"] = rows(conn, "SELECT * FROM deliverables WHERE task_id = ? ORDER BY created_at", (task_id,))
    row["events"] = rows(conn, "SELECT * FROM task_events WHERE task_id = ? ORDER BY created_at, id", (task_id,))
    row["dependencies"] = rows(
        conn,
        """
        SELECT d.*, other.title AS depends_on_title, other.status AS depends_on_status
        FROM task_dependencies d
        JOIN tasks other ON other.id = d.depends_on_task_id
        WHERE d.task_id = ?
        """,
        (task_id,),
    )
    row["dependents"] = rows(
        conn,
        """
        SELECT d.*, other.title AS task_title
        FROM task_dependencies d
        JOIN tasks other ON other.id = d.task_id
        WHERE d.depends_on_task_id = ?
        """,
        (task_id,),
    )
    row["contributors"] = rows(
        conn,
        """
        SELECT c.*, p.name AS person_name
        FROM task_contributors c JOIN people p ON p.id = c.person_id
        WHERE c.task_id = ?
        """,
        (task_id,),
    )
    row["children"] = rows(conn, "SELECT id, title, status FROM tasks WHERE parent_id = ? ORDER BY title", (task_id,))
    return row


def create_task(
    conn: sqlite3.Connection,
    *,
    title: str,
    team_id: str,
    creator: str,
    role: str,
    acting_team_id: str | None,
    description: str | None = None,
    assignee_id: str | None = None,
    status: str | None = None,
    priority: str | None = None,
    start_date: str | None = None,
    deadline: str | None = None,
    parent_id: str | None = None,
    role_slug: str | None = None,
    source_meeting_id: str | None = None,
    source_proposal_id: str | None = None,
    support: str = "manual",
    blocker: bool = False,
    blocker_note: str | None = None,
    effective_on: str | None = None,
    deliverables: list[str] | None = None,
) -> dict:
    assert_team_write(role, acting_team_id or team_id, team_id)
    title = (title or "").strip()
    if not title:
        raise ValidationError("A task needs a title. Nothing was created.")
    if priority is not None and priority not in {"low", "medium", "high"}:
        raise ValidationError("Priority must be low, medium, or high.")
    if source_proposal_id:
        existing = one(conn, "SELECT id FROM tasks WHERE source_proposal_id = ?", (source_proposal_id,))
        if existing:
            return get_task(conn, existing["id"], role)
    title_key = norm_title(title)
    duplicate = one(
        conn,
        "SELECT id, title FROM tasks WHERE team_id = ? AND title_norm = ?",
        (team_id, title_key),
    )
    if duplicate:
        raise ValidationError(
            f"'{duplicate['title']}' is already an approved task on this team. "
            "Merge into it or rename. Nothing was duplicated."
        )
    desired = status or ("assigned" if assignee_id else "looking_for_owner")
    if desired not in STATUSES:
        raise ValidationError(f"Invalid status '{desired}'. Nothing was created.")
    if desired != "looking_for_owner" and not assignee_id:
        raise ValidationError("Assigned, in progress, and complete require an assignee. Nothing was created.")
    if desired == "looking_for_owner":
        assignee_id = None
    task_id = new_id("task")
    now = utcnow()
    initial = "assigned" if assignee_id else "looking_for_owner"
    with transaction(conn):
        conn.execute(
            """
            INSERT INTO tasks (
                id, title, title_norm, description, creator, assignee_id, team_id,
                parent_id, role_slug, priority, status, blocker, blocker_note,
                start_date, deadline, source_meeting_id, source_proposal_id, support,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                task_id,
                title,
                title_key,
                description,
                creator,
                assignee_id if initial != "looking_for_owner" else None,
                team_id,
                parent_id,
                role_slug,
                priority,
                initial,
                1 if blocker else 0,
                blocker_note,
                start_date,
                deadline,
                source_meeting_id,
                source_proposal_id,
                support,
                now,
                now,
            ),
        )
        _event(
            conn,
            task_id,
            "create",
            None,
            initial,
            actor=creator,
            note="Approved task created.",
            effective_on=effective_on,
        )
        audit(
            conn,
            actor=creator,
            role=role,
            action="create_task",
            entity_type="task",
            entity_id=task_id,
            after={"title": title, "status": initial, "support": support},
        )
        for name in deliverables or []:
            if name and name.strip():
                add_deliverable(conn, task_id, name.strip(), actor=creator, role=role, acting_team_id=acting_team_id or team_id)
        from src.ops.sync import enqueue_entity

        enqueue_entity(conn, "task", task_id)
    if desired != initial:
        advance_status(
            conn,
            task_id,
            desired,
            actor=creator,
            role=role,
            acting_team_id=acting_team_id or team_id,
            assignee_id=assignee_id,
            effective_on=effective_on,
            walk=True,
        )
    return get_task(conn, task_id, role)


def update_task(
    conn: sqlite3.Connection,
    task_id: str,
    *,
    actor: str,
    role: str,
    acting_team_id: str | None,
    fields: dict,
    effective_on: str | None = None,
) -> dict:
    task = get_task(conn, task_id, role)
    assert_team_write(role, acting_team_id, task["team_id"])
    allowed = {
        "title",
        "description",
        "priority",
        "deadline",
        "start_date",
        "blocker",
        "blocker_note",
        "role_slug",
        "parent_id",
        "assignee_id",
    }
    unknown = set(fields) - allowed - {"status"}
    if unknown:
        raise ValidationError(f"Cannot edit {', '.join(sorted(unknown))}.")
    if "priority" in fields and fields["priority"] not in {None, "low", "medium", "high"}:
        raise ValidationError("Priority must be low, medium, or high.")
    if "start_date" in fields and fields["start_date"] == "":
        fields["start_date"] = None
    before = {key: task.get(key) for key in allowed}
    sql_fields = dict(fields)
    if task["status"] == "looking_for_owner" and sql_fields.get("assignee_id"):
        # The assignee is applied together with the move to Assigned.
        if sql_fields.get("status", "looking_for_owner") == "looking_for_owner":
            raise ValidationError(
                "Set the status to Assigned when you choose an owner. Nothing was saved."
            )
        sql_fields.pop("assignee_id")
    assignments = []
    values = []
    for key in allowed:
        if key not in sql_fields:
            continue
        value = sql_fields[key]
        if key == "blocker":
            value = 1 if value else 0
        if key == "title":
            value = (value or "").strip()
            if not value:
                raise ValidationError("A task needs a title.")
            assignments.append("title_norm = ?")
            values.append(norm_title(value))
        assignments.append(f"{key} = ?")
        values.append(value)
    if not assignments and "status" not in fields:
        return task
    with transaction(conn):
        if assignments:
            assignments.append("updated_at = ?")
            values.append(utcnow())
            values.append(task_id)
            try:
                conn.execute(f"UPDATE tasks SET {', '.join(assignments)} WHERE id = ?", values)
            except sqlite3.IntegrityError as exc:
                raise ValidationError(
                    "That change breaks a task rule (duplicate title or missing assignee). Nothing was saved."
                ) from exc
            after = one(conn, "SELECT * FROM tasks WHERE id = ?", (task_id,))
            for key in allowed:
                if key in fields and before.get(key) != after.get(key):
                    _event(
                        conn,
                        task_id,
                        key,
                        _as_text(before.get(key)),
                        _as_text(after.get(key)),
                        actor=actor,
                        effective_on=effective_on,
                    )
            audit(
                conn,
                actor=actor,
                role=role,
                action="update_task",
                entity_type="task",
                entity_id=task_id,
                before=before,
                after={key: fields[key] for key in fields if key in allowed},
            )
            from src.ops.sync import enqueue_entity

            enqueue_entity(conn, "task", task_id)
    if "status" in fields and fields["status"] != task["status"]:
        advance_status(
            conn,
            task_id,
            fields["status"],
            actor=actor,
            role=role,
            acting_team_id=acting_team_id,
            assignee_id=fields.get("assignee_id", task["assignee_id"]),
            effective_on=effective_on,
        )
    return get_task(conn, task_id, role)


def advance_status(
    conn: sqlite3.Connection,
    task_id: str,
    target: str,
    *,
    actor: str,
    role: str,
    acting_team_id: str | None,
    assignee_id: str | None = None,
    effective_on: str | None = None,
    walk: bool = False,
) -> dict:
    if target not in STATUSES:
        raise ValidationError(
            f"Invalid status '{target}'. Use one of: {', '.join(STATUSES)}. Nothing was changed."
        )
    current = one(conn, "SELECT status FROM tasks WHERE id = ?", (task_id,))
    if current is None:
        raise NotFound("Task not found.")
    distance = abs(_ORDER[target] - _ORDER[current["status"]])
    if distance > 1 and not walk:
        raise ValidationError(
            f"Cannot move from {current['status']} to {target} in one step. Nothing was changed."
        )
    guard = 0
    while guard < 4:
        guard += 1
        task = one(conn, "SELECT * FROM tasks WHERE id = ?", (task_id,))
        if task is None:
            raise NotFound("Task not found.")
        assert_team_write(role, acting_team_id, task["team_id"])
        if task["status"] == target:
            return get_task(conn, task_id, role)
        step = _next_step(task["status"], target)
        next_assignee = assignee_id or task["assignee_id"]
        if step == "looking_for_owner":
            next_assignee = None
        elif not next_assignee:
            raise ValidationError(
                "Assigned, in progress, and complete require an assignee. Nothing was changed."
            )
        with transaction(conn):
            before = task["status"]
            try:
                conn.execute(
                    "UPDATE tasks SET status = ?, assignee_id = ?, updated_at = ? WHERE id = ?",
                    (step, next_assignee, utcnow(), task_id),
                )
            except sqlite3.IntegrityError as exc:
                raise ValidationError(
                    "That status change breaks the assignee rule. Nothing was changed."
                ) from exc
            _event(
                conn,
                task_id,
                "status",
                before,
                step,
                actor=actor,
                effective_on=effective_on,
            )
            audit(
                conn,
                actor=actor,
                role=role,
                action="task_status",
                entity_type="task",
                entity_id=task_id,
                before={"status": before},
                after={"status": step, "assignee_id": next_assignee},
            )
            if step == "complete":
                conn.execute(
                    """
                    UPDATE deliverables
                    SET status = 'complete', completed_at = COALESCE(completed_at, ?)
                    WHERE task_id = ? AND status != 'complete'
                    """,
                    (effective_on or utcnow(), task_id),
                )
            from src.ops.sync import enqueue_entity

            enqueue_entity(conn, "task", task_id)
    raise ValidationError("Status could not be applied. Nothing further was changed.")


def add_deliverable(
    conn: sqlite3.Connection,
    task_id: str,
    name: str,
    *,
    actor: str,
    role: str,
    acting_team_id: str | None,
    ref: str | None = None,
) -> str:
    task = one(conn, "SELECT team_id FROM tasks WHERE id = ?", (task_id,))
    if task is None:
        raise NotFound("Task not found.")
    assert_team_write(role, acting_team_id, task["team_id"])
    existing = one(
        conn,
        "SELECT id FROM deliverables WHERE task_id = ? AND lower(name) = lower(?)",
        (task_id, name),
    )
    if existing:
        return existing["id"]
    deliverable_id = new_id("del")
    with transaction(conn):
        conn.execute(
            """
            INSERT INTO deliverables (id, task_id, name, ref, status, created_at)
            VALUES (?, ?, ?, ?, 'open', ?)
            """,
            (deliverable_id, task_id, name, ref, utcnow()),
        )
        audit(
            conn,
            actor=actor,
            role=role,
            action="add_deliverable",
            entity_type="deliverable",
            entity_id=deliverable_id,
            after={"task_id": task_id, "name": name, "ref": ref},
        )
    return deliverable_id


def add_dependency(
    conn: sqlite3.Connection,
    task_id: str,
    depends_on_task_id: str,
    *,
    actor: str,
    role: str,
    acting_team_id: str | None,
) -> str | None:
    if task_id == depends_on_task_id:
        raise ValidationError("A task cannot depend on itself. Nothing was linked.")
    task = one(conn, "SELECT * FROM tasks WHERE id = ?", (task_id,))
    other = one(conn, "SELECT * FROM tasks WHERE id = ?", (depends_on_task_id,))
    if task is None or other is None:
        raise NotFound("Both tasks must exist before a dependency is recorded.")
    assert_team_write(role, acting_team_id, task["team_id"])
    if _cycle(conn, task_id, depends_on_task_id):
        raise ValidationError("That dependency would create a cycle. Nothing was linked.")
    existing = one(
        conn,
        "SELECT id FROM task_dependencies WHERE task_id = ? AND depends_on_task_id = ?",
        (task_id, depends_on_task_id),
    )
    if existing:
        return existing["id"]
    dep_id = new_id("dep")
    with transaction(conn):
        conn.execute(
            """
            INSERT INTO task_dependencies (id, task_id, depends_on_task_id, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (dep_id, task_id, depends_on_task_id, utcnow()),
        )
        audit(
            conn,
            actor=actor,
            role=role,
            action="add_dependency",
            entity_type="task",
            entity_id=task_id,
            after={"depends_on_task_id": depends_on_task_id},
        )
    return dep_id


def add_contributor(
    conn: sqlite3.Connection,
    task_id: str,
    person_id: str,
    *,
    actor: str,
    role: str,
    acting_team_id: str | None,
) -> str | None:
    task = one(conn, "SELECT team_id FROM tasks WHERE id = ?", (task_id,))
    if task is None:
        raise NotFound("Task not found.")
    assert_team_write(role, acting_team_id, task["team_id"])
    existing = one(
        conn,
        "SELECT id FROM task_contributors WHERE task_id = ? AND person_id = ?",
        (task_id, person_id),
    )
    if existing:
        return existing["id"]
    contributor_id = new_id("ctr")
    with transaction(conn):
        conn.execute(
            "INSERT INTO task_contributors (id, task_id, person_id, created_at) VALUES (?, ?, ?, ?)",
            (contributor_id, task_id, person_id, utcnow()),
        )
        audit(
            conn,
            actor=actor,
            role=role,
            action="add_contributor",
            entity_type="task",
            entity_id=task_id,
            after={"person_id": person_id},
            note="Explicit contributor link, not an inference.",
        )
    return contributor_id


def propose_matches(
    conn: sqlite3.Connection,
    text: str,
    *,
    role: str,
    team_id: str | None = None,
    embedder=None,
) -> dict:
    """Return candidate tasks. This function does not write."""
    require(role, "operations")
    query_tokens = content_tokens(text)
    candidates = []
    tasks = list_tasks(conn, role, team_id=None)
    vectors = None
    if embedder is not None and tasks:
        blobs = [f"{task['title']}\n{task.get('description') or ''}" for task in tasks]
        vectors = embedder(blobs)
        query_vector = embedder([text])[0]
    else:
        query_vector = None
    for index, task in enumerate(tasks):
        blob = f"{task['title']} {task.get('description') or ''}"
        shared = sorted(set(query_tokens) & set(content_tokens(blob)))
        lexical = _jaccard(query_tokens, content_tokens(blob))
        title_tokens = set(content_tokens(task["title"]))
        if title_tokens and title_tokens <= set(query_tokens):
            lexical = max(lexical, 0.75)
        semantic = None
        reasons = []
        if vectors is not None and query_vector is not None:
            semantic = _cosine(query_vector, vectors[index])
        include = False
        if len(shared) >= SHARED_MIN and lexical >= LEXICAL_MIN:
            include = True
            reasons.append("lexical")
        if semantic is not None and semantic >= SEMANTIC_MIN and len(shared) >= 1:
            include = True
            reasons.append("semantic")
        if team_id and task["team_id"] != team_id and "lexical" in reasons and lexical < 0.8:
            # Cross-team lexical hits stay visible when the overlap is strong.
            pass
        if include:
            candidates.append(
                {
                    "task_id": task["id"],
                    "title": task["title"],
                    "team_id": task["team_id"],
                    "team_name": task["team_name"],
                    "status": task["status"],
                    "lexical": round(lexical, 4),
                    "semantic": None if semantic is None else round(semantic, 4),
                    "shared": shared,
                    "reasons": reasons,
                }
            )
    candidates.sort(key=lambda item: (item["lexical"], item["semantic"] or 0), reverse=True)
    ambiguous = False
    if len(candidates) >= 2:
        gap = candidates[0]["lexical"] - candidates[1]["lexical"]
        if gap < 0.12:
            ambiguous = True
    return {"candidates": candidates, "ambiguous": ambiguous}


def timeline_items(tasks: list[dict]) -> dict:
    """Dates that were stored. Missing starts stay missing."""
    dated = []
    undated = []
    for task in tasks:
        if task.get("start_date") or task.get("deadline"):
            dated.append(
                {
                    "id": task["id"],
                    "title": task["title"],
                    "start_date": task.get("start_date"),
                    "deadline": task.get("deadline"),
                    "status": task.get("status"),
                }
            )
        else:
            undated.append({"id": task["id"], "title": task["title"]})
    return {"dated": dated, "undated": undated, "invented_start": False}


def find_person_by_name(conn: sqlite3.Connection, name: str | None) -> dict | None:
    if not name:
        return None
    found = rows(conn, "SELECT * FROM people WHERE lower(name) = lower(?)", (name.strip(),))
    if len(found) == 1:
        return found[0]
    return None


def find_task_by_title(conn: sqlite3.Connection, team_id: str | None, title: str) -> list[dict]:
    key = norm_title(title)
    if team_id:
        return rows(
            conn,
            "SELECT * FROM tasks WHERE title_norm = ? AND team_id = ?",
            (key, team_id),
        )
    return rows(conn, "SELECT * FROM tasks WHERE title_norm = ?", (key,))


def _next_step(current: str, target: str) -> str:
    if current not in _ORDER or target not in _ORDER:
        raise ValidationError(f"Invalid status '{target}'. Nothing was changed.")
    delta = _ORDER[target] - _ORDER[current]
    if delta == 0:
        return current
    if abs(delta) != 1 and abs(delta) > 1:
        # Walk one legal step toward the target. The caller loops.
        if delta > 1:
            return STATUSES[_ORDER[current] + 1]
        return STATUSES[_ORDER[current] - 1]
    if abs(delta) == 1:
        return target
    raise ValidationError(f"Cannot move from {current} to {target}. Nothing was changed.")


def _cycle(conn: sqlite3.Connection, task_id: str, depends_on: str) -> bool:
    """True if depends_on already depends (transitively) on task_id."""
    seen = set()
    stack = [depends_on]
    while stack:
        current = stack.pop()
        if current == task_id:
            return True
        if current in seen:
            continue
        seen.add(current)
        for row in conn.execute(
            "SELECT depends_on_task_id FROM task_dependencies WHERE task_id = ?",
            (current,),
        ):
            stack.append(row["depends_on_task_id"])
    return False


def _event(
    conn,
    task_id: str,
    event_type: str,
    from_value,
    to_value,
    *,
    actor: str,
    note: str | None = None,
    evidence_id: str | None = None,
    effective_on: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO task_events (
            id, task_id, event_type, from_value, to_value, note, actor,
            evidence_id, effective_on, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            new_id("tev"),
            task_id,
            event_type,
            from_value,
            to_value,
            note,
            actor,
            evidence_id,
            effective_on,
            utcnow(),
        ),
    )


def _jaccard(left: list[str], right: list[str]) -> float:
    a, b = set(left), set(right)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _cosine(left: list[float], right: list[float]) -> float:
    dot = sum(x * y for x, y in zip(left, right))
    na = sum(x * x for x in left) ** 0.5
    nb = sum(y * y for y in right) ** 0.5
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def _as_text(value) -> str | None:
    if value is None:
        return None
    return str(value)
