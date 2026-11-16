# Deployment baseline (Step 0, 2026-11-16)

Branch `deploy-hardening` (from `ui-scroll-shell-and-voice-input`, tree was clean). Nothing pushed. No app code changed.

## Test baseline
| Check | Result | Time |
|---|---|---|
| `.venv/bin/python -m pytest -q` | 1120 passed, 0 failed, 9 skipped | 94.6 s |
| `npm run test:unit` (frontend) | 17 passed, 0 failed, 0 skipped | 0.4 s |
| `npx tsc -b` (frontend) | exit 0, no errors | 0.6 s |
Playwright not run (not in this step).

## GitHub
`gh` is not installed, so `RagNaidu/Team_Anatovision` visibility could not be checked.

## Inventory (file:line, from a grep of `src/` and `app_api/`; `app/` is the old Streamlit UI)

### Env vars read
| Name | File:line | Default |
|---|---|---|
| API_TIMING_LOG | app_api/routers/ask.py:82 | unset (off) |
| ANATOVISION_API_SESSIONS_PATH | app_api/config.py:16 | data/api_sessions.db |
| APP_ENV | app_api/config.py:21 | development |
| API_COOKIE_SECURE | app_api/config.py:26 | 0 |
| LOGIN_IP_MAX | app_api/config.py:31 | 20 |
| HELPER_CACHE_SECONDS | app_api/main.py:44 | 120 |
| ANATOVISION_USERS_PATH | src/auth.py:23 | data/users.json |
| ANATOVISION_DEMO | src/auth.py:35 | 1 (demo accounts on) |
| DEMO_PROFESSOR_PASSWORD, DEMO_STUDENT_PASSWORD | src/auth.py:106 | unset (random, printed once) |
| RERANK | src/llm.py:233 (also set/unset in src/notes_manager.py:901-917) | on |
| ANATOVISION_GUIDE_SESSIONS_PATH | src/guide_store.py:25 | data/guide_sessions.db |
| NEW_REVISION_FLAGS | src/modes/qa.py:280 | show |
| FAST_BRIEF_FIX | src/modes/qa.py:522 | on |
| JUDGE_MODEL | src/ingest/guide_map.py:23 | openai/gpt-oss-120b |
| ANATOVISION_CHATS_PATH | src/chat_store.py:32 | data/chats.db |
| CHAT_RETENTION_DAYS | src/chat_store.py:56 | 90 |
| ANATOVISION_QUIZ_PATH | src/quiz/store.py:23 | data/quizzes.db |
| BULLSAI_VERIFIER_MODEL | src/quiz/generate.py:30 | openai/gpt-oss-120b |
| LLM_PROVIDER | src/llm.py:64 | bullsai |
| LLM_MODEL | src/llm.py:70 (anthropic path only) | claude-sonnet-5-5 |
| BULLSAI_MODEL | src/llm.py:71 | google/gemma-4-31B-it |
| REWRITE_MODEL | src/llm.py:77 (anthropic only) | claude-haiku-4-5-20251001 |
| BULLSAI_REWRITE_MODEL | src/llm.py:78 | = BULLSAI_MODEL |
| BULLSAI_THINKING | src/llm.py:84 | default |
| BULLSAI_API_KEY, BULLSAI_BASE_URL | src/llm.py:92, 253 | none (required) |
| BULLSAI_REASONING_EFFORT | src/llm.py:179 | unset |
| BULLSAI_RERANK_MODEL | src/llm.py:256 | BAAI/bge-reranker-v2-m3 (local) |
| QUIZ_LLM_PROVIDER, QUIZ_GEN_MODEL, QUIZ_VERIFIER_MODEL | src/llm.py:323-329 | unset (bullsai); "anthropic" switches to Anthropic |
| WEB_FALLBACK, WEB_ALLOW_WIKIPEDIA (and other flags via helper) | src/web_sources.py:49 | on / on |
| TAVILY_API_KEY | src/web_sources.py:68 | unset |
| LLM_EFFORT | src/audit/factcheck.py:581 | medium (CLI only) |
| ANATOVISION_MARKS_PATH | src/guide_marks.py:20 | data/guide_annotations.db |
| ANATOVISION_BANK_PATH | src/qbank/store.py:19 | data/question_bank/bank.db |
Completed in Step 2: the `_flag` helper (src/web_sources.py:47) is called with exactly two names, `WEB_FALLBACK` (line 53, default on) and, through `site["env"]` of the single site that has one (line 33), `WEB_ALLOW_WIKIPEDIA` (default on). No other flag goes through it. Added by Step 2: APP_ENV production checks, BOOTSTRAP_PROFESSOR_*, WEB_FALLBACK_TAVILY_OK, READY_CHECK_GATEWAY, REQUEST_LOG (all in docs/DEPLOY.md). Front-end build variables: VITE_USE_MOCK and VITE_API_URL (frontend/src/lib/api.ts:10-11). Also read: NEW_REVISION_FLAGS, FAST_BRIEF_FIX (src/modes/qa.py:280, 522), BULLSAI_RERANK_MODEL.

