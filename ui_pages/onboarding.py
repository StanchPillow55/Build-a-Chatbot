"""Onboarding checklists and a read-only chat grounded in that officer's records."""

from __future__ import annotations

import streamlit as st

from src.ops.adapters import get_adapter
from src.ops.chat import answer_club_query
from src.ops.db import rows
from src.ops.onboarding import complete_onboarding, list_onboardings, person_context, refresh_simulated_drive, set_checklist, start_onboarding
from src.ops.ui import acting_team, badge, database, reviewer, role, run

st.title("Onboarding")
st.caption("Drive access is a simulated checklist. This page does not change Google Drive.")

conn = database()
notice = st.session_state.pop("onboarding_notice", None)
if notice:
    st.success(notice)


def _refresh(message: str) -> None:
    st.session_state["onboarding_notice"] = message
    conn.close()
    st.rerun()


try:
    onboardings = list_onboardings(conn, role())
except Exception as exc:
    st.error(str(exc))
    conn.close()
    st.stop()

people = rows(conn, "SELECT id, name FROM people ORDER BY name")
positions = rows(conn, "SELECT id, title FROM positions ORDER BY title")
with st.form("start"):
    person = st.selectbox("Person", [item["id"] for item in people] or [""], format_func=lambda value: next((item["name"] for item in people if item["id"] == value), "—"))
    position = st.selectbox("Position", ["(none)"] + [item["id"] for item in positions], format_func=lambda value: "(none)" if value == "(none)" else next(item["title"] for item in positions if item["id"] == value))
    role_slug = st.text_input("Role slug", value="academic-workshop-aide")
    accepted = st.text_input("Accepted on", value="2026-10-20")
    start = st.form_submit_button("Start onboarding")
if start and person:
    result = run(
        "Starting onboarding...",
        lambda: start_onboarding(
            conn, person_id=person, position_id=None if position == "(none)" else position,
            role_slug=role_slug, accepted_on=accepted, actor=reviewer(), role=role(),
        ),
    )
    if result:
        _refresh(f"Onboarding {result['id']} is {result['status']}.")

if not onboardings:
    st.info("No onboarding records yet.")
    conn.close()
    st.stop()

selected = st.selectbox(
    "Onboarding",
    [item["id"] for item in onboardings],
    format_func=lambda value: next(f"{item['person_name']} · {item['role_slug']} · {item['status']}" for item in onboardings if item["id"] == value),
)
current = next(item for item in onboardings if item["id"] == selected)
st.markdown(badge(current["status"]), unsafe_allow_html=True)
context = person_context(conn, current["person_id"], role())
st.subheader("Role and assigned work")
if context["roles"]:
    for assignment in context["roles"]:
        ended = assignment.get("ended_on") or "still current"
        st.markdown(
            f"**{assignment['role_slug']}** ({assignment.get('semester') or 'semester not recorded'}), "
            f"started {assignment.get('started_on') or 'not recorded'}, ended {ended}."
        )
else:
    st.info("No role assignment is recorded for this person.")
if context["tasks"]:
    for task in context["tasks"]:
        st.markdown(
            f"- **{task['title']}** — {task['status'].replace('_', ' ')}, "
            f"deadline {task.get('deadline') or 'not recorded'}"
        )
else:
    st.info("No assigned task is recorded.")
for item in current["checklist"]:
    st.markdown(f"**{item['title']}** {badge(item['status'])}", unsafe_allow_html=True)
    if item.get("detail"):
        st.caption(item["detail"])
    new_status = st.selectbox("Status", ["pending", "submitted", "complete", "waived"], index=["pending", "submitted", "complete", "waived"].index(item["status"]), key=f"status-{item['id']}")
    if st.button("Update item", key=f"update-{item['id']}"):
        result = run("Updating checklist...", lambda item_id=item["id"], status=new_status: set_checklist(conn, item_id, status, actor=reviewer(), role=role()))
        if result:
            _refresh(f"{item['title']} is {result['status']}.")

if st.button("Refresh simulated Drive checklist"):
    result = run(
        "Checking the mock Drive...",
        lambda: refresh_simulated_drive(conn, current["id"], get_adapter("drive", use_mock=True), actor=reviewer(), role=role()),
    )
    if result:
        _refresh(result["detail"])

confirm = st.checkbox("I confirm onboarding is complete")
if st.button("Complete onboarding"):
    result = run(
        "Completing...",
        lambda: complete_onboarding(conn, current["id"], actor=reviewer(), role=role(), confirmed=confirm),
    )
    if result:
        _refresh("Onboarding is complete.")

st.subheader("Ask about this officer's role")
st.caption("The question is read against approved records. It does not change the checklist.")
question = st.text_input("Question", value="What is on my checklist and what work is assigned?")
if st.button("Ask onboarding question"):
    answer = run(
        "Reading approved records...",
        lambda: answer_club_query(conn, question, role(), onboarding_person_id=current["person_id"]),
    )
    if answer:
        st.write(answer.answer)
        for source in answer.sources:
            st.markdown(f"- **[{source.label}]** {source.document_name} `{source.source}`")
conn.close()
