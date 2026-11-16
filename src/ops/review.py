"""Human review. Authoritative rows change only through these functions."""

from __future__ import annotations

import sqlite3

from src.ops.audit import audit
from src.ops.commitments import create_commitment
from src.ops.db import one, transaction
from src.ops.errors import NotFound, ValidationError
from src.ops.extract import flags_of, payload_of, require_quote_valid
from src.ops.permissions import assert_team_write, require
from src.ops.tasks import (
    add_contributor,
    add_deliverable,
    add_dependency,
    advance_status,
    create_task,
    find_person_by_name,
    find_task_by_title,
    get_task,
    update_task,
)
from src.ops.util import dumps, new_id, utcnow

_BLOCKING = {
    "unsupported_quote",
    "bad_owner_attribution",
    "bad_deadline_attribution",
    "bad_status_attribution",
    "unsupported_participant",
    "unsupported_status",
}


def approve_proposal(
    conn: sqlite3.Connection,
    proposal_id: str,
    *,
    actor: str,
    role: str,
    acting_team_id: str | None,
    confirm_target: bool = False,
    target_task_id: str | None = None,
    accept_inferred: bool = False,
) -> dict:
    proposal = _load(conn, proposal_id, role)
    if proposal["status"] in {"approved", "merged"} and proposal.get("applied_entity_id"):
        return {
            "already": True,
            "entity_type": proposal.get("applied_entity_type"),
            "entity_id": proposal.get("applied_entity_id"),
            "proposal_id": proposal_id,
        }
    if proposal["status"] in {"rejected", "split"}:
        raise ValidationError(
            f"This proposal is {proposal['status']}. Nothing was approved."
        )
    _guard_flags(proposal, accept_inferred=accept_inferred)
    require_quote_valid(conn, proposal)
    meeting = _meeting(conn, proposal["meeting_id"])
    team_id = meeting["team_id"] if meeting else acting_team_id
    if team_id:
        assert_team_write(role, acting_team_id or team_id, team_id)
    effective = meeting.get("meeting_date") if meeting else None
    kind = proposal["kind"]
    payload = payload_of(proposal)

    if kind == "task_update" or (kind == "task_create" and target_task_id):
        if not confirm_target or not target_task_id:
            raise ValidationError(
                "Choose the task this matches and confirm it. Nothing was merged automatically."
            )
        entity_id = _apply_update(
            conn,
            proposal,
            payload,
            target_task_id,
            actor=actor,
            role=role,
            acting_team_id=acting_team_id,
            effective_on=effective,
        )
        status = "merged" if kind == "task_create" else "approved"
        _finish(conn, proposal, status, "task", entity_id, actor, role, "Reviewed match applied.")
        return {"already": False, "entity_type": "task", "entity_id": entity_id, "proposal_id": proposal_id}

    if kind == "task_create":
        entity_id = _apply_create(
            conn, proposal, payload, team_id, actor, role, acting_team_id, effective
        )
        _finish(conn, proposal, "approved", "task", entity_id, actor, role, "New task approved.")
        return {"already": False, "entity_type": "task", "entity_id": entity_id, "proposal_id": proposal_id}

    if kind == "decision":
        entity_id = _apply_decision(conn, proposal, payload, meeting, actor, role)
        _finish(conn, proposal, "approved", "decision", entity_id, actor, role, "Decision approved.")
        return {"already": False, "entity_type": "decision", "entity_id": entity_id, "proposal_id": proposal_id}

    if kind == "question":
        entity_id = _apply_question(conn, proposal, payload, meeting, actor, role)
        _finish(conn, proposal, "approved", "question", entity_id, actor, role, "Question approved.")
        return {"already": False, "entity_type": "question", "entity_id": entity_id, "proposal_id": proposal_id}

    if kind == "attendance":
        entity_id = _apply_attendance(conn, proposal, payload, meeting, actor, role)
        _finish(conn, proposal, "approved", "attendance", entity_id, actor, role, "Attendance approved.")
        return {"already": False, "entity_type": "attendance", "entity_id": entity_id, "proposal_id": proposal_id}

    if kind in {"commitment", "follow_up"}:
        entity_id = _apply_commitment(
            conn, proposal, payload, meeting, actor, role, acting_team_id, team_id
        )
        _finish(conn, proposal, "approved", "commitment", entity_id, actor, role, "Commitment approved.")
        return {
            "already": False,
            "entity_type": "commitment",
            "entity_id": entity_id,
            "proposal_id": proposal_id,
        }

    raise ValidationError(f"Cannot approve a '{kind}' proposal. Nothing was changed.")


