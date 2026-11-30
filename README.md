# PrivacyLens

A grounded Q&A assistant for **India's DPDP Act 2023** and the **EU GDPR**, built end to end on **Databricks Free Edition**. Every answer cites the exact article or section it came from.

> Educational project. Not legal advice.

## The problem

A product engineer building features that touch personal data must follow two laws: GDPR (88 pages) and the DPDP Act (21 pages). Reading them is slow, general chatbots answer without sources, and lawyers are expensive for everyday questions.

PrivacyLens answers questions such as *"Can a user make a company delete their data?"* in a few sentences, citing for example **GDPR Article 17** and **DPDP Section 12**, so the answer can be checked in seconds. Questions outside the two laws are refused instead of answered from guesswork. The assistant is deployed as a Databricks App with a feedback loop.

## Architecture

| Phase | What it does | Databricks components |
|---|---|---|
| 1. Prepare & govern data | PDFs in a Volume → bronze (one row per page) → silver (chunks split by article/section, with citation metadata; the DPDP penalty table rebuilt from word positions). A Job runs the pipeline on file arrival and fails if the article or table counts are wrong | Unity Catalog, Volumes, Delta Lake, Change Data Feed, Lakeflow Jobs |
| 2. Vector index | Delta Sync index with managed embeddings (`databricks-gte-large-en`), synced as the last Job task | AI Search |
| 3. Retrieval | Meaning-based (ANN) search, 3 chunks per law, optional law filter, then article expansion (every part of each retrieved section) | AI Search Python SDK |
| 4. Generation | Llama 3.3 70B answers only from retrieved chunks, cites each one, refuses off-topic questions. Packaged as an MLflow model with tracing and validated in a fresh environment | Foundation Model APIs, MLflow models, MLflow Tracing |
| 5. Registration | System prompt versioned in the Prompt Registry; model registered in Unity Catalog with the alias `champion`, with the prompt version pinned inside | MLflow Prompt Registry, Unity Catalog model registry |
| 7a. Evaluation | 33-question exam with code scorers and LLM judges; graders verified before trusting the baseline | MLflow GenAI evaluation |
| 6. Deployment | Serving endpoint (CPU, scale to zero) behind AI Gateway with inference tables, usage tracking and rate limits; Lakebase stores chats and feedback; Streamlit Databricks App for users | Model Serving, AI Gateway, Lakebase (Postgres), Databricks Apps |
| 7b. Improvement | Champion/challenger experiments compared run by run and question by question; model version 4 is champion | MLflow evaluation, model aliases |

## Evaluation baseline

Model version 2 with prompt version 1, on 30 questions (7 GDPR-only, 7 DPDP-only, 8 comparison, 4 specific-detail, 4 off-topic traps):

| Scorer | Score |
|---|---|
| Citation valid (no invented citations) | 100% |
| No hedged citations | 100% |
| Grounded (LLM judge) | 97% |
| Correct refusal | 97% |
| Retrieval hit | 93% |
| Citation recall | 93% |
| Correct, key facts present (LLM judge) | 73% |

The first run reported 83% citation recall; reading the failures showed the scorer rejected valid forms such as `[GDPR Article 4(1)]`, and two answer keys were wrong. The grader was fixed before the baseline was recorded.

**What the baseline shows:** the writer is grounded but sometimes incomplete (it leaves out conditions), it once stated a penalty figure from outside knowledge, and long sections such as DPDP Section 2 (definitions) and Section 29 (appeals) are hard to retrieve. These are the targets for Phase 7b.

## Improvement log (Phase 7b)

New versions compete as `@challenger`; the app keeps `@champion` until a challenger wins without regressions.

**Measuring noise first.** Three runs of the same model scored 73%, 73% and 63% on correctness, while every other scorer was identical. The writer's wording and the LLM judge vary, so single runs cannot separate small gains from luck. Versions are compared over several runs and question by question.

**Exam v1 (30 questions):**

| Version | Change | Correct (runs) | Outcome |
|---|---|---|---|
| 2 | Baseline (prompt v1) | 73%, 73%, 63% | Replaced |
| 3 | Prompt v2: no outside figures, plain citations, completeness rule, 300 words | 77%, 73% | Promoted, then replaced |

**Exam v2 (33 questions, clean penalty table):**

| Version | Change | Correct (runs) | Outcome |
|---|---|---|---|
| 3 | Prompt v2 | 70%, 70% | Replaced |
| 4 | Prompt v2 + article expansion | 73%, 82% | **Current champion** |

**Findings from the question-by-question comparison:**

