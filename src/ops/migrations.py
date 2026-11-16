"""Ordered SQL migrations. Each version runs once inside schema_migrations."""

from __future__ import annotations

MIGRATION_1 = """
CREATE TABLE teams (
    id TEXT PRIMARY KEY,
    slug TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    mission TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE people (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    email TEXT,
    directory_role TEXT,
    team_id TEXT REFERENCES teams(id),
    reports_to_id TEXT REFERENCES people(id),
    availability TEXT,
    interests TEXT,
    goals TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE semesters (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    start_date TEXT,
    end_date TEXT,
    is_current INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE meetings (
    id TEXT PRIMARY KEY,
    team_id TEXT REFERENCES teams(id),
    title TEXT NOT NULL,
    meeting_date TEXT,
    source_filename TEXT,
    source_text TEXT NOT NULL,
    source_kind TEXT NOT NULL,
    content_hash TEXT NOT NULL UNIQUE,
    uploaded_by TEXT,
    extraction_error TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE evidence (
    id TEXT PRIMARY KEY,
    meeting_id TEXT REFERENCES meetings(id),
    entity_type TEXT,
    entity_id TEXT,
    quote TEXT NOT NULL,
    start_offset INTEGER,
    end_offset INTEGER,
    valid INTEGER NOT NULL,
    support TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE proposals (
    id TEXT PRIMARY KEY,
    meeting_id TEXT REFERENCES meetings(id),
    kind TEXT NOT NULL,
    status TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    support TEXT NOT NULL,
    flags_json TEXT NOT NULL,
    import_key TEXT NOT NULL UNIQUE,
    target_task_id TEXT,
    match_json TEXT,
    evidence_id TEXT REFERENCES evidence(id),
    applied_entity_type TEXT,
    applied_entity_id TEXT,
    reviewer TEXT,
    reviewer_role TEXT,
    reviewed_at TEXT,
    review_note TEXT,
    created_at TEXT NOT NULL,
    CHECK (status IN (
        'pending', 'needs_review', 'approved', 'rejected', 'merged', 'split'
    )),
    CHECK (support IN ('source_supported', 'inferred', 'manual', 'approved'))
);

CREATE TABLE tasks (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    title_norm TEXT NOT NULL,
    description TEXT,
    creator TEXT NOT NULL,
    assignee_id TEXT REFERENCES people(id),
    team_id TEXT NOT NULL REFERENCES teams(id),
    parent_id TEXT REFERENCES tasks(id),
    role_slug TEXT,
    priority TEXT,
    status TEXT NOT NULL,
    blocker INTEGER NOT NULL DEFAULT 0,
    blocker_note TEXT,
    start_date TEXT,
    deadline TEXT,
    source_meeting_id TEXT REFERENCES meetings(id),
    source_proposal_id TEXT UNIQUE REFERENCES proposals(id),
    support TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (team_id, title_norm),
    CHECK (status IN ('looking_for_owner', 'assigned', 'in_progress', 'complete')),
    CHECK (priority IS NULL OR priority IN ('low', 'medium', 'high')),
    CHECK (blocker IN (0, 1)),
    CHECK (
        (status = 'looking_for_owner' AND assignee_id IS NULL)
        OR (status IN ('assigned', 'in_progress', 'complete') AND assignee_id IS NOT NULL)
    )
);

CREATE TABLE deliverables (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(id),
    name TEXT NOT NULL,
    ref TEXT,
    status TEXT NOT NULL,
    completed_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE task_dependencies (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(id),
    depends_on_task_id TEXT NOT NULL REFERENCES tasks(id),
    created_at TEXT NOT NULL,
    UNIQUE (task_id, depends_on_task_id),
    CHECK (task_id <> depends_on_task_id)
);

CREATE TABLE task_contributors (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(id),
    person_id TEXT NOT NULL REFERENCES people(id),
    created_at TEXT NOT NULL,
    UNIQUE (task_id, person_id)
);

CREATE TABLE task_events (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(id),
    event_type TEXT NOT NULL,
    from_value TEXT,
    to_value TEXT,
    note TEXT,
    actor TEXT NOT NULL,
    evidence_id TEXT REFERENCES evidence(id),
    effective_on TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE decisions (
    id TEXT PRIMARY KEY,
    meeting_id TEXT REFERENCES meetings(id),
    team_id TEXT REFERENCES teams(id),
    text TEXT NOT NULL,
    rationale TEXT,
    support TEXT NOT NULL,
    evidence_id TEXT REFERENCES evidence(id),
    proposal_id TEXT UNIQUE REFERENCES proposals(id),
    created_at TEXT NOT NULL
);

CREATE TABLE open_questions (
    id TEXT PRIMARY KEY,
    meeting_id TEXT REFERENCES meetings(id),
    team_id TEXT REFERENCES teams(id),
    text TEXT NOT NULL,
    status TEXT NOT NULL,
    evidence_id TEXT,
    proposal_id TEXT UNIQUE,
    created_at TEXT NOT NULL,
    CHECK (status IN ('open', 'resolved'))
);

CREATE TABLE attendance (
    id TEXT PRIMARY KEY,
    meeting_id TEXT NOT NULL REFERENCES meetings(id),
    person_id TEXT REFERENCES people(id),
    person_name TEXT NOT NULL,
    status TEXT NOT NULL,
    evidence_id TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (meeting_id, person_name),
    CHECK (status IN ('present', 'absent', 'not_documented'))
);

CREATE TABLE commitments (
    id TEXT PRIMARY KEY,
    contact_name TEXT NOT NULL,
    contact_email TEXT,
    summary TEXT,
    related_task_id TEXT REFERENCES tasks(id),
    related_meeting_id TEXT REFERENCES meetings(id),
    owner_id TEXT REFERENCES people(id),
    last_interaction TEXT,
    expected_response TEXT,
    next_action TEXT,
    due_date TEXT,
    waiting_on TEXT,
    status TEXT NOT NULL,
    support TEXT NOT NULL,
    evidence_id TEXT,
    proposal_id TEXT UNIQUE,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK (status IN ('open', 'completed', 'cancelled'))
);

CREATE TABLE followup_drafts (
    id TEXT PRIMARY KEY,
    commitment_id TEXT NOT NULL REFERENCES commitments(id),
    body TEXT NOT NULL,
    channel TEXT NOT NULL,
    status TEXT NOT NULL,
    provider TEXT NOT NULL,
    reviewer TEXT,
    reviewed_at TEXT,
    created_at TEXT NOT NULL,
    CHECK (status IN ('pending_review', 'approved', 'discarded')),
    CHECK (channel IN ('email', 'other'))
);

CREATE TABLE objectives (
    id TEXT PRIMARY KEY,
    team_id TEXT NOT NULL REFERENCES teams(id),
    title TEXT NOT NULL,
    detail TEXT,
    semester TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (team_id, title)
);

CREATE TABLE artifacts (
    id TEXT PRIMARY KEY,
    team_id TEXT REFERENCES teams(id),
    task_id TEXT REFERENCES tasks(id),
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    ref TEXT NOT NULL UNIQUE,
    note TEXT,
    created_at TEXT NOT NULL,
    CHECK (kind IN ('slides', 'notebook', 'doc', 'repo', 'other'))
);

CREATE TABLE org_documents (
    id TEXT PRIMARY KEY,
    doc_type TEXT NOT NULL,
    slug TEXT NOT NULL,
    title TEXT NOT NULL,
    version INTEGER NOT NULL,
    body TEXT NOT NULL,
    status TEXT NOT NULL,
    rationale TEXT,
    semester TEXT,
    role_slug TEXT,
    supersedes_id TEXT REFERENCES org_documents(id),
    created_at TEXT NOT NULL,
    UNIQUE (slug, version),
    CHECK (status IN ('approved', 'notes', 'ai_interpretation')),
    CHECK (doc_type IN (
        'structure', 'role', 'policy', 'expectation', 'handoff', 'semester'
    ))
);

CREATE TABLE role_assignments (
    id TEXT PRIMARY KEY,
    person_id TEXT NOT NULL REFERENCES people(id),
    role_slug TEXT NOT NULL,
    team_id TEXT REFERENCES teams(id),
    semester TEXT,
    started_on TEXT,
    ended_on TEXT,
    rationale TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (person_id, role_slug, semester)
);

CREATE TABLE knowledge_flags (
    id TEXT PRIMARY KEY,
    left_id TEXT REFERENCES org_documents(id),
    right_id TEXT REFERENCES org_documents(id),
    note TEXT NOT NULL,
    status TEXT NOT NULL,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (status IN ('open', 'resolved'))
);

CREATE TABLE positions (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT,
    team_id TEXT REFERENCES teams(id),
    period_start TEXT,
    period_end TEXT,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (title, period_start),
    CHECK (status IN ('open', 'closed'))
);

CREATE TABLE applicants (
    id TEXT PRIMARY KEY,
    position_id TEXT NOT NULL REFERENCES positions(id),
    name TEXT NOT NULL,
    email TEXT,
    resume_path TEXT,
    resume_text TEXT,
    completeness TEXT NOT NULL,
    missing_items TEXT,
    eligibility TEXT NOT NULL,
    scheduling_status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (position_id, email),
    CHECK (completeness IN ('complete', 'incomplete')),
    CHECK (eligibility IN ('eligible', 'ineligible', 'not_reviewed')),
    CHECK (scheduling_status IN ('not_scheduled', 'scheduled', 'complete'))
);

CREATE TABLE interviews (
    id TEXT PRIMARY KEY,
    applicant_id TEXT NOT NULL REFERENCES applicants(id),
    interviewer TEXT NOT NULL,
    occurred_on TEXT,
    notes TEXT,
    rubric_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE recruitment_decisions (
    id TEXT PRIMARY KEY,
    applicant_id TEXT NOT NULL REFERENCES applicants(id),
    position_id TEXT NOT NULL REFERENCES positions(id),
    decision TEXT NOT NULL,
    rationale TEXT,
    decider TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (applicant_id, position_id),
    CHECK (decision IN ('selected', 'not_selected', 'pending'))
);

CREATE TABLE draft_notifications (
    id TEXT PRIMARY KEY,
    applicant_id TEXT NOT NULL REFERENCES applicants(id),
    body TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (status IN ('draft', 'reviewed', 'discarded'))
);

CREATE TABLE elections (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    semester TEXT,
    note TEXT NOT NULL,
    recorded_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (title, semester)
);

CREATE TABLE election_entries (
    id TEXT PRIMARY KEY,
    election_id TEXT NOT NULL REFERENCES elections(id),
    candidate_name TEXT NOT NULL,
    recorded_tally INTEGER,
    note TEXT
);

CREATE TABLE onboardings (
    id TEXT PRIMARY KEY,
    person_id TEXT NOT NULL REFERENCES people(id),
    position_id TEXT REFERENCES positions(id),
    role_slug TEXT,
    status TEXT NOT NULL,
    accepted_at TEXT,
    completed_at TEXT,
    created_at TEXT NOT NULL,
    CHECK (status IN ('accepted', 'in_progress', 'complete'))
);

CREATE TABLE checklist_items (
    id TEXT PRIMARY KEY,
    onboarding_id TEXT NOT NULL REFERENCES onboardings(id),
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    status TEXT NOT NULL,
    detail TEXT,
    updated_at TEXT NOT NULL,
    UNIQUE (onboarding_id, title),
    CHECK (kind IN (
        'required_doc', 'form', 'orientation', 'intro_task',
        'drive_access_sim', 'policy_ack', 'checkin'
    )),
    CHECK (status IN ('pending', 'submitted', 'complete', 'waived'))
);

CREATE TABLE index_sync (
    id TEXT PRIMARY KEY,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    op TEXT NOT NULL,
    status TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    payload_text TEXT,
    content_hash TEXT,
    domain TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (entity_type, entity_id),
    CHECK (status IN ('pending', 'synced', 'failed')),
    CHECK (op IN ('upsert', 'delete'))
);

CREATE TABLE audit_events (
    id TEXT PRIMARY KEY,
    occurred_at TEXT NOT NULL,
    actor TEXT NOT NULL,
    actor_role TEXT NOT NULL,
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    before_json TEXT,
    after_json TEXT,
    note TEXT
);

CREATE INDEX idx_tasks_status ON tasks(status);
CREATE INDEX idx_tasks_assignee ON tasks(assignee_id);
CREATE INDEX idx_tasks_team ON tasks(team_id);
CREATE INDEX idx_tasks_parent ON tasks(parent_id);
CREATE INDEX idx_proposals_meeting ON proposals(meeting_id);
CREATE INDEX idx_proposals_status ON proposals(status);
CREATE INDEX idx_events_task ON task_events(task_id);
CREATE INDEX idx_audit_entity ON audit_events(entity_type, entity_id);
CREATE INDEX idx_commitments_status ON commitments(status);
CREATE INDEX idx_sync_status ON index_sync(status);
"""

MIGRATION_2 = """
ALTER TABLE commitments ADD COLUMN reminder_basis TEXT;
"""

MIGRATIONS: list[tuple[int, str, str]] = [
    (1, "ops_initial", MIGRATION_1),
    (2, "commitment_reminder_basis", MIGRATION_2),
]
