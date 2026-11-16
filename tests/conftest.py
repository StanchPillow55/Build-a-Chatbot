"""Shared fixtures. Tests never open the developer's club.sqlite or index."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from src.ops.db import connect, migrate


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "club.sqlite"


@pytest.fixture
def conn(db_path: Path):
    connection = connect(db_path)
    migrate(connection)
    yield connection
    connection.close()


def fake_embed(texts: list[str], dim: int = 32) -> list[list[float]]:
    vectors = []
    for text in texts:
        digest = hashlib.sha256(text.encode("utf-8")).digest()
        vectors.append([byte / 255 for byte in digest[:dim]])
    return vectors
