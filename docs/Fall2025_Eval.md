# Fall 2025 — Tuning Experiments

Individual retrieval and generation experiments run against the Fall 2025 corpus.
Each entry documents one change, its outcome, and what to try next.

For full per-question harness results see `EVAL_RESULTS.md`.

---

## Setup

| Field | Value |
|-------|-------|
| Test date | |
| Chat model | |
| Embedding model | |
| Files indexed | |

---

## Experiment template

| Field | Value |
|-------|-------|
| Question | |
| Expected answer | |
| Supporting source | |
| Setting tested | |
| Result | |
| **Supporting passage retrieved** | Pass / Fail |
| **Answer correct** | Pass / Fail |
| **Citation supports answer** | Pass / Fail |
| Remaining issue | |
| Proposed next experiment | |

---

## Experiment 1

| Field | Value |
|-------|-------|
| Question | What days are the Project Pitches? |
| Expected answer | September 10 and September 17, 2025 |
| Supporting source | Project Timeline.docx |
| Setting tested | `top_k=4` (baseline) → `top_k=8` |
| Result | Baseline: refused — timeline ranked 7th, not retrieved. At `top_k=8`: correct dates returned, but citation pointed to the PDF agenda instead of the timeline doc. |
| **Supporting passage retrieved** | Pass |
| **Answer correct** | Pass |
| **Citation supports answer** | Fail |
| Remaining issue | Citation selection |
| Proposed next experiment | Strengthen citation instructions in the system prompt — **not yet verified** |
