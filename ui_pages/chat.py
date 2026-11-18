"""Chat over documents and approved operational records."""

from __future__ import annotations

import time

import streamlit as st

from src import config
from src.ops.chat import answer_club_query
from src.ops.providers import OpenAICompatibleProvider
from src.ops.sync import openai_embedder
from src.ops.ui import badge, database, role

st.title("Chat")
st.caption(
    "Document questions use the club index. Narrative questions also search approved "
    "operational records. Status, owner, deadline, and counts come from SQLite. "
    "Pending proposals are not facts."
)
st.caption(
    f"Chat model: `{config.OPENAI_CHAT_MODEL}` · "
    f"Embeddings: `{config.OPENAI_EMBEDDING_MODEL}` · demo role: `{role()}`"
)

if "chat_history" not in st.session_state:
    st.session_state["chat_history"] = []

for turn in st.session_state["chat_history"]:
    with st.chat_message(turn["role"]):
        st.markdown(turn["content"])

query = st.chat_input("Ask about documents or approved club records...")
if not query:
    st.stop()

st.session_state["chat_history"].append({"role": "user", "content": query})
with st.chat_message("user"):
    st.write(query)

with st.chat_message("assistant"):
    start = time.perf_counter()
    conn = database()
    try:
        provider = OpenAICompatibleProvider(config.OPENAI_CHAT_MODEL)

        def completer(system: str, user: str) -> str:
            return provider.complete_text(system, user)

        with st.spinner("Looking up documents and approved records..."):
            result = answer_club_query(
                conn,
                query,
                role(),
                completer=completer,
                embedder=openai_embedder,
            )
        error = None
    except Exception as exc:
        result = None
        error = f"{type(exc).__name__}: {exc}"
        if config.OPENAI_API_KEY and config.OPENAI_API_KEY in error:
            error = error.replace(config.OPENAI_API_KEY, "[redacted]")
    finally:
        conn.close()
    latency = time.perf_counter() - start
    if error:
        st.error(f"Request failed: {error}")
        st.info("If the index is missing, run `python -m src.ingest`. Operational answers still work from SQLite.")
    else:
        st.write(result.answer)
        if result.permission_denied:
            st.warning("This demo role cannot see that material. Nothing sensitive was retrieved.")
        st.subheader("Sources")
        if result.insufficient_context and not result.sources:
            st.write("_No sources: nothing approved was enough to answer._")
        elif result.sources:
            for source in result.sources:
                page = f", page {source.page_number}" if source.page_number is not None else ""
                st.markdown(f"- **[{source.label}]** {source.document_name}{page} `{source.source}`")
        else:
            st.write("_The answer cited no sources._")
        for warning in result.warnings:
            st.warning(warning)
        with st.expander("Debug panel", expanded=False):
            st.markdown(f"**Approximate latency:** {latency:.2f}s")
            st.markdown(f"**insufficient_context:** `{result.insufficient_context}`")
            st.markdown("Document distances and operational-record distances are separate lanes.")
            st.json(result.lanes)
        st.session_state["chat_history"].append({"role": "assistant", "content": result.answer})
