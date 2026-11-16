"""Meeting upload, parse, and extraction. Parsers are the document ingester's."""

from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path

from src.ingest import parse_file
from src.ops.audit import audit
from src.ops.db import one, rows, transaction
from src.ops.errors import ExtractionError, NotFound, ValidationError
from src.ops.extract import (
    EXTRACT_SYSTEM,
    store_proposals,
    transcript_prompt,
    validate_extraction,
)
from src.ops.permissions import require
from src.ops.util import new_id, sha256_text, utcnow

SUPPORTED = {".txt", ".md", ".pdf", ".docx"}


def list_meetings(conn: sqlite3.Connection, role: str) -> list[dict]:
    require(role, "operations")
    return rows(
        conn,
        """
        SELECT m.*, t.name AS team_name,
               (SELECT COUNT(*) FROM proposals p WHERE p.meeting_id = m.id) AS proposal_count
        FROM meetings m
        LEFT JOIN teams t ON t.id = m.team_id
        ORDER BY COALESCE(m.meeting_date, m.created_at) DESC, m.created_at DESC
        """,
    )


def get_meeting(conn: sqlite3.Connection, meeting_id: str, role: str) -> dict:
    require(role, "operations")
    row = one(conn, "SELECT * FROM meetings WHERE id = ?", (meeting_id,))
    if row is None:
        raise NotFound("Meeting not found.")
    return row


def text_from_bytes(filename: str, data: bytes) -> tuple[str, str]:
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED:
        raise ValidationError(
            f"Unsupported file type '{suffix or '(none)'}'. Upload txt, md, pdf, or docx."
        )
    if not data:
        raise ValidationError("The file is empty. Nothing was imported.")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / f"upload{suffix}"
        path.write_bytes(data)
        try:
            pages = parse_file(path)
        except Exception as exc:
            raise ValidationError(f"Could not parse {filename}: {exc}") from None
    parts = []
    for page in pages:
        piece = (page.text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
        if piece:
            parts.append(piece)
    text = "\n\n".join(parts).strip()
    if not text:
        raise ValidationError(f"No text could be read from {filename}. Nothing was imported.")
    return text, suffix.lstrip(".")


def import_meeting(
    conn: sqlite3.Connection,
    *,
    filename: str,
    data: bytes,
    team_id: str,
    actor: str,
    role: str,
    acting_team_id: str | None,
) -> tuple[dict, bool]:
    """Store a meeting transcript. The same text is not imported twice.

    Returns (meeting, created). Extraction is a separate explicit step.
    The team is the one the reviewer selected, never a line inside the file.
    """
    require(role, "operations")
    from src.ops.permissions import assert_team_write

    assert_team_write(role, acting_team_id or team_id, team_id)
    if one(conn, "SELECT id FROM teams WHERE id = ?", (team_id,)) is None:
        raise ValidationError("Pick a team before importing. Nothing was imported.")
    text, kind = text_from_bytes(filename, data)
    digest = sha256_text(text)
    existing = one(conn, "SELECT * FROM meetings WHERE content_hash = ?", (digest,))
    if existing:
        return existing, False
    title = _title_from_text(text, filename)
    meeting_date = _date_line(text)
    meeting_id = new_id("mtg")
    with transaction(conn):
        conn.execute(
            """
            INSERT INTO meetings (
                id, team_id, title, meeting_date, source_filename, source_text,
                source_kind, content_hash, uploaded_by, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                meeting_id,
                team_id,
                title,
                meeting_date,
                Path(filename).name,
                text,
                kind,
                digest,
                actor,
                utcnow(),
            ),
        )
        audit(
            conn,
            actor=actor,
            role=role,
            action="import_meeting",
            entity_type="meeting",
            entity_id=meeting_id,
            after={"title": title, "filename": Path(filename).name, "team_id": team_id},
        )
    return get_meeting(conn, meeting_id, role), True


def extract_meeting(conn: sqlite3.Connection, meeting_id: str, provider, actor: str, role: str) -> dict:
    """Run the model and store proposals. Does not approve anything."""
    require(role, "operations")
    meeting = get_meeting(conn, meeting_id, role)
    text = meeting["source_text"]
    if not text.strip():
        raise ValidationError("The transcript is empty. Nothing was extracted.")
    try:
        raw = provider.complete_json(EXTRACT_SYSTEM, transcript_prompt(text))
    except ExtractionError as exc:
        conn.execute(
            "UPDATE meetings SET extraction_error = ? WHERE id = ?",
            (str(exc), meeting_id),
        )
        raise
    if not isinstance(raw, dict):
        message = "The model did not return a JSON object. No proposals were stored."
        conn.execute(
            "UPDATE meetings SET extraction_error = ? WHERE id = ?",
            (message, meeting_id),
        )
        raise ExtractionError(message)
    drafts = validate_extraction(text, raw)
    drafts = [draft for draft in drafts if _worth_storing(draft)]
    inserted, skipped = store_proposals(conn, meeting_id, drafts)
    conn.execute("UPDATE meetings SET extraction_error = NULL WHERE id = ?", (meeting_id,))
    with transaction(conn):
        audit(
            conn,
            actor=actor,
            role=role,
            action="extract_meeting",
            entity_type="meeting",
            entity_id=meeting_id,
            after={"inserted": inserted, "skipped_duplicates": skipped},
            note="Proposals are not approved records.",
        )
    return {"inserted": inserted, "skipped_duplicates": skipped, "drafts": len(drafts)}


def list_proposals(
    conn: sqlite3.Connection,
    role: str,
    meeting_id: str | None = None,
    status: str | None = None,
) -> list[dict]:
    require(role, "operations")
    sql = """
        SELECT p.*, e.quote, e.valid AS quote_valid, e.start_offset, e.end_offset,
               m.title AS meeting_title, m.meeting_date
        FROM proposals p
        LEFT JOIN evidence e ON e.id = p.evidence_id
        LEFT JOIN meetings m ON m.id = p.meeting_id
        WHERE 1=1
    """
    params: list = []
    if meeting_id:
        sql += " AND p.meeting_id = ?"
        params.append(meeting_id)
    if status:
        sql += " AND p.status = ?"
        params.append(status)
    sql += " ORDER BY p.rowid"
    return rows(conn, sql, tuple(params))


def _worth_storing(draft: dict) -> bool:
    payload = draft.get("payload") or {}
    if payload.get("name") or payload.get("text") or payload.get("title"):
        return True
    return bool(draft.get("flags"))


def _title_from_text(text: str, filename: str) -> str:
    for line in text.splitlines():
        if line.startswith("# "):
            return line[2:].strip()[:180]
    return Path(filename).stem.replace("_", " ")[:180]


def _date_line(text: str) -> str | None:
    for line in text.splitlines():
        if line.lower().startswith("date:"):
            from src.ops.evidence import parse_meeting_date

            return parse_meeting_date(line.split(":", 1)[1], text)
    return None