- Seven questions failed in every run for both versions, so the completeness rule alone did not help.
- For two of them, the needed sentence was in a different part of the right section than the one retrieved. Long sections are split into parts, and the `retrieval_hit` scorer only checked the article label, so it missed this.
- Version 3 removed the 500 crore error, but its penalty list attached real amounts to the wrong breaches: the PDF reader had scrambled the rows of the DPDP Schedule table. Groundedness and correctness both passed, because the numbers exist in the context and the answer key checked only the highest figure.

**Fixes that followed:**

- **Article expansion:** when any part of a section is retrieved, the writer receives every part, in order. Version 4 fixed D02 and C08 in both runs and C05 and D03 in one run each.
- **Clean penalty table:** `pdfplumber` found no table borders, so the Schedule is rebuilt from word positions, guarded by a 7-row quality gate. Three new exam questions on individual penalties (exam v2) verify it.
- The earlier version 4 regression on penalty questions disappeared on clean data: it came from the scrambled table, not from expansion.

## Known limitations

| Question | Cause | Next fix |
|---|---|---|
| D01 (Data Fiduciary definition) | DPDP Section 2 is never retrieved, so the model refuses | One chunk per definition |
| S04 (appeals) | Section 29 is never retrieved, so the 60-day limit is missing | Investigate retrieval for the appeals section |
| S06 (children's penalty) | The clean table is retrieved, but the writer takes the amount from the next row; both rows say "additional obligations" | Name the section first in each row, or ask the writer to quote the row |
| D03, G03, G06 | The right text is retrieved, but the answer omits a condition | Prompt v3 asking for each condition explicitly |

Other planned extensions: the DPDP Rules 2025, a second embedding model (Qwen3), and an AI/BI dashboard over the inference table.

## Lessons learned

- **Measure noise first.** The same model scored 63–73% across runs; single-run comparisons can mislead.
- **Compare question by question.** Averages hid that a prompt change fixed none of its target questions.
- **Check the grader.** A scorer rejected valid citations and two answer keys were wrong; a judge passed a wrong penalty figure.
- **Look at what the writer received.** Several "writer" failures were retrieval failures: the right article, but the wrong part.
- **Tables in PDFs need their own parsing.** Plain text extraction scrambled the penalty table's rows.
- **One model version per Python process.** Two versions packing different copies of `retrieval.py` collided in one notebook session.

## Key design decisions

- **Structure-based chunking.** Chunks follow the laws' own articles and sections, and each chunk starts with its citation label, so retrieval and citations stay aligned.
- **Data quality gate.** The pipeline fails unless it finds exactly 99 GDPR articles and 45 DPDP units (44 sections plus the penalty Schedule). This check caught two real parsing bugs.
- **Measured retrieval choice.** On 5 test questions with 10 expected articles, meaning-based search found 10/10 while hybrid search found 6–7/10, because common words pulled the wrong articles up.
- **Balanced retrieval.** Three chunks from each law, so comparison questions never lose one law.
- **Grounded generation.** The model answers only from retrieved text and uses a fixed refusal sentence when the text does not cover the question.
- **Pinned prompts.** Each model version stores the exact prompt version it was logged with, so every evaluation score maps to one prompt and one model.
- **Feedback with privacy in mind.** Lakebase stores each chat with the model version, so user ratings can be compared across versions, and uses a random session ID instead of user identity (data minimisation).

## Repository structure

| File | Purpose |
|---|---|
| `01_ingest` | Create the schema and volume |
| `02_bronze` | Extract page text from the PDFs |
| `03_silver` | Clean, split by article/section, rebuild the penalty table, quality gates, Change Data Feed |
| `03b_schedule_exploration` | How the penalty-table parser was found (table detection, layout text, word positions) |
| `04_sync_index` | Trigger the vector index sync |
| `05_retrieve` | Retrieval experiments (ANN vs hybrid) and decision |
| `06_generate` | Prompt, tracing, model logging and validation |
| `07_register` | Prompt Registry, model registration, `champion` alias |
| `08_evaluate` | Evaluation exam, scoring and failure analysis |
| `retrieval.py` | Retrieval functions, including article expansion |
| `privacylens_model.py` | MLflow model definition |
| `exam_set.py` | The 33-question evaluation set with answer keys |
| `scorers.py` | Code scorers and LLM-judge scorers |
| `app/` | Streamlit Databricks App (`app.py`, `app.yaml`, `requirements.txt`) |

## Data sources

- GDPR: Regulation (EU) 2016/679, from EUR-Lex.
- DPDP Act 2023: Gazette of India text.

## Status

All phases are complete. Model version 4 (prompt v2 with article expansion) is the champion, served by the endpoint and used by the app. The known limitations above are the next round of work.
