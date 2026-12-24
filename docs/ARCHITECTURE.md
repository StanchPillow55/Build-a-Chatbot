# Architecture

Modular monolith. Streamlit calls service functions. Services write SQLite. A sync worker copies approved rows into Chroma.

```
ui_pages/*  ->  src/ops/*  ->  data/ops/club.sqlite
                    |
                    +-> index/ collection aiml_ops     (approved text only)
src/ingest.py -> index/ collection aiml_club_mvp      (documents only)
src/rag.py      document answers with validated [S#]
src/ops/chat.py exact operational facts from SQLite, narrative from retrieval
```

## Modules

| Module | Responsibility |
|---|---|
| `src/ops/db.py` | Connection, foreign keys, migrations, transactions |
| `src/ops/migrations.py` | Schema versions |
| `src/ops/evidence.py` | Quote offsets, owner and deadline checks, quote recovery |
| `src/ops/extract.py` | JSON extraction and proposal drafts |
| `src/ops/providers.py` | `MockProvider` and the local OpenAI-compatible client |
| `src/ops/review.py` | Approve, edit, reject, merge, retarget, split, audit |
| `src/ops/tasks.py` | Inventory, hierarchy, dependencies, status, matches |
| `src/ops/commitments.py` | Follow-ups and unsent drafts |
| `src/ops/teams.py` | Teams, people, objectives, artifacts |
| `src/ops/org.py` | Versioned roles, policies, handoffs |
| `src/ops/recruitment.py` | Positions, applicants, interviews, human decisions |
| `src/ops/onboarding.py` | Checklists and a simulated Drive checklist |
| `src/ops/analytics.py` | Dashboard figures tied to rows |
| `src/ops/sync.py` | Pending sync rows, upsert, rebuild of `aiml_ops` |
| `src/ops/permissions.py` | Demo-role checks used by the UI and by chat |
| `src/ops/adapters.py` | Mock Drive, Sheets, Docs, Gmail, Forms, Calendar, Meet, GitHub, website auth |
| `src/ops/story.py` | Fictional multi-team story |

## Schema

Migrations live in `src/ops/migrations.py`. Core tables include `people`, `teams`, `meetings`, `evidence`, `proposals`, `tasks`, `task_events`, `decisions`, `commitments`, `approvals` via `audit_events`, `org_documents`, recruitment tables, onboarding tables, and `index_sync`. Tasks use stable text ids. Status values are `looking_for_owner`, `assigned`, `in_progress`, and `complete`. An assigned task requires an assignee. A blocker is a separate flag.

## Retrieval

Current owner, deadline, status, counts, and open commitments are SQL. A question that asks together for workshop status, pending commitments, responsibilities, and prior decisions is also SQL. `src/ops/chat.py` chooses that path before any vector query. Role and policy questions read approved `org_documents`. Other narrative questions can use the document retriever and `aiml_ops`. The document index is always `index/`. The default database keeps its `aiml_ops` collection there too; a database set with `OPS_DB_PATH` keeps it in `<database file>.index` beside it.

`split_fresh` drops operational chunks whose embedded text does not match the current SQLite render, so a failed or stale index is not offered as the current status.

Pending and rejected proposals are not rendered into `aiml_ops`. Resumes are not indexed. `src/ingest.py` deletes `aiml_club_mvp` only.

## Security boundary

`permissions.can` gates public docs, operations, leadership, recruitment, and admin. Officers write only the team selected in the sidebar. Admin writes every team. Recruitment reads are limited to the recruitment and admin demo roles. The same functions run for chat. This is not production authentication.

## Integrations

`get_adapter` returns an in-memory mock unless `INTEGRATIONS_ENABLED` is set. Enabled production adapters still refuse to perform live calls in this build and require a credential before they report health. `send` always refuses.

## Index sync

Approving a record inserts an `index_sync` row inside the same transaction as the SQLite write. `process_sync` embeds and upserts. Failures increment `attempts` and keep `status = failed`. `rebuild_ops_from_sqlite` recreates `aiml_ops` from the database and does not open the document collection for deletion.
