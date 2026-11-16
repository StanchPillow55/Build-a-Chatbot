"""Versioned organization knowledge."""

from __future__ import annotations

import streamlit as st

from src.ops.db import rows
from src.ops.org import (
    approve_handoff_copy,
    assign_role,
    compare_versions,
    flag_conflict,
    generate_handoff,
    link_task_to_role,
    list_documents,
    revise_document,
    structure,
)
from src.ops.ui import acting_team, badge, database, reviewer, role, run

st.title("Organization")
st.caption("New versions are appended. Approved policy, notes, and AI interpretation stay distinct.")

conn = database()
try:
    chart = structure(conn, role())
    documents = list_documents(conn, role())
except Exception as exc:
    st.error(str(exc))
    conn.close()
    st.stop()

st.subheader("Structure")
if not chart["teams"]:
    st.info("No organization records yet.")
else:
    st.dataframe(chart["teams"], hide_index=True)
    st.dataframe(
        [{"name": person["name"], "team": person.get("team_name"), "reports to": person.get("reports_to_name"), "label": person.get("directory_role")} for person in chart["people"]],
        hide_index=True,
    )
    if chart["assignments"]:
        st.markdown("**Role assignments**")
        st.dataframe(chart["assignments"], hide_index=True)

st.subheader("Records")
if not documents:
    st.info("No organization documents are visible to this demo role.")
else:
    for doc in documents:
        st.markdown(f"**{doc['title']}** v{doc['version']} {badge(doc['status'])}", unsafe_allow_html=True)
        st.write(doc["body"])
        if doc.get("rationale"):
            st.caption(f"Rationale: {doc['rationale']}")

slugs = sorted({doc["slug"] for doc in documents})
if slugs:
    st.subheader("Compare versions")
    slug = st.selectbox("Record", slugs)
    versions = [doc["version"] for doc in documents if doc["slug"] == slug]
    left, right = st.columns(2)
    v1 = left.selectbox("Earlier", versions, key="v1")
    v2 = right.selectbox("Later", versions, index=len(versions) - 1, key="v2")
    if st.button("Compare"):
        result = run("Comparing...", lambda: compare_versions(conn, slug, int(v1), int(v2), role()))
        if result:
            st.code(result["diff"] or "(no textual difference)")

st.subheader("Record a change")
with st.form("revise"):
    slug_input = st.text_input("Slug", value="academic-lead")
    title = st.text_input("Title", value="Academic Lead")
    body = st.text_area("Body")
    status = st.selectbox("Status", ["notes", "approved", "ai_interpretation"])
    rationale = st.text_input("Why this changed")
    semester = st.text_input("Semester", value="Fall 2026")
    role_slug = st.text_input("Role slug", value="academic-lead")
    save = st.form_submit_button("Save as a new version")
if save:
    result = run(
        "Saving version...",
        lambda: revise_document(
            conn, slug=slug_input, doc_type="role", title=title, body=body, status=status,
            rationale=rationale or None, semester=semester or None, role_slug=role_slug or None,
            actor=reviewer(), role=role(),
        ),
    )
    if result:
        st.success(f"Saved version {result['version']}. Earlier versions were kept.")

tasks = []
try:
    tasks = rows(conn, "SELECT id, title FROM tasks ORDER BY title")
except Exception:
    tasks = []
if tasks:
    st.subheader("Link a task to a role")
    task_id = st.selectbox("Task", [task["id"] for task in tasks], format_func=lambda value: next(task["title"] for task in tasks if task["id"] == value))
    link_slug = st.text_input("Role slug for the task", value="academic-lead")
    if st.button("Link task"):
        result = run(
            "Linking...",
            lambda: link_task_to_role(conn, task_id, link_slug, actor=reviewer(), role=role(), acting_team_id=acting_team()),
        )
        if result is not None:
            st.success("Linked. The previous task row was updated and audited.")

if len(documents) >= 2:
    st.subheader("Flag a conflict")
    a = st.selectbox("First record", [doc["id"] for doc in documents], format_func=lambda value: next(f"{doc['title']} v{doc['version']}" for doc in documents if doc["id"] == value), key="flag-a")
    b = st.selectbox("Second record", [doc["id"] for doc in documents], format_func=lambda value: next(f"{doc['title']} v{doc['version']}" for doc in documents if doc["id"] == value), key="flag-b")
    note = st.text_input("What conflicts?")
    if st.button("Flag conflict"):
        result = run("Flagging...", lambda: flag_conflict(conn, a, b, note, actor=reviewer(), role=role()))
        if result:
            st.success("Flag saved. Neither document was overwritten.")

st.subheader("Handoff draft")
handoff_role = st.text_input("Role slug to summarize", value="academic-lead")
if st.button("Generate handoff draft"):
    result = run("Drafting handoff...", lambda: generate_handoff(conn, handoff_role, actor=reviewer(), role=role()))
    if result:
        st.warning("This draft is an AI interpretation, not approved policy.")
        st.write(result["body"])
        st.session_state["handoff_id"] = result["id"]
if st.session_state.get("handoff_id") and st.button("Approve handoff as a new version"):
    result = run(
        "Approving handoff...",
        lambda: approve_handoff_copy(conn, st.session_state["handoff_id"], actor=reviewer(), role=role()),
    )
    if result:
        st.success(f"Approved as version {result['version']}. The draft version remains an interpretation.")

people = rows(conn, "SELECT id, name FROM people ORDER BY name") if role() != "public" else []
if people:
    with st.form("assignment"):
        person = st.selectbox("Person", [item["id"] for item in people], format_func=lambda value: next(item["name"] for item in people if item["id"] == value))
        assigned = st.text_input("Assignment role slug", value="academic-lead")
        term = st.text_input("Assignment semester", value="Fall 2026")
        why = st.text_input("Assignment rationale")
        clicked = st.form_submit_button("Record role assignment")
    if clicked:
        result = run(
            "Recording assignment...",
            lambda: assign_role(
                conn, person_id=person, role_slug=assigned, team_id=acting_team(), semester=term,
                started_on=None, ended_on=None, rationale=why or None, actor=reviewer(), role=role(),
            ),
        )
        if result:
            st.success("Assignment recorded.")
conn.close()
