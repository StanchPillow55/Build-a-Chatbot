"""Small shared helpers. No I/O beyond the clock."""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import date, datetime, timezone

from src import config


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def today_iso() -> str:
    return date.today().isoformat()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha1_text(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def norm_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).strip()


def dumps(obj) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False)


def loads(text: str | None, default=None):
    if not text:
        return {} if default is None else default
    return json.loads(text)


def public_error(exc: BaseException) -> str:
    """Exception text with the API key removed if it ever appears."""
    text = f"{type(exc).__name__}: {exc}"
    secret = config.OPENAI_API_KEY
    if secret and secret in text:
        text = text.replace(secret, "[redacted]")
    return text[:800]


_STOP = {
    "a", "an", "the", "to", "for", "of", "and", "or", "on", "in", "with",
    "from", "by", "at", "as", "is", "was", "be", "this", "that", "it", "its",
    "what", "who", "when", "where", "which", "how", "many", "does", "do",
    "did", "are", "were", "the", "our", "your", "their", "about", "into",
    "status", "current", "please", "tell", "me", "club",
}


def content_tokens(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    return [w for w in words if w not in _STOP and len(w) > 2]
