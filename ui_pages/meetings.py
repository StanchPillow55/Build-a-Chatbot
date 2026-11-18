"""Upload notes, extract proposals, and review them."""

from __future__ import annotations

import json

import streamlit as st

from src import config
from src.ops.db import rows
from src.ops.extract import flags_of, payload_of
from src.ops.meetings import extract_meeting, get_meeting, import_meeting, list_meetings, list_proposals
from src.ops.providers import MockProvider, OpenAICompatibleProvider, pick_json_model
from src.ops.review import (
    approve_clean_proposals,
    approve_proposal,
    edit_proposal,
    reject_proposal,
    retarget_proposal,
    split_proposal,
)
from src.ops.tasks import list_tasks, propose_matches
from src.ops.ui import acting_team, badge, database, reviewer, role, run, show_badge

st.title("Meetings")
st.caption("Extractions stay proposals until a named reviewer approves them.")

conn = database()
notice = st.session_state.pop("meeting_notice", None)
if notice:
    st.success(notice)


def _refresh(message: str, meeting_id: str | None = None) -> None:
    st.session_state["meeting_notice"] = message
    if meeting_id:
        st.session_state["selected_meeting"] = meeting_id
    conn.close()
    st.rerun()
try:
    meetings = list_meetings(conn, role())
except Exception as exc:
    st.error(str(exc))
    st.stop()

if not meetings and not acting_team():
    st.info("Load the demo or add a team from Admin/Settings before importing notes.")

with st.form("paste_meeting"):
    st.subheader("Import notes")
    pasted = st.text_area("Paste transcript (txt/markdown)", height=160)
    uploaded = st.file_uploader("Or upload txt, md, pdf, or docx", type=["txt", "md", "pdf", "docx"])
    fixture_names = sorted(path.name for path in (config.OPS_FIXTURES_DIR / "meetings").glob("*.md"))
    fixture = st.selectbox("Or import a fictional fixture", ["(none)"] + fixture_names)
    submitted = st.form_submit_button("Import meeting")
if submitted:
    team_id = acting_team()
    if not team_id:
        st.error("Select an acting team in the sidebar first. Nothing was imported.")
    elif uploaded is not None:
        def _upload():
            return import_meeting(
                conn, filename=uploaded.name, data=uploaded.getvalue(), team_id=team_id,
                actor=reviewer(), role=role(), acting_team_id=team_id,
            )
        result = run("Importing upload...", _upload)
        if result:
            _refresh(f"Imported {result[0]['title']}. Created new row: {result[1]}.", result[0]["id"])
    elif fixture != "(none)":
        path = config.OPS_FIXTURES_DIR / "meetings" / fixture
        result = run(
            "Importing fixture...",
            lambda: import_meeting(
                conn, filename=path.name, data=path.read_bytes(), team_id=team_id,
                actor=reviewer(), role=role(), acting_team_id=team_id,
            ),
        )
        if result:
            _refresh(f"{'Created' if result[1] else 'Already had'} {result[0]['title']}.", result[0]["id"])
    elif pasted.strip():
        result = run(
            "Importing pasted notes...",
            lambda: import_meeting(
                conn, filename="pasted.md", data=pasted.encode(), team_id=team_id,
                actor=reviewer(), role=role(), acting_team_id=team_id,
            ),
        )
        if result:
            _refresh(f"{'Created' if result[1] else 'Already had'} {result[0]['title']}.", result[0]["id"])
    else:
        st.warning("Add notes, a file, or a fixture. Nothing was imported.")

meetings = []
try:
    meetings = list_meetings(conn, role())
except Exception as exc:
    st.error(str(exc))

if not meetings:
    st.info("No meetings yet. Import notes above. This empty state is expected on a fresh database.")
    conn.close()
    st.stop()

meeting_ids = [meeting["id"] for meeting in meetings]
if st.session_state.get("selected_meeting") not in meeting_ids:
    st.session_state.pop("selected_meeting", None)
choice = st.selectbox(
    "Meeting",
    options=meeting_ids,
    format_func=lambda meeting_id: next(
        f"{meeting['meeting_date'] or 'undated'} — {meeting['title']}" for meeting in meetings if meeting["id"] == meeting_id
    ),
    key="selected_meeting",
)
meeting = get_meeting(conn, choice, role())
st.markdown(f"**Source:** {meeting.get('source_filename') or 'pasted'} · team id `{meeting['team_id']}`")
if meeting.get("extraction_error"):
    st.error(meeting["extraction_error"])
with st.expander("Source text", expanded=False):
    st.text(meeting["source_text"][:4000])

use_model = st.checkbox("Use local Ollama for extraction (otherwise the deterministic parser)", value=False)
if st.button("Extract proposals"):
    def _extract():
        if use_model:
            model = pick_json_model()
            provider = OpenAICompatibleProvider(model)
        else:
            provider = MockProvider()
        return extract_meeting(conn, meeting["id"], provider, reviewer(), role())
    summary = run("Extracting...", _extract)
    if summary:
        _refresh(f"Stored {summary['inserted']} proposals. Skipped {summary['skipped_duplicates']} duplicates. Nothing was approved.")

