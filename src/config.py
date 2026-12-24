"""Centralized configuration for the RAG MVP.

All model literals and tunable constants live here so that changing a model
or a retrieval parameter requires zero changes to application code. The rest
of the codebase imports from this module; it never hard-codes model names.
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

# Load .env from the repository root (one level above src/).
PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

# ---------------------------------------------------------------------------
# OpenAI configuration
# ---------------------------------------------------------------------------

# Secret. Loaded from .env; never committed. May be empty for ingest/eval
# code paths that only need to validate structure, but is required to make
# live API calls.
OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "")

# Generation model. Default is gpt-6-luna (current cheap/fast OpenAI model).
# Set OPENAI_CHAT_MODEL=gpt-4o-mini in .env as a fallback if account/model
# availability differs. Changing the model is an env change, not a code change.
OPENAI_CHAT_MODEL: str = os.getenv("OPENAI_CHAT_MODEL", "gpt-6-luna")

# Embedding model. Small and inexpensive; adequate for a one-semester corpus.
OPENAI_EMBEDDING_MODEL: str = os.getenv(
    "OPENAI_EMBEDDING_MODEL", "text-embedding-3-small"
)

# Optional OpenAI-compatible base URL (for example local Ollama). The SDK also
# reads OPENAI_BASE_URL from the environment. Empty uses the SDK default host.
OPENAI_BASE_URL: str = os.getenv("OPENAI_BASE_URL", "")

# ---------------------------------------------------------------------------
# Vector store (Chroma)
# ---------------------------------------------------------------------------

# Local persistent Chroma directory. This is DERIVED data: deleting it is safe,
# and `python -m src.ingest` regenerates it from the authoritative corpus.
INDEX_DIR: Path = PROJECT_ROOT / "index"

# Document collection. Ingestion drops and recreates ONLY this collection.
# The operational collection below must survive a document rebuild.
COLLECTION_NAME: str = "aiml_club_mvp"

# Operational chunks (approved records only). Retrieval aid, not the system of
# record. SQLite remains authoritative for status, owner, deadline, and counts.
OPS_COLLECTION_NAME: str = "aiml_ops"

# ---------------------------------------------------------------------------
# Corpus locations
# ---------------------------------------------------------------------------

# Default input directory for ingestion (the real, gitignored corpus).
DEFAULT_INPUT_DIR: Path = PROJECT_ROOT / "data" / "raw"

# Committed smoke-test corpus for `--input-dir data/sample`.
SAMPLE_INPUT_DIR: Path = PROJECT_ROOT / "data" / "sample"

# ---------------------------------------------------------------------------
# Operational system of record (SQLite). Gitignored DB; committed fixtures.
# ---------------------------------------------------------------------------

OPS_DIR: Path = PROJECT_ROOT / "data" / "ops"
OPS_DB_PATH: Path = Path(
    os.getenv("OPS_DB_PATH", "") or (OPS_DIR / "club.sqlite")
)

# Approved-record chunks belong to one database. A database chosen with
# OPS_DB_PATH gets its own index beside it, so two databases never read or
# rebuild each other's chunks. The document index is always INDEX_DIR.
def ops_index_dir(db_path: Path) -> Path:
    if db_path.resolve() == (OPS_DIR / "club.sqlite").resolve():
        return INDEX_DIR
    return db_path.with_name(f"{db_path.name}.index")


OPS_INDEX_DIR: Path = ops_index_dir(OPS_DB_PATH)
OPS_FIXTURES_DIR: Path = OPS_DIR / "fixtures"
OPS_UPLOAD_DIR: Path = OPS_DIR / "uploads"

# Local model used for meeting JSON extraction. Not a paid provider.
# `python -m src.ops.extract_smoke` falls back through installed Ollama tags.
OPS_EXTRACT_MODEL: str = os.getenv(
    "OPS_EXTRACT_MODEL", "qwen2.5:7b-instruct-q4_K_M"
)

# Live Google/GitHub/website adapters stay off unless this is explicitly set.
# The app uses in-process mocks through the same interface either way.
INTEGRATIONS_ENABLED: bool = os.getenv("INTEGRATIONS_ENABLED", "").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}

# ---------------------------------------------------------------------------
# Chunking
# ---------------------------------------------------------------------------

CHUNK_SIZE: int = 1000
CHUNK_OVERLAP: int = 150

# ---------------------------------------------------------------------------
# Retrieval
# ---------------------------------------------------------------------------

# Number of chunks to retrieve per query. Tunable here only.
TOP_K: int = 4

# ---------------------------------------------------------------------------
# RAG behavior
# ---------------------------------------------------------------------------

# One consistent, human-readable refusal message. When the model cannot answer
# from the supplied context it must return exactly this string, which lets the
# evaluation harness detect refusals deterministically instead of parsing prose.
INSUFFICIENT_CONTEXT_MESSAGE: str = (
    "I don't have enough information in the provided club documents to answer "
    "that question."
)
