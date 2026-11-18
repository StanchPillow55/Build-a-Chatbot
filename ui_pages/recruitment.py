"""Recruitment. Humans decide. Nothing is ranked or sent."""

from __future__ import annotations

import streamlit as st

from src import config
from src.ops.db import rows
from src.ops.recruitment import (
    add_applicant,
    add_interview,
    create_position,
    draft_notification,
    list_applicants,
    list_positions,
    record_decision,
    record_election,
    review_notification,
    set_eligibility,
    set_scheduling,
    store_resume,
)
from src.ops.ui import acting_team, badge, database, reviewer, role, run

st.title("Recruitment")
st.caption(
    "Multiple candidates for one role are ordinary competition. "
    "Eligibility, scheduling, and the human decision are separate. "
    "Nothing here ranks, rejects automatically, or sends a message."
)
st.caption("A local election entry is an auditable note, not a production-secure vote.")

conn = database()
notice = st.session_state.pop("recruit_notice", None)
if notice:
    st.success(notice)


def _refresh(message: str) -> None:
    st.session_state["recruit_notice"] = message
    conn.close()
    st.rerun()


try:
    positions = list_positions(conn, role())
except Exception as exc:
    st.error(str(exc))
    st.info("Switch the demo role to Recruitment-sensitive or Admin to open these records.")
    conn.close()
    st.stop()

teams = rows(conn, "SELECT id, name FROM teams ORDER BY name")
with st.form("position"):
    title = st.text_input("Position")
    description = st.text_area("Description")
    start = st.text_input("Period start", value="2026-09-01")
    end = st.text_input("Period end", value="2026-10-15")
    team = st.selectbox("Team", [team["id"] for team in teams] or [""], format_func=lambda value: next((team["name"] for team in teams if team["id"] == value), "—"))
    save = st.form_submit_button("Create position")
if save and title.strip():
    result = run(
        "Creating position...",
        lambda: create_position(
            conn, title=title, description=description, team_id=team or None,
            period_start=start, period_end=end, actor=reviewer(), role=role(),
        ),
    )
    if result:
        _refresh(f"Position {result['title']} is open.")

if not positions:
    st.info("No positions yet.")
    conn.close()
    st.stop()

position_id = st.selectbox("Open position", [item["id"] for item in positions], format_func=lambda value: next(item["title"] for item in positions if item["id"] == value))
applicants = list_applicants(conn, role(), position_id)
st.caption("Applicants are listed alphabetically. There is no score column.")
if not applicants:
    st.info("No applicants yet.")
else:
    st.dataframe(
        [{
            "name": item["name"],
            "completeness": item["completeness"],
            "missing": item.get("missing_items"),
            "eligibility": item["eligibility"],
            "scheduling": item["scheduling_status"],
            "decision": (item["decisions"][0]["decision"] if item["decisions"] else "pending"),
        } for item in applicants],
        hide_index=True,
    )

with st.form("applicant"):
    name = st.text_input("Applicant name")
    email = st.text_input("Applicant email")
    add = st.form_submit_button("Add applicant")
if add and name.strip():
    result = run("Adding applicant...", lambda: add_applicant(conn, position_id=position_id, name=name, email=email or None, actor=reviewer(), role=role()))
    if result:
        _refresh(f"{result['name']} is {result['completeness']}. Missing: {result.get('missing_items') or 'nothing'}.")

