"""Sync approved operational text into the aiml_ops Chroma collection.

SQLite is committed first. A failed sync stays pending and is never treated as
the current status, owner, deadline, or count. Rebuild touches aiml_ops only.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import chromadb

from src import config
from src.ops.db import one, rows, transaction
from src.ops.util import new_id, public_error, sha256_text, utcnow

PUBLIC_ORG_TYPES = {"policy", "role", "structure", "expectation", "handoff", "semester"}


def chunk_id(entity_type: str, entity_id: str) -> str:
    return f"ops:{entity_type}:{entity_id}"


def render_record(conn: sqlite3.Connection, entity_type: str, entity_id: str) -> dict | None:
    """Text snapshot of one approved record. None when it must not be indexed."""
    if entity_type == "task":
        row = one(
            conn,
            """
            SELECT t.*, tm.name AS team_name, p.name AS assignee_name
            FROM tasks t
            JOIN teams tm ON tm.id = t.team_id
            LEFT JOIN people p ON p.id = t.assignee_id
            WHERE t.id = ?
            """,
            (entity_id,),
        )
        if row is None:
            return None
        owner = row.get("assignee_name") or "no owner recorded"
        deadline = row.get("deadline") or "no deadline recorded"
        text = (
            f"Task {row['id']}: {row['title']}\n"
            f"Team: {row['team_name']}\n"
            f"Status: {row['status']}\n"
            f"Owner: {owner}\n"
            f"Deadline: {deadline}\n"
            f"Start date: {row.get('start_date') or 'not recorded'}\n"
            f"Blocker: {'yes' if row['blocker'] else 'no'} {row.get('blocker_note') or ''}\n"
            f"Description: {row.get('description') or ''}\n"
            f"Updated: {row['updated_at']}"
        )
        return {"text": text, "domain": "operations", "title": row["title"]}
    if entity_type == "decision":
        row = one(conn, "SELECT * FROM decisions WHERE id = ?", (entity_id,))
        if row is None:
            return None
        text = (
            f"Decision {row['id']}: {row['text']}\n"
            f"Rationale: {row.get('rationale') or 'not recorded'}\n"
            f"Support: {row['support']}"
        )
        return {"text": text, "domain": "operations", "title": row["text"][:80]}
    if entity_type == "commitment":
        row = one(conn, "SELECT * FROM commitments WHERE id = ?", (entity_id,))
        if row is None:
            return None
        text = (
            f"Commitment {row['id']}: contact {row['contact_name']}\n"
            f"Status: {row['status']}\n"
            f"Due: {row.get('due_date') or 'not recorded'}\n"
            f"Waiting on: {row.get('waiting_on') or 'not recorded'}\n"
            f"Next action: {row.get('next_action') or 'not recorded'}\n"
            f"Expected response: {row.get('expected_response') or 'not recorded'}"
        )
        return {"text": text, "domain": "operations", "title": row["contact_name"]}
    if entity_type == "org_document":
        row = one(conn, "SELECT * FROM org_documents WHERE id = ?", (entity_id,))
        if row is None or row["status"] != "approved":
            return None
        if row["doc_type"] not in PUBLIC_ORG_TYPES and row["status"] == "approved":
            domain = "operations"
        else:
            domain = "public" if row["doc_type"] in PUBLIC_ORG_TYPES else "operations"
        text = (
            f"Organization record {row['id']} ({row['doc_type']}, {row['status']}, "
            f"version {row['version']}): {row['title']}\n{row['body']}\n"
            f"Rationale: {row.get('rationale') or 'not recorded'}"
        )
        return {"text": text, "domain": domain, "title": row["title"]}
    if entity_type == "artifact":
        row = one(conn, "SELECT * FROM artifacts WHERE id = ?", (entity_id,))
        if row is None:
            return None
        text = (
            f"Artifact {row['id']}: {row['title']}\n"
            f"Kind: {row['kind']}\n"
            f"Reference: {row.get('ref') or 'not recorded'}\n"
            f"Note: {row.get('note') or 'not recorded'}\n"
            f"This is a local record. No external document was edited."
        )
        return {"text": text, "domain": "operations", "title": row["title"]}
    return None


def enqueue_entity(conn: sqlite3.Connection, entity_type: str, entity_id: str, op: str = "upsert") -> None:
    rendered = render_record(conn, entity_type, entity_id)
    if rendered is None:
        op = "delete"
        text = ""
        domain = "operations"
        digest = ""
    else:
        text = rendered["text"]
        domain = rendered["domain"]
        digest = sha256_text(text)[:16]
    existing = one(
        conn,
        "SELECT * FROM index_sync WHERE entity_type = ? AND entity_id = ?",
        (entity_type, entity_id),
    )
    now = utcnow()
    if existing and existing["status"] == "synced" and existing["content_hash"] == digest and existing["op"] == op:
        return
    if existing:
        conn.execute(
            """
            UPDATE index_sync
            SET op = ?, status = 'pending', payload_text = ?, content_hash = ?,
                domain = ?, updated_at = ?, last_error = NULL
            WHERE id = ?
            """,
            (op, text, digest, domain, now, existing["id"]),
        )
        return
    conn.execute(
        """
        INSERT INTO index_sync (
            id, entity_type, entity_id, op, status, attempts, payload_text,
            content_hash, domain, created_at, updated_at
        ) VALUES (?, ?, ?, ?, 'pending', 0, ?, ?, ?, ?, ?)
        """,
        (new_id("sync"), entity_type, entity_id, op, text, digest, domain, now, now),
    )


def process_sync(
    conn: sqlite3.Connection,
    embedder,
    chroma_path: Path | None = None,
    *,
    max_attempts: int = 5,
) -> dict:
    """Upsert or delete queued ops chunks. Failures stay in SQLite as failed."""
    path = Path(chroma_path) if chroma_path is not None else config.OPS_INDEX_DIR
    path.mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(path=str(path))
    _guard_collection_name()
    collection = _ops_collection(client, create=True)
    queued = rows(
        conn,
        """
        SELECT * FROM index_sync
        WHERE status IN ('pending', 'failed') AND attempts < ?
        ORDER BY updated_at
        """,
        (max_attempts,),
    )
    synced = 0
    failed = 0
    for item in queued:
        try:
            cid = chunk_id(item["entity_type"], item["entity_id"])
            if item["op"] == "delete" or not item.get("payload_text"):
                _delete_quiet(collection, cid)
            else:
                vector = embedder([item["payload_text"]])[0]
                collection.upsert(
                    ids=[cid],
                    documents=[item["payload_text"]],
                    embeddings=[vector],
                    metadatas=[
                        {
                            "entity_type": item["entity_type"],
                            "entity_id": item["entity_id"],
                            "domain": item["domain"],
                            "content_hash": item["content_hash"] or "",
                            "source": f"record:{item['entity_type']}:{item['entity_id']}",
                            "document_name": f"{item['entity_type']} {item['entity_id']}",
                        }
                    ],
                )
            with transaction(conn):
                conn.execute(
                    """
                    UPDATE index_sync
                    SET status = 'synced', last_error = NULL, updated_at = ?
                    WHERE id = ?
                    """,
                    (utcnow(), item["id"]),
                )
            synced += 1
        except Exception as exc:
            failed += 1
            conn.execute(
                """
                UPDATE index_sync
                SET status = 'failed', attempts = attempts + 1, last_error = ?, updated_at = ?
                WHERE id = ?
                """,
                (public_error(exc), utcnow(), item["id"]),
            )
    return {"synced": synced, "failed": failed, "collection": config.OPS_COLLECTION_NAME}


def rebuild_ops_from_sqlite(conn: sqlite3.Connection, embedder, chroma_path: Path | None = None) -> dict:
    """Replace aiml_ops from SQLite. Does not open the document collection for deletion."""
    path = Path(chroma_path) if chroma_path is not None else config.OPS_INDEX_DIR
    path.mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(path=str(path))
    _guard_collection_name()
    try:
        client.delete_collection(config.OPS_COLLECTION_NAME)
    except Exception:
        pass
    collection = client.create_collection(config.OPS_COLLECTION_NAME)
    records = []
    for entity_type, table in (
        ("task", "tasks"),
        ("decision", "decisions"),
        ("commitment", "commitments"),
        ("org_document", "org_documents"),
        ("artifact", "artifacts"),
    ):
        for row in rows(conn, f"SELECT id FROM {table}"):
            rendered = render_record(conn, entity_type, row["id"])
            if rendered is None:
                continue
            records.append((entity_type, row["id"], rendered))
    if records:
        vectors = embedder([item[2]["text"] for item in records])
        collection.add(
            ids=[chunk_id(item[0], item[1]) for item in records],
            documents=[item[2]["text"] for item in records],
            embeddings=vectors,
            metadatas=[
                {
                    "entity_type": item[0],
                    "entity_id": item[1],
                    "domain": item[2]["domain"],
                    "content_hash": sha256_text(item[2]["text"])[:16],
                    "source": f"record:{item[0]}:{item[1]}",
                    "document_name": f"{item[0]} {item[1]}",
                }
                for item in records
            ],
        )
    now = utcnow()
    with transaction(conn):
        conn.execute("DELETE FROM index_sync")
        for entity_type, entity_id, rendered in records:
            conn.execute(
                """
                INSERT INTO index_sync (
                    id, entity_type, entity_id, op, status, attempts, payload_text,
                    content_hash, domain, created_at, updated_at
                ) VALUES (?, ?, ?, 'upsert', 'synced', 0, ?, ?, ?, ?, ?)
                """,
                (
                    new_id("sync"),
                    entity_type,
                    entity_id,
                    rendered["text"],
                    sha256_text(rendered["text"])[:16],
                    rendered["domain"],
                    now,
                    now,
                ),
            )
    return {
        "upserted": len(records),
        "collection": config.OPS_COLLECTION_NAME,
        "document_collection_untouched": config.COLLECTION_NAME,
    }


def query_ops(embedding: list[float], chroma_path: Path | None = None, k: int = 4) -> tuple[list[dict], str]:
    """Return ops hits and a status of ok or missing. Distances stay in this lane."""
    path = Path(chroma_path) if chroma_path is not None else config.OPS_INDEX_DIR
    if not path.exists():
        return [], "missing"
    client = chromadb.PersistentClient(path=str(path))
    collection = _ops_collection(client, create=False)
    if collection is None:
        return [], "missing"
    count = collection.count()
    if count == 0:
        return [], "empty"
    result = collection.query(
        query_embeddings=[embedding],
        n_results=min(k, count),
        include=["documents", "metadatas", "distances"],
    )
    hits = []
    documents = (result.get("documents") or [[]])[0]
    metadatas = (result.get("metadatas") or [[]])[0]
    distances = (result.get("distances") or [[]])[0]
    for text, meta, distance in zip(documents, metadatas, distances):
        hits.append({"text": text, "metadata": dict(meta or {}), "distance": distance})
    return hits, "ok"


def split_fresh(conn: sqlite3.Connection, hits: list[dict]) -> tuple[list[dict], list[dict]]:
    fresh = []
    stale = []
    for hit in hits:
        meta = hit.get("metadata") or {}
        rendered = render_record(conn, meta.get("entity_type") or "", meta.get("entity_id") or "")
        current = sha256_text(rendered["text"])[:16] if rendered else None
        if rendered is None or meta.get("content_hash") != current:
            stale.append(hit)
        else:
            fresh.append(hit)
    return fresh, stale


def openai_embedder(texts: list[str]) -> list[list[float]]:
    from src.ingest import embed_texts
    from src.ops.providers import openai_client

    if not texts:
        return []
    return embed_texts(openai_client(), texts)


def _ops_collection(client, create: bool):
    _guard_collection_name()
    try:
        return client.get_collection(config.OPS_COLLECTION_NAME)
    except Exception:
        if not create:
            return None
        return client.create_collection(config.OPS_COLLECTION_NAME)


def _delete_quiet(collection, cid: str) -> None:
    try:
        collection.delete(ids=[cid])
    except Exception:
        return


def _guard_collection_name() -> None:
    if config.OPS_COLLECTION_NAME == config.COLLECTION_NAME:
        raise RuntimeError("The ops collection must stay separate from the document collection.")
