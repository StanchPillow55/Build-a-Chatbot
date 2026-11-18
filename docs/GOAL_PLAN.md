# Goal plan

Standalone operations platform on top of the Proposal A chatbot. SQLite is the system of record. Chroma `aiml_club_mvp` stays the document index. Approved operational text is a separate collection, `aiml_ops`. Document ingest deletes only `aiml_club_mvp`.

## Workstreams

| Workstream | Where | State |
|---|---|---|
| Proposal A RAG | `src/ingest.py`, `src/retrieve.py`, `src/rag.py`, `app.py` | Kept. Ingest still rebuilds only the document collection. |
| Operations database | `src/ops/db.py`, `src/ops/migrations.py` | Migrations 1 and 2. Foreign keys, audit, sync queue. |
| Meetings and review | `src/ops/extract.py`, `src/ops/review.py`, `ui_pages/meetings.py` | Upload, validate, approve, edit, reject, merge, retarget, split. |
| Tasks | `src/ops/tasks.py`, `ui_pages/tasks.py` | Academic fields and statuses, hierarchy, blocker, kanban, timeline, history. |
| Follow-ups | `src/ops/commitments.py`, `ui_pages/followups.py` | Drafts stay in the app. No send. |
| Teams and org memory | `src/ops/teams.py`, `src/ops/org.py` | Versioned documents. Prior versions are not overwritten. |
| Recruitment and onboarding | `src/ops/recruitment.py`, `src/ops/onboarding.py` | Human decisions. Demo Drive checklist does not call Google. |
| Analytics | `src/ops/analytics.py` | Evidence lists. No officer score. |
| Chat | `src/ops/chat.py`, `ui_pages/chat.py` | Exact status, owner, deadline, and counts come from SQLite. Narrative uses retrieval. |
| Adapters | `src/ops/adapters.py` | Mocks implement the interface. Live adapters stay off. |
| Demo data | `src/ops/story.py`, `data/ops/fixtures/` | Reset with `python -m src.ops.seed --reset`. |

## Decisions

- Missing model quotes are recovered only when the fact is a substring of the transcript. A non-empty quote that is not in the source is rejected and not replaced.
- Invented owners and deadlines are cleared and block approval until a reviewer edits the proposal.
- Task matching proposes candidates. It does not merge on overlap alone.
- Demo roles (`public`, `officer`, `team_lead`, `recruitment`, `admin`) are a labeled selector. They are not login.
- `INTEGRATIONS_ENABLED` defaults off. Nothing in this build sends mail or edits Google files.

## Shown

- Chat answered an owner/status/deadline question from SQLite, and the task inventory survived a Streamlit restart.
- A pasted meeting was extracted without an owner or deadline, approved, and appeared on the task kanban as looking for an owner.
- The live Ollama smoke on 2026-11-17 held the three Academic meeting invariants. See `docs/QA_REPORT.md`.
- As Admin, Chat cited Quinn Adler's pending decision and the recorded reason. The same question is refused for the public and officer demo roles.
- A separate database on port 8766 walked the Academic notebook from an unowned week-1 proposal through a confirmed week-2 update, the task inventory, the team dashboard, an unsent Dana Brooks draft, Academic Lead versions 1 and 2, Avery Quinn's selection and onboarding, and Analytics. After that process was restarted on the same file, Chat cited those approved rows and a meeting document as `[S1]`. The public demo role could not see the operations records.
