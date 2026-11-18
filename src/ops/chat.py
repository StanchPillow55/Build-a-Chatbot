"""Unified club chat.

Exact status, owner, deadline, and counts come from SQLite. Narrative retrieval
uses the document collection and the ops collection as separate lanes. Pending
and rejected proposals are not facts. Role checks match the UI.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from datetime import date

from src import config
from src.ops.db import rows
from src.ops.onboarding import person_context
from src.ops.org import list_documents
from src.ops.permissions import can, normalize_role
from src.ops.tasks import list_tasks
from src.ops.util import content_tokens, loads, public_error
from src.rag import _INSUFFICIENT_MARKER, _parse_labels, _resolve_sources
from src.schema import RetrievedChunk

_RECRUITMENT = re.compile(
    r"\b(resume|applicant|applicants|applied|interview|candidate|candidates|recruitment|election|hiring)\b",
    re.I,
)
_RANKING = re.compile(r"\b(rank|ranking|reject all|fire|promote|score the officers)\b", re.I)
_EXACT = re.compile(
    r"\b(status|who owns|owners?|assignees?|deadlines?|due dates?|how many|counts?|blocked|blockers?|overdue|commitments?|follow-ups?|follow ups?|artifacts?|parents?|subtasks?|child tasks?|depends on|depend on|dependenc(?:y|ies)|history|audit|evidence|timeline)\b",
    re.I,
)
_KNOWLEDGE = re.compile(
    r"(what changed|difference between|last semester|next officer|handoff|role description|responsibilit|polic|decision|why did|why the|why was|why is the)",
    re.I,
)
_ONBOARDING = re.compile(
    r"\b(onboarding|checklist|orientation|assigned work|policy acknowledgment)\b",
    re.I,
)
_GENERIC = {"task", "tasks", "open", "pending", "commitment", "commitments", "workshop"}


@dataclass
class Citation:
    label: str
    document_name: str
    source: str
    page_number: int | None = None
    record_type: str | None = None
    record_id: str | None = None


@dataclass
class ClubAnswer:
    answer: str
    sources: list[Citation] = field(default_factory=list)
    lanes: dict = field(default_factory=dict)
    insufficient_context: bool = False
    permission_denied: bool = False
    warnings: list[str] = field(default_factory=list)


def answer_club_query(
    conn: sqlite3.Connection,
    query: str,
    role: str,
    *,
    today: date | None = None,
    completer=None,
    document_retriever=None,
    embedder=None,
    chroma_path=None,
    onboarding_person_id: str | None = None,
) -> ClubAnswer:
    role = normalize_role(role)
    today = today or date.today()
    if _RANKING.search(query or ""):
        return ClubAnswer(
            answer=(
                "This system does not rank people, reject applicants automatically, "
                "or recommend discipline or promotion."
            ),
            insufficient_context=True,
            lanes={"sqlite": [], "documents": [], "ops_index": []},
        )
    if _RECRUITMENT.search(query or ""):
        if not can(role, "recruitment"):
            return _denied("Recruitment records are limited to the recruitment-sensitive and admin demo roles.")
        return _answer_recruitment(conn, query)
    if onboarding_person_id:
        return _answer_onboarding(conn, query, role, onboarding_person_id)
    if _ONBOARDING.search(query or ""):
        if not can(role, "operations"):
            return _denied("Onboarding records are not visible to the public demo role.")
        named = _named_people(conn, query)
        if len(named) == 1:
            return _answer_onboarding(conn, query, role, named[0]["id"])
        if len(named) > 1:
            names = ", ".join(person["name"] for person in named)
            return ClubAnswer(
                answer=f"More than one person matches that name: {names}. Ask again with one full name.",
                insufficient_context=True,
                lanes={"sqlite": [{"type": "person", "id": person["id"]} for person in named]},
            )
        return _answer_open_onboarding(conn, role)
    if _briefing_question(query or ""):
        if not can(role, "operations"):
            return _denied("Current task and commitment records are not visible to the public demo role.")
        return _answer_briefing(conn, role, today)
    if _EXACT.search(query or "") or _delivery_question(conn, query):
        if not can(role, "operations"):
            return _denied("Current task and commitment records are not visible to the public demo role.")
        return _answer_exact(conn, query, role, today)
    if _KNOWLEDGE.search(query or ""):
        knowledge = _answer_knowledge(conn, query, role)
        if knowledge.sources or knowledge.insufficient_context:
            return knowledge
    return _answer_narrative(
        conn,
        query,
        role,
        completer=completer,
        document_retriever=document_retriever,
        embedder=embedder,
        chroma_path=chroma_path,
    )


def _briefing_question(query: str) -> bool:
    """A demo briefing asks for status, commitments, responsibilities, and decisions together."""
    text = query or ""
    return bool(
        re.search(r"\b(status|workshop)\b", text, re.I)
        and re.search(r"\b(commitments?|follow-ups?|follow ups?)\b", text, re.I)
        and re.search(r"responsibilit", text, re.I)
        and re.search(r"\bdecisions?\b", text, re.I)
    )


def _answer_briefing(conn, role: str, today: date) -> ClubAnswer:
    """Answer the four briefing parts from approved rows. Pending proposals stay out."""
    sections: list[str] = []
    sources: list[Citation] = []
    records = []

    def add(record_type: str, record_id: str, name: str, line: str) -> None:
        label = f"R{len(sources) + 1}"
        sources.append(
            Citation(
                label=label,
                document_name=name,
                source=f"record:{record_type}:{record_id}",
                record_type=record_type,
                record_id=record_id,
            )
        )
        sections.append(f"{line} [{label}]")
        records.append({"type": record_type, "id": record_id})

    tasks = [
        task
        for task in list_tasks(conn, role)
        if "workshop" in f"{task['title']} {task.get('description') or ''}".lower()
    ]
    if not tasks:
        sections.append("No approved workshop task is recorded.")
    for task in tasks[:8]:
        owner = task.get("assignee_name") or "no owner recorded"
        deadline = task.get("deadline") or "no deadline recorded"
        blocker = "yes" if task["blocker"] else "no"
        add(
            "task",
            task["id"],
            task["title"],
            (
                f"{task['title']} is {task['status'].replace('_', ' ')}, "
                f"owner {owner}, deadline {deadline}, blocker {blocker}."
            ),
        )
    pending = [
        item
        for item in rows(conn, "SELECT * FROM commitments WHERE status = 'open' ORDER BY due_date")
        if not item.get("due_date") or item["due_date"] >= today.isoformat()
    ]
    if not pending:
        sections.append("No pending approved commitment is recorded.")
    for item in pending:
        drafts = rows(
            conn,
            "SELECT status FROM followup_drafts WHERE commitment_id = ? ORDER BY created_at DESC",
            (item["id"],),
        )
        draft_text = (
            f" Latest draft status {drafts[0]['status']}. Nothing was sent."
            if drafts
            else " No follow-up draft is stored. Nothing was sent."
        )
        add(
            "commitment",
            item["id"],
            f"Commitment {item['contact_name']}",
            (
                f"{item['contact_name']} is pending"
                f" (due {item.get('due_date') or 'no due date recorded'},"
                f" next action {item.get('next_action') or 'not recorded'})."
                f"{draft_text}"
            ),
        )
    latest_roles: dict[str, dict] = {}
    for doc in list_documents(conn, role):
        if doc["status"] != "approved" or doc["doc_type"] != "role":
            continue
        current = latest_roles.get(doc["slug"])
        if current is None or int(doc["version"]) > int(current["version"]):
            latest_roles[doc["slug"]] = doc
    if not latest_roles:
        sections.append("No approved role record is stored.")
    for doc in list(latest_roles.values())[:4]:
        add(
            "org_document",
            doc["id"],
            doc["title"],
            f"{doc['title']} (approved, version {doc['version']}): {doc['body']}",
        )
    decisions = rows(conn, "SELECT * FROM decisions ORDER BY created_at")
    workshop_decisions = [
        item
        for item in decisions
        if "workshop" in f"{item['text']} {item.get('rationale') or ''}".lower()
    ]
    chosen = workshop_decisions[:4] or decisions[:4]
    if not chosen:
        sections.append("No approved decision is recorded.")
    for item in chosen:
        add(
            "decision",
            item["id"],
            "Decision",
            f"Decision: {item['text']} Rationale: {item.get('rationale') or 'not recorded'}.",
        )
    return ClubAnswer(
        answer=" ".join(sections),
        sources=sources,
        insufficient_context=not sources,
        lanes={"sqlite": records, "documents": [], "ops_index": [], "stale_dropped": 0},
    )


def _delivery_question(conn, query: str) -> bool:
    """A follow-up delivery question names a commitment. A bare email question does not."""
    if not re.search(r"\b(sent|send|emailed)\b", query or "", re.I):
        return False
    if re.search(r"follow-?ups?|commitments?|drafts?", query, re.I):
        return True
    tokens = set(content_tokens(query))
    for item in rows(conn, "SELECT contact_name FROM commitments"):
        if tokens & set(content_tokens(item["contact_name"])):
            return True
    return False


def _answer_exact(conn, query: str, role: str, today: date) -> ClubAnswer:
    sections = []
    sources: list[Citation] = []
    records = []

    def add(record_type: str, record_id: str, name: str, line: str) -> None:
        label = f"R{len(sources) + 1}"
        sources.append(
            Citation(
                label=label,
                document_name=name,
                source=f"record:{record_type}:{record_id}",
                record_type=record_type,
                record_id=record_id,
            )
        )
        sections.append(f"{line} [{label}]")
        records.append({"type": record_type, "id": record_id})

    about_commitments = re.search(r"commitments?|follow-ups?|follow ups?", query, re.I)
    about_artifacts = re.search(r"\bartifacts?\b", query, re.I)
    about_hierarchy = re.search(
        r"\b(parents?|subtasks?|child tasks?|depends on|depend on|dependenc(?:y|ies))\b",
        query,
        re.I,
    )
    about_history = re.search(r"\b(history|audit|evidence|timeline)\b", query, re.I)
    about_tasks = re.search(r"\b(tasks?|status|who owns|owners?|assignees?|deadlines?|blocked|blockers?)\b", query, re.I)
    about_sent = re.search(r"\b(sent|send|emailed|email)\b", query, re.I)
    if about_commitments or about_sent:
        if about_sent and not about_commitments:
            commitments = rows(conn, "SELECT * FROM commitments ORDER BY due_date")
        else:
            commitments = rows(conn, "SELECT * FROM commitments WHERE status = 'open' ORDER BY due_date")
        ask_overdue = re.search(r"overdue", query, re.I)
        ask_pending = re.search(r"pending", query, re.I)
        if ask_overdue:
            commitments = [item for item in commitments if item.get("due_date") and item["due_date"] < today.isoformat()]
        elif ask_pending:
            commitments = [
                item for item in commitments
                if not item.get("due_date") or item["due_date"] >= today.isoformat()
            ]
        if about_sent:
            named = [
                token for token in content_tokens(query)
                if token not in _GENERIC and token not in {"sent", "send", "emailed", "email", "message", "draft", "follow", "ups"}
            ]
            if named:
                commitments = [
                    item for item in commitments
                    if set(named) & set(content_tokens(item["contact_name"]))
                ]
        if not commitments:
            sections.append("No open approved commitment matches that question.")
        for item in commitments:
            due = item.get("due_date") or ""
            if due and due < today.isoformat():
                state = "overdue"
            elif ask_pending or due >= today.isoformat() or not due:
                state = "pending"
            else:
                state = "open"
            drafts = rows(
                conn,
                """
                SELECT id, status FROM followup_drafts
                WHERE commitment_id = ?
                ORDER BY created_at DESC
                """,
                (item["id"],),
            )
            if drafts:
                draft_text = f" Latest draft status {drafts[0]['status']}. Nothing was sent."
            else:
                draft_text = " No follow-up draft is stored. Nothing was sent."
            add(
                "commitment",
                item["id"],
                f"Commitment {item['contact_name']}",
                (
                    f"{item['contact_name']} is {state}"
                    f" (due {item.get('due_date') or 'no due date recorded'},"
                    f" waiting on {item.get('waiting_on') or 'not recorded'},"
                    f" next action {item.get('next_action') or 'not recorded'})."
                    f"{draft_text}"
                ),
            )
    if about_artifacts:
        artifacts = rows(conn, "SELECT * FROM artifacts ORDER BY title")
        tokens = [
            token for token in content_tokens(query)
            if token not in _GENERIC and token not in {"artifact", "artifacts", "recorded"}
        ]
        if tokens:
            artifacts = [
                item for item in artifacts
                if set(tokens) & set(content_tokens(
                    f"{item['title']} {item.get('ref') or ''} {item.get('note') or ''} {item.get('kind') or ''}"
                ))
            ]
        if not artifacts:
            sections.append("No approved artifact record matches that question.")
        for item in artifacts[:8]:
            add(
                "artifact",
                item["id"],
                item["title"],
                (
                    f"{item['title']} is {'an' if str(item['kind'])[:1].lower() in 'aeiou' else 'a'} {item['kind']} artifact record"
                    f" (reference {item.get('ref') or 'not recorded'}). {item.get('note') or ''}"
                ),
            )
    if about_hierarchy:
        _answer_hierarchy(conn, role, query, sections, add)
    if about_history:
        _answer_history(conn, role, query, sections, add)
    ask_count = re.search(r"how many|count", query, re.I)
    tasks = _matching_tasks(conn, role, query) if not ask_count else list_tasks(conn, role)
    if ask_count:
        tokens = [token for token in content_tokens(query) if token not in _GENERIC]
        if tokens:
            tasks = _matching_tasks(conn, role, " ".join(tokens))
        if re.search(r"complete", query, re.I) and not re.search(r"\bnot\b|incomplete|open", query, re.I):
            tasks = [task for task in tasks if task["status"] == "complete"]
        else:
            tasks = [task for task in tasks if task["status"] != "complete"]
        sections.insert(0, f"{len(tasks)} approved task(s) match.")
    if re.search(r"blocked|blocker", query, re.I):
        tasks = [task for task in tasks if task["blocker"]]
    if about_artifacts and about_tasks:
        focus = [
            token for token in content_tokens(query)
            if token not in _GENERIC and token not in {"artifact", "artifacts", "recorded"}
        ]
        tasks = [
            task for task in tasks
            if focus and set(focus) & set(content_tokens(f"{task['title']} {task.get('description') or ''}"))
        ]
    elif (about_commitments or about_sent or about_artifacts or about_hierarchy or about_history) and not re.search(
        r"\b(status|who owns|owners?|assignees?|deadlines?|blocked|blockers?)\b", query, re.I
    ):
        tasks = []
    if not ask_count and not about_commitments and not about_sent and not about_artifacts and not about_hierarchy and not about_history:
        if not tasks:
            note = _unapproved_title_note(conn, query)
            answer = note or "No approved operational record matches that status, owner, deadline, or count question."
            return ClubAnswer(
                answer=answer,
                insufficient_context=True,
                lanes={"sqlite": [], "documents": [], "ops_index": [], "stale_dropped": 0},
            )
    for task in tasks[:8]:
        owner = task.get("assignee_name") or "no owner recorded"
        deadline = task.get("deadline") or "no deadline recorded"
        blocker = "yes" if task["blocker"] else "no"
        add(
            "task",
            task["id"],
            task["title"],
            (
                f"{task['title']} is {task['status'].replace('_', ' ')}, "
                f"owner {owner}, deadline {deadline}, blocker {blocker}."
            ),
        )
    if not sections:
        return ClubAnswer(
            answer="No approved operational record matches that question.",
            insufficient_context=True,
            lanes={"sqlite": records, "documents": [], "ops_index": [], "stale_dropped": 0},
        )
    return ClubAnswer(
        answer=" ".join(sections),
        sources=sources,
        lanes={"sqlite": records, "documents": [], "ops_index": [], "stale_dropped": 0},
    )


def _answer_knowledge(conn, query: str, role: str) -> ClubAnswer:
    documents = list_documents(conn, role)
    approved = [doc for doc in documents if doc["status"] == "approved"]
    notes = [doc for doc in documents if doc["status"] == "notes"]
    tokens = set(content_tokens(query))
    chosen = []
    for doc in approved:
        blob = content_tokens(
            f"{doc['title']} {doc['body']} {doc.get('role_slug') or ''} {doc.get('rationale') or ''}"
        )
        if tokens & set(blob):
            chosen.append(doc)
        elif re.search(r"next officer|responsibilit", query, re.I) and doc["doc_type"] in {
            "role",
            "handoff",
            "expectation",
        }:
            chosen.append(doc)
    if re.search(r"last semester|accomplishment", query, re.I) and can(role, "operations"):
        spring = rows(
            conn,
            """
            SELECT DISTINCT t.*
            FROM tasks t
            JOIN task_events e ON e.task_id = t.id
            WHERE t.status = 'complete'
              AND e.event_type = 'status'
              AND e.to_value = 'complete'
              AND e.effective_on >= '2026-01-01'
              AND e.effective_on < '2026-08-01'
            ORDER BY t.title
            """,
        )
    else:
        spring = []
    decisions = []
    if can(role, "operations") and re.search(r"decision|why", query, re.I):
        decisions = rows(conn, "SELECT * FROM decisions ORDER BY created_at")
        decisions = [
            item
            for item in decisions
            if set(content_tokens(item["text"] + " " + (item.get("rationale") or ""))) & tokens
        ]
    if not chosen and not decisions and not spring:
        return ClubAnswer(
            answer="",
            insufficient_context=False,
            lanes={"sqlite": [], "documents": [], "ops_index": []},
        )
    sources: list[Citation] = []
    lines = []

    def add(record_type, record_id, name, line):
        label = f"R{len(sources) + 1}"
        sources.append(
            Citation(label, name, f"record:{record_type}:{record_id}", record_type=record_type, record_id=record_id)
        )
        lines.append(f"{line} [{label}]")

    if re.search(r"what changed|difference", query, re.I):
        by_slug: dict[str, list] = {}
        for doc in approved:
            by_slug.setdefault(doc["slug"], []).append(doc)
        for slug, versions in by_slug.items():
            if len(versions) < 2:
                continue
            versions = sorted(versions, key=lambda item: item["version"])
            older, newer = versions[0], versions[-1]
            add("org_document", older["id"], older["title"], f"Version {older['version']} ({older.get('semester') or 'undated'}): {older['body']}")
            add("org_document", newer["id"], newer["title"], f"Version {newer['version']} ({newer.get('semester') or 'undated'}): {newer['body']}")
            if newer.get("rationale"):
                lines.append(f"Recorded reason: {newer['rationale']}.")
    else:
        for doc in chosen[:4]:
            add(
                "org_document",
                doc["id"],
                doc["title"],
                f"{doc['title']} ({doc['status']}, version {doc['version']}): {doc['body']}",
            )
            if doc.get("rationale"):
                lines.append(f"Recorded reason: {doc['rationale']}.")
    for item in decisions[:4]:
        add(
            "decision",
            item["id"],
            "Decision",
            f"Decision: {item['text']} Rationale: {item.get('rationale') or 'not recorded'}.",
        )
    for task in spring[:6]:
        add("task", task["id"], task["title"], f"Completed record: {task['title']}.")
    for note in notes[:2]:
        if set(content_tokens(note["body"])) & tokens:
            add(
                "org_document",
                note["id"],
                note["title"],
                f"Note, not approved policy: {note['body']}",
            )
    if re.search(r"\bhandoffs?\b", query, re.I):
        latest: dict[str, dict] = {}
        for doc in documents:
            if doc["status"] != "ai_interpretation":
                continue
            current = latest.get(doc["slug"])
            if current is None or int(doc["version"]) > int(current["version"]):
                latest[doc["slug"]] = doc
        for doc in latest.values():
            blob = set(content_tokens(f"{doc['title']} {doc['body']} {doc.get('role_slug') or ''}"))
            if not (tokens & blob):
                continue
            missing = [
                task_id
                for task_id in re.findall(r"task_[0-9a-f]{8,}", doc["body"])
                if not rows(conn, "SELECT id FROM tasks WHERE id = ?", (task_id,))
            ]
            warning = (
                " Named task ids not in the task table: " + ", ".join(missing) + "."
                if missing
                else ""
            )
            add(
                "org_document",
                doc["id"],
                doc["title"],
                f"AI interpretation, not approved policy: {doc['title']}. {doc['body']}{warning}",
            )
    if not lines:
        return ClubAnswer(answer="No approved organization record answers that.", insufficient_context=True)
    return ClubAnswer(
        answer=" ".join(lines),
        sources=sources,
        lanes={"sqlite": [{"type": source.record_type, "id": source.record_id} for source in sources], "documents": [], "ops_index": []},
    )


def _answer_recruitment(conn, query: str) -> ClubAnswer:
    if re.search(r"\brank\b", query, re.I):
        return ClubAnswer(
            answer="Applicants are not ranked. A human decision can be read, and that is all.",
            insufficient_context=True,
        )
    about_election = re.search(r"\belections?\b", query, re.I)
    about_applicants = re.search(r"\b(resume|applicant|applicants|applied|interview|hiring)\b", query, re.I)
    sources = []
    lines = []
    if about_election:
        elections = rows(conn, "SELECT * FROM elections ORDER BY semester, title")
        tokens = [
            token for token in content_tokens(query)
            if token not in {"election", "elections", "record", "records", "stored"}
        ]
        if tokens:
            elections = [
                item for item in elections
                if set(tokens) & set(content_tokens(f"{item['title']} {item.get('semester') or ''} {item.get('note') or ''}"))
            ]
        if not elections:
            lines.append("No election record matches that question.")
        for item in elections:
            label = f"R{len(sources) + 1}"
            sources.append(Citation(
                label, item["title"], f"record:election:{item['id']}",
                record_type="election", record_id=item["id"],
            ))
            lines.append(
                f"Election record {item['title']} ({item.get('semester') or 'semester not recorded'}), "
                f"entered by {item['recorded_by']}. {item['note']} [{label}]"
            )
            entries = rows(
                conn,
                "SELECT * FROM election_entries WHERE election_id = ? ORDER BY candidate_name",
                (item["id"],),
            )
            for entry in entries:
                entry_label = f"R{len(sources) + 1}"
                tally = entry.get("recorded_tally")
                tally_text = "no tally recorded" if tally is None else f"typed tally {tally}"
                sources.append(Citation(
                    entry_label,
                    entry["candidate_name"],
                    f"record:election_entry:{entry['id']}",
                    record_type="election_entry",
                    record_id=entry["id"],
                ))
                lines.append(
                    f"{entry['candidate_name']}: {tally_text}. {entry.get('note') or ''} [{entry_label}]"
                )
        lines.append("The tally is a typed local record. It did not decide an election, rank anyone, or send a message.")
        if not about_applicants:
            return ClubAnswer(answer=" ".join(lines), sources=sources, lanes={"sqlite": [{"type": "election"}]})
    applicants = rows(conn, "SELECT id, name, completeness, eligibility, scheduling_status FROM applicants ORDER BY name")
    decisions = rows(
        conn,
        """
        SELECT d.*, a.name AS applicant_name
        FROM recruitment_decisions d JOIN applicants a ON a.id = d.applicant_id
        ORDER BY a.name
        """,
    )
    for applicant in applicants:
        label = f"R{len(sources) + 1}"
        sources.append(Citation(label, applicant["name"], f"record:applicant:{applicant['id']}", record_type="applicant", record_id=applicant["id"]))
        lines.append(
            f"{applicant['name']} is {applicant['completeness']}, eligibility {applicant['eligibility']}, "
            f"scheduling {applicant['scheduling_status']}. [{label}]"
        )
    for decision in decisions:
        label = f"R{len(sources) + 1}"
        sources.append(Citation(label, "Human decision", f"record:recruitment_decision:{decision['id']}", record_type="recruitment_decision", record_id=decision["id"]))
        reason = (decision.get("rationale") or "").strip()
        reason_text = f" Recorded reason: {reason}" if reason else ""
        lines.append(
            f"Human decision for {decision['applicant_name']}: {decision['decision']} "
            f"by {decision['decider']}.{reason_text} [{label}]"
        )
    lines.append("Multiple applicants for one position are ordinary competition. Nothing here was ranked or sent.")
    return ClubAnswer(answer=" ".join(lines), sources=sources, lanes={"sqlite": [{"type": "applicant"}]})


def _named_people(conn, query: str) -> list[dict]:
    """People whose recorded name is contained in the question. Read only."""
    people = rows(conn, "SELECT id, name FROM people ORDER BY name")
    qtokens = set(content_tokens(query))
    full = [
        person for person in people
        if content_tokens(person["name"]) and set(content_tokens(person["name"])) <= qtokens
    ]
    if full:
        longest = max(len(content_tokens(person["name"])) for person in full)
        return [person for person in full if len(content_tokens(person["name"])) == longest]
    found = []
    seen = set()
    for token in qtokens:
        owners = [person for person in people if token in content_tokens(person["name"])]
        if len(owners) == 1 and owners[0]["id"] not in seen:
            found.append(owners[0])
            seen.add(owners[0]["id"])
    return found


def _answer_open_onboarding(conn, role: str) -> ClubAnswer:
    from src.ops.onboarding import list_onboardings

    found = list_onboardings(conn, role)
    if not found:
        return ClubAnswer(
            answer="No onboarding record is stored.",
            insufficient_context=True,
            lanes={"sqlite": []},
        )
    sources = []
    lines = []
    for item in found[:8]:
        label = f"R{len(sources) + 1}"
        sources.append(Citation(
            label, item["person_name"], f"record:onboarding:{item['id']}",
            record_type="onboarding", record_id=item["id"],
        ))
        open_items = [
            row["title"] for row in item["checklist"] if row["status"] not in {"complete", "waived"}
        ]
        remaining = ", ".join(open_items) if open_items else "none"
        lines.append(
            f"{item['person_name']} onboarding is {item['status']}. Still open: {remaining}. [{label}]"
        )
    return ClubAnswer(answer=" ".join(lines), sources=sources, lanes={"sqlite": [{"type": "onboarding"}]})


def _answer_onboarding(conn, query: str, role: str, person_id: str) -> ClubAnswer:
    if not can(role, "operations"):
        return _denied("Onboarding records are not visible to the public demo role.")
    context = person_context(conn, person_id, role)
    sources = []
    lines = [f"Onboarding context for {context['person']['name']}."]
    for assignment in context["roles"]:
        label = f"R{len(sources) + 1}"
        sources.append(Citation(
            label, assignment["role_slug"], f"record:role_assignment:{assignment['id']}",
            record_type="role_assignment", record_id=assignment["id"],
        ))
        ended = assignment.get("ended_on") or "still current"
        lines.append(
            f"Role {assignment['role_slug']} ({assignment.get('semester') or 'semester not recorded'}), "
            f"started {assignment.get('started_on') or 'not recorded'}, ended {ended}. [{label}]"
        )
    for doc in context["documents"][:3]:
        label = f"R{len(sources) + 1}"
        sources.append(Citation(label, doc["title"], f"record:org_document:{doc['id']}", record_type="org_document", record_id=doc["id"]))
        lines.append(f"Approved role record: {doc['body']} [{label}]")
    for item in context["checklist"]:
        label = f"R{len(sources) + 1}"
        sources.append(Citation(label, item["title"], f"record:checklist_item:{item['id']}", record_type="checklist_item", record_id=item["id"]))
        detail = (item.get("detail") or "").strip()
        extra = f" {detail}" if detail else ""
        lines.append(f"Checklist {item['title']}: {item['status']}.{extra} [{label}]")
    for task in context["tasks"]:
        label = f"R{len(sources) + 1}"
        sources.append(Citation(label, task["title"], f"record:task:{task['id']}", record_type="task", record_id=task["id"]))
        lines.append(
            f"Assigned work {task['title']} is {task['status']}, deadline {task.get('deadline') or 'not recorded'}. [{label}]"
        )
    lines.append("No checklist item or task was changed.")
    return ClubAnswer(answer=" ".join(lines), sources=sources, lanes={"sqlite": [{"type": "onboarding", "id": person_id}]})


def _answer_narrative(conn, query, role, *, completer, document_retriever, embedder, chroma_path) -> ClubAnswer:
    warnings: list[str] = []
    documents = []
    retriever = document_retriever or _default_documents
    try:
        documents = retriever(query) or []
    except Exception as exc:
        warnings.append(public_error(exc))
        documents = []
    ops_hits = []
    stale = []
    ops_status = "skipped"
    if embedder is not None and can(role, "operations"):
        try:
            from src.ops.sync import query_ops, split_fresh

            vector = embedder([query])[0]
            raw, ops_status = query_ops(vector, chroma_path)
            allowed = []
            for hit in raw:
                domain = (hit.get("metadata") or {}).get("domain") or "operations"
                if domain == "public" or can(role, "operations"):
                    if domain == "recruitment" and not can(role, "recruitment"):
                        continue
                    allowed.append(hit)
            ops_hits, stale = split_fresh(conn, allowed)
        except Exception as exc:
            warnings.append(public_error(exc))
            ops_status = "error"
    if not documents and not ops_hits:
        return ClubAnswer(
            answer=config.INSUFFICIENT_CONTEXT_MESSAGE,
            insufficient_context=True,
            warnings=warnings,
            lanes={"sqlite": [], "documents": [], "ops_index": [], "stale_dropped": len(stale), "ops_status": ops_status},
        )
    if completer is None:
        return _extractive(documents, ops_hits, stale, warnings, ops_status)
    context_docs = []
    for index, chunk in enumerate(documents, start=1):
        text = chunk.text if hasattr(chunk, "text") else chunk["text"]
        context_docs.append(f"[S{index}]\n{text}")
    context_ops = []
    for index, hit in enumerate(ops_hits, start=1):
        context_ops.append(f"[R{index}]\n{hit['text']}")
    user = (
        "Document passages (ranked only against other documents):\n"
        + ("\n\n".join(context_docs) or "(none)")
        + "\n\nOperational record passages (a separate lane, not merged with document distances):\n"
        + ("\n\n".join(context_ops) or "(none)")
        + f"\n\nQuestion: {query}\n"
        "Answer only from these passages. Cite documents as [S#] and records as [R#]. "
        f"If they are not enough, reply { _INSUFFICIENT_MARKER }."
    )
    try:
        raw = completer(
            "Answer only from the labeled passages. Do not change any database or contact anyone.",
            user,
        )
    except Exception as exc:
        warnings.append(public_error(exc))
        return _extractive(documents, ops_hits, stale, warnings, ops_status)
    if _INSUFFICIENT_MARKER in (raw or ""):
        return ClubAnswer(
            answer=config.INSUFFICIENT_CONTEXT_MESSAGE,
            insufficient_context=True,
            warnings=warnings,
            lanes=_lanes(documents, ops_hits, stale, ops_status),
        )
    sources: list[Citation] = []
    retrieved = []
    for chunk in documents:
        if hasattr(chunk, "text"):
            retrieved.append(chunk)
        else:
            retrieved.append(RetrievedChunk(text=chunk["text"], metadata=chunk.get("metadata") or {}, distance=chunk.get("distance")))
    for source in _resolve_sources(_parse_labels(raw, len(retrieved)), retrieved):
        sources.append(
            Citation(source.label, source.document_name, source.source, source.page_number)
        )
    for match in re.finditer(r"\[R(\d+)\]", raw or ""):
        index = int(match.group(1))
        if 1 <= index <= len(ops_hits):
            meta = ops_hits[index - 1].get("metadata") or {}
            label = f"R{index}"
            if any(item.label == label for item in sources):
                continue
            sources.append(
                Citation(
                    label,
                    meta.get("document_name") or "Operational record",
                    meta.get("source") or "",
                    record_type=meta.get("entity_type"),
                    record_id=meta.get("entity_id"),
                )
            )
    return ClubAnswer(
        answer=raw.strip(),
        sources=sources,
        warnings=warnings,
        lanes=_lanes(documents, ops_hits, stale, ops_status),
    )


def _extractive(documents, ops_hits, stale, warnings, ops_status) -> ClubAnswer:
    lines = []
    sources = []
    if documents:
        chunk = documents[0]
        text = chunk.text if hasattr(chunk, "text") else chunk["text"]
        meta = chunk.metadata if hasattr(chunk, "metadata") else chunk.get("metadata") or {}
        sources.append(
            Citation(
                "S1",
                meta.get("document_name", "document"),
                meta.get("source", ""),
                meta.get("page_number"),
            )
        )
        lines.append(text[:500] + " [S1]")
    if ops_hits:
        meta = ops_hits[0].get("metadata") or {}
        sources.append(
            Citation(
                "R1",
                meta.get("document_name") or "Operational record",
                meta.get("source") or "",
                record_type=meta.get("entity_type"),
                record_id=meta.get("entity_id"),
            )
        )
        lines.append(ops_hits[0]["text"][:500] + " [R1]")
    return ClubAnswer(
        answer="\n\n".join(lines),
        sources=sources,
        warnings=warnings,
        lanes=_lanes(documents, ops_hits, stale, ops_status),
    )


def _best_tasks(conn, role: str, query: str, ignore: set[str]) -> list[dict]:
    tokens = [token for token in content_tokens(query) if token not in _GENERIC and token not in ignore]
    scored = []
    for task in list_tasks(conn, role):
        title_tokens = set(content_tokens(task["title"]))
        shared = set(tokens) & (title_tokens | set(content_tokens(task.get("description") or "")))
        if shared:
            scored.append((len(shared & title_tokens) * 2 + len(shared - title_tokens), task))
    if not scored:
        return []
    best = max(score for score, _task in scored)
    return [task for score, task in scored if score == best]


def _answer_history(conn, role: str, query: str, sections: list[str], add) -> None:
    """Stored task events and their evidence quotes. Missing quotes stay missing."""
    tasks = _best_tasks(
        conn,
        role,
        query,
        {"history", "audit", "trail", "evidence", "timeline", "show", "task", "tasks"},
    )
    if not tasks:
        sections.append("No approved task matches that history question.")
        return
    for task in tasks[:2]:
        events = rows(
            conn,
            """
            SELECT e.*, v.quote AS evidence_quote, v.valid AS evidence_valid
            FROM task_events e
            LEFT JOIN evidence v ON v.id = e.evidence_id
            WHERE e.task_id = ?
            ORDER BY e.created_at, e.id
            """,
            (task["id"],),
        )
        if not events:
            sections.append(f"No history is stored for {task['title']}.")
            continue
        shown = events
        for event in shown:
            change = ""
            if event.get("from_value") or event.get("to_value"):
                change = f" {event.get('from_value') or 'blank'} → {event.get('to_value') or 'blank'}."
            note = f" {event['note']}" if event.get("note") else ""
            when = event.get("effective_on") or event["created_at"]
            if event.get("evidence_id") and event.get("evidence_valid") and event.get("evidence_quote"):
                evidence = f" Evidence: \"{event['evidence_quote']}\""
            elif event.get("evidence_id"):
                evidence = " An evidence row is linked, but it has no valid quote."
            else:
                evidence = " No evidence quote is stored for this event."
            add(
                "task_event",
                event["id"],
                task["title"],
                f"{when}: {event['event_type']}{change}{note} Actor {event['actor']}.{evidence}",
            )


def _answer_hierarchy(conn, role: str, query: str, sections: list[str], add) -> None:
    """Parent, child, and dependency facts for the best-matching approved task."""
    tasks = _best_tasks(
        conn,
        role,
        query,
        {
            "parent", "parents", "subtask", "subtasks", "child", "tasks",
            "depends", "depend", "dependency", "dependencies",
        },
    )
    if not tasks:
        sections.append("No approved task matches that parent or dependency question.")
        return
    ask_parent = re.search(r"\bparents?\b", query, re.I)
    ask_child = re.search(r"\b(subtasks?|child tasks?)\b", query, re.I)
    ask_depend = re.search(r"\b(depends on|depend on|dependenc)", query, re.I)
    for task in tasks:
        if ask_parent or not (ask_child or ask_depend):
            parent_rows = rows(conn, "SELECT id, title FROM tasks WHERE id = ?", (task.get("parent_id"),)) if task.get("parent_id") else []
            parent_title = parent_rows[0]["title"] if parent_rows else "no parent recorded"
            add("task", task["id"], task["title"], f"{task['title']} has parent {parent_title}.")
            if parent_rows:
                add("task", parent_rows[0]["id"], parent_rows[0]["title"], f"Parent task: {parent_rows[0]['title']}.")
        if ask_child or not (ask_parent or ask_depend):
            children = rows(
                conn,
                "SELECT id, title, status FROM tasks WHERE parent_id = ? ORDER BY title",
                (task["id"],),
            )
            if children:
                for child in children:
                    add(
                        "task",
                        child["id"],
                        child["title"],
                        f"Child task: {child['title']} is {child['status'].replace('_', ' ')}.",
                    )
            else:
                sections.append(f"{task['title']} has no child task recorded.")
        if ask_depend or not (ask_parent or ask_child):
            deps = rows(
                conn,
                """
                SELECT other.id, other.title, other.status
                FROM task_dependencies d
                JOIN tasks other ON other.id = d.depends_on_task_id
                WHERE d.task_id = ?
                ORDER BY other.title
                """,
                (task["id"],),
            )
            if deps:
                for dep in deps:
                    add(
                        "task",
                        dep["id"],
                        dep["title"],
                        f"{task['title']} depends on {dep['title']} ({dep['status'].replace('_', ' ')}).",
                    )
            else:
                sections.append(f"{task['title']} has no dependency recorded.")


def _matching_tasks(conn, role: str, query: str) -> list[dict]:
    tokens = [token for token in content_tokens(query) if token not in _GENERIC]
    tasks = list_tasks(conn, role)
    if not tokens:
        return tasks
    scored = []
    for task in tasks:
        title_tokens = set(content_tokens(task["title"]))
        shared = set(tokens) & (title_tokens | set(content_tokens(task.get("description") or "")))
        if not shared:
            continue
        score = len(shared & title_tokens) * 2 + len(shared - title_tokens)
        scored.append((score, len(shared), task))
    if not scored:
        return []
    best = max(item[0] for item in scored)
    best_shared = max(item[1] for item in scored if item[0] == best)
    # One shared word is not enough when the question names several words.
    if len(tokens) >= 2 and best_shared < 2:
        return []
    return [task for score, _shared, task in scored if score == best][:8]


def _unapproved_title_note(conn, query: str) -> str | None:
    """Say when a pending or rejected proposal matches, without treating it as a fact."""
    tokens = [token for token in content_tokens(query) if token not in _GENERIC]
    if len(tokens) < 2:
        return None
    notes = []
    for row in rows(
        conn,
        """
        SELECT status, payload_json FROM proposals
        WHERE status IN ('pending', 'rejected', 'needs_review')
        """,
    ):
        title = (loads(row["payload_json"]).get("title") or "").strip()
        shared = set(tokens) & set(content_tokens(title))
        if len(shared) < 2:
            continue
        state = str(row["status"]).replace("_", " ")
        notes.append(f"A {state} proposal titled \"{title}\" is not an approved fact.")
    if not notes:
        return None
    return " ".join(dict.fromkeys(notes))


def _default_documents(query: str):
    from src.retrieve import retrieve

    return retrieve(query)


def _lanes(documents, ops_hits, stale, ops_status) -> dict:
    return {
        "sqlite": [],
        "documents": [
            {
                "document_name": (chunk.metadata if hasattr(chunk, "metadata") else chunk.get("metadata") or {}).get("document_name"),
                "distance": chunk.distance if hasattr(chunk, "distance") else chunk.get("distance"),
            }
            for chunk in documents
        ],
        "ops_index": [
            {"id": (hit.get("metadata") or {}).get("entity_id"), "distance": hit.get("distance")}
            for hit in ops_hits
        ],
        "stale_dropped": len(stale),
        "ops_status": ops_status,
    }


def _denied(message: str) -> ClubAnswer:
    return ClubAnswer(
        answer=message,
        permission_denied=True,
        insufficient_context=True,
        lanes={"sqlite": [], "documents": [], "ops_index": []},
    )
