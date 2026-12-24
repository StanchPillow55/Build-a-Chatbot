# AI & ML Club @ SJSU: document chatbot and operations demo

A local Streamlit app with two parts:

1. **Document chat.** Ask questions about club documents. Answers cite their source, and the app refuses when the documents do not contain the answer.
2. **Operations demo.** Meetings, tasks, teams, follow-ups, role handoffs, recruitment, onboarding and analytics, stored in SQLite. People approve every record; nothing is sent to anyone.

It is a prototype for learning what officers need, not the club's production platform. The demo role selector is **not** a login. Do not put it on a public server or load real applicant data into it.

---

## Problem

Club officers and members have institutional knowledge scattered across PDFs,
Word docs, and notes (meeting logistics, membership, officer handoffs, events).
We want to ask natural-language questions and get answers that are **grounded in
those documents** and **cite their source**, instead of hoping someone remembers
where a fact lives. The MVP must also **refuse** when the documents don't
contain the answer, rather than making something up.

## Architecture

```
        Static club documents
                 │
                 ▼
        Python ingestion
      pypdf / python-docx
                 │
                 ▼
       Normalize + provenance
                 │
                 ▼
RecursiveCharacterTextSplitter
                 │
                 ▼
 text-embedding-3-small
                 │
                 ▼
       Local Chroma index
                 │
        ┌────────┴────────┐
        │                 │
        ▼                 ▼
    Retriever       Debug/evaluation
        │
        ▼
   gpt-6-luna
        │
        ▼
 Grounded answer + [S#]
        │
        ▼
Trusted metadata resolves
citations to actual sources
        │
        ▼
       Streamlit
```

The data flow in code:

```
query
  → OpenAI embedding          (src/retrieve.py)
  → Chroma query (top-k)      (src/retrieve.py)
  → build [S1], [S2], ... context   (src/rag.py)
  → OpenAI generation call    (src/rag.py)
  → parse [S#] citations      (src/rag.py)
  → resolve against trusted metadata   (src/rag.py)
```

Module map:

| File              | Responsibility                                                      |
|-------------------|---------------------------------------------------------------------|
| `src/config.py`   | **All** model literals and tunables (nothing hard-coded elsewhere)  |
| `src/schema.py`   | Provenance helpers + `Chunk`, `RetrievedChunk`, `Source`, `RAGResult` |
| `src/ingest.py`   | Full index rebuild: parse → normalize → chunk → embed → populate    |
| `src/retrieve.py` | Embed a query, return top-k chunks + raw Chroma distance            |
| `src/rag.py`      | Retrieve, prompt, generate, validate `[S#]` citations               |
| `app.py`, `ui_pages/` | Streamlit navigation and pages                                  |
| `src/ops/`        | Operations services: review, tasks, teams, recruitment, sync        |
| `eval/`           | YAML question set + custom evaluation harness                       |

## Data

```
data/
  sample/        committed smoke-test corpus (tiny, non-sensitive)
    sample.txt
  raw/           real club documents (gitignored, never committed)
    .gitignore   (ignores everything but itself)
  ops/fixtures/  committed fictional club used by the operations demo
  ops/club.sqlite  operations database (gitignored)
index/           generated Chroma DB (gitignored, regenerable)
```

- **Authoritative:** `data/raw/`. The real documents live here and are never
  committed. The folder survives a fresh clone (its `.gitignore` is tracked),
  but its contents are ignored.
- **Derived:** `index/`. Generated from the corpus. **Deleting `index/` is
  always safe**; `python -m src.ingest` rebuilds it from scratch.
- **Committed smoke test:** `data/sample/sample.txt` lets a fresh clone run the
  whole pipeline with no private data.

Supported file types: `.pdf` (page-by-page via pypdf), `.docx` (python-docx),
`.txt` / `.md` (stdlib). Unsupported files are **reported and skipped**, never
silently dropped.

## Setup

Requires Python 3.11+ (initialized and verified on Python 3.12).

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
```

Then edit `.env` and add your `OPENAI_API_KEY`. The other two values are
pre-filled:

```
OPENAI_API_KEY=
OPENAI_CHAT_MODEL=gpt-6-luna
OPENAI_EMBEDDING_MODEL=text-embedding-3-small
```

If `gpt-6-luna` is unavailable on your account, set `OPENAI_CHAT_MODEL=gpt-4o-mini`.
Optional `OPENAI_BASE_URL` (documented in `.env.example`) points the OpenAI SDK at
an OpenAI-compatible endpoint such as local Ollama. Re-ingest after changing embedding models.
Eval results and the provider used for them are in `docs/EVAL_RESULTS.md`.

## Running

```bash
# 1. Build the index (smoke-test corpus)
python -m src.ingest --input-dir data/sample

#    …or the real corpus (default is data/raw)
python -m src.ingest

# 2. Launch the chat UI
streamlit run app.py

