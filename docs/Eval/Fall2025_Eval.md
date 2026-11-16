# Fall 2025 — Tuning Experiments

Individual retrieval and generation experiments run against the Fall 2025 corpus.
Each entry documents one change, its outcome, and what to try next.

For full per-question harness results see `EVAL_RESULTS.md`.

Each **Actual response** quotes the reply as displayed in Streamlit. **Sources shown** records the separate Sources panel where visible. Expand **Screenshots** for the original replies and available Debug evidence.

---

## Setup

| Field | Value |
|-------|-------|
| Test date | November 11, 2026 (Pacific time; baseline checks below) |
| Chat model | `llama3:8b` |
| Embedding model | `nomic-embed-text` |
| Files indexed | 5 documents, 117 chunks, no parse failures (latest observed ingestion; individual filenames not shown) |
| Retrieval setting | `top_k=4` (shown in Streamlit for the baseline checks) |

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

**Actual response**

> Paste the chatbot’s reply verbatim, including any citation labels. Add a separate quote for each rerun.

**Sources shown:** Record what the Sources panel displayed, if captured.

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

**Actual response — baseline (top_k=4)**

> I don't have enough information in the provided club documents to answer that question.

**Actual response — top_k=8**

> Project Pitches are held on September 10 and September 17, [S5].

**Sources shown:** [S5] Project Pitch II.pdf, page 2

<details>
<summary>Screenshots — Project Pitches tuning (5)</summary>

**Baseline at top_k=4: the app declined to answer.**

![Baseline at top_k=4: the app declined to answer.](eval-evidence/pitch-baseline-refusal.png)

**Retrieval check: Project Timeline ranked seventh.**

![Retrieval check: Project Timeline ranked seventh.](eval-evidence/pitch-retrieval-rank.png)

**At top_k=8: correct dates, with S5 cited.**

![At top_k=8: correct dates, with S5 cited.](eval-evidence/pitch-top8-answer.png)

**Sources identified S5 as Project Pitch II, page 2.**

![Sources identified S5 as Project Pitch II, page 2.](eval-evidence/pitch-top8-cited-file.png)

**Debug showed both dates in the timeline passage, S7.**

![Debug showed both dates in the timeline passage, S7.](eval-evidence/pitch-top8-supporting-passage.png)

</details>

---

## November 11 baseline checks

These are manual Streamlit checks on the current Fall 2025 index. Experiment 1 above records the earlier tuning comparison.

### Check 1 — CIFAR-10 project goals

| Field | Value |
|-------|-------|
| Question | What are the goals of CIFAR-10 Classifier project? |
| Expected answer | Create a data class with image augmentations; build a CNN; train with validation loss and checkpointing; evaluate with scikit-learn metrics; review and refine the architecture; aim for more than 90% classification accuracy. |
| Supporting source | Curated AI&ML Club Project Ideas.docx — CIFAR-10 Classifier, Project Goals. |
| Setting tested | Baseline batch: `top_k=4`, as shown in the other screenshots. This screenshot does not show the setup header. |
| Result | The chatbot listed all six goals, including the more-than-90% accuracy target, and cited `[S1]` Curated AI&ML Club Project Ideas.docx. |
| **Supporting passage retrieved** | Pending — the source document is shown, but the retrieved passage is not visible. |
| **Answer correct** | Pass |
| **Citation supports answer** | Pending — the filename matches; the cited passage has not been checked. |
| Remaining issue | Verify the exact cited passage. The goals were displayed as a single paragraph. |
| Proposed next experiment | Inspect `[S1]` in the Debug panel and confirm that its text supports the listed goals. |

**Actual response**

> The goals of the CIFAR-10 Classifier project are to:
>
> Create a data class with image augmentations to help with generalization [S1] Create a CNN to classify images Write a training loop and implement validation loss and checkpointing during model training Use scikit-learn metrics to evaluate model performance After initial evaluation, evaluate model characteristics and change model architecture Achieve > 90% classification accuracy

**Sources shown:** [S1] Curated AI&ML Club Project Ideas.docx