if st.button("Approve source-supported items"):
    summary = run(
        "Approving clean items...",
        lambda: approve_clean_proposals(
            conn, meeting["id"], actor=reviewer(), role=role(), acting_team_id=acting_team(),
        ),
    )
    if summary:
        _refresh(f"Approved {len(summary['approved'])}. Skipped {len(summary['skipped'])} that need a match or a fix.")

proposals = list_proposals(conn, role(), meeting_id=meeting["id"])
if not proposals:
    st.info("No proposals yet. Extract the meeting to see candidates. They are not facts until approved.")
else:
    tasks = []
    try:
        tasks = list_tasks(conn, role())
    except Exception:
        tasks = []
    for proposal in proposals:
        payload = payload_of(proposal)
        flags = flags_of(proposal)
        st.markdown("---")
        st.markdown(
            f"**{proposal['kind']}** {badge(proposal['status'])} {badge(proposal['support'])}",
            unsafe_allow_html=True,
        )
        st.json(payload)
        st.caption("Evidence quote (must be in the source unless a reviewer attests a manual edit)")
        st.code(proposal.get("quote") or "(none)")
        if flags:
            st.warning("Flags: " + ", ".join(flags))
        if proposal["status"] not in {"pending", "needs_review"}:
            st.caption(f"Reviewed by {proposal.get('reviewer') or '—'} at {proposal.get('reviewed_at') or '—'}")
            continue
        match = propose_matches(conn, payload.get("title") or "", role=role())
        if match["candidates"]:
            st.caption("Match candidates (not applied until you confirm)")
            st.dataframe(
                [{"title": item["title"], "lexical": item["lexical"], "reasons": ",".join(item["reasons"])} for item in match["candidates"]],
                hide_index=True,
            )
            if match["ambiguous"]:
                st.warning("These candidates are close. Pick one explicitly.")
        target = None
        if tasks:
            target = st.selectbox(
                "Target task",
                options=[""] + [task["id"] for task in tasks],
                format_func=lambda task_id: "—" if not task_id else next(task["title"] for task in tasks if task["id"] == task_id),
                key=f"target-{proposal['id']}",
            )
        confirm_match = st.checkbox("I confirm this match", key=f"confirm-{proposal['id']}")
        accept_inferred = st.checkbox("I reviewed inferred dates", key=f"inferred-{proposal['id']}")
        cols = st.columns(4)
        if cols[0].button("Approve", key=f"approve-{proposal['id']}"):
            result = run(
                "Approving...",
                lambda: approve_proposal(
                    conn, proposal["id"], actor=reviewer(), role=role(), acting_team_id=acting_team(),
                    confirm_target=confirm_match, target_task_id=target or None, accept_inferred=accept_inferred,
                ),
            )
            if result:
                _refresh(f"Approved as {result['entity_type']} {result['entity_id']}.")
        if cols[1].button("Reject", key=f"reject-{proposal['id']}"):
            if st.session_state.get(f"reject-confirm-{proposal['id']}"):
                result = run(
                    "Rejecting...",
                    lambda: reject_proposal(
                        conn, proposal["id"], actor=reviewer(), role=role(),
                        acting_team_id=acting_team(), confirmed=True,
                    ),
                )
                if result:
                    _refresh("Rejected. It will not be treated as a fact.")
            else:
                st.warning("Check the confirmation box, then reject again. Nothing was changed.")
        st.checkbox("I confirm this rejection", key=f"reject-confirm-{proposal['id']}")
        if cols[2].button("Retarget", key=f"retarget-{proposal['id']}"):
            if not target:
                st.warning("Choose a target task. Nothing was retargeted.")
            else:
                result = run(
                    "Retargeting...",
                    lambda: retarget_proposal(
                        conn, proposal["id"], target, actor=reviewer(), role=role(), acting_team_id=acting_team(),
                    ),
                )
                if result:
                    _refresh("Retargeted. Still not approved.")
        with st.form(f"edit-{proposal['id']}"):
            new_title = st.text_input("Edited title", value=payload.get("title") or "")
            new_owner = st.text_input("Edited owner", value=payload.get("owner") or "")
            new_deadline = st.text_input("Edited deadline", value=payload.get("deadline") or "")
            new_quote = st.text_area("Evidence or manual note", value=proposal.get("quote") or "")
            attest = st.checkbox("I attest this edit (manual support)")
            save = st.form_submit_button("Save edit")
        if save:
            if not attest:
                st.warning("Attest the edit before saving. Nothing was saved.")
            else:
                result = run(
                    "Saving edit...",
                    lambda: edit_proposal(
                        conn, proposal["id"],
                        {"title": new_title, "owner": new_owner or None, "deadline": new_deadline or None},
                        actor=reviewer(), role=role(), acting_team_id=acting_team(),
                        attest_manual=True, quote=new_quote,
                    ),
                )
                if result:
                    _refresh("Edit saved as manual support. It is still not approved.")
        with st.form(f"split-{proposal['id']}"):
            left = st.text_input("Split title A", key=f"split-a-{proposal['id']}")
            right = st.text_input("Split title B", key=f"split-b-{proposal['id']}")
            do_split = st.form_submit_button("Split into two tasks")
        if do_split:
            result = run(
                "Splitting...",
                lambda: split_proposal(
                    conn, proposal["id"], [left, right], actor=reviewer(), role=role(), acting_team_id=acting_team(),
                ),
            )
            if result:
                _refresh(f"Split into {', '.join(result['task_ids'])}.")
conn.close()
