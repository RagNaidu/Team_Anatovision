# data/

Course data and the search index for AnatoVision, included so the project can be reproduced from this repository alone (CDA 650 submission). The project book (`docs/AnatoVision_Project_Book.pdf`, Sections 3, 4 and 13) explains how each file was made.

Dr. Inglis's notes, dissection guides and question material belong to him and the University at Buffalo. They are here for the course submission only; ask him before reusing them. OpenStax is CC BY-NC-SA 4.0 (see `raw/open_text/ATTRIBUTION.md`).

## What is here

| Path | What it is | Used by |
|---|---|---|
| `raw/notes_revised/` | Revised lecture notes from Dr. Inglis (DOCX, 28 files) | rebuild only |
| `raw/notes/` | Original lecture notes for review (one lecture has no revised version, so the final build still uses it) | rebuild only |
| `raw/notes_managed/` | Files added through the professor's Notes manager | app |
| `raw/dissection_guides_revised/` | Revised dissection guides (PPTX, 26 files) | rebuild, guide pictures |
| `raw/dissection_guides/Dissection Guide (For Review)/` | Original dissection guides for review | guide pictures (fallback) |
| `raw/open_text/` | OpenStax *Anatomy and Physiology 2e* (CNXML source, licence, attribution) | rebuild only |
| `raw/assessment_guidelines/` | NBME Test Writing Guide (PDF) | quiz writing rules |
| `processed/sections.jsonl` | Lecture notes parsed into 618 sections (29 lecture documents) | app |
| `processed/openstax_sections.jsonl` | OpenStax parsed into 1,579 sections | app |
| `processed/guide_slides.jsonl`, `processed/guide_chunks.jsonl` | Dissection guides: 485 slides, 338 searchable chunks | app |
| `processed/guide_images/` | Pictures cropped from the guide slides | app (Guide mode) |
| `processed/guide_cache/`, `processed/guide_map_cache.json` | Guide cards and the cached guide-to-lecture matches | app, rebuild |
| `processed/audit_cache/` | Cached fact-checker results | rebuild |
| `processed/text/`, `processed/revised/` | Plain-text copies and intermediate files of the revised build | rebuild |
| `index_versions/v1/` (and the `index` link to it) | The search index: 4,671 passages (654 notes, 338 guide, 3,679 OpenStax), `chunks.jsonl` for BM25 and a Chroma store with bge-small-en-v1.5 embeddings | app |
| `dissection_guides_map.json` | Which guide belongs to which lecture (matched by content) | app |
| `guide_annotations.db` | The instructor's marks on guide pictures | app |
| `verified_fixes.jsonl` | Dr. Inglis's verified corrections (top source tier; empty so far) | app |

The fact-check results the review queue reads are in `../reports/factcheck_all.json`.

## What is NOT here, on purpose

- **Student and account data:** `users.json`, `app_state.db`, `chats.db`, `quizzes.db`, `guide_sessions.db`, `api_sessions.db`, `question_log.jsonl`, `flags.jsonl`. The app creates fresh, empty ones on first start.
- **Caches and counters:** `answer_cache.db`, `grader_cache.db`, `gateway_usage.db`, `ratelimit.db`, `web_cache/`.
- **Test and demo databases:** `notes_manager.db`, `question_bank/bank.db` (5 sample questions).
- **Duplicates and old builds:** the original `.zip` downloads (their contents are in the folders above), `archive/` (the first version, before the revised notes), `staging_v2/` (the build folder of the revised version).
