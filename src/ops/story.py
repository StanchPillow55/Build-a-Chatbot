"""Fictional demo story. Every operational row is written through services.

Running this twice does not duplicate approved tasks, meetings, or versions.
"""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path

from src import config
from src.ops.adapters import get_adapter
from src.ops.commitments import (
    create_commitment,
    draft_followup,
    get_commitment,
    list_commitments,
    review_draft,
    set_commitment_status,
)
from src.ops.db import one, rows
from src.ops.extract import payload_of
from src.ops.meetings import extract_meeting, import_meeting, list_proposals
from src.ops.onboarding import refresh_simulated_drive, set_checklist, start_onboarding
from src.ops.org import (
    assign_role,
    ensure_semester,
    flag_conflict,
    generate_handoff,
    revise_document,
)
from src.ops.providers import MockProvider
from src.ops.recruitment import (
    add_applicant,
    add_interview,
    create_position,
    draft_notification,
    list_applicants,
    record_decision,
    record_election,
    review_notification,
    set_eligibility,
    store_resume,
)
from src.ops.review import approve_clean_proposals, approve_proposal
from src.ops.tasks import advance_status, create_task, find_task_by_title, propose_matches
from src.ops.teams import add_artifact, add_objective, ensure_person, ensure_team
from src.ops.util import norm_title

ACTOR = "Demo Reviewer"
ROLE = "admin"
TODAY = date(2026, 11, 16)

MEETING_ORDER = (
    ("meetings/academic_w1.md", "academic"),
    ("meetings/events_room.md", "events"),
    ("meetings/academic_w2.md", "academic"),
    ("meetings/academic_w3.md", "academic"),
    ("meetings/events_resolved.md", "events"),
    ("threads/community_center.txt", "outreach"),
)


def run_story(conn: sqlite3.Connection, *, chroma_path: Path | None = None, embedder=None) -> dict:
    teams = _directory(conn)
    _knowledge(conn, teams)
    _meetings(conn, teams)
    _manual_work(conn, teams)
    _followups(conn, teams)
    _artifacts(conn, teams)
    recruitment = _recruitment(conn, teams)
    onboarding = _onboard(conn, teams, recruitment)
    if embedder is not None and chroma_path is not None:
        from src.ops.sync import rebuild_ops_from_sqlite

        rebuild_ops_from_sqlite(conn, embedder, chroma_path)
    notebook = find_task_by_title(conn, teams["academic"]["id"], "Prepare the shared Colab notebook for the fall workshop series")
    return {
        "teams": {slug: row["id"] for slug, row in teams.items()},
        "notebook_task_id": notebook[0]["id"] if notebook else None,
        "onboarding_id": onboarding["id"] if onboarding else None,
        "avery_id": recruitment.get("avery_person_id"),
    }