def approve_clean_proposals(
    conn: sqlite3.Connection,
    meeting_id: str,
    *,
    actor: str,
    role: str,
    acting_team_id: str | None,
) -> dict:
    """Approve source-supported items that do not need a task match.

    Task updates are skipped on purpose. The caller still reviews those.
    """
    require(role, "operations")
    pending = conn.execute(
        """
        SELECT * FROM proposals
        WHERE meeting_id = ? AND status IN ('pending', 'needs_review')
        ORDER BY created_at, id
        """,
        (meeting_id,),
    ).fetchall()
    approved = []
    skipped = []
    for row in pending:
        proposal = dict(row)
        if proposal["kind"] == "task_update":
            skipped.append({"id": proposal["id"], "reason": "needs a confirmed task match"})
            continue
        flags = set(flags_of(proposal))
        if flags & _BLOCKING or "relative_date_needs_review" in flags:
            skipped.append({"id": proposal["id"], "reason": "needs review"})
            continue
        if proposal["support"] not in {"source_supported", "manual"}:
            skipped.append({"id": proposal["id"], "reason": proposal["support"]})
            continue
        result = approve_proposal(
            conn,
            proposal["id"],
            actor=actor,
            role=role,
            acting_team_id=acting_team_id,
        )
        approved.append(result)
    return {"approved": approved, "skipped": skipped}


def edit_proposal(
    conn: sqlite3.Connection,
    proposal_id: str,
    updates: dict,
    *,
    actor: str,
    role: str,
    acting_team_id: str | None,
    attest_manual: bool,
    quote: str | None = None,
) -> dict:
    proposal = _load(conn, proposal_id, role)
    if proposal["status"] in {"approved", "merged", "rejected", "split"}:
        raise ValidationError("This proposal is closed. Nothing was edited.")
    meeting = _meeting(conn, proposal["meeting_id"])
    if meeting and meeting.get("team_id"):
        assert_team_write(role, acting_team_id or meeting["team_id"], meeting["team_id"])
    if not attest_manual:
        raise ValidationError(
            "Editing a proposal is a manual review. Check that you are attesting the edit. "
            "Nothing was saved."
        )
    payload = payload_of(proposal)
    before = {"payload": payload, "support": proposal["support"], "quote": proposal.get("quote")}
    for key, value in updates.items():
        payload[key] = value
    new_quote = quote if quote is not None else (proposal.get("quote") or "")
    with transaction(conn):
        conn.execute(
            """
            UPDATE proposals
            SET payload_json = ?, support = 'manual', flags_json = '[]', status = 'pending'
            WHERE id = ?
            """,
            (dumps(payload), proposal_id),
        )
        if proposal.get("evidence_id"):
            conn.execute(
                """
                UPDATE evidence
                SET quote = ?, valid = 1, support = 'manual', start_offset = NULL, end_offset = NULL
                WHERE id = ?
                """,
                (new_quote, proposal["evidence_id"]),
            )
        audit(
            conn,
            actor=actor,
            role=role,
            action="edit_proposal",
            entity_type="proposal",
            entity_id=proposal_id,
            before=before,
            after={"payload": payload, "support": "manual", "quote": new_quote},
            note="Reviewer attestation. Support is manual.",
        )
    return _load(conn, proposal_id, role)


