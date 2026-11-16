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
from src.ops.util import content_tokens, public_error
from src.rag import _INSUFFICIENT_MARKER, _parse_labels, _resolve_sources
from src.schema import RetrievedChunk

_RECRUITMENT = re.compile(
    r"\b(resume|applicant|applicants|applied|interview|candidate|candidates|recruitment|election|hiring)\b",
    re.I,
)
_RANKING = re.compile(r"\b(rank|ranking|reject all|fire|promote|score the officers)\b", re.I)
_EXACT = re.compile(
    r"\b(status|who owns|owners?|assignees?|deadlines?|due dates?|how many|counts?|blocked|blockers?|overdue|commitments?|follow-ups?|follow ups?)\b",
    re.I,
)
_KNOWLEDGE = re.compile(
    r"(what changed|difference between|last semester|next officer|handoff|role description|responsibilit|polic|decision|why did|why the|why was|why is the)",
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
    if _EXACT.search(query or ""):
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

    if re.search(r"commitments?|follow-ups?|follow ups?", query, re.I):
        commitments = rows(conn, "SELECT * FROM commitments WHERE status = 'open' ORDER BY due_date")
        if re.search(r"overdue", query, re.I):
            commitments = [item for item in commitments if item.get("due_date") and item["due_date"] < today.isoformat()]
        if not commitments:
            sections.append("No open approved commitment matches that question.")
        for item in commitments:
            add(
                "commitment",
                item["id"],
                f"Commitment {item['contact_name']}",
                (
                    f"{item['contact_name']} is an open commitment"
                    f" (due {item.get('due_date') or 'no due date recorded'},"
                    f" waiting on {item.get('waiting_on') or 'not recorded'},"
                    f" next action {item.get('next_action') or 'not recorded'})."
                ),
            )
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
    if not ask_count and not re.search(r"commitment|follow-up|follow up", query, re.I):
        if not tasks:
            return ClubAnswer(
                answer="No approved operational record matches that status, owner, deadline, or count question.",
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
    sources = []
    lines = []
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
        lines.append(
            f"Human decision for {decision['applicant_name']}: {decision['decision']} "
            f"by {decision['decider']}. [{label}]"
        )
    lines.append("Multiple applicants for one position are ordinary competition. Nothing here was ranked or sent.")
    return ClubAnswer(answer=" ".join(lines), sources=sources, lanes={"sqlite": [{"type": "applicant"}]})


def _answer_onboarding(conn, query: str, role: str, person_id: str) -> ClubAnswer:
    if not can(role, "operations"):
        return _denied("Onboarding records are not visible to the public demo role.")
    context = person_context(conn, person_id, role)
    sources = []
    lines = [f"Onboarding context for {context['person']['name']}."]
    for doc in context["documents"][:3]:
        label = f"R{len(sources) + 1}"
        sources.append(Citation(label, doc["title"], f"record:org_document:{doc['id']}", record_type="org_document", record_id=doc["id"]))
        lines.append(f"Approved role record: {doc['body']} [{label}]")
    for item in context["checklist"]:
        label = f"R{len(sources) + 1}"
        sources.append(Citation(label, item["title"], f"record:checklist_item:{item['id']}", record_type="checklist_item", record_id=item["id"]))
        lines.append(f"Checklist {item['title']}: {item['status']}. [{label}]")
    for task in context["tasks"]:
        label = f"R{len(sources) + 1}"
        sources.append(Citation(label, task["title"], f"record:task:{task['id']}", record_type="task", record_id=task["id"]))
        lines.append(
            f"Assigned work {task['title']} is {task['status']}, deadline {task.get('deadline') or 'not recorded'}. [{label}]"
        )
    lines.append("The question was read as a question. No checklist item or task was changed.")
    if query.strip():
        lines.append(f"Question noted: {query.strip()[:240]}")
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


def _matching_tasks(conn, role: str, query: str) -> list[dict]:
    tokens = [token for token in content_tokens(query) if token not in _GENERIC]
    tasks = list_tasks(conn, role)
    if not tokens:
        return tasks
    scored = []
    for task in tasks:
        shared = set(tokens) & set(content_tokens(f"{task['title']} {task.get('description') or ''}"))
        if shared:
            scored.append((len(shared), task))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [task for score, task in scored if score >= 1][:8]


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
