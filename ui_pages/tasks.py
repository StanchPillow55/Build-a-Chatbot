"""Task inventory: table, kanban, detail, timeline, and hierarchy."""

from __future__ import annotations

import streamlit as st

from src.ops.audit import list_audit
from src.ops.db import rows
from src.ops.tasks import STATUSES, advance_status, create_task, get_task, list_tasks, timeline_items, update_task
from src.ops.ui import acting_team, badge, database, reviewer, role, run, show_badge

st.title("Tasks")
st.caption("Looking for an owner → Assigned → In Progress → Complete. A blocker is separate from status.")

conn = database()
notice = st.session_state.pop("task_notice", None)
if notice:
    st.success(notice)


def _refresh(message: str) -> None:
    st.session_state["task_notice"] = message
    conn.close()
    st.rerun()


try:
    people = rows(conn, "SELECT id, name FROM people ORDER BY name")
    teams = rows(conn, "SELECT id, name FROM teams ORDER BY name")
except Exception as exc:
    st.error(str(exc))
    conn.close()
    st.stop()

if not teams:
    st.info("No teams yet, so there is nowhere to put a task. Load the demo from Admin/Settings.")
    conn.close()
    st.stop()

filters = st.columns(5)
query = filters[0].text_input("Search")
status = filters[1].selectbox("Status", ["(any)"] + list(STATUSES))
team_filter = filters[2].selectbox("Team", ["(any)"] + [team["id"] for team in teams], format_func=lambda value: "(any)" if value == "(any)" else next(team["name"] for team in teams if team["id"] == value))
blocker = filters[3].selectbox("Blocker", ["(any)", "blocked", "not blocked"])
sort = filters[4].selectbox("Sort", ["updated_at", "deadline", "title", "priority", "status"])
group = st.checkbox("Group by team")

try:
    tasks = list_tasks(
        conn,
        role(),
        team_id=None if team_filter == "(any)" else team_filter,
        status=None if status == "(any)" else status,
        blocker=None if blocker == "(any)" else (1 if blocker == "blocked" else 0),
        query=query or None,
        sort=sort,
        descending=sort != "title",
    )
except Exception as exc:
    st.error(str(exc))
    tasks = []

if not tasks:
    st.info("No tasks match. Approve a meeting proposal or create one below.")
else:
    table = [
        {
            "id": task["id"],
            "title": task["title"],
            "team": task["team_name"],
            "status": task["status"],
            "owner": task.get("assignee_name") or "—",
            "deadline": task.get("deadline") or "—",
            "start": task.get("start_date") or "not recorded",
            "blocker": "yes" if task["blocker"] else "no",
            "priority": task.get("priority") or "—",
            "updated": task["updated_at"],
        }
        for task in tasks
    ]
    if group:
        for team_name in sorted({row["team"] for row in table}):
            st.subheader(team_name)
            st.dataframe([row for row in table if row["team"] == team_name], hide_index=True)
    else:
        st.dataframe(table, hide_index=True)

    st.subheader("Kanban")
    columns = st.columns(4)
    for column, name in zip(columns, STATUSES):
        with column:
            st.markdown(badge(name), unsafe_allow_html=True)
            for task in tasks:
                if task["status"] != name:
                    continue
                st.markdown(f"**{task['title']}**")
                st.caption(task.get("assignee_name") or "no owner")
                if task["blocker"]:
                    st.markdown(badge("blocked"), unsafe_allow_html=True)

    st.subheader("Timeline")
    timeline = timeline_items(tasks)
    st.caption("Only recorded dates are shown. A missing start date stays missing.")
    if not timeline["dated"]:
        st.info("No selected task has a start date or a deadline, so the timeline is empty.")
    else:
        for item in timeline["dated"]:
            if item["start_date"] and item["deadline"]:
                st.markdown(f"- **{item['title']}** {item['start_date']} → {item['deadline']}")
            elif item["deadline"]:
                st.markdown(f"- **{item['title']}** deadline {item['deadline']} (start date not recorded)")
            else:
                st.markdown(f"- **{item['title']}** starts {item['start_date']} (deadline not recorded)")
        if timeline["undated"]:
            st.caption(f"{len(timeline['undated'])} tasks have no dates and are omitted.")

    st.subheader("Hierarchy")
    by_parent: dict[str | None, list] = {}
    for task in tasks:
        by_parent.setdefault(task.get("parent_id"), []).append(task)
    def _walk(parent_id, depth):
        for task in by_parent.get(parent_id, []):
            st.markdown(("&nbsp;" * depth * 4) + f"**{task['title']}** — {task['status']}", unsafe_allow_html=True)
            _walk(task["id"], depth + 1)
    known = {item["id"] for item in tasks}
    roots = [task for task in tasks if task.get("parent_id") not in known]
    if not roots:
        st.info("No hierarchy to show.")
    for root in roots:
        st.markdown(f"**{root['title']}** — {root['status']}")
        _walk(root["id"], 1)