def _directory(conn) -> dict:
    executive = ensure_team(conn, slug="executive", name="Executive", mission="Keep the club's semester coherent.", actor=ACTOR, role=ROLE)
    academic = ensure_team(conn, slug="academic", name="Academic", mission="Run workshops members can finish.", actor=ACTOR, role=ROLE)
    events = ensure_team(conn, slug="events", name="Events", mission="Deliver rooms, promo, and logistics.", actor=ACTOR, role=ROLE)
    outreach = ensure_team(conn, slug="outreach", name="Outreach", mission="Answer external education requests.", actor=ACTOR, role=ROLE)
    ensure_semester(conn, name="Spring 2026", start_date="2026-01-20", end_date="2026-05-15", is_current=False, actor=ACTOR, role=ROLE)
    ensure_semester(conn, name="Fall 2026", start_date="2026-08-20", end_date="2026-12-15", is_current=True, actor=ACTOR, role=ROLE)
    noor = ensure_person(conn, name="Noor Elamin", email="noor@aiml.example", directory_role="president", team_id=executive["id"], reports_to_id=None, availability="Office hours Monday", interests="Club history", goals="Leave a written handoff", actor=ACTOR, role=ROLE)
    samira = ensure_person(conn, name="Samira Iqbal", email="samira@aiml.example", directory_role="outreach lead", team_id=outreach["id"], reports_to_id=noor["id"], availability="Wednesday afternoons", interests="Community demos", goals="Answer external mail within two weeks", actor=ACTOR, role=ROLE)
    priya = ensure_person(conn, name="Priya Shah", email="priya@aiml.example", directory_role="academic lead", team_id=academic["id"], reports_to_id=noor["id"], availability="Tuesday evenings", interests="Teaching fundamentals", goals="Finish the fall workshop series", actor=ACTOR, role=ROLE)
    elena = ensure_person(conn, name="Elena Voss", email="elena@aiml.example", directory_role="events lead", team_id=events["id"], reports_to_id=noor["id"], availability="Thursday afternoons", interests="Logistics", goals="Confirm rooms before promo goes out", actor=ACTOR, role=ROLE)
    ensure_person(conn, name="Maya Chen", email="maya@aiml.example", directory_role="academic officer", team_id=academic["id"], reports_to_id=priya["id"], availability="Weeknights", interests="Notebooks and datasets", goals="Publish the workshop notebook", actor=ACTOR, role=ROLE)
    ensure_person(conn, name="Jonah Hale", email="jonah@aiml.example", directory_role="academic officer", team_id=academic["id"], reports_to_id=priya["id"], availability="One evening a week", interests="Exercises", goals=None, actor=ACTOR, role=ROLE)
    ensure_person(conn, name="Chris Okonkwo", email="chris@aiml.example", directory_role="outreach officer", team_id=outreach["id"], reports_to_id=samira["id"], availability="Fridays", interests="External requests", goals="Close the community-center thread", actor=ACTOR, role=ROLE)
    add_objective(conn, team_id=academic["id"], title="Run the fall workshop series", detail="Members can finish without prior ML coursework.", semester="Fall 2026", actor=ACTOR, role=ROLE)
    add_objective(conn, team_id=events["id"], title="Hold the workshop room", detail="Room and promo slot for the Academic series.", semester="Fall 2026", actor=ACTOR, role=ROLE)
    add_objective(conn, team_id=outreach["id"], title="Answer external requests", detail="Reply within two weeks.", semester="Fall 2026", actor=ACTOR, role=ROLE)
    return {"executive": executive, "academic": academic, "events": events, "outreach": outreach}


def _knowledge(conn, teams: dict) -> None:
    _doc(
        conn,
        slug="academic-lead",
        doc_type="role",
        title="Academic Lead",
        body="The Academic Lead runs one workshop series and keeps the member roster.",
        status="approved",
        rationale=None,
        semester="Spring 2026",
        role_slug="academic-lead",
    )
    _doc(
        conn,
        slug="academic-lead",
        doc_type="role",
        title="Academic Lead",
        body="The Academic Lead runs the workshop series, keeps the materials inventory, and coordinates room needs with Events.",
        status="approved",
        rationale="The fall series now depends on a shared room hold with Events, so the role includes that coordination.",
        semester="Fall 2026",
        role_slug="academic-lead",
    )
    policy = _doc(
        conn,
        slug="spend-limit",
        doc_type="policy",
        title="Spend limit",
        body="Officers do not spend more than $100 without a recorded vote.",
        status="approved",
        rationale="The club adopted the limit so small purchases stay visible.",
        semester="Fall 2026",
        role_slug=None,
    )
    note = _doc(
        conn,
        slug="spend-limit-note",
        doc_type="policy",
        title="Spend limit note",
        body="The academic lead may spend up to $300 on workshop materials without a vote.",
        status="notes",
        rationale=None,
        semester="Fall 2026",
        role_slug="academic-lead",
    )
    existing_flags = rows(conn, "SELECT id FROM knowledge_flags WHERE left_id = ? AND right_id = ?", (policy["id"], note["id"]))
    if not existing_flags:
        flag_conflict(
            conn,
            policy["id"],
            note["id"],
            "The note contradicts the approved $100 vote threshold. The note is not policy.",
            actor=ACTOR,
            role=ROLE,
        )
    jonah = _person(conn, "Jonah Hale")
    priya = _person(conn, "Priya Shah")
    assign_role(conn, person_id=jonah["id"], role_slug="academic-lead", team_id=teams["academic"]["id"], semester="Spring 2026", started_on="2026-01-20", ended_on="2026-05-15", rationale="Spring term assignment.", actor=ACTOR, role=ROLE)
    assign_role(conn, person_id=priya["id"], role_slug="academic-lead", team_id=teams["academic"]["id"], semester="Fall 2026", started_on="2026-08-20", ended_on=None, rationale="Priya took the revised Academic Lead responsibilities for fall.", actor=ACTOR, role=ROLE)