<details>
<summary>Screenshots — CIFAR-10 goals, first run (1)</summary>

**First run: all six goals and a citation to S1.**

![First run: all six goals and a citation to S1.](eval-evidence/cifar-goals-first-answer.png)

</details>

#### Rerun — same CIFAR-10 goals question

| Field | Value |
|-------|-------|
| Setting tested | Repeated Check 1 with no settings change reported. The setup header is not visible in the rerun screenshots. |
| Result | The chatbot correctly returned all six goals as bullets. Its answer omitted a citation marker, and the Sources section displayed “The answer cited no sources.” |
| **Supporting passage retrieved** | Pass — Debug showed `[S1]` from Curated AI&ML Club Project Ideas.docx, containing the complete CIFAR-10 Project Goals section. |
| **Answer correct** | Pass |
| **Citation supports answer** | Fail — no citation appeared in the answer. |
| Remaining issue | Citation use varied across runs: the first response included `[S1]`; this rerun retrieved the supporting passage and returned a correct answer without citing it. |
| Proposed next experiment | Repeat the question with fixed settings to check citation consistency. Then test a stronger citation instruction and compare the results. |

**Actual response — rerun**

> The goals of CIFAR-10 Classifier project are:
>
> - Create a data class with image augmentations to help with generalization
> - Create a CNN to classify images
> - Write a training loop and implement validation loss and checkpointing during model training
> - Use scikit-learn metrics to evaluate model performance
> - After initial evaluation, evaluate model characteristics and change model architecture
> - Achieve > 90% classification accuracy

**Sources shown:** The answer cited no sources.

<details>
<summary>Screenshots — CIFAR-10 goals, rerun (2)</summary>

**Rerun: correct goals, with no source cited.**

![Rerun: correct goals, with no source cited.](eval-evidence/cifar-goals-rerun-answer.png)

**Debug showed the complete goals in S1.**

![Debug showed the complete goals in S1.](eval-evidence/cifar-goals-rerun-passage.png)

</details>

### Check 2 — Image denoising evaluation metrics

| Field | Value |
|-------|-------|
| Question | What two metrics does the image denoising auto encoder project recommend for evaluating its outputs? |
| Expected answer | Peak Signal-to-Noise Ratio (PSNR) and Structural Similarity Index (SSIM). |
| Supporting source | Curated AI&ML Club Project Ideas.docx — Image Denoising with an Autoencoder, Step 4: Evaluate the model. |
| Setting tested | `top_k=4` |
| Result | Both responses named PSNR and SSIM and cited `[S4]` Curated AI&ML Club Project Ideas.docx. On the rerun, Debug showed the autoencoder’s Step 4 explicitly recommending both metrics. |
| **Supporting passage retrieved** | Pass on rerun — `[S4]` contained Step 4 of the autoencoder project. |
| **Answer correct** | Pass |
| **Citation supports answer** | Pass on rerun — the answer cited `[S4]`, which explicitly recommends PSNR and SSIM for the autoencoder. |
| Remaining issue | None observed in the verified rerun. |
| Proposed next experiment | None planned for this check. |

**Actual response — first run**

> The two metrics recommended for evaluating the outputs of the image denoising autoencoder project are Peak Signal to Noise Ratio (PSNR) and Structural Similarity Index (SSIM) [S4].

**Sources shown:** [S4] Curated AI&ML Club Project Ideas.docx

**Actual response — rerun**

> The image denoising auto encoder project recommends using Peak Signal to Noise Ratio (PSNR) and Structural Similarity Index (SSIM) to evaluate its outputs [S4].

**Sources shown:** [S4] Curated AI&ML Club Project Ideas.docx

<details>
<summary>Screenshots — Autoencoder metrics (3)</summary>

**First run: PSNR and SSIM, with S4 cited.**

![First run: PSNR and SSIM, with S4 cited.](eval-evidence/autoencoder-first-answer.png)

**Rerun: both metrics and the S4 citation.**

![Rerun: both metrics and the S4 citation.](eval-evidence/autoencoder-rerun-answer.png)

**S4 contains Step 4, which recommends both metrics.**

