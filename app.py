"""Streamlit entrypoint. Chat stays the default page; operations pages sit beside it.

Document answers still use the Proposal A RAG pipeline. Operational facts come
from SQLite. Demo roles in the sidebar are not authentication.
"""

from __future__ import annotations

import streamlit as st

from src.ops.ui import render_sidebar

st.set_page_config(page_title="AI & ML Club", page_icon="🤖", layout="wide")
render_sidebar()

navigation = st.navigation(
    [
        st.Page("ui_pages/chat.py", title="Chat", default=True),
        st.Page("ui_pages/meetings.py", title="Meetings"),
        st.Page("ui_pages/tasks.py", title="Tasks"),
        st.Page("ui_pages/teams.py", title="Teams"),
        st.Page("ui_pages/followups.py", title="Follow-ups"),
        st.Page("ui_pages/organization.py", title="Organization"),
        st.Page("ui_pages/recruitment.py", title="Recruitment"),
        st.Page("ui_pages/onboarding.py", title="Onboarding"),
        st.Page("ui_pages/analytics.py", title="Analytics"),
        st.Page("ui_pages/admin.py", title="Admin/Settings"),
    ]
)
navigation.run()