def _doc(conn, **kwargs) -> dict:
    found = rows(conn, "SELECT * FROM org_documents WHERE slug = ?", (kwargs["slug"],))
    for doc in found:
        if doc["body"] == kwargs["body"] and doc["status"] == kwargs["status"]:
            return doc
    return revise_document(conn, actor=ACTOR, role=ROLE, **kwargs)


def _meetings(conn, teams: dict) -> None:
    provider = MockProvider()
    for relative, slug in MEETING_ORDER:
        path = config.OPS_FIXTURES_DIR / relative
        meeting, _created = import_meeting(
            conn,
            filename=path.name,
            data=path.read_bytes(),
            team_id=teams[slug]["id"],
            actor=ACTOR,
            role=ROLE,
            acting_team_id=teams[slug]["id"],
        )
        extract_meeting(conn, meeting["id"], provider, ACTOR, ROLE)
        approve_clean_proposals(
            conn,
            meeting["id"],
            actor=ACTOR,
            role=ROLE,
            acting_team_id=teams[slug]["id"],
        )
        for proposal in list_proposals(conn, ROLE, meeting_id=meeting["id"]):
            if proposal["kind"] != "task_update" or proposal["status"] not in {"pending", "needs_review"}:
                continue
            payload = payload_of(proposal)
            hint = payload.get("title") or ""
            match = propose_matches(conn, hint, role=ROLE)
            target = None
            for candidate in match["candidates"]:
                if norm_title(candidate["title"]) == norm_title(hint):
                    target = candidate["task_id"]
                    break
            if target is None:
                raise RuntimeError(f"No confirmed match for {hint!r}. Refusing to guess.")
            approve_proposal(
                conn,
                proposal["id"],
                actor=ACTOR,
                role=ROLE,
                acting_team_id=teams[slug]["id"],
                confirm_target=True,
                target_task_id=target,
            )


