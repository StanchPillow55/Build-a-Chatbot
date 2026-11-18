"""Team objectives, work, blockers, and artifact records."""

from __future__ import annotations

from datetime import date

import streamlit as st

from src.ops.db import rows
from src.ops.teams import add_artifact, add_objective, ensure_person, team_dashboard
from src.ops.ui import acting_team, badge, database, reviewer, role, run

st.title("Teams")
st.caption("Objectives and task records. Artifact links are records, not live edits.")

conn = database()
notice = st.session_state.pop("team_notice", None)
if notice:
    st.success(notice)


def _refresh(message: str) -> None:
    st.session_state["team_notice"] = message
    conn.close()
    st.rerun()


teams = rows(conn, "SELECT id, name FROM teams ORDER BY name")
if not teams:
    st.info("No teams yet. Load the demo from Admin/Settings.")
    conn.close()
    st.stop()

team_id = st.selectbox("Team", options=[team["id"] for team in teams], index=max(0, [team["id"] for team in teams].index(acting_team()) if acting_team() in [team["id"] for team in teams] else 0), format_func=lambda value: next(team["name"] for team in teams if team["id"] == value))
try:
    board = team_dashboard(conn, team_id, role(), date.today())
except Exception as exc:
    st.error(str(exc))
    conn.close()
    st.stop()

st.subheader(board["team"]["name"])
st.write(board["team"].get("mission") or "_No mission recorded._")

st.markdown("**Chief objectives**")
if not board["objectives"]:
    st.info("No objectives recorded for this team.")
else:
    for item in board["objectives"]:
        st.markdown(f"- **{item['title']}** ({item.get('semester') or 'undated'}): {item.get('detail') or ''}")

left, right = st.columns(2)
with left:
    st.markdown("**Overdue**")
    if not board["overdue"]:
        st.info("No overdue tasks.")
    for task in board["overdue"]:
        st.markdown(f"- {task['title']} · due {task['deadline']} {badge(task['status'])}", unsafe_allow_html=True)
with right:
    st.markdown("**Blockers**")
    if not board["blockers"]:
        st.info("No blockers.")
    for task in board["blockers"]:
        st.markdown(f"- {task['title']}: {task.get('blocker_note') or 'blocked'}")

st.markdown("**Workstreams**")
if board["tasks"]:
    st.dataframe(
        [{"title": task["title"], "status": task["status"], "owner": task.get("assignee_name") or "—", "deadline": task.get("deadline") or "—", "id": task["id"]} for task in board["tasks"]],
        hide_index=True,
    )
else:
    st.info("This team has no tasks.")

st.markdown("**Cross-team dependencies**")
if not board["dependencies"]:
    st.info("No cross-team dependencies recorded.")
else:
    st.dataframe(board["dependencies"], hide_index=True)

st.markdown("**Deliverable history**")
if not board["deliverables"]:
    st.info("No deliverables recorded.")
else:
    st.dataframe(board["deliverables"], hide_index=True)

st.markdown("**Decisions**")
if not board["decisions"]:
    st.info("No approved decisions for this team.")
else:
    for decision in board["decisions"]:
        st.markdown(f"- {decision['text']}")
        if decision.get("rationale"):
            st.caption(f"Rationale: {decision['rationale']}")

st.markdown("**Artifacts**")
if not board["artifacts"]:
    st.info("No artifact records.")
else:
    st.dataframe(board["artifacts"], hide_index=True)

with st.form("artifact"):
    title = st.text_input("Artifact title")
    kind = st.selectbox("Kind", ["slides", "notebook", "doc", "repo", "other"])
    ref = st.text_input("Reference (a record, not a live edit)")
    note = st.text_input("Note")
    save = st.form_submit_button("Add artifact record")
if save:
    result = run(
        "Saving artifact...",
        lambda: add_artifact(
            conn, team_id=team_id, task_id=None, kind=kind, title=title, ref=ref, note=note,
            actor=reviewer(), role=role(),
        ),
    )
    if result:
        _refresh(f"Recorded {result['ref']}. No external document was edited.")

with st.form("objective"):
    objective = st.text_input("Objective")
    detail = st.text_input("Detail")
    semester = st.text_input("Semester", value="Fall 2026")
    add = st.form_submit_button("Add objective")
if add:
    result = run(
        "Saving objective...",
        lambda: add_objective(conn, team_id=team_id, title=objective, detail=detail, semester=semester, actor=reviewer(), role=role()),
    )
    if result:
        _refresh("Objective saved.")

with st.form("person"):
    st.caption("Directory entry. This does not grant a demo role.")
    name = st.text_input("Person name")
    email = st.text_input("Email")
    directory_role = st.text_input("Directory label")
    add_person = st.form_submit_button("Add person")
if add_person:
    result = run(
        "Adding person...",
        lambda: ensure_person(
            conn, name=name, email=email or None, directory_role=directory_role or None,
            team_id=team_id, reports_to_id=None, availability=None, interests=None, goals=None,
            actor=reviewer(), role="admin" if role() == "admin" else role(),
        ),
    )
    if result:
        _refresh(f"Directory has {result['name']}.")
conn.close()