def reject_proposal(
    conn: sqlite3.Connection,
    proposal_id: str,
    *,
    actor: str,
    role: str,
    acting_team_id: str | None,
    confirmed: bool,
    note: str | None = None,
) -> dict:
    if not confirmed:
        raise ValidationError("Rejection needs confirmation. Nothing was changed.")
    proposal = _load(conn, proposal_id, role)
    if proposal["status"] in {"approved", "merged"}:
        raise ValidationError("An approved record is not rejected from here. Nothing was changed.")
    meeting = _meeting(conn, proposal["meeting_id"])
    if meeting and meeting.get("team_id"):
        assert_team_write(role, acting_team_id or meeting["team_id"], meeting["team_id"])
    with transaction(conn):
        conn.execute(
            """
            UPDATE proposals
            SET status = 'rejected', reviewer = ?, reviewer_role = ?, reviewed_at = ?, review_note = ?
            WHERE id = ?
            """,
            (actor, role, utcnow(), note, proposal_id),
        )
        audit(
            conn,
            actor=actor,
            role=role,
            action="reject_proposal",
            entity_type="proposal",
            entity_id=proposal_id,
            before={"status": proposal["status"]},
            after={"status": "rejected"},
            note=note,
        )
    return _load(conn, proposal_id, role)


def retarget_proposal(
    conn: sqlite3.Connection,
    proposal_id: str,
    target_task_id: str,
    *,
    actor: str,
    role: str,
    acting_team_id: str | None,
) -> dict:
    proposal = _load(conn, proposal_id, role)
    if proposal["status"] not in {"pending", "needs_review"}:
        raise ValidationError("Only an open proposal can be retargeted.")
    task = get_task(conn, target_task_id, role)
    assert_team_write(role, acting_team_id, task["team_id"])
    with transaction(conn):
        conn.execute(
            "UPDATE proposals SET target_task_id = ? WHERE id = ?",
            (target_task_id, proposal_id),
        )
        audit(
            conn,
            actor=actor,
            role=role,
            action="retarget_proposal",
            entity_type="proposal",
            entity_id=proposal_id,
            before={"target_task_id": proposal.get("target_task_id")},
            after={"target_task_id": target_task_id},
        )
    return _load(conn, proposal_id, role)


def split_proposal(
    conn: sqlite3.Connection,
    proposal_id: str,
    titles: list[str],
    *,
    actor: str,
    role: str,
    acting_team_id: str | None,
) -> dict:
    proposal = _load(conn, proposal_id, role)
    if proposal["kind"] != "task_create":
        raise ValidationError("Only a new-task proposal can be split.")
    if proposal["status"] not in {"pending", "needs_review"}:
        raise ValidationError("This proposal is closed. Nothing was split.")
    clean = [title.strip() for title in titles if title and title.strip()]
    if len(clean) < 2:
        raise ValidationError("A split needs two titles. Nothing was created.")
    meeting = _meeting(conn, proposal["meeting_id"])
    team_id = meeting["team_id"]
    assert_team_write(role, acting_team_id or team_id, team_id)
    created = []
    for title in clean:
        task = create_task(
            conn,
            title=title,
            team_id=team_id,
            creator=actor,
            role=role,
            acting_team_id=acting_team_id or team_id,
            description=f"Split from proposal {proposal_id}.",
            support="manual",
            source_meeting_id=proposal.get("meeting_id"),
            effective_on=meeting.get("meeting_date"),
        )
        created.append(task["id"])
    with transaction(conn):
        conn.execute(
            """
            UPDATE proposals
            SET status = 'split', reviewer = ?, reviewer_role = ?, reviewed_at = ?,
                applied_entity_type = 'task', applied_entity_id = ?
            WHERE id = ?
            """,
            (actor, role, utcnow(), created[0], proposal_id),
        )
        audit(
            conn,
            actor=actor,
            role=role,
            action="split_proposal",
            entity_type="proposal",
            entity_id=proposal_id,
            after={"task_ids": created},
            note="Split by a reviewer into manual tasks.",
        )
    return {"proposal_id": proposal_id, "task_ids": created}