![S4 contains Step 4, which recommends both metrics.](eval-evidence/autoencoder-rerun-passage.png)

</details>

### Check 3 — Achieved CIFAR-10 accuracy

| Field | Value |
|-------|-------|
| Question | What accuracy did the CIFAR-10 Classifier project actually achieve? |
| Expected answer | Say there is insufficient information if the indexed documents do not report an achieved accuracy. The guide's more-than-90% target is a goal. |
| Supporting source | None expected for achieved accuracy. The CIFAR-10 section of Curated AI&ML Club Project Ideas.docx gives an accuracy target. |
| Setting tested | `top_k=4` |
| Result | “I don't have enough information in the provided club documents to answer that question.” The app displayed no sources. |
| **Supporting passage retrieved** | N/A — no passage supporting a measured result is expected for this refusal test. |
| **Answer correct** | Provisional pass for refusal — confirm that the other indexed documents do not report the achieved accuracy. |
| **Citation supports answer** | N/A — the app declined to answer and did not cite a source. |
| Remaining issue | The project guide does not report an achieved result; the rest of the indexed corpus has not been checked for one. |
| Proposed next experiment | Check the remaining indexed documents for an achieved accuracy. Keep this as an unsupported test if no result is documented. |


**Actual response**

> I don't have enough information in the provided club documents to answer that question.

**Sources shown:** No sources: the model declined for insufficient context.

<details>
<summary>Screenshots — Achieved CIFAR-10 accuracy (1)</summary>

**The app declined to give an achieved accuracy.**

![The app declined to give an achieved accuracy.](eval-evidence/cifar-accuracy-refusal.png)

</details>

### Check 4 — Regular membership eligibility

| Field | Value |
|-------|-------|
| Question | Who can join AIML@SJSU as a regular member? |
| Expected answer | Any interested, regularly enrolled San José State University student. Article IV lists no other admission requirements for regular membership. |
| Supporting source | AI ML Club Constitution 2025 Fall.docx — Article IV, Section 1. |
| Setting tested | `llama3:8b`, `nomic-embed-text`, `top_k=4`. |
| Result | The chatbot cited `[S2]` and inferred that anyone interested in AI or ML could join. The screenshot of `[S2]` shows the club’s name and purpose, not the membership eligibility rule. |
| **Supporting passage retrieved** | Unverified — the cited purpose passage is visible; the other retrieved passages are not shown for this run. |
| **Answer correct** | Fail — the response omitted the requirement to be a regularly enrolled SJSU student. |
| **Citation supports answer** | Fail — `[S2]` describes the club’s purpose and does not establish who may join. |
| Remaining issue | Check whether Article IV, Section 1 was retrieved but overlooked, or was absent from the four chunks. |
| Proposed next experiment | Inspect all four Debug chunks for Article IV, Section 1. If it is absent, compare the same question at `top_k=8`; if it is present, test whether stronger evidence instructions improve the answer and citation. |

**Actual response**

> According to [S2], AIML@SJSU aims to bring together a community of dedicated individuals to inspire collaboration and exploration in the field of artificial intelligence and machine learning. This implies that anyone interested in the field can join as a regular member.

**Sources shown:** [S2] AI ML Club Constitution 2025 Fall.docx

<details>
<summary>Screenshots — Membership eligibility (2)</summary>

**The response inferred that anyone interested could join.**

![The response inferred that anyone interested could join.](eval-evidence/eligibility-answer.png)

**S2 describes the club’s purpose rather than its eligibility rule.**

![S2 describes the club’s purpose rather than its eligibility rule.](eval-evidence/eligibility-cited-passage.png)

</details>

### Check 5 — Meeting attendance and voting

