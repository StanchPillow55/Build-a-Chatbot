"""Commitments and unsent follow-up drafts."""

from __future__ import annotations

from datetime import date

import streamlit as st

from src import config
from src.ops.commitments import (
    create_commitment,
    draft_followup,
    get_commitment,
    import_thread_text,
    list_commitments,
    review_draft,
    set_commitment_status,
)
from src.ops.db import rows
from src.ops.meetings import import_meeting
from src.ops.providers import MockProvider
from src.ops.review import approve_proposal
from src.ops.ui import acting_team, badge, database, reviewer, role, run

st.title("Follow-ups")
st.caption("Reminders are calculated here. Nothing on this page sends email or chat messages.")

conn = database()
today = date.today()
notice = st.session_state.pop("followup_notice", None)
if notice:
    st.success(notice)


def _refresh(message: str) -> None:
    st.session_state["followup_notice"] = message
    conn.close()
    st.rerun()
try:
    pending = list_commitments(conn, role(), queue="pending", today=today)
    overdue = list_commitments(conn, role(), queue="overdue", today=today)
    done = list_commitments(conn, role(), status="completed", today=today)
except Exception as exc:
    st.error(str(exc))
    conn.close()
    st.stop()

st.subheader("Pending")
if not pending:
    st.info("No pending commitments.")
else:
    for item in pending:
        st.markdown(f"**{item['contact_name']}** {badge(item['queue'])}", unsafe_allow_html=True)
        st.write(item["reminder"])

st.subheader("Overdue")
if not overdue:
    st.info("No overdue commitments.")
else:
    for item in overdue:
        st.markdown(f"**{item['contact_name']}** {badge('overdue')}", unsafe_allow_html=True)
        st.write(item["reminder"])

st.subheader("Completed")
if not done:
    st.info("No completed follow-ups yet.")
else:
    st.dataframe(
        [{"contact": item["contact_name"], "due": item.get("due_date"), "status": item["status"]} for item in done],
        hide_index=True,
    )

people = rows(conn, "SELECT id, name FROM people ORDER BY name")
tasks = rows(conn, "SELECT id, title FROM tasks ORDER BY title")
meetings = rows(conn, "SELECT id, title FROM meetings ORDER BY created_at DESC")

st.subheader("Manual entry")
with st.form("new_commitment"):
    contact = st.text_input("Contact")
    email = st.text_input("Email")
    expected = st.text_input("Expected response")
    action = st.text_input("Next action")
    due = st.text_input("Due date (YYYY-MM-DD)")
    waiting = st.text_input("Waiting on")
    owner = st.selectbox("Owner", ["(none)"] + [person["id"] for person in people], format_func=lambda value: "(none)" if value == "(none)" else next(person["name"] for person in people if person["id"] == value))
    task = st.selectbox("Related task", ["(none)"] + [item["id"] for item in tasks], format_func=lambda value: "(none)" if value == "(none)" else next(item["title"] for item in tasks if item["id"] == value))
    meeting = st.selectbox("Related meeting", ["(none)"] + [item["id"] for item in meetings], format_func=lambda value: "(none)" if value == "(none)" else next(item["title"] for item in meetings if item["id"] == value))
    save = st.form_submit_button("Save commitment")
if save:
    result = run(
        "Saving commitment...",
        lambda: create_commitment(
            conn,
            contact_name=contact,
            contact_email=email or None,
            actor=reviewer(),
            role=role(),
            acting_team_id=acting_team(),
            owner_team_id=acting_team(),
            owner_id=None if owner == "(none)" else owner,
            expected_response=expected or None,
            next_action=action or None,
            due_date=due or None,
            waiting_on=waiting or None,
            related_task_id=None if task == "(none)" else task,
            related_meeting_id=None if meeting == "(none)" else meeting,
            support="manual",
        ),
    )
    if result:
        _refresh(f"Saved {result['id']}. {result['reminder']}")

st.subheader("Example thread")
if st.button("Import community-center thread"):
    path = config.OPS_FIXTURES_DIR / "threads" / "community_center.txt"
    team = acting_team()
    if not team:
        st.warning("Select an acting team first. Nothing was imported.")
    else:
        meeting_row = run(
            "Importing thread...",
            lambda: import_meeting(
                conn, filename=path.name, data=path.read_bytes(), team_id=team,
                actor=reviewer(), role=role(), acting_team_id=team,
            ),
        )
        if meeting_row:
            st.success("Thread stored as a meeting. Extract and approve it on the Meetings page. Nothing was sent.")
            st.json(import_thread_text(path.read_text(encoding="utf-8")))

all_open = pending + overdue
if all_open:
    st.subheader("Draft and close")
    selected = st.selectbox("Commitment", options=[item["id"] for item in all_open], format_func=lambda cid: next(item["contact_name"] for item in all_open if item["id"] == cid))
    detail = get_commitment(conn, selected, role())
    st.write(detail["reminder"])
    if st.button("Draft follow-up"):
        draft = run("Drafting...", lambda: draft_followup(conn, selected, MockProvider(), actor=reviewer(), role=role()))
        if draft:
            _refresh("Draft stored for review. It has not been sent.")
    for draft in detail["drafts"]:
        st.markdown(f"Draft {badge(draft['status'])} via {draft['provider']}", unsafe_allow_html=True)
        st.text(draft["body"])
        if draft["status"] == "pending_review":
            left, right = st.columns(2)
            if left.button("Mark draft reviewed", key=f"ok-{draft['id']}"):
                reviewed = run(
                    "Reviewing draft...",
                    lambda: review_draft(conn, draft["id"], "approved", actor=reviewer(), role=role()),
                )
                if reviewed:
                    _refresh("Reviewed. Still not sent.")
            if right.button("Discard draft", key=f"no-{draft['id']}"):
                discarded = run(
                    "Discarding draft...",
                    lambda: review_draft(conn, draft["id"], "discarded", actor=reviewer(), role=role()),
                )
                if discarded:
                    _refresh("Discarded. Nothing was sent.")
    confirm_cancel = st.checkbox("I confirm cancel")
    left, right = st.columns(2)
    if left.button("Mark follow-up complete"):
        result = run(
            "Completing...",
            lambda: set_commitment_status(
                conn, selected, "completed", actor=reviewer(), role=role(),
                acting_team_id=acting_team(), owner_team_id=acting_team(),
            ),
        )
        if result:
            _refresh("Marked complete. No message was sent.")
    if right.button("Cancel commitment"):
        result = run(
            "Cancelling...",
            lambda: set_commitment_status(
                conn, selected, "cancelled", actor=reviewer(), role=role(),
                acting_team_id=acting_team(), owner_team_id=acting_team(), confirmed=confirm_cancel,
            ),
        )
        if result:
            _refresh("Cancelled. No message was sent.")
conn.close()