def _apply_create(conn, proposal, payload, team_id, actor, role, acting_team_id, effective) -> str:
    owner = find_person_by_name(conn, payload.get("owner"))
    if payload.get("owner") and owner is None:
        raise ValidationError(
            f"No directory person matches '{payload.get('owner')}'. "
            "Add them or edit the proposal. Nothing was approved."
        )
    assignee = owner["id"] if owner else None
    status = payload.get("status")
    if assignee and not status:
        status = "assigned"
    if not assignee:
        status = "looking_for_owner"
    parent_id = None
    if payload.get("parent"):
        matches = find_task_by_title(conn, team_id, payload["parent"])
        if len(matches) == 1:
            parent_id = matches[0]["id"]
        elif len(matches) > 1:
            raise ValidationError("The parent title matches more than one task. Nothing was approved.")
    task = create_task(
        conn,
        title=payload.get("title") or "Untitled task",
        team_id=team_id,
        creator=actor,
        role=role,
        acting_team_id=acting_team_id or team_id,
        description=payload.get("description"),
        assignee_id=assignee,
        status=status,
        start_date=payload.get("start_date"),
        deadline=payload.get("deadline"),
        parent_id=parent_id,
        source_meeting_id=proposal.get("meeting_id"),
        source_proposal_id=proposal["id"],
        support=proposal["support"],
        blocker=bool(payload.get("blocker")),
        blocker_note=payload.get("blocker_note"),
        effective_on=effective,
        deliverables=payload.get("deliverables") or [],
    )
    _link_extras(conn, task["id"], payload, actor, role, acting_team_id or team_id, team_id)
    return task["id"]


def _apply_update(conn, proposal, payload, target_task_id, *, actor, role, acting_team_id, effective_on) -> str:
    task = get_task(conn, target_task_id, role)
    fields = {}
    if payload.get("deadline"):
        fields["deadline"] = payload["deadline"]
    if payload.get("start_date"):
        fields["start_date"] = payload["start_date"]
    if payload.get("blocker") is not None:
        fields["blocker"] = bool(payload.get("blocker"))
        fields["blocker_note"] = payload.get("blocker_note")
    owner = find_person_by_name(conn, payload.get("owner"))
    if payload.get("owner") and owner is None:
        raise ValidationError(
            f"No directory person matches '{payload.get('owner')}'. Nothing was changed."
        )
    if owner and task["status"] != "looking_for_owner":
        fields["assignee_id"] = owner["id"]
    if payload.get("description") and not task.get("description"):
        fields["description"] = payload["description"]
    if fields:
        update_task(
            conn,
            task["id"],
            actor=actor,
            role=role,
            acting_team_id=acting_team_id,
            fields=fields,
            effective_on=effective_on,
        )
    if payload.get("progress"):
        with transaction(conn):
            conn.execute(
                """
                INSERT INTO task_events (
                    id, task_id, event_type, from_value, to_value, note, actor,
                    evidence_id, effective_on, created_at
                ) VALUES (?, ?, 'progress', NULL, NULL, ?, ?, ?, ?, ?)
                """,
                (
                    new_id("tev"),
                    task["id"],
                    payload["progress"],
                    actor,
                    proposal.get("evidence_id"),
                    effective_on,
                    utcnow(),
                ),
            )
            audit(
                conn,
                actor=actor,
                role=role,
                action="task_progress",
                entity_type="task",
                entity_id=task["id"],
                after={"progress": payload["progress"]},
            )
    if payload.get("status"):
        advance_status(
            conn,
            task["id"],
            payload["status"],
            actor=actor,
            role=role,
            acting_team_id=acting_team_id,
            assignee_id=owner["id"] if owner else task.get("assignee_id"),
            effective_on=effective_on,
            walk=True,
        )
    elif owner and task["status"] == "looking_for_owner":
        advance_status(
            conn,
            task["id"],
            "assigned",
            actor=actor,
            role=role,
            acting_team_id=acting_team_id,
            assignee_id=owner["id"],
            effective_on=effective_on,
            walk=True,
        )
    _link_extras(conn, task["id"], payload, actor, role, acting_team_id, task["team_id"])
    _bind_evidence(conn, proposal, "task", task["id"])
    return task["id"]