def _manual_work(conn, teams: dict) -> None:
    maya = _person(conn, "Maya Chen")
    jonah = _person(conn, "Jonah Hale")
    priya = _person(conn, "Priya Shah")
    chris = _person(conn, "Chris Okonkwo")
    academic = teams["academic"]["id"]
    outreach = teams["outreach"]["id"]
    _task(conn, title="Hold workshop office hours", team_id=academic, assignee_id=maya["id"], status="assigned", deadline="2026-11-30", description="Optional office hours. Start date was not recorded.")
    _task(conn, title="Collect workshop feedback forms", team_id=academic, assignee_id=jonah["id"], status="assigned", deadline="2026-11-01", description="Paper forms from the last session. Still open.")
    agenda = _task(conn, title="Publish the workshop agenda", team_id=academic, assignee_id=priya["id"], status="assigned", deadline="2026-10-10", description="One-page agenda for members.")
    if agenda["status"] != "complete":
        advance_status(conn, agenda["id"], "complete", actor=ACTOR, role=ROLE, acting_team_id=academic, assignee_id=priya["id"], effective_on="2026-10-09", walk=True)
    outline = _task(conn, title="Draft the community demo outline", team_id=outreach, assignee_id=chris["id"], status="assigned", deadline="2026-11-20", description="Outline only. Not sent to the community center.")
    if outline["status"] == "assigned":
        advance_status(conn, outline["id"], "in_progress", actor=ACTOR, role=ROLE, acting_team_id=outreach, assignee_id=chris["id"], effective_on="2026-11-12", walk=False)
    slides = _task(conn, title="Spring 2026 intro workshop slides", team_id=academic, assignee_id=jonah["id"], status="assigned", deadline="2026-04-10", description="Completed in the spring term.")
    if slides["status"] != "complete":
        advance_status(conn, slides["id"], "complete", actor=ACTOR, role=ROLE, acting_team_id=academic, assignee_id=jonah["id"], effective_on="2026-04-02", walk=True)
    notebook = find_task_by_title(conn, academic, "Prepare the shared Colab notebook for the fall workshop series")
    if notebook:
        from src.ops.org import link_task_to_role

        if notebook[0].get("role_slug") != "academic-lead":
            link_task_to_role(conn, notebook[0]["id"], "academic-lead", actor=ACTOR, role=ROLE, acting_team_id=academic)
    drafts = rows(conn, "SELECT id FROM org_documents WHERE slug = ? AND status = 'ai_interpretation'", ("handoff-academic-lead",))
    if not drafts:
        generate_handoff(conn, "academic-lead", actor=ACTOR, role=ROLE)


def _task(conn, **kwargs) -> dict:
    found = find_task_by_title(conn, kwargs["team_id"], kwargs["title"])
    if found:
        return found[0]
    return create_task(conn, creator=ACTOR, role=ROLE, acting_team_id=kwargs["team_id"], support="manual", **kwargs)


def _followups(conn, teams: dict) -> None:
    chris = _person(conn, "Chris Okonkwo")
    jordan = list_commitments(conn, ROLE)
    jordan = [item for item in jordan if item["contact_name"] == "Jordan Lee"]
    if jordan:
        commitment = get_commitment(conn, jordan[0]["id"], ROLE)
        if not commitment["drafts"]:
            draft = draft_followup(conn, commitment["id"], MockProvider(), actor=ACTOR, role=ROLE)
            review_draft(conn, draft["id"], "approved", actor=ACTOR, role=ROLE)
        if commitment["status"] == "open":
            set_commitment_status(conn, commitment["id"], "completed", actor=ACTOR, role=ROLE, acting_team_id=teams["outreach"]["id"], owner_team_id=teams["outreach"]["id"])
    existing = [item for item in list_commitments(conn, ROLE) if item["contact_name"] == "Riley Nguyen"]
    if not existing:
        created = create_commitment(
            conn,
            contact_name="Riley Nguyen",
            contact_email="riley@citylibrary.example",
            actor=ACTOR,
            role=ROLE,
            acting_team_id=teams["outreach"]["id"],
            owner_team_id=teams["outreach"]["id"],
            owner_id=chris["id"],
            summary="Unanswered request for a one-page workshop flyer.",
            expected_response="Whether the library wants the flyer.",
            next_action="Send the one-page workshop flyer",
            due_date="2026-11-10",
            waiting_on="Riley Nguyen",
            last_interaction="2026-11-01",
            support="manual",
        )
        draft_followup(conn, created["id"], MockProvider(), actor=ACTOR, role=ROLE)