if applicants:
    applicant_id = st.selectbox("Applicant", [item["id"] for item in applicants], format_func=lambda value: next(item["name"] for item in applicants if item["id"] == value))
    current_applicant = next(item for item in applicants if item["id"] == applicant_id)
    stored_decision = current_applicant["decisions"][0] if current_applicant.get("decisions") else None
    resume = st.file_uploader("Resume (txt or md)", type=["txt", "md"])
    if resume is not None and st.button("Store resume"):
        result = run(
            "Storing resume...",
            lambda: store_resume(conn, applicant_id, resume.name, resume.getvalue(), actor=reviewer(), role=role(), upload_dir=config.OPS_UPLOAD_DIR),
        )
        if result:
            _refresh(f"Completeness is now {result['completeness']}.")
    eligibility_options = ["not_reviewed", "eligible", "ineligible"]
    eligibility_key = f"eligibility-{applicant_id}"
    if eligibility_key not in st.session_state:
        stored_eligibility = current_applicant.get("eligibility") or "not_reviewed"
        st.session_state[eligibility_key] = stored_eligibility if stored_eligibility in eligibility_options else "not_reviewed"
    eligibility = st.selectbox("Eligibility", eligibility_options, key=eligibility_key)
    if st.button("Save eligibility"):
        saved = run("Saving eligibility...", lambda: set_eligibility(conn, applicant_id, eligibility, actor=reviewer(), role=role()))
        if saved:
            _refresh("Eligibility saved. This is not a hiring decision.")
    scheduling_options = ["not_scheduled", "scheduled", "complete"]
    scheduling_key = f"scheduling-{applicant_id}"
    if scheduling_key not in st.session_state:
        stored_scheduling = current_applicant.get("scheduling_status") or "not_scheduled"
        st.session_state[scheduling_key] = stored_scheduling if stored_scheduling in scheduling_options else "not_scheduled"
    scheduling = st.selectbox("Scheduling", scheduling_options, key=scheduling_key)
    if st.button("Save scheduling"):
        saved = run("Saving scheduling...", lambda: set_scheduling(conn, applicant_id, scheduling, actor=reviewer(), role=role()))
        if saved:
            _refresh("Scheduling saved. This is not a hiring decision.")
    with st.form("interview"):
        interviewer = st.text_input("Interviewer", value=reviewer())
        when = st.text_input("Interview date")
        notes = st.text_area("Human notes")
        experience = st.text_input("Rubric: experience notes")
        availability = st.text_input("Rubric: availability notes")
        questions = st.text_input("Rubric: questions they asked")
        save_interview = st.form_submit_button("Save interview")
    if save_interview:
        result = run(
            "Saving interview...",
            lambda: add_interview(
                conn, applicant_id=applicant_id, interviewer=interviewer, occurred_on=when or None,
                notes=notes, rubric={"experience": experience, "availability": availability, "questions": questions},
                actor=reviewer(), role=role(),
            ),
        )
        if result:
            _refresh("Interview stored. It was not scored into a ranking.")
    decision_options = ["pending", "selected", "not_selected"]
    decision_key = f"decision-{applicant_id}"
    rationale_key = f"rationale-{applicant_id}"
    if decision_key not in st.session_state:
        stored_value = stored_decision["decision"] if stored_decision else "pending"
        st.session_state[decision_key] = stored_value if stored_value in decision_options else "pending"
    if rationale_key not in st.session_state:
        st.session_state[rationale_key] = (stored_decision.get("rationale") or "") if stored_decision else ""
    decision = st.selectbox("Human decision", decision_options, key=decision_key)
    rationale = st.text_input("Decision rationale", key=rationale_key)
    if stored_decision:
        st.caption(
            f"Stored decision: {stored_decision['decision']} by {stored_decision.get('decider') or '—'}. "
            "The form opens on that decision. A blank rationale does not erase the stored reason."
        )
    if st.button("Record human decision"):
        result = run(
            "Recording decision...",
            lambda: record_decision(
                conn, applicant_id=applicant_id, position_id=position_id, decision=decision,
                rationale=rationale, decider=reviewer(), actor=reviewer(), role=role(),
            ),
        )
        if result:
            _refresh(f"Recorded {result['decision']} by {result['decider']}. No message was sent.")
    if st.button("Draft notification"):
        draft = run("Drafting notification...", lambda: draft_notification(conn, applicant_id, actor=reviewer(), role=role()))
        if draft:
            st.warning("Unsent draft:")
            st.text(draft["body"])
            st.session_state["notice_id"] = draft["id"]
    if st.session_state.get("notice_id") and st.button("Mark notification reviewed"):
        result = run("Reviewing...", lambda: review_notification(conn, st.session_state["notice_id"], "reviewed", actor=reviewer(), role=role()))
        if result:
            st.success("Marked reviewed. Still not sent.")

st.subheader("Local election record")
with st.form("election"):
    election_title = st.text_input("Election title", value="Fall 2026 sample record")
    semester = st.text_input("Semester", value="Fall 2026")
    candidate = st.text_input("Candidate name")
    tally = st.number_input("Typed tally", min_value=0, step=1)
    note = st.text_area("Note", value="Officers typed this tally. This is not a production-secure voting system.")
    save_election = st.form_submit_button("Record election entry")
if save_election and candidate.strip():
    result = run(
        "Recording election...",
        lambda: record_election(
            conn, title=election_title, semester=semester, note=note, recorded_by=reviewer(),
            entries=[{"candidate_name": candidate, "recorded_tally": int(tally), "note": "Typed by an officer."}],
            actor=reviewer(), role=role(),
        ),
    )
    if result:
        _refresh("Stored as a local audit record. It did not decide an election.")
elections = rows(conn, "SELECT * FROM elections ORDER BY created_at DESC")
if elections:
    st.dataframe(elections, hide_index=True)
conn.close()
