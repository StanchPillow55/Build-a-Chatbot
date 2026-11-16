"""Leadership visibility without scores or recommendations."""

from __future__ import annotations

from datetime import date

import streamlit as st

from src.ops.analytics import dashboard
from src.ops.ui import acting_person, database, role

st.title("Analytics")
st.caption("Counts and links to records. This page does not score officers or recommend discipline or promotion.")

conn = database()
try:
    report = dashboard(conn, role(), today=date.today(), focus_person_id=acting_person())
except Exception as exc:
    st.error(str(exc))
    st.info("Public demo access does not include this dashboard. Team leadership and admin see the full view. Officers see the selected person.")
    conn.close()
    st.stop()

st.info(report["disclaimer"])
if report["missing_data"]:
    st.subheader("Missing data")
    for note in report["missing_data"]:
        st.warning(note)

st.subheader("Workload")
st.caption("Alphabetical. These counts are not a ranking.")
if not report["workload"]:
    st.info("No people are in this view. Officers need an acting person selected in the sidebar.")
else:
    st.dataframe(
        [{key: value for key, value in row.items() if key != "records"} for row in report["workload"]],
        hide_index=True,
    )
    for row in report["workload"]:
        with st.expander(f"Records for {row['name']}"):
            if not row["records"]:
                st.write("No task records.")
            for record in row["records"]:
                st.markdown(f"- `{record['type']}:{record['id']}` {record['label']}")

def _section(title, items, empty):
    st.subheader(title)
    if not items:
        st.info(empty)
        return
    for item in items:
        label = item.get("label") or item.get("name") or item.get("role_slug")
        ident = item.get("id")
        st.markdown(f"- {label}" + (f" (`{item.get('type')}:{ident}`)" if ident else ""))

_section("Missed deadlines", report["missed_deadlines"], "No incomplete task is past its recorded deadline.")
st.caption(report["missed_deadline_definition"])
_section("Blockers", report["blocked"], "No blockers are recorded.")
_section("Completed deliverables", report["completed_deliverables"], "No deliverable is marked complete.")
_section("Unresolved commitments", report["unresolved_commitments"], "No open commitments.")
_section("Bottlenecks", report["bottlenecks"], "No blocked tasks or overdue commitments.")

st.subheader("Attendance")
if not report["attendance"]:
    st.info("No attendance view for this role.")
for row in report["attendance"]:
    st.markdown(f"**{row['name']}** — documented present rows: {row['documented_present']}")
    if row.get("missing"):
        st.caption(row["missing"])
    for record in row["records"]:
        st.markdown(f"- `{record['type']}:{record['id']}` {record['label']}")

st.subheader("Completions by month")
if not report["trends"]:
    st.info("No completion timestamps to chart.")
else:
    st.dataframe(report["trends"], hide_index=True)
    st.caption("Months come from recorded update times. Missing months are omitted, not filled with zeros that imply inactivity.")

st.subheader("Expectation changes")
_section("Recorded reasons", report["expectation_changes"], "No rationale has been recorded.")

st.subheader("Collaborative work")
shared = report["collaborative"]["explicit_contributors"]
ambiguous = report["collaborative"]["ambiguous_notes"]
if not shared:
    st.info("No explicit contributor links.")
for item in shared:
    st.markdown(f"- `{item['type']}:{item['id']}` {item['label']}")
if ambiguous:
    st.warning("Some notes do not identify who contributed. They are not scored.")
    for item in ambiguous:
        st.markdown(f"- `{item['type']}:{item['id']}` {item['label']}")

st.subheader("Handoff readiness")
if not report["handoff_readiness"]:
    st.info("No roles have linked descriptions yet.")
for item in report["handoff_readiness"]:
    st.markdown(
        f"**{item['role_slug']}** — approved description: {item['approved_description']}, "
        f"unapproved drafts: {item['unapproved_drafts']}, open linked tasks: {len(item['open_tasks'])}"
    )
    for record in item["approved_records"] + item["open_tasks"]:
        st.markdown(f"- `{record['type']}:{record['id']}` {record['label']}")
conn.close()