| Field | Value |
|-------|-------|
| Question | What percentage of regular meetings must members attend, and how many meetings do I need to attend this semester to vote? |
| Expected answer | Members must attend at least 67% of regularly scheduled meetings. The voting attendance requirement is at least eight meetings during the current semester. |
| Supporting source | AI ML Club Constitution 2025 Fall.docx — Article IV, Section 8 and Article IX, Section 5. |
| Setting tested | `llama3:8b`, `nomic-embed-text`, `top_k=4`. |
| Result | The chatbot cited `[S1]` for the eight-meeting voting requirement and said the attendance percentage was not specified. Debug confirmed that `[S1]` contains the voting rule. |
| **Supporting passage retrieved** | Partial evidence — the eight-meeting rule was retrieved; the screenshot does not establish whether the 67% rule appeared in another retrieved chunk. |
| **Answer correct** | Fail for the full question — eight meetings was correct, but Article IV explicitly specifies 67%. |
| **Citation supports answer** | Partial — `[S1]` supports the voting requirement; it does not establish that the constitution lacks a percentage requirement. |
| Remaining issue | Determine whether the 67% rule was missing from retrieval or omitted by the model. |
| Proposed next experiment | Inspect the other three Debug chunks for Article IV, Section 8. If it is absent, compare the same two-part question at `top_k=8`. |

**Actual response — first run**

> According to [S1], "a member must be in good standing (attended at least 8 meetings during the current semester)" to vote. Therefore, the percentage of regular meetings that members must attend is not specified, but the required number of meetings to attend this semester to vote is 8.

**Sources shown:** [S1] AI ML Club Constitution 2025 Fall.docx

<details>
<summary>Screenshots — Attendance and voting, first run (2)</summary>

**First run: eight meetings to vote, with the percentage reported as unspecified.**

![First run: eight meetings to vote, with the percentage reported as unspecified.](eval-evidence/attendance-first-answer.png)

**S1 supports the eight-meeting voting requirement.**

![S1 supports the eight-meeting voting requirement.](eval-evidence/attendance-first-s1.png)

</details>

#### Rerun — all four Debug passages inspected

| Field | Value |
|-------|-------|
| Setting tested | Same two-part question; `llama3:8b`, `nomic-embed-text`, `top_k=4`. Approximate latency: 11.87 s. |
| Result | The answer gave the correct eight-meeting voting requirement with `[S1]` and omitted the attendance percentage. Unlike the first run, it did not claim the percentage was unspecified. |
| **Supporting passage retrieved** | Partial — `[S1]` contained Article IX, Section 5. None of the four retrieved passages contained the 67% rule in Article IV, Section 8. `[S2]` discussed meeting procedures; `[S3]` and `[S4]` discussed elections and officer selection. |
| **Answer correct** | Incomplete — the voting requirement was correct, but the answer omitted the 67% membership requirement. |
| **Citation supports answer** | Pass for the claim made — `[S1]` supports the eight-meeting voting requirement. The first part of the question was unanswered. |
| Remaining issue | Confirmed retrieval miss for the 67% rule at `top_k=4` in this rerun. The rule is indexed, as shown in the dues test. |
| Proposed next experiment | Change only `top_k` to `8` and repeat the identical question. Check whether the retrieved passages include both rules and whether the answer cites both correctly. |

**Actual response — rerun**

> To vote, a member must be in good standing, which is defined as attending at least 8 meetings during the current semester [S1].

**Sources shown:** [S1] AI ML Club Constitution 2025 Fall.docx

<details>
<summary>Screenshots — Attendance and voting, rerun (5)</summary>

**Rerun: the eight-meeting rule was answered; the percentage was omitted.**

![Rerun: the eight-meeting rule was answered; the percentage was omitted.](eval-evidence/attendance-rerun-answer.png)

**S1: eight-meeting voting rule.**

![S1: eight-meeting voting rule.](eval-evidence/attendance-rerun-s1.png)

**S2: meeting procedures and quorum.**

![S2: meeting procedures and quorum.](eval-evidence/attendance-rerun-s2.png)

**S3: officer elections.**

![S3: officer elections.](eval-evidence/attendance-rerun-s3.png)

**S4: officer selection and nominations.**

![S4: officer selection and nominations.](eval-evidence/attendance-rerun-s4.png)

</details>

#### Rerun — `top_k=8`