### Files the app writes at runtime
| File | Written by |
|---|---|
| data/api_sessions.db (SQLite) | app_api/sessions.py:34 |
| data/chats.db | src/chat_store.py:91 |
| data/guide_sessions.db | src/guide_store.py:57 |
| data/quizzes.db | src/quiz/store.py:51 |
| data/guide_annotations.db | src/guide_marks.py:102 |
| data/question_bank/bank.db (+ import temp json) | src/qbank/store.py:107, src/qbank/service.py:111 |
| data/notes_manager.db | src/notes_manager.py:62 (also opens guide_sessions at :1029) |
| data/users.json (tmp + replace) | src/auth.py:73 |
| data/settings.json | src/usage.py:38 |
| data/question_log.jsonl (append) | src/usage.py:47 |
| data/flags.jsonl (append) | src/modes/qa.py:650 (student reports via src/student_report.py) |
| data/verified_fixes.jsonl, flags.jsonl rewrite | src/verified.py:54 |
| data/raw/notes_uploaded/manifest.json, sections.jsonl merge | src/notes_upload.py:50,154 (old Streamlit path) |
| data/raw/notes_managed/<doc>/v<N>/ (original, content.json) | src/notes_manager.py:333,420 |
| live swap targets: data/processed/*.jsonl, data/index/chunks.jsonl + chroma | src/notes_manager.py `_swap` (:816-968) |
| data/web_cache/*.json | src/web_fallback.py:359 |
| data/processed/guide_cache, audit_cache | src/modes/guide.py:210, src/audit/factcheck.py:214,271 |
| data/processed/guide_images/ + meta.json | src/guide_images.py:139,174 |
| data/dissection_guides_map.json cache | src/ingest/guide_map.py:107,161 |
| API timing log (path from API_TIMING_LOG) | app_api/routers/ask.py:84 |
| reports/*.md/json | src/audit/factcheck.py:469,557 |
Ingest scripts (parse.py:532, openstax.py:231, guides.py:366, index.py:146,220) write data/processed and data/index offline.

### LLM clients and model calls
- Single client factory: `src/llm.py:98` `OpenAI(api_key, base_url=BULLSAI_BASE_URL, timeout 90 s, max_retries=1)`; calls at `src/llm.py:182` (`chat.completions.create`) and `:306` (health ping, 50 tokens).
- Default model `google/gemma-4-31B-it` (llm.py:30); helper/rewrite model = BULLSAI_REWRITE_MODEL or the default (llm.py:78).
- Quiz: draft + Gemma solve use the default; verifier and audit use `openai/gpt-oss-120b` (src/quiz/generate.py:30); guide mapping judge also gpt-oss-120b (src/ingest/guide_map.py:23).
- Reranker (`BAAI/bge-reranker-v2-m3`) and embeddings (`BAAI/bge-small-en-v1.5`) are local, not API calls (llm.py:227/256, retrieval/index.py:29, search.py:124, notes_manager.py:771).
- **Anthropic paths exist**: `src/llm.py:69-91` (LLM_PROVIDER=anthropic) and `:323-329` (QUIZ_LLM_PROVIDER=anthropic). Off by default.
- Non-LLM outside calls: Wikipedia, MeSH/MedlinePlus (src/web_fallback.py, web_sources.py); Tavily only with a key.

### Locks, semaphores, pools, threads
- app_api/routers/auth.py:16 Lock (login lockout, in memory)
- app_api/routers/quiz.py:46 Lock + :58 daemon Thread per quiz-build job (in-memory job table)
- app_api/routers/ask.py:22 `BoundedSemaphore(4)` around every Q&A answer; :48 Lock (in-memory progress table)
- app_api/deps.py:22 Lock (runtime load)
- app_api/main.py:55 daemon Thread `warm-runtime`
- src/ttlcache.py:29 Lock
- src/notes_manager.py:37 RLock; :424 daemon Thread per upload; :541-547 ThreadPoolExecutor(4)
- src/modes/guide.py:557 ThreadPoolExecutor(workers) (card extraction)
- src/stagetime.py:23 Lock
- src/quiz/generate.py:38 `BoundedSemaphore(CALL_SLOTS)` (global model-call limit, 4 per notes); :118 Lock; :120 Event; :173 ThreadPoolExecutor(2); :268 ThreadPoolExecutor(MAX_CANDIDATES)
- src/web_fallback.py:52 Lock (NCBI spacing); :393 ThreadPoolExecutor(4)
- src/audit/factcheck.py:609 ThreadPoolExecutor (CLI only)

### `async def`
| Endpoint | Blocking work? |
|---|---|
| app_api/routers/notes.py:54 `upload` | `await file.read` is fine, but then calls `NM.create_upload` (disk write, SQLite, starts thread) directly on the event loop: **blocking** |
| notes.py:71 `replace_file` | same, plus `NM.ensure_managed_if_live`: **blocking** |
| bank.py:66 `import_preview` | `await file.read`, then `service.preview_import` (parsing a CSV/XLSX/Word, SQLite): **blocking** |
| main.py:39 lifespan, :92 `same_site_only` middleware, errors.py:45-58 handlers | no blocking work (lifespan runs purges on the loop once at start) |
All other endpoints are plain `def`, so FastAPI runs them in its threadpool.

## What surprised me / looks risky
1. **Ask concurrency collapse.** `ask` is a sync endpoint (threadpool, default about 40 threads) and waits on a 4-slot semaphore (ask.py:117). With 100 students, up to 36 threads sit waiting and the whole API (login, status polling, every other request) can stall once the pool is full. Needs a bounded queue/429 and/or a larger pool.
2. **No SQLite WAL, busy_timeout or check_same_thread settings anywhere** (grep found none). Seven DBs, several opened per call with default 5 s or 10 s timeouts; sessions/chats/quiz writes under load can hit "database is locked".
3. **Everything is single process, in memory**: login lockout, ask progress, quiz jobs, runtime cache. More than one uvicorn worker would break lockouts, progress polling and job lookup. Quiz and notes jobs are daemon threads that die on restart.
4. **Three blocking `async def` endpoints** (uploads, bank import) stall the event loop for all users while they run.
5. **Plain JSON/JSONL files with no cross-process locking**: flags.jsonl and question_log.jsonl are append-only (ok-ish), but `verified.py:54`, `users.json`, `settings.json` are rewritten in full, so concurrent writers can lose updates.
6. **Anthropic code paths exist** (llm.py:69-91, 323-329, behind LLM_PROVIDER / QUIZ_LLM_PROVIDER). They conflict with the "BullsAI only" rule; unset by default but worth removing or hard-blocking.
7. **Demo accounts default ON** (`ANATOVISION_DEMO=1`, auth.py:35) and `APP_ENV` defaults to `development`, `API_COOKIE_SECURE` to 0: unsafe defaults for a public deployment.
8. Gateway limits are unknown: the model-call limits (4 questions, 4 quiz calls) are per process, so 100 students share very few model slots; expect long queues.
9. src/notes_manager.py:901-917 flips the process-wide `RERANK` env var during a retrieval check, which would affect concurrent student questions.
10. Per-request SQLite connections, timing log appends and web cache files are not rotated or pruned (web_cache, API_TIMING_LOG, question_log.jsonl grow unbounded).