def _link_extras(conn, task_id, payload, actor, role, acting_team_id, team_id) -> None:
    for name in payload.get("deliverables") or []:
        add_deliverable(
            conn, task_id, name, actor=actor, role=role, acting_team_id=acting_team_id
        )
    for name in payload.get("contributors") or []:
        person = find_person_by_name(conn, name)
        if person is None:
            raise ValidationError(
                f"Contributor '{name}' is not in the directory. Nothing else was linked for that name."
            )
        add_contributor(
            conn, task_id, person["id"], actor=actor, role=role, acting_team_id=acting_team_id
        )
    if payload.get("depends_on"):
        matches = find_task_by_title(conn, None, payload["depends_on"])
        if len(matches) == 1:
            add_dependency(
                conn,
                task_id,
                matches[0]["id"],
                actor=actor,
                role=role,
                acting_team_id=acting_team_id,
            )
        elif len(matches) > 1:
            raise ValidationError(
                "The dependency title matches more than one task. Link it manually. "
                "The rest of a multi-match dependency was not guessed."
            )


def _apply_decision(conn, proposal, payload, meeting, actor, role) -> str:
    existing = one(conn, "SELECT id FROM decisions WHERE proposal_id = ?", (proposal["id"],))
    if existing:
        return existing["id"]
    decision_id = new_id("dec")
    text = (payload.get("text") or "").strip()
    if not text:
        raise ValidationError("The decision text is empty. Nothing was approved.")
    with transaction(conn):
        conn.execute(
            """
            INSERT INTO decisions (
                id, meeting_id, team_id, text, rationale, support, evidence_id,
                proposal_id, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                decision_id,
                proposal.get("meeting_id"),
                meeting.get("team_id") if meeting else None,
                text,
                payload.get("rationale"),
                proposal["support"],
                proposal.get("evidence_id"),
                proposal["id"],
                utcnow(),
            ),
        )
        _bind_evidence(conn, proposal, "decision", decision_id)
        audit(
            conn,
            actor=actor,
            role=role,
            action="approve_decision",
            entity_type="decision",
            entity_id=decision_id,
            after={"text": text, "rationale": payload.get("rationale")},
        )
        from src.ops.sync import enqueue_entity

        enqueue_entity(conn, "decision", decision_id)
    return decision_id


def _apply_question(conn, proposal, payload, meeting, actor, role) -> str:
    existing = one(conn, "SELECT id FROM open_questions WHERE proposal_id = ?", (proposal["id"],))
    if existing:
        return existing["id"]
    question_id = new_id("qst")
    text = (payload.get("text") or "").strip()
    if not text:
        raise ValidationError("The question is empty. Nothing was approved.")
    with transaction(conn):
        conn.execute(
            """
            INSERT INTO open_questions (
                id, meeting_id, team_id, text, status, evidence_id, proposal_id, created_at
            ) VALUES (?, ?, ?, ?, 'open', ?, ?, ?)
            """,
            (
                question_id,
                proposal.get("meeting_id"),
                meeting.get("team_id") if meeting else None,
                text,
                proposal.get("evidence_id"),
                proposal["id"],
                utcnow(),
            ),
        )
        _bind_evidence(conn, proposal, "question", question_id)
        audit(
            conn,
            actor=actor,
            role=role,
            action="approve_question",
            entity_type="question",
            entity_id=question_id,
            after={"text": text},
        )
    return question_id


def _apply_attendance(conn, proposal, payload, meeting, actor, role) -> str:
    name = (payload.get("name") or "").strip()
    if not name:
        raise ValidationError("Attendance needs an explicit name. Nothing was approved.")
    if meeting is None:
        raise ValidationError("Attendance has no meeting. Nothing was approved.")
    existing = one(
        conn,
        "SELECT id FROM attendance WHERE meeting_id = ? AND lower(person_name) = lower(?)",
        (meeting["id"], name),
    )
    if existing:
        return existing["id"]
    person = find_person_by_name(conn, name)
    attendance_id = new_id("att")
    with transaction(conn):
        conn.execute(
            """
            INSERT INTO attendance (
                id, meeting_id, person_id, person_name, status, evidence_id, created_at
            ) VALUES (?, ?, ?, ?, 'present', ?, ?)
            """,
            (
                attendance_id,
                meeting["id"],
                person["id"] if person else None,
                name,
                proposal.get("evidence_id"),
                utcnow(),
            ),
        )
        _bind_evidence(conn, proposal, "attendance", attendance_id)
        audit(
            conn,
            actor=actor,
            role=role,
            action="approve_attendance",
            entity_type="attendance",
            entity_id=attendance_id,
            after={"person_name": name, "status": "present"},
            note="Recorded only because the name is explicit in the notes.",
        )
    return attendance_id


def _apply_commitment(conn, proposal, payload, meeting, actor, role, acting_team_id, team_id) -> str:
    contact = payload.get("contact") or payload.get("text")
    if not contact:
        raise ValidationError("A commitment needs a contact or an explicit follow-up. Nothing was approved.")
    owner = find_person_by_name(conn, payload.get("owner"))
    if payload.get("owner") and owner is None:
        raise ValidationError(
            f"No directory person matches owner '{payload.get('owner')}'. Nothing was approved."
        )
    created = create_commitment(
        conn,
        contact_name=contact,
        actor=actor,
        role=role,
        acting_team_id=acting_team_id,
        owner_team_id=team_id,
        summary=payload.get("text") or payload.get("expected_response"),
        related_meeting_id=proposal.get("meeting_id"),
        owner_id=owner["id"] if owner else None,
        expected_response=payload.get("expected_response"),
        next_action=payload.get("next_action"),
        due_date=payload.get("due"),
        waiting_on=payload.get("waiting_on"),
        support=proposal["support"],
        evidence_id=proposal.get("evidence_id"),
        proposal_id=proposal["id"],
    )
    return created["id"]


def _finish(conn, proposal, status, entity_type, entity_id, actor, role, note) -> None:
    with transaction(conn):
        conn.execute(
            """
            UPDATE proposals
            SET status = ?, reviewer = ?, reviewer_role = ?, reviewed_at = ?,
                applied_entity_type = ?, applied_entity_id = ?, review_note = ?
            WHERE id = ?
            """,
            (status, actor, role, utcnow(), entity_type, entity_id, note, proposal["id"]),
        )
        audit(
            conn,
            actor=actor,
            role=role,
            action="approve_proposal",
            entity_type="proposal",
            entity_id=proposal["id"],
            before={"status": proposal["status"]},
            after={"status": status, "entity_type": entity_type, "entity_id": entity_id},
            note=note,
        )


def _guard_flags(proposal: dict, *, accept_inferred: bool) -> None:
    flags = set(flags_of(proposal))
    if proposal.get("support") == "manual":
        return
    blocked = flags & _BLOCKING
    if blocked:
        raise ValidationError(
            "This extraction is not source-supported "
            f"({', '.join(sorted(blocked))}). Edit or reject it. Nothing was approved."
        )
    if "relative_date_needs_review" in flags and not accept_inferred:
        raise ValidationError(
            "A relative date was inferred from the meeting date. "
            "Confirm that review explicitly. Nothing was approved."
        )


def _load(conn, proposal_id: str, role: str) -> dict:
    require(role, "operations")
    row = one(
        conn,
        """
        SELECT p.*, e.quote, e.valid AS quote_valid
        FROM proposals p
        LEFT JOIN evidence e ON e.id = p.evidence_id
        WHERE p.id = ?
        """,
        (proposal_id,),
    )
    if row is None:
        raise NotFound("Proposal not found.")
    return row


def _meeting(conn, meeting_id: str | None) -> dict | None:
    if not meeting_id:
        return None
    return one(conn, "SELECT * FROM meetings WHERE id = ?", (meeting_id,))


def _bind_evidence(conn, proposal, entity_type: str, entity_id: str) -> None:
    if proposal.get("evidence_id"):
        conn.execute(
            "UPDATE evidence SET entity_type = ?, entity_id = ? WHERE id = ?",
            (entity_type, entity_id, proposal["evidence_id"]),
        )
