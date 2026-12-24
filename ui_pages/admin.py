"""Demo controls: seed, reset, index sync, and adapter health."""

from __future__ import annotations

import streamlit as st

from src import config
from src.ops.adapters import ADAPTER_NAMES, get_adapter
from src.ops.audit import list_audit
from src.ops.db import rows, wipe
from src.ops.story import run_story
from src.ops.sync import openai_embedder, process_sync, rebuild_ops_from_sqlite
from src.ops.ui import database, reviewer, role, run

st.title("Admin / Settings")
st.caption("Demo roles are not accounts. Reset deletes operational rows in the local SQLite file.")
st.write(f"Database: `{config.OPS_DB_PATH}`")
st.write(f"Document collection: `{config.COLLECTION_NAME}` · ops collection: `{config.OPS_COLLECTION_NAME}`")
st.write(f"Live integrations enabled: `{config.INTEGRATIONS_ENABLED}` (default off; mocks are what the app calls).")

if role() != "admin":
    st.warning("Switch the demo role to Admin to seed, reset, or rebuild the index.")

conn = database()
counts = {
    "meetings": rows(conn, "SELECT COUNT(*) AS n FROM meetings")[0]["n"],
    "tasks": rows(conn, "SELECT COUNT(*) AS n FROM tasks")[0]["n"],
    "proposals": rows(conn, "SELECT COUNT(*) AS n FROM proposals")[0]["n"],
    "commitments": rows(conn, "SELECT COUNT(*) AS n FROM commitments")[0]["n"],
}
st.json(counts)
if counts["tasks"] == 0 and counts["meetings"] == 0:
    st.info("The database is empty. Load the fictional demo or import a meeting.")

if st.button("Load fictional demo", disabled=role() != "admin"):
    result = run("Loading the demo story...", lambda: run_story(conn))
    if result:
        st.success(f"Demo loaded. Notebook task: {result.get('notebook_task_id')}")

confirm_empty = st.checkbox("I confirm wiping operational rows")
if st.button("Reset to empty database", disabled=role() != "admin"):
    if not confirm_empty:
        st.warning("Check the confirmation box first. Nothing was deleted.")
    else:
        run("Resetting...", lambda: wipe(conn))
        st.success("Operational rows were deleted. The schema is still there. Document index was not touched.")

confirm_reseed = st.checkbox("I confirm wiping and reloading the demo")
if st.button("Reset and reload demo", disabled=role() != "admin"):
    if not confirm_reseed:
        st.warning("Check the confirmation box first. Nothing was deleted.")
    else:
        def _reload():
            wipe(conn)
            return run_story(conn)
        result = run("Reloading...", _reload)
        if result:
            st.success("Demo reloaded from fixtures.")

st.subheader("Operational index")
st.caption("Sync updates the aiml_ops collection only. A failure leaves SQLite as the source of truth.")
queued = rows(conn, "SELECT status, COUNT(*) AS n FROM index_sync GROUP BY status")
if not queued:
    st.info("Nothing is queued for the ops index.")
else:
    st.dataframe(queued, hide_index=True)
if st.button("Retry index sync", disabled=role() != "admin"):
    result = run("Syncing...", lambda: process_sync(conn, openai_embedder, config.OPS_INDEX_DIR))
    if result:
        st.success(f"Synced {result['synced']}. Failed {result['failed']}.")
if st.button("Rebuild ops index from SQLite", disabled=role() != "admin"):
    result = run("Rebuilding aiml_ops...", lambda: rebuild_ops_from_sqlite(conn, openai_embedder, config.OPS_INDEX_DIR))
    if result:
        st.success(f"Rebuilt {result['upserted']} chunks in {result['collection']}. Left {result['document_collection_untouched']} alone.")

st.subheader("Adapter health (mocks)")
st.caption("These checks use the in-memory providers. They do not call Google, GitHub, or the website.")
if st.button("Check mock adapters"):
    health = []
    for name in ADAPTER_NAMES:
        adapter = get_adapter(name, use_mock=True)
        item = adapter.health()
        item["records"] = len(adapter.list_records())
        health.append(item)
    st.dataframe(health, hide_index=True)

st.subheader("Recent audit")
events = list_audit(conn, limit=50)
if not events:
    st.info("No audit events yet.")
else:
    st.dataframe(events, hide_index=True)
conn.close()