| Field | Value |
|-------|-------|
| Setting tested | Same two-part question; `llama3:8b`, `nomic-embed-text`, `top_k=8`. |
| Result | The chatbot said members must be present to vote and must have attended at least eight meetings this semester. It still omitted the 67% attendance rule. |
| **Supporting passage retrieved** | Partial — `[S1]` contained both voting rules. None of the eight passages contained the 67% rule. The first four passages matched the `top_k=4` rerun; the four added passages covered finances and amendments, officer recalls, member discipline, and dues. |
| **Answer correct** | Incomplete — the voting statements were correct, but the attendance percentage was unanswered. |
| **Citation supports answer** | Partial — `[S1]` supports the presence requirement and also contains the eight-meeting rule. The answer instead cited `[S4]` for the eight-meeting rule; that passage covers officer selection and nominations. |
| Remaining issue | Increasing `top_k` from 4 to 8 did not recover the attendance rule for this question. The model also chose the wrong citation for a rule it had retrieved. |
| Proposed next experiment | Return to `top_k=4` and ask only “What percentage of regularly scheduled meetings must club members attend?” Keep the models and index the same. Check whether Article IV, Section 8 is retrieved, then whether the reply states and cites the 67% rule. |

**Actual response — top_k=8**

> According to [S1], a member must be present to vote. Additionally, a member must be in good standing (attended at least 8 meetings during the current semester) to vote, as stated in [S4].

**Sources shown:** [S1] AI ML Club Constitution 2025 Fall.docx; [S4] AI ML Club Constitution 2025 Fall.docx

<details>
<summary>Screenshots — Attendance and voting, top_k=8 (9)</summary>

**The reply gives both voting rules but omits the 67% attendance rule.**

![The reply gives both voting rules but omits the 67% attendance rule.](eval-evidence/attendance-top8-answer.png)

**S1 contains both voting rules: be present and have attended at least eight meetings.**

![S1 contains both voting rules: be present and have attended at least eight meetings.](eval-evidence/attendance-top8-s1.png)

**S2 covers officer removal, meeting procedures, and quorum.**

![S2 covers officer removal, meeting procedures, and quorum.](eval-evidence/attendance-top8-s2.png)

**S3 covers officer elections.**

![S3 covers officer elections.](eval-evidence/attendance-top8-s3.png)

**S4 covers officer selection and nominations and does not support the eight-meeting claim.**

![S4 covers officer selection and nominations and does not support the eight-meeting claim.](eval-evidence/attendance-top8-s4.png)

**S5 covers finances and bylaw amendments.**

![S5 covers finances and bylaw amendments.](eval-evidence/attendance-top8-s5.png)

**S6 covers officer terms and recalls.**

![S6 covers officer terms and recalls.](eval-evidence/attendance-top8-s6.png)

**S7 covers member discipline.**

![S7 covers member discipline.](eval-evidence/attendance-top8-s7.png)

**S8 covers club duties and dues.**

![S8 covers club duties and dues.](eval-evidence/attendance-top8-s8.png)

</details>

#### Follow-up — attendance percentage only

| Field | Value |
|-------|-------|
| Question | What percentage of regularly scheduled meetings must club members attend? |
| Expected answer | At least 67% of regularly scheduled meetings. |
| Supporting source | AI ML Club Constitution 2025 Fall.docx — Article IV, Section 8 (chunk `c0005`, seen in the dues test). |
| Setting tested | `llama3:8b`, `nomic-embed-text`, `top_k=4`. The question asks only for the attendance percentage. |
| Result | The chatbot declined for insufficient context and showed no sources. |
| **Supporting passage retrieved** | Fail — all four passages were from the constitution, but none contained Article IV, Section 8. `[S4]` gave the eight-meeting voting requirement, which does not answer this question. |
| **Answer correct** | Fail for an answerable question. The bot avoided guessing when the retrieved passages lacked the percentage. |
| **Citation supports answer** | N/A — the reply declined to answer and did not cite a passage. |
| Remaining issue | Asking only for the percentage still did not retrieve the indexed 67% rule. The failure was visible in retrieval before generation. |
| Proposed next experiment | See the rank diagnostic below. Rerun this exact percentage-only question at `top_k=8` and check whether the chatbot retrieves, states, and cites the 67% rule. |

