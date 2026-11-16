"""Shared Streamlit pieces. Demo roles are labels, not authentication."""

from __future__ import annotations

import streamlit as st

from src.ops.db import connect, migrate
from src.ops.errors import OpsError
from src.ops.permissions import ROLE_LABELS, ROLES
from src.ops.util import public_error

STATUS_COLORS = {
    "looking_for_owner": "#6b7280",
    "assigned": "#2563eb",
    "in_progress": "#d97706",
    "complete": "#15803d",
    "open": "#2563eb",
    "completed": "#15803d",
    "cancelled": "#6b7280",
    "pending": "#d97706",
    "pending_review": "#d97706",
    "needs_review": "#b45309",
    "approved": "#15803d",
    "rejected": "#b91c1c",
    "merged": "#0f766e",
    "split": "#7c3aed",
    "overdue": "#b91c1c",
    "blocked": "#b91c1c",
    "draft": "#7c3aed",
    "reviewed": "#15803d",
    "discarded": "#6b7280",
    "incomplete": "#b45309",
    "source_supported": "#0f766e",
    "inferred": "#b45309",
    "manual": "#2563eb",
    "notes": "#6b7280",
    "ai_interpretation": "#7c3aed",
}


def database():
    conn = connect()
    migrate(conn)
    return conn


def badge(status: str | None) -> str:
    key = (status or "unknown").replace(" ", "_")
    color = STATUS_COLORS.get(key, "#44403c")
    label = (status or "unknown").replace("_", " ")
    return (
        f"<span style='background:{color};color:white;padding:2px 8px;"
        f"border-radius:999px;font-size:0.8rem'>{label}</span>"
    )


def show_badge(status: str | None) -> None:
    st.markdown(badge(status), unsafe_allow_html=True)


def render_sidebar() -> None:
    st.sidebar.caption("Demo access only. This selector is not authentication.")
    st.sidebar.selectbox(
        "Demo role (not real authentication)",
        options=list(ROLES),
        format_func=lambda role: ROLE_LABELS[role],
        key="demo_role",
    )
    if "reviewer_name" not in st.session_state:
        st.session_state["reviewer_name"] = "Demo Reviewer"
    st.sidebar.text_input("Reviewer name (local demo)", key="reviewer_name")
    conn = database()
    teams = []
    try:
        from src.ops.db import rows

        teams = rows(conn, "SELECT id, name FROM teams ORDER BY name")
    except Exception:
        teams = []
    if teams:
        team_ids = [team["id"] for team in teams]
        if st.session_state.get("acting_team_id") not in team_ids:
            st.session_state["acting_team_id"] = team_ids[0]
        st.sidebar.selectbox(
            "Acting team",
            options=team_ids,
            format_func=lambda team_id: next(team["name"] for team in teams if team["id"] == team_id),
            key="acting_team_id",
        )
        people = rows(conn, "SELECT id, name FROM people ORDER BY name")
        if people:
            person_ids = [person["id"] for person in people]
            if st.session_state.get("acting_person_id") not in person_ids:
                st.session_state["acting_person_id"] = person_ids[0]
            st.sidebar.selectbox(
                "Acting person (for your own dashboard view)",
                options=person_ids,
                format_func=lambda person_id: next(person["name"] for person in people if person["id"] == person_id),
                key="acting_person_id",
            )
    else:
        st.sidebar.info("No teams yet. Load the demo from Admin/Settings.")
    conn.close()


def role() -> str:
    return st.session_state.get("demo_role") or "public"


def reviewer() -> str:
    return (st.session_state.get("reviewer_name") or "Demo Reviewer").strip() or "Demo Reviewer"


def acting_team() -> str | None:
    return st.session_state.get("acting_team_id")


def acting_person() -> str | None:
    return st.session_state.get("acting_person_id")


def run(label: str, fn):
    try:
        with st.spinner(label):
            return fn()
    except OpsError as exc:
        st.error(str(exc))
    except Exception as exc:
        st.error(public_error(exc))
    return None