def _artifacts(conn, teams: dict) -> None:
    notebook = find_task_by_title(conn, teams["academic"]["id"], "Prepare the shared Colab notebook for the fall workshop series")
    task_id = notebook[0]["id"] if notebook else None
    add_artifact(conn, team_id=teams["academic"]["id"], task_id=task_id, kind="notebook", title="Workshop Colab notebook", ref="artifact://notebooks/workshop-colab", note="Record only. The app does not edit Colab.", actor=ACTOR, role=ROLE)
    add_artifact(conn, team_id=teams["academic"]["id"], task_id=task_id, kind="slides", title="Workshop deck", ref="artifact://slides/workshop-deck", note="Record only.", actor=ACTOR, role=ROLE)
    add_artifact(conn, team_id=teams["academic"]["id"], task_id=None, kind="repo", title="Exercise repo", ref="artifact://github/aiml-workshop-exercises", note="Record only. No live GitHub call.", actor=ACTOR, role=ROLE)


def _recruitment(conn, teams: dict) -> dict:
    position = create_position(
        conn,
        title="Academic Workshop Aide",
        description="Help facilitate the fall workshop. Multiple applicants are expected.",
        team_id=teams["academic"]["id"],
        period_start="2026-09-01",
        period_end="2026-10-15",
        actor=ACTOR,
        role=ROLE,
    )
    avery = add_applicant(conn, position_id=position["id"], name="Avery Quinn", email="avery.quinn@example.edu", actor=ACTOR, role=ROLE)
    blake = add_applicant(conn, position_id=position["id"], name="Blake Moreno", email="blake.moreno@example.edu", actor=ACTOR, role=ROLE)
    cameron = add_applicant(conn, position_id=position["id"], name="Cameron Holt", email="cameron.holt@example.edu", actor=ACTOR, role=ROLE)
    resume_dir = config.OPS_FIXTURES_DIR / "resumes"
    if not avery.get("resume_path"):
        avery = store_resume(conn, avery["id"], "avery_quinn.txt", (resume_dir / "avery_quinn.txt").read_bytes(), actor=ACTOR, role=ROLE, upload_dir=config.OPS_UPLOAD_DIR)
    if not blake.get("resume_path"):
        blake = store_resume(conn, blake["id"], "blake_moreno.txt", (resume_dir / "blake_moreno.txt").read_bytes(), actor=ACTOR, role=ROLE, upload_dir=config.OPS_UPLOAD_DIR)
    set_eligibility(conn, avery["id"], "eligible", actor=ACTOR, role=ROLE)
    set_eligibility(conn, blake["id"], "eligible", actor=ACTOR, role=ROLE)
    if not rows(conn, "SELECT id FROM interviews WHERE applicant_id = ?", (avery["id"],)):
        add_interview(conn, applicant_id=avery["id"], interviewer="Priya Shah", occurred_on="2026-10-02", notes="Asked about facilitating a notebook exercise. Human notes only.", rubric={"experience": "Tutored a Python lab", "availability": "Tuesday evenings", "questions": "Asked how materials are reviewed"}, actor=ACTOR, role=ROLE)
    if not rows(conn, "SELECT id FROM interviews WHERE applicant_id = ?", (blake["id"],)):
        add_interview(conn, applicant_id=blake["id"], interviewer="Priya Shah", occurred_on="2026-10-03", notes="Solid statistics background. Human notes only.", rubric={"experience": "Statistics coursework", "availability": "Thursday afternoons", "questions": "Asked about time commitment"}, actor=ACTOR, role=ROLE)
    record_decision(conn, applicant_id=avery["id"], position_id=position["id"], decision="selected", rationale="Priya chose Avery because the Tuesday availability matches the workshop.", decider="Priya Shah", actor=ACTOR, role=ROLE)
    record_decision(conn, applicant_id=blake["id"], position_id=position["id"], decision="not_selected", rationale="Priya recorded Blake as not selected for this term. This is one human decision, not a ranking.", decider="Priya Shah", actor=ACTOR, role=ROLE)
    record_decision(conn, applicant_id=cameron["id"], position_id=position["id"], decision="pending", rationale="The application is incomplete, so no hiring decision was made.", decider="Priya Shah", actor=ACTOR, role=ROLE)
    for applicant in list_applicants(conn, ROLE, position["id"]):
        if applicant["name"] == "Cameron Holt":
            continue
        if not applicant["drafts"]:
            draft = draft_notification(conn, applicant["id"], actor=ACTOR, role=ROLE)
            review_notification(conn, draft["id"], "reviewed", actor=ACTOR, role=ROLE)
    record_election(
        conn,
        title="Spring 2026 secretary record",
        semester="Spring 2026",
        note="Officers typed this tally into the local record.",
        recorded_by="Noor Elamin",
        entries=[
            {"candidate_name": "Samira Iqbal", "recorded_tally": 9, "note": "Typed tally, not a secure ballot."},
            {"candidate_name": "Elena Voss", "recorded_tally": 7, "note": "Typed tally, not a secure ballot."},
        ],
        actor=ACTOR,
        role=ROLE,
    )
    return {"position_id": position["id"], "avery_id": avery["id"]}


