# Officer interview demo script

Local-only demo for Proposal A. Do **not** rely on a public URL — the real
corpus in `data/raw/` is gitignored.

**Provider:** prefer a funded OpenAI key (`gpt-4o-mini` or `gpt-6-luna` +
`text-embedding-3-small`). If none is available, the current `.env` may point
the OpenAI SDK at local Ollama (`OPENAI_BASE_URL`); keep Ollama running before
ingest/UI. See `docs/EVAL_RESULTS.md` for the recorded temporary-provider run.

## Cold start (under 5 minutes)

```bash
source .venv/bin/activate
# If the index is missing or stale:
python -m src.ingest
streamlit run app.py
```

Walkthrough order for each question: **answer → Sources → Debug panel**.

## Script (6 questions)

Use these in order. The last failure-shaped question is optional but useful for
soliciting feedback.

| # | Question | Expected behavior |
|---|----------|-------------------|
| 1 | When and where does the AI & ML Club meet? | Grounded answer; cite `Fall_2025_Meetings.md` |
| 2 | What topics does the Fall 2025 workshop series cover? | Grounded answer; cite `Fall_2025_Events_Workshops.pdf` (page ~1) |
| 3 | What officer roles lead the club? | Grounded answer; cite `Fall_2025_Officer_Handoff.docx` |
| 4 | Who was the club president in 2035? | Clean refusal (`insufficient_context`); no fabricated name |
| 5 | Is there a membership fee for Fall 2025? | Grounded answer; cite `Fall_2025_Membership.txt` |
| 6 | *(optional)* What is the club's annual operating budget in dollars? | Refusal — docs only mention a $100 vote threshold, not a total budget |

## Debug panel talking points

Use Debug to show how you localize failures:

| If you see… | Likely stage |
|-------------|--------------|
| Empty / garbled chunk text | Parsing |
| Oddly split sentences / missing neighbors | Chunking |
| Wrong documents or high distances for an easy fact | Retrieval |
| Good chunks, wrong or empty prose | Generation |

Distances are **distances** (smaller = more similar), not confidence scores.

## Interview framing

Do **not** ask “what should an AI chatbot have?” Show the demo, then ask:

1. What information is missing?
2. What answers are wrong?
3. What would actually save officers time?

Capture answers in `docs/PROPOSAL_B_HANDOFF.md` after the session.

## Operations platform

The same app now has Meetings, Tasks, Teams, Follow-ups, Organization, Recruitment, Onboarding, Analytics, and Admin. The sidebar demo role is not authentication. Use **Admin** to load data and **Officer** or **Team leadership** to work tasks.

```bash
source .venv/bin/activate
python -m src.ops.seed --reset    # fictional story, then try to sync aiml_ops
python -m src.ops.seed --empty    # schema only
streamlit run app.py
```

Reset from Admin as well: check “I confirm wiping and reloading the demo”, then reload. The SQLite file is `data/ops/club.sqlite` (gitignored). Fixtures live in `data/ops/fixtures/`.

Walk the Academic notebook task through week 1 (no owner, no deadline), week 2 (Maya Chen, 2026-10-28, Colab blocker), and week 3 (progress, then complete). Then open the outreach commitment, compare the Academic Lead role versions, open the recruitment decision, and the onboarding checklist for Avery Quinn. Chat questions that ask for a current owner, deadline, count, or open commitment are answered from SQLite. A question that asks together for workshop status, pending commitments, organizational responsibilities, and prior decisions is also answered from those approved rows. Narrative questions still use document retrieval.

One verification sitting used a separate SQLite file and did not reset `data/ops/club.sqlite`. It uploaded week 1, approved the notebook with no owner and no deadline, matched the week-2 update onto that same task, saved an unsent follow-up, compared Academic Lead versions, selected Avery Quinn, started onboarding, and restarted the app. Chat then cited the saved task, commitment, and role records, and cited the meeting place from the document index. Set `OPS_DB_PATH` before starting Streamlit to use another database. Both processes still share `index/`, so a narrative answer can retrieve approved chunks from the other database. Exact status answers use the database for that process.

Live extraction, as opposed to the seeded story, is `python -m src.ops.extract_smoke`. That command needs Ollama. A missing quote is filled only when the extracted sentence is already in the transcript. A quote the model fabricates is rejected.