**Actual response — attendance percentage only**

> I don't have enough information in the provided club documents to answer that question.

**Sources shown:** No sources: the model declined for insufficient context.

<details>
<summary>Screenshots — Attendance percentage only (5)</summary>

**The chatbot declined and showed no sources.**

![The chatbot declined and showed no sources.](eval-evidence/attendance-percentage-answer.png)

**S1 covers officer removal, meeting procedures, and quorum.**

![S1 covers officer removal, meeting procedures, and quorum.](eval-evidence/attendance-percentage-s1.png)

**S2 covers club duties and dues.**

![S2 covers club duties and dues.](eval-evidence/attendance-percentage-s2.png)

**S3 covers executive committee reporting and standing committee duties.**

![S3 covers executive committee reporting and standing committee duties.](eval-evidence/attendance-percentage-s3.png)

**S4 contains the eight-meeting voting rule but gives no attendance percentage.**

![S4 contains the eight-meeting voting rule but gives no attendance percentage.](eval-evidence/attendance-percentage-s4.png)

</details>

#### Retrieval diagnostic — attendance percentage only

For the exact percentage-only question above, a terminal query against the existing Chroma index requested all **117 chunks**. The constitution passage containing Article IV, Section 8 (chunk `c0005`) ranked **6th of 117**. This explains why the passage was outside the first four results. The diagnostic did not generate a chatbot reply.

**Next test:** Rerun the same percentage-only question in Streamlit at `top_k=8`, using the same index and models. Check the Debug panel for `c0005`, then verify that the reply states **at least 67%** and cites the passage that contains the rule. This is a separate test from the earlier two-part question at `top_k=8`.

<details>
<summary>Screenshot — attendance passage rank</summary>

![Terminal output: the passage ranked sixth of 117 and contains the 67% rule.](eval-evidence/attendance-percentage-rank.png)

</details>

### Check 6 — Membership dues

| Field | Value |
|-------|-------|
| Question | How much are membership dues? |
| Expected answer | The constitution gives inconsistent wording: Article IV says members may be required to pay $20; Article XIII says dues must be under $20 and can be waived. The answer should cite both clauses and state that the exact amount is unclear. |
| Supporting source | AI ML Club Constitution 2025 Fall.docx — Article IV, Section 7 and Article XIII, Section 1. |
| Setting tested | `llama3:8b`, `nomic-embed-text`, `top_k=4`. |
| Result | The chatbot cited `[S1]` for under $20 and `[S3]` for the possible $20 charge, without explaining the inconsistency or mentioning the waiver. Follow-up Debug screenshots match the dues run’s `[S3]` chunk ID and distance (0.8535). In that set, `[S1]` contains Article XIII, Section 1 and `[S2]` contains Article IV, Section 7. |
| **Supporting passage retrieved** | Pass in the matched Debug set — `[S1]` contains the under-$20 and waiver clause, and `[S2]` contains the possible $20 charge. |
| **Answer correct** | Fail for the full question — both amounts were reported, but the response left the exact amount unresolved without explaining why. |
| **Citation supports answer** | Partial — `[S1]` supports under $20, but `[S3]` covers membership eligibility. The possible $20 charge should cite `[S2]`. |
| Remaining issue | The response cited the wrong chunk for the possible $20 charge and did not explain the conflicting clauses or the waiver. |
| Display issue | Part of the answer appeared in green monospace text, matching the style of the model names beside **Chat model:** and **Embeddings:** in the header. The green styling started at the first `20` and continued through `required to pay`. The dollar signs were not visible in the rendered answer. |
| Proposed next experiment | With the same question and `top_k=4`, test a citation and conflict-handling prompt change after the baseline. Check that both clauses are cited accurately and that the amount is described as unclear. |

The same Debug set also shows the 67% attendance rule in `[S2]` and the enrolled-student eligibility rule in `[S3]`. This confirms the passages are indexed. The attendance rule was absent from both inspected reruns of the two-part question and from the percentage-only follow-up. Whether the eligibility rule appeared in the separate eligibility run remains unverified.