st.subheader("Task detail")
if tasks:
    selected = st.selectbox("Open a task", options=[task["id"] for task in tasks], format_func=lambda task_id: next(task["title"] for task in tasks if task["id"] == task_id))
    detail = get_task(conn, selected, role())
    show_badge(detail["status"])
    if detail["blocker"]:
        st.markdown(badge("blocked") + " " + (detail.get("blocker_note") or ""), unsafe_allow_html=True)
    st.write(detail.get("description") or "_No description recorded._")
    st.caption(f"Creator: {detail['creator']} · support: {detail['support']} · updated {detail['updated_at']}")
    if detail["deliverables"]:
        st.markdown("**Deliverables**")
        st.dataframe(detail["deliverables"], hide_index=True)
    if detail["dependencies"]:
        st.markdown("**Depends on**")
        st.dataframe(detail["dependencies"], hide_index=True)
    if detail["events"]:
        st.markdown("**History**")
        st.dataframe(detail["events"], hide_index=True)
    evidence = rows(conn, "SELECT quote, support, valid FROM evidence WHERE entity_type = 'task' AND entity_id = ?", (detail["id"],))
    if evidence:
        st.markdown("**Evidence**")
        for item in evidence:
            st.code(item["quote"])
    audits = list_audit(conn, entity_type="task", entity_id=detail["id"])
    if audits:
        with st.expander("Audit trail"):
            st.dataframe(audits, hide_index=True)
    def _person_label(person_id: str) -> str:
        if not person_id:
            return "(none)"
        return next(person["name"] for person in people if person["id"] == person_id)

    assignee_ids = [""] + [person["id"] for person in people]
    with st.form("edit_task"):
        title = st.text_input("Title", value=detail["title"])
        description = st.text_area("Description", value=detail.get("description") or "")
        deadline = st.text_input("Deadline (YYYY-MM-DD or blank)", value=detail.get("deadline") or "")
        start = st.text_input("Start date (only if you know it)", value=detail.get("start_date") or "")
        priority = st.selectbox(
            "Priority",
            ["", "low", "medium", "high"],
            index=["", "low", "medium", "high"].index(detail.get("priority") or ""),
        )
        assignee = st.selectbox(
            "Assignee",
            assignee_ids,
            index=assignee_ids.index(detail.get("assignee_id") or ""),
            format_func=_person_label,
        )
        new_status = st.selectbox("Status", list(STATUSES), index=list(STATUSES).index(detail["status"]))
        blocked = st.checkbox("Blocker", value=bool(detail["blocker"]))
        blocker_note = st.text_input("Blocker note", value=detail.get("blocker_note") or "")
        save = st.form_submit_button("Save task")
    if save:
        result = run(
            "Saving task...",
            lambda: update_task(
                conn,
                detail["id"],
                actor=reviewer(),
                role=role(),
                acting_team_id=acting_team(),
                fields={
                    "title": title,
                    "description": description,
                    "deadline": deadline or None,
                    "start_date": start or None,
                    "priority": priority or None,
                    "assignee_id": assignee or None,
                    "status": new_status,
                    "blocker": blocked,
                    "blocker_note": blocker_note or None,
                },
            ),
        )
        if result:
            _refresh("Saved. The history has a new event.")

st.subheader("Create a manual task")
with st.form("new_task"):
    new_title = st.text_input("New title")
    new_team = st.selectbox("Team", options=[team["id"] for team in teams], format_func=lambda team_id: next(team["name"] for team in teams if team["id"] == team_id))
    new_owner = st.selectbox("Owner", ["(none)"] + [person["id"] for person in people], format_func=lambda person_id: "(none)" if person_id == "(none)" else next(person["name"] for person in people if person["id"] == person_id))
    create = st.form_submit_button("Create task")
if create:
    if not new_title.strip():
        st.warning("A title is required. Nothing was created.")
    else:
        result = run(
            "Creating task...",
            lambda: create_task(
                conn,
                title=new_title,
                team_id=new_team,
                creator=reviewer(),
                role=role(),
                acting_team_id=acting_team() or new_team,
                assignee_id=None if new_owner == "(none)" else new_owner,
                status="assigned" if new_owner != "(none)" else "looking_for_owner",
                support="manual",
            ),
        )
        if result:
            _refresh(f"Created {result['id']} as {result['support']}.")

if tasks and st.button("Advance selected task one step"):
    if not tasks:
        st.info("Nothing to advance.")
    else:
        current = get_task(conn, selected, role())
        order = list(STATUSES)
        index = order.index(current["status"])
        if index == len(order) - 1:
            st.info("That task is already complete.")
        else:
            nxt = order[index + 1]
            result = run(
                "Updating status...",
                lambda: advance_status(
                    conn, current["id"], nxt, actor=reviewer(), role=role(),
                    acting_team_id=acting_team(), assignee_id=current.get("assignee_id"),
                ),
            )
            if result:
                _refresh(f"Status is now {result['status']}.")
conn.close()