# 3. Run the evaluation harness (needs the documents described under Evaluation)
python -m eval.run_eval
```

### Operations demo

This works without an API key. It loads a fictional club:

```bash
python -m src.ops.seed --reset   # replaces the records in the operations database
streamlit run app.py
```

Pick a demo role in the sidebar. Questions about owners, status, deadlines and
open commitments are answered from SQLite. Without a model, the seed reports that
index sync failed; only free-form questions over those records are affected, and
Admin has a retry button.

To use a separate database, set `OPS_DB_PATH` before both commands. Its record
index is stored beside it. See `docs/DEMO.md` for a walkthrough and
`docs/ARCHITECTURE.md` for the design.

## Tests

```bash
python -m pytest tests -q
```

The tests need no key and use temporary databases. They cover the operations
services, document ingest, and that every page renders for three demo roles.

The ingester prints a summary (files parsed by type, unsupported files skipped
with reasons, parse failures, documents processed, chunks created) and exits
with a clear message if it finds no usable documents — it never writes an empty
index silently.

The Streamlit UI shows the grounded answer, a **Sources** section (document name
+ page number where available, derived only from validated `[S#]` citations),
and a collapsible **Debug panel** with each retrieved chunk, its metadata, its
raw Chroma distance, and approximate latency.

## Evaluation

`eval/questions.yaml` holds ~10 questions aimed at the Fall 2025 stand-in corpus
in `data/raw/` (2 deliberately unanswerable). Those documents are not in the
repository, so a fresh clone cannot reproduce the result. Recorded run, with local
Ollama models: **retrieval 8/8**, **refusal 2/2** — see `docs/EVAL_RESULTS.md`. A
separate question on other club documents was refused at the default setting; see
`docs/Fall2025_Eval.md`.
`python -m eval.run_eval` reports, per question: id, question, whether an
expected source was retrieved, retrieved sources, a truncated answer, expected
answerability, `insufficient_context`, whether an unanswerable question was
correctly refused, and latency.

- **Retrieval correctness** is programmatic: retrieving at least one listed
  `expected_source` counts as success.
- **Refusal correctness** uses `RAGResult.insufficient_context` (set
  deterministically), so the harness never guesses refusal from prose.
- **No LLM judges semantic correctness.** A human reviews whether answers are
  actually right — for ten questions, anything fancier is wasted effort.

## Design decisions

- **Model literals centralized in `src/config.py`.** Swapping `gpt-6-luna` for
  `gpt-4o-mini` (or anything else) is an `.env` change, not a code change.
- **The index is derived data.** Ingestion drops and recreates the collection on
  every run (no incremental sync, no upsert-based cleanup), so stale chunks can
  never linger and deleting `index/` is harmless.
- **The system owns provenance, not the LLM.** Every chunk carries a
  deterministic `document_id` (from its relative path), `document_name`,
  `source`, deterministic `chunk_id`, and `page_number` for paginated sources.
  The LLM only ever sees opaque labels like `[S1]`; the application resolves
  those back to trusted metadata. The LLM is never trusted for filenames/URLs.
- **Citations are validated.** Only `[S#]` markers the model actually emitted
  **and** that point at a real retrieved chunk become sources; hallucinated or
  out-of-range labels are discarded. All retrieved chunks stay available for
  debugging regardless.
- **Deterministic refusals.** The model is told to emit a sentinel on
  insufficient context; the app converts that into one consistent human-readable
  message and sets `insufficient_context = True`.
- **The retrieval metric is labeled honestly** as a *distance* (smaller = more
  similar), never as "confidence". No relevance-threshold system yet — the
  metrics are exposed so evaluation can tell us whether a threshold is even
  needed.
- **`page_number` is omitted (not null) when unavailable**, so metadata writes
  work regardless of whether the installed Chroma supports null values.
- **Direct code over frameworks.** OpenAI SDK + Chroma + one text splitter, so
  the pipeline is understandable end-to-end instead of hidden behind
  `chain.invoke(...)`.

## Limitations

- Local execution only. The private corpus is gitignored, so Streamlit Community
  Cloud deployment is **not** assumed to work.
- No OCR, no PowerPoint/Excel parsing. If a `.pptx` holds a fact you need this
  week, export that one file to PDF rather than building a general presentation
  parser.
- No authentication. The demo role selector is not access control.
- Google, GitHub and website connections are mocks. Follow-up drafts are never sent.
- No incremental indexing — every ingest is a full rebuild (fine for a static,
  one-semester corpus).
- No automatic semantic grading; answer correctness needs human review.
- One OpenAI-compatible provider at a time.
- The default OpenAI models have not been run end to end; recorded runs used Ollama.

## Future work

Real authentication, Google Drive sync, website integration, hosting, OCR and
PPTX/XLSX parsing are not built. They depend on the club's real website, hosting
and officer feedback. See `docs/PROPOSAL_B_HANDOFF.md`.

## License

No license has been chosen, so the code is not licensed for reuse.