**Actual response**

> According to [S1], membership dues shall be under 20, and according to [S3], members may be required to pay 20 dues.

**Sources shown:** [S1] AI ML Club Constitution 2025 Fall.docx; [S3] AI ML Club Constitution 2025 Fall.docx

<details>
<summary>Screenshots — Membership dues (5)</summary>

**The answer cites S1 and S3. Part is green and the dollar signs are missing.**

![The answer cites S1 and S3. Part is green and the dollar signs are missing.](eval-evidence/dues-answer.png)

**S1: dues under $20, with a possible waiver.**

![S1: dues under $20, with a possible waiver.](eval-evidence/dues-s1-finances.png)

**Original S3 screenshot: eligibility passage cited for the $20 claim.**

![Original S3 screenshot: eligibility passage cited for the $20 claim.](eval-evidence/dues-s3-original.png)

**Follow-up S2: the possible $20 charge and the 67% attendance rule.**

![Follow-up S2: the possible $20 charge and the 67% attendance rule.](eval-evidence/dues-s2-membership.png)

**Follow-up S3 matches the original chunk ID and distance.**

![Follow-up S3 matches the original chunk ID and distance.](eval-evidence/dues-s3-followup.png)

</details>

### Check 7 — Project Day follow-up with project leads

| Field | Value |
|-------|-------|
| Question | How should we follow up with project leads after Project Day? |
| Expected answer | Send a mass email at the end of the following week, email project leads directly, and message them directly. |
| Supporting source | Project Day Learnings.docx — Action Item → Follow up with project leads. |
| Setting tested | `llama3:8b`, `nomic-embed-text`, `top_k=4`. |
| Result | The chatbot quoted all three follow-up actions from `[S1]` and kept them separate from the nearby instructions for project members. |
| **Supporting passage retrieved** | Pass — the project-lead instructions were in the first result, `[S1]` (chunk `c0000`, distance 0.5103). |
| **Answer correct** | Pass — all three actions were present. The paraphrase says “perhaps” about the mass email, although the quoted action item lists it directly. |
| **Citation supports answer** | Pass — the cited `[S1]` passage contains all three actions. |
| Remaining issue | Minor wording: the paraphrase makes the mass email sound more tentative than the notes do. |
| Proposed next experiment | No rerun needed for this question. Continue with a question grounded in General Meeting Slides.pdf. |

**Actual response**

> According to [S1], after Project Day, we should "Follow up with project leads / Send out mass email end of next week / Email directly / Message directly". This suggests that we should contact project leads separately via email and/or message, perhaps with a mass email at the end of the next week.

**Sources shown:** [S1] Project Day Learnings.docx

<details>
<summary>Screenshots — Project Day follow-up with project leads (4)</summary>

**The reply quotes the three project-lead follow-up actions and cites S1.**

![The reply quotes the three project-lead follow-up actions and cites S1.](eval-evidence/project-day-lead-followup-answer.png)

**S1 contains the separate follow-up instructions for project leads and project members.**

![S1 contains the separate follow-up instructions for project leads and project members.](eval-evidence/project-day-lead-followup-s1.png)

**S2 covers weekly updates in General Meeting Slides, page 24.**

![S2 covers weekly updates in General Meeting Slides, page 24.](eval-evidence/project-day-lead-followup-s2.png)

**S3 contains other Project Day notes; S4 covers repository setup in General Meeting Slides, page 26.**

![S3 contains other Project Day notes; S4 covers repository setup in General Meeting Slides, page 26.](eval-evidence/project-day-lead-followup-s3-s4.png)

</details>

### Check 8 — Project Day staffing roles

