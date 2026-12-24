"""Create or reset the local operations database from the fictional fixtures.

Usage:
    python -m src.ops.seed --reset
    python -m src.ops.seed --empty
"""

from __future__ import annotations

import argparse
import sys

from src import config
from src.ops.db import connect, migrate, wipe
from src.ops.story import run_story
from src.ops.util import public_error


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Seed the club operations database.")
    parser.add_argument("--reset", action="store_true", help="Delete operational rows, then load the demo.")
    parser.add_argument("--empty", action="store_true", help="Migrate only. Leave the database empty.")
    args = parser.parse_args(argv)
    conn = connect()
    migrate(conn)
    if args.empty:
        wipe(conn)
        print(f"Empty database ready at {config.OPS_DB_PATH}")
        return 0
    if args.reset:
        wipe(conn)
    run_story(conn)
    try:
        from src.ops.sync import openai_embedder, process_sync

        summary = process_sync(conn, openai_embedder, config.OPS_INDEX_DIR)
        print(f"Ops index sync: {summary}")
    except Exception as exc:
        print(f"Ops index sync left pending: {public_error(exc)}")
    print(f"Demo database ready at {config.OPS_DB_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