def _onboard(conn, teams: dict, recruitment: dict) -> dict:
    existing = _person_optional(conn, "Avery Quinn")
    if existing is None:
        priya = _person(conn, "Priya Shah")
        person = ensure_person(
            conn,
            name="Avery Quinn",
            email="avery.quinn@example.edu",
            directory_role="workshop aide",
            team_id=teams["academic"]["id"],
            reports_to_id=priya["id"],
            availability="Tuesday evenings",
            interests="Facilitating exercises",
            goals="Learn the workshop materials",
            actor=ACTOR,
            role=ROLE,
        )
    else:
        person = existing
    onboarding = start_onboarding(
        conn,
        person_id=person["id"],
        position_id=recruitment["position_id"],
        role_slug="academic-workshop-aide",
        accepted_on="2026-10-20",
        actor=ACTOR,
        role=ROLE,
    )
    assign_role(conn, person_id=person["id"], role_slug="academic-workshop-aide", team_id=teams["academic"]["id"], semester="Fall 2026", started_on="2026-10-20", ended_on=None, rationale="Selected by Priya for the workshop aide role.", actor=ACTOR, role=ROLE)
    for item in onboarding["checklist"]:
        if item["kind"] in {"required_doc", "orientation"} and item["status"] == "pending":
            set_checklist(conn, item["id"], "complete", actor=ACTOR, role=ROLE, detail="Recorded by an officer during onboarding.")
        if item["kind"] == "form" and item["status"] == "pending":
            set_checklist(conn, item["id"], "submitted", actor=ACTOR, role=ROLE, detail="Form marked submitted in the demo. No external form was filed.")
    drive_item = next(item for item in onboarding["checklist"] if item["kind"] == "drive_access_sim")
    if not (drive_item.get("detail") or "").startswith("Simulated"):
        refresh_simulated_drive(conn, onboarding["id"], get_adapter("drive", use_mock=True), actor=ACTOR, role=ROLE)
    found = find_task_by_title(conn, teams["academic"]["id"], "Shadow one workshop planning meeting")
    if not found:
        create_task(
            conn,
            title="Shadow one workshop planning meeting",
            team_id=teams["academic"]["id"],
            creator=ACTOR,
            role=ROLE,
            acting_team_id=teams["academic"]["id"],
            assignee_id=person["id"],
            status="assigned",
            deadline="2026-11-30",
            description="Intro task for the workshop aide.",
            role_slug="academic-workshop-aide",
            support="manual",
        )
    recruitment["avery_person_id"] = person["id"]
    return onboarding


def _person(conn, name: str) -> dict:
    row = one(conn, "SELECT * FROM people WHERE name = ?", (name,))
    if row is None:
        raise RuntimeError(f"Missing person {name}")
    return row


def _person_optional(conn, name: str) -> dict | None:
    return one(conn, "SELECT * FROM people WHERE name = ?", (name,))