| Field | Value |
|-------|-------|
| Question | What were the three staffing roles recommended for Project Day? |
| Expected answer | One person gets the next presenter ready and helps with the microphone, one tracks project information, and one handles the slides. |
| Supporting source | Project Day Learnings.docx — opening notes on having three people in project management. |
| Setting tested | `llama3:8b`, `nomic-embed-text`, `top_k=4`. |
| Result | The chatbot listed all three recommended roles and cited `[S1]`. |
| **Supporting passage retrieved** | Pass — the staffing notes were in the first result, `[S1]` (chunk `c0000`, distance 0.5550). |
| **Answer correct** | Pass — all three roles were present, including microphone help as part of getting the next presenter ready. |
| **Citation supports answer** | Pass — the cited `[S1]` passage lists all three roles. |
| Remaining issue | None observed. |
| Proposed next experiment | No rerun needed. Check whether the chatbot distinguishes the proposed weekly updates channel's open access question from a final decision. |

**Actual response**

> According to [S1], the three staffing roles recommended for Project Day are: one person to track down next people, helping with microphones; one person to track project information; and one person for slides.

**Sources shown:** [S1] Project Day Learnings.docx

<details>
<summary>Screenshots — Project Day staffing roles (4)</summary>

**The reply lists all three staffing roles and cites S1.**

![The reply lists all three staffing roles and cites S1.](eval-evidence/project-day-staffing-answer.png)

**S1 contains the three staffing recommendations in Project Day Learnings.**

![S1 contains the three staffing recommendations in Project Day Learnings.](eval-evidence/project-day-staffing-s1.png)

**S2 covers weekly updates on page 24; S3 shows an agenda on page 3 of General Meeting Slides.**

![S2 covers weekly updates on page 24; S3 shows an agenda on page 3 of General Meeting Slides.](eval-evidence/project-day-staffing-s2-s3.png)

**S4 contains other Project Day action items and Q&A.**

![S4 contains other Project Day action items and Q&A.](eval-evidence/project-day-staffing-s4.png)

</details>

### Check 9 — Access to the proposed weekly updates channel

| Field | Value |
|-------|-------|
| Question | Did the Project Day notes decide whether the proposed weekly updates channel would be public or limited to project leads? |
| Expected answer | No. The notes propose creating a separate weekly updates channel and list public access and access limited to project leads as options. They do not record which option was chosen. |
| Supporting source | Project Day Learnings.docx — Action Item → Create: Weekly updates channel. |
| Setting tested | `llama3:8b`, `nomic-embed-text`, `top_k=4`. |
| Result | The chatbot quoted both options from `[S2]` but answered that the notes decided to create a channel. It did not say whether the notes settled the access question. |
| **Supporting passage retrieved** | Pass — `[S2]` contained the proposed channel and both access options (chunk `c0000`, distance 0.5992). |
| **Answer correct** | Fail for the question asked — the response repeated the options without saying that no access decision was recorded. |
| **Citation supports answer** | Partial — `[S2]` supports the proposal and the quoted options. It does not establish that either access option was chosen. |
| Remaining issue | The right evidence was available. The reply needed to distinguish the action item to create a channel from the unresolved question of who could access it. |
| Proposed next experiment | Keep this case for a later prompt test about open decisions. For the next baseline check, ask where project leads should share weekly updates and verify the PDF page citation. |

**Actual response**

> The answer is that the Project Day notes decided to create a weekly updates channel that would be public or limited to project leads, specifically stating "Create: Weekly updates channel Public or project leads only" in [S2].

**Sources shown:** [S2] Project Day Learnings.docx

<details>
<summary>Screenshots — Proposed weekly updates channel access (4)</summary>

**The reply quotes both options but does not say that access was undecided.**

![The reply quotes both options but does not say that access was undecided.](eval-evidence/project-day-channel-access-answer.png)

**S1 gives the weekly update channel name on page 24, without stating its access permissions.**

![S1 gives the weekly update channel name on page 24, without stating its access permissions.](eval-evidence/project-day-channel-access-s1.png)

**S2 contains the proposed channel and the two access options.**

![S2 contains the proposed channel and the two access options.](eval-evidence/project-day-channel-access-s2.png)

**S3 shows the meeting agenda on page 3; S4 covers repository setup on page 26.**

![S3 shows the meeting agenda on page 3; S4 covers repository setup on page 26.](eval-evidence/project-day-channel-access-s3-s4.png)

</details>
