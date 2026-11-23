# Deploying AnatoVision (December, about 100 students)

Status: started in Step 2 of the deployment hardening. Later steps add capacity, storage and the server recipe. Nothing here needs the real BullsAI gateway to be read.

## What is deployed, and what is not
Deployed: the JSON API (`app_api/` with `src/`) behind HTTPS, and the built React app (`frontend/`, `npm run build` with NO `VITE_USE_MOCK` set, served from the same origin as `/api`).
**NOT deployed:**
- the legacy Streamlit app in `app/` (and `streamlit`, `pandas`: only in `requirements-dev.txt`). It never runs on the server.
- `scripts/`, `tests/`, `eval/`, the Playwright tests, and any Anthropic code path (see "To remove after launch").
- Dr. Inglis's originals and every file under `data/` or `reports/`: they are never in git; they are copied to the server by hand.

> **Docker on the shared droplet:** `docs/DEPLOY_DOCKER.md` (click-by-click), files in `deploy/docker/`, `docker-compose.yml`. Measured behaviour: `docs/BENCHMARK_DOCKER.md`.

## Run it (one process, behind a reverse proxy on the same machine)
```
APP_ENV=production .venv/bin/uvicorn app_api.main:app --host 127.0.0.1 --port 8000 \
    --proxy-headers --forwarded-allow-ips=127.0.0.1
```
- `--proxy-headers --forwarded-allow-ips=127.0.0.1` is required. The login limiter (`LOGIN_IP_MAX` failures per client address in 5 minutes) uses the client address; without these flags every student looks like the proxy (127.0.0.1) and a few wrong passwords lock EVERYONE out. The proxy (nginx) must send `X-Forwarded-For` (set, not appended from the client) and may send `X-Request-ID`. Never put an address you do not control in `--forwarded-allow-ips`.
- One uvicorn worker is the tested setup. More than one is supported since Step 5B (see "State that is shared between workers" below) but two limits are per worker; a WARNING names them if `WEB_CONCURRENCY` or `UVICORN_WORKERS` is above 1. (The Step 0 baseline in `docs/deploy/BASELINE.md` lists what used to be per process; Step 5B moved it into the database.)
- Install with `pip install -r requirements.lock` (exact versions, made on macOS: check torch for Linux) or `pip install -r requirements.txt`.

## What happens at start
1. `APP_ENV=production` runs the settings check. It refuses to start, naming every unsafe variable (never a value), unless:
   `LLM_PROVIDER` is `bullsai` or unset; `QUIZ_LLM_PROVIDER` is `bullsai` or unset; `API_COOKIE_SECURE=1`; `ANATOVISION_DEMO=0`;
   `BULLSAI_API_KEY` and `BULLSAI_BASE_URL` are set; `TAVILY_API_KEY` is unset (or `WEB_FALLBACK_TAVILY_OK=1`).
2. `/api/docs`, `/api/redoc` and `/api/openapi.json` return 404.
3. One log line `startup_config` with the effective, non-secret settings (keys only as `set`/`unset`, the gateway only as its host name).
4. Accounts: they are in `data/app_state.db`. If there are none, production creates **no demo accounts and prints no password**: it needs `BOOTSTRAP_PROFESSOR_USERNAME` and `BOOTSTRAP_PROFESSOR_PASSWORD` (at least 10 characters) for the first start, creates that ONE professor, and then both variables must be removed. The professor adds students in the app. If the accounts still include `inglis`, `student1` or `student2`, **production refuses to start** and names them. Create the real professor with `NEW_PW='...' python -m src.auth create-professor <username> --password-env NEW_PW`, then run `python -m src.auth remove-demo` (it refuses to leave the table without a professor). Passwords are read from the environment variable and never printed.
5. The chat, guide-session and quiz stores are purged of everything not touched for `CHAT_RETENTION_DAYS` (default 90, minimum 1). All three use the same setting (`chat_store.retention_days()`). A failed purge is logged as `purge_failed` (store name and error type), not swallowed.
6. The search index and embedding model load in the background. `/api/ready` stays 503 until they are loaded.

## Health, logs, ids
- `GET /api/health`: the process is up (no database, no model, no file; answers even when all workers are busy).
- `GET /api/ready`: search loaded, all SQLite databases open, `data/index` present, users file present. 503 with the failed checks otherwise. `READY_CHECK_GATEWAY=1` also asks BullsAI (2 s timeout, cached 60 s). Point the load balancer or monitor at `/api/ready`, a liveness check at `/api/health`.
- `GET /api/meta`: `{"ask_status": true, "version": "1.0"}` for the front end.
- Request log: one JSON line per request on stdout: `request_id, method, path` (the route template such as `/api/chats/{chat_id}`, never the raw URL), `status, duration_ms, role` (`anonymous`/`student`/`instructor`). It never contains question text, usernames, cookies or query strings. `REQUEST_LOG=off` silences it. Every response carries `X-Request-ID`; error JSON carries the same value as `request_id`. A client or proxy id is reused only if it is 8 to 64 characters of `[A-Za-z0-9_-]`.
- `API_TIMING_LOG` stays unset in production. When set it appends **the text of each question** to that file (`app_api/routers/ask.py`), so it is a privacy risk; use it only for a short measured session and delete the file.
- `data/question_log.jsonl` (instructor usage page) stores student questions with usernames by design; it is not part of the request log.

## Answer grading

A second model checks every Ask answer against the passages it cites, before the student sees it (`src/grader.py`; nothing ever edits the notes). Only BullsAI is called (`BULLSAI_GRADER_MODEL`, default `openai/gpt-oss-120b`); production refuses any grader, judge or verifier model that is not a BullsAI model name.
- **pass** → shown, `grade: checked`. **fix** (an unsupported sentence or a wrong citation) → the answer is rewritten ONCE with the grader's feedback and graded again; a pass is shown, anything else is treated as a fail. **fail** or unsafe → `label` mode shows the answer marked `not_supported`; `block` mode replaces it with "I couldn't find this in the course notes" and links to the closest passages. **Grader timeout or error** → the answer is shown `unverified` (in `block` mode `GRADER_ON_ERROR=block` replaces it instead). It is never labelled "checked" when no check ran.
- Every non-pass, rewrite or grader error goes to the instructor's review queue (`Answer check`), once per request id, with the question, the first and rewritten answers, the cited passage ids, the grader JSON, the model ids and the prompt version.
- Fewer needless rewrites (step 5C): the answer prompt (`ANSWER_PROMPT_VERSION` a2 in `src/modes/qa.py`, part of the answer-cache key) forbids uncited framing openers and mixing passages in one bullet, and a how-to answer starts with step 1. The program's own notices (the "Dr. Inglis is reviewing this line" sentence, "(flagged for review, see fact-check)", the "may be incomplete" note, the closing "Ask for more detail" line) are removed from the text BEFORE grading, in code, so they are never claims; the student still sees them. The grader prompt is unchanged (g1). A rewrite's review-queue reason is now `rewritten_ok` (the rewrite passed), `rewritten_not_fixed`, or the grade reason when nothing was rewritten.
- Cost per answer, worst case: 1 grader call (2 if the model returns bad JSON once) + 1 rewrite (up to 3 calls inside it) + 1 re-grade (2). Typical: 1 grader call. A cache (`data/grader_cache.db`, WAL, 7 days) answers a repeated identical request without a call; it is keyed on the question, the cited passages with a hash of their text, the answer, the grader model and `GRADER_PROMPT_VERSION`, so publishing a change to a note invalidates the old grades by itself.
- A grader call is `grader.call_model` (one function, 20 s timeout, temperature 0, no client retry): the shared gateway limiter of the next step wraps that function.
- Logs: the request line of `POST /api/ask` carries `grade`, `grade_regens`, `grader_ms`, `grader_cache_hit` (never text). `GET /api/admin/stats` has the grade counts of the last 7 days.
- Other checks no longer let the main model mark its own work: the Guide station judge (`GUIDE_JUDGE_MODEL`, default the grader model), the notes manager's fact-check verify pass (`NOTES_VERIFY_MODEL`, default `BULLSAI_VERIFIER_MODEL`), and the Guide "Explain simply" text (graded in label mode only: a badge and a queue entry, never blocked, step order checked). The Quiz already uses two blind solves plus a `gpt-oss-120b` audit and is unchanged; in production it cannot use Anthropic (`llm.quiz_backend` ignores `QUIZ_LLM_PROVIDER=anthropic` there and startup refuses it).
- Turn it off with `GRADER_MODE=off`. Start with `label`; use `block` only after the instructor has looked at the queue.

## Capacity: gateway limiter, ask gate, retries, limits (Step 4)

- **One limiter for every BullsAI request** (`src/gateway.py`): `GATEWAY_MAX_INFLIGHT` slots for the whole process. A slot is held only while one HTTP request is in flight (not while backing off). Priority when full: Ask and its grader, then Guide, then Quiz and notes fact-check; those last two together hold at most `QUIZ_MAX_INFLIGHT`. No slot within `GATEWAY_QUEUE_TIMEOUT_S` -> `GatewayBusy` -> HTTP 503 `{"error": "busy", "message": "Lots of students are asking right now. Trying again in a few seconds."}` with `Retry-After: 10` (and `request_id`). The grader, the rewrite and rerank degrade instead of failing the question: an unchecked answer is shown "unverified", rerank keeps the search's own order.
- **The ask endpoint is `async def` with an admission gate** (`app_api/admission.py`). The old design (a `BoundedSemaphore(4)` inside a synchronous endpoint) parked one of the ~40 worker threads for every waiting asker, and those threads are the same ones `/auth/me`, the status polls, chats and health use, so a burst of questions stalled the whole site (measured: `/auth/me` up to 6 s with 50 asks). Now a request waits on the event loop (free), takes a worker thread only after it is admitted (`ASK_MAX_CONCURRENT`, default 8), and the pool is `ASK_MAX_CONCURRENT + 32` threads, so 32 are always free for everything else. Waiting is bounded by `GATEWAY_QUEUE_TIMEOUT_S` (503 busy). The notes upload, notes replace and bank import-preview endpoints (`async def`) run their blocking work in the thread pool.
- **One retry policy** (`src/llm.py`): the SDK's own retries are OFF (`max_retries=0`); `_send` retries only a 429/502/503/504, a failed connection or a connect timeout, at most 2 attempts per request, after a jittered backoff (about 0.5 s) or the server's `Retry-After` (capped at 10 s). Never retried: other statuses, a read timeout, a quota answer. `complete_json` still retries a reply that is not valid JSON once. **Worst case per logical call: 2 reply attempts x 2 HTTP attempts = 4 HTTP requests.** One shared client per process (`service.build_runtime`), httpx pool `GATEWAY_MAX_INFLIGHT + 4`, read timeout `LLM_READ_TIMEOUT_S` (60), connect 10 s.
- **"budget exceeded"** (HTTP 429 from the gateway) is fatal and not retried: 503 `{"error": "quota", "message": "The AI service limit was reached. Tell your instructor."}`, logged at ERROR (`gateway_quota_exceeded`, no key).
- **Daily call counter** (`data/gateway_usage.db`, per day and per user). `GATEWAY_DAILY_CALL_SOFT_CAP` logs one WARNING per day; both caps and today's count are in the professor stats (`gateway`). The old per-session spending cap does nothing on BullsAI (its models are not priced, so every cost is 0); this counter is the load measure.
- **Per-user rate limits** (`src/ratelimit.py`, `data/ratelimit.db`): keyed on the user id, kept in SQLite so a restart does not reset them. 429 with `Retry-After` and a friendly message. Professors are exempt.
- **SQLite**: every database is opened by `src/sqlite_util.py` with WAL, `synchronous=NORMAL`, `busy_timeout=5000`, `foreign_keys=ON`. The notes manager's schema script runs once at startup; a session lookup writes nothing (`last_seen` is refreshed at most every 5 minutes) and expired sessions are deleted at startup and then hourly.
- **Hot-path caches** reload when the file's mtime or size changes, not on a timer: the fact-check context and verified fixes (`qa.load_context`) and the users file (`auth.get_user`).
- **Answer cache** (`src/answer_cache.py`): exact match only, 7 days, only answers the grader marked "checked", never a follow-up that used the chat history or a rewrite; its key includes the text of every passage as the model saw it, so a notes publish (or a new verified fix or "under review" flag) simply misses, and publishing also empties it.
- **CPU**: the embedding model is built with `device="cpu"` (`EMBED_DEVICE`) and torch uses `EMBED_THREADS` threads. Embedding, Chroma and BM25 run inside the synchronous pipeline, which runs in a worker thread, never on the event loop.
- **Workers.** A WARNING is logged at start when `WEB_CONCURRENCY` or `UVICORN_WORKERS` is above 1, naming what is still per worker (the gateway limiter and ask gate limits, and the in-memory search index): see "State that is shared between workers".

### Time and calls per question
- Typical: 1 answer call + 1 grader call (the grade is cached for a repeated answer; a cached checked answer needs none).
- With grading on, the optional part is bounded: nothing new starts after `ASK_TOTAL_DEADLINE_S` (45 s) from the start of the question (a grade needs 3 s left, a rewrite 20 s), and a call in flight is cut to the time left. So **grading and rewriting can never keep a question open past 45 s**; if the answer itself took longer, the answer is shown "unverified".
- Logical model calls, worst case: follow-up rewrite 1 + scope/coverage check 1 + answer up to 3 (first try, the copyright or format retry, the verbatim fix) + grade 1 + rewrite up to 3 + re-grade 1 = **10** (+ 1 rerank request) = 11 requests when nothing fails. Every call can add retries (at most 4 requests per logical call), so the absolute ceiling is 41; a healthy gateway never gets near it.
- The answer path itself has no whole-question deadline: each request waits at most `GATEWAY_QUEUE_TIMEOUT_S` for a slot and `LLM_READ_TIMEOUT_S` for a reply, plus one retry.

## Application state database (Step 5A)
Accounts, flags (the review queue), verified fixes, the question log and the settings are in **`data/app_state.db`** (`ANATOVISION_APP_STATE_PATH`, mode 0600, WAL). They used to be five JSON files (`users.json`, `flags.jsonl`, `verified_fixes.jsonl`, `question_log.jsonl`, `settings.json`) updated without locking. Full inventory and design: `docs/deploy/STATE_MIGRATION.md`.
- **Migration is explicit.** Back up `data/`, then `.venv/bin/python scripts/migrate_to_sqlite.py --dry-run`, check the old-vs-new counts and checksums, then run it without `--dry-run` (idempotent; copies the originals to `data/archive/pre_sqlite_<date>/` first and never edits or deletes them; writes a marker row in `schema_version`). **Startup never migrates**: in production the app refuses to start while an old file exists and the marker is missing; in development it only logs a warning and does not seed demo accounts over your old `users.json`.
- The CLI tools work as before: `python -m src.verified list | resolve | unresolve`, `python -m src.auth remove-demo | create-professor`.
- The legacy Streamlit app in `app/` is never deployed. It has no direct file reads and calls the same functions, so it uses the database too; nothing in it needs the old files.
- **Retention** runs at startup and every 24 hours (`src/maintenance.py`): `CHAT_RETENTION_DAYS` (chats, saved Guide sessions, quizzes; 90), `QUESTION_LOG_RETENTION_DAYS` (the question log; 90, 0 = keep), `WEB_CACHE_DAYS` (files of `data/web_cache/` and lines of the `API_TIMING_LOG` file; 30). Dr. Inglis mentioned 60 to 90 days for chats: set `CHAT_RETENTION_DAYS` to his choice.
- **Evaluation export:** `EVAL_EXPORT_SALT=<secret> .venv/bin/python scripts/export_eval_log.py --out reports/eval_log.jsonl` writes only a salted-hash user, the timestamp, the question text, the mode and the grade. Real usernames, costs, lectures, URLs and professor previews are dropped. The salt is never printed or written.

## State that is shared between workers (Step 5B)
Now in `data/app_state.db` (WAL, transactions): accounts, flags, verified fixes, the question log, settings, **ask progress** (`ask_progress`, 2-minute retention, a student can only read their own request id), **quiz jobs** (`quiz_jobs`: any worker answers a poll; at startup a job whose process is gone is marked failed with "The server restarted. Please start the quiz again."), **publish jobs** (`publish_jobs`, same rule), **login throttles** (`login_fails`: 5 failures per username, `LOGIN_IP_MAX` per address, 5 minutes), the roster imports waiting for a confirm, and the **index version**. Sessions, chats, guide sessions, rate limits and the grader/answer caches were already in SQLite.

**Still per worker (nothing else):**
1. The gateway limiter and the ask gate (`GATEWAY_MAX_INFLIGHT`, `QUIZ_MAX_INFLIGHT`, `ASK_MAX_CONCURRENT`, the thread pool): with N workers the totals are N times as large. Divide the settings by N so the sum matches BullsAI's real limit.
2. The search index, BM25 and the embedding model in memory: one copy per worker (RAM), reloaded within `INDEX_CHECK_SECONDS` (10 s) after a publish by ANY worker.
3. Small caches that only save work and can differ between workers for a moment: the 2-minute rewrite/rerank cache, the Guide "Explain simply" cache, the lecture catalog (cleared on an index reload).
4. A quiz build or a publish runs in a thread of the worker that accepted it; if that worker dies the job is marked failed at the next start.
5. While a publish stages the new index, the module paths of THAT worker point at the staged copy (`src/ingest/stage.py`); that worker skips index reloads until it is done. Other workers are not affected, and publishes are serialized across workers by a file lock (`data/publish.lock`).
With these limits more than one worker is safe for correctness; the first production deployment should still run one worker (the tested setup).

## Safe notes publish (Step 5B)
- **No global switches:** the retrieval self-check passes `rerank=False` to its own searches; the old `os.environ["RERANK"]` flip is gone (a test fails if a publish touches the environment), so students keep reranking during a publish.
- **Maintenance window:** `PUBLISH_WINDOW` (for example `18:00-07:00`, 24-hour, may cross midnight; several windows separated by commas; empty = always) read in `PUBLISH_TZ` (default `America/New_York`). Outside it, `POST /api/admin/notes/{id}/publish` answers 409 `{"error": "publish_window", "message": ...}` unless the request has `override=true`. `GET /api/meta` shows `publish_window: {window, tz, open}`. Only Publish is gated; edit, rollback, archive and restore also swap the index and are not (open decision). Production refuses to start with a window or zone it cannot read.
- **Versioned index:** `data/index` is a symlink to `data/index_versions/v<N>`. A publish builds `v<N>.building`, renames it to `v<N>` when complete and switches the pointer with one `os.replace`; the last 2 older versions are kept (rollback: `src/index_versions.rollback`), older ones deleted. The first production start converts a plain `data/index` directory into `v1` + the pointer (an instant rename, before any request is served; set `INDEX_VERSIONING=on` to do the same in development, otherwise the first publish converts it). To undo it: stop the app, `rm data/index`, `mv data/index_versions/vN data/index`. A reader follows the pointer once and reads both the chunks and the vectors from that one directory. The existing backup under `data/archive/notes_swaps/` and the retrieval self-check are unchanged.
- **Publish is a background job:** the POST answers 202 `{job_id}`; `GET /api/admin/notes/jobs/{job_id}` returns `{done, step, result, error}`. The Notes page polls it (`frontend/src/lib/jobs.ts`).

## Accounts without single sign-on (Step 5B; backend only)
- Class list: `POST /api/admin/students/import` (CSV: `username`, `name`, `lectures` = lecture ids separated by `;`; at most 300 rows) previews and creates nothing; `POST /api/admin/students/import/confirm {import_id}` creates every student in ONE transaction and answers with the CSV of one-time temporary passwords (shown once; only hashes are stored; never logged, never in an audit log).
- New and reset accounts have `must_change_password`: until the user calls `POST /api/auth/change-password` (current password, at least 10 characters; it ends their other sessions) every other call except `/auth/logout` and `/auth/me` answers 403 `password_change_required`. `POST /api/admin/students/{id}/reset-password` returns a new temporary password once.
- `auth.backend` (`LocalAuth`) is the one adapter the API uses (`authenticate`, `get_user`, `change_password`, `reset_password`, `create_students`); the later UB SSO replaces that object. SSO is not implemented. The roster screen, the forced-change screen and the reset button are Step 6.

## Accuracy evaluation runs
Any run that measures answer accuracy (the planned `scripts/eval_run.py`, `scripts/live_eval.py`, a manual spot check) must set **`ANSWER_CACHE=off`**: a cached checked answer would be replayed instead of a fresh model answer and would hide a regression. Also set `GRADER_MODE` explicitly and keep the run on a throw-away data folder.

## Environment variables
Prod = the value to use in production. "-" = no production value needed. Secrets are set in the server's environment or `.env` (never committed, never logged).

| Name | Default | Prod | What it does |
|---|---|---|---|
| APP_ENV | development | **production** | production = startup checks, no CORS, no API docs, no Anthropic paths |
| API_COOKIE_SECURE | 0 | **1** | `Secure` flag on the session cookie |
| ANATOVISION_DEMO | 1 | **0** | 1 shows the "demo login" notice |
| LOGIN_IP_MAX | 20 | 300 | failed logins per client address in 5 minutes; only FAILED sign-ins count, correct ones never do. 300 because a class on one Wi-Fi shares one public address and mistypes one-time passwords (60 seats x a few tries); the 5-failures-per-username lockout still applies (the counters are in app_state.db: shared by every worker and kept over a restart) |
| TEMP_PASSWORD_STYLE | urlsafe | urlsafe (or readable on class days) | format of the one-time passwords of new and reset accounts: `urlsafe` = 12 URL-safe characters; `readable` = 10 characters from an alphabet without l, o, 0, 1 and `_`, grouped `xxxxx-xxxxx` (for slips people type by hand). The first sign-in with a one-time password asks only for a new password and its confirmation. |
| TRUSTED_PROXY_CIDRS | 172.16.0.0/12,10.0.0.0/8,192.168.0.0/16,fc00::/7 (unset) | unset | networks whose connections may tell the app the real client address in `X-Forwarded-For` / `X-Real-IP` (`app_api/clientip.py`; used for the login limit). Read from the right of `X-Forwarded-For`, skipping trusted proxies; a header from any other peer is ignored. Empty = trust nobody. Loopback is not trusted by default (use uvicorn `--proxy-headers` for a same-machine nginx). Docker: `docs/DEPLOY_DOCKER.md` |
| BACKUP_HOUR_UTC, BACKUP_KEEP | 7, 14 | 7, 14 | Docker only (the backup container, `deploy/docker/tools/backup_loop.py`): the hour (UTC) of the nightly online-safe copy of every SQLite file into `/data/backups/`, and how many dated copies to keep |
| BOOTSTRAP_PROFESSOR_USERNAME / _PASSWORD | unset | first start only | creates the first professor when there are no accounts; remove afterwards |
| DEMO_PROFESSOR_PASSWORD, DEMO_STUDENT_PASSWORD | unset | unset | development seeding only |
| ANATOVISION_APP_STATE_PATH | data/app_state.db | same | accounts, flags, verified fixes, question log, settings (WAL) |
| ANATOVISION_USERS_PATH | data/users.json | unset | the OLD accounts file: read only by `scripts/migrate_to_sqlite.py` |
| QUESTION_LOG_RETENTION_DAYS | 90 | 90 | question log rows older than this are deleted daily (0 = keep) |
| WEB_CACHE_DAYS | 30 | 30 | `data/web_cache/` files and `API_TIMING_LOG` lines older than this are deleted daily |
| EVAL_EXPORT_SALT | unset | secret, only when exporting | salt for `scripts/export_eval_log.py` (at least 8 characters) |
| ANATOVISION_API_SESSIONS_PATH | data/api_sessions.db | same | login sessions |
| ANATOVISION_CHATS_PATH | data/chats.db | same | chat history |
| ANATOVISION_GUIDE_SESSIONS_PATH | data/guide_sessions.db | same | guide conversations |
| ANATOVISION_QUIZ_PATH | data/quizzes.db | same | quizzes |
| ANATOVISION_MARKS_PATH | data/guide_annotations.db | same | guide image marks |
| ANATOVISION_BANK_PATH | data/question_bank/bank.db | same | question bank |
| CHAT_RETENTION_DAYS | 90 | 90 | startup purge of chats, guide sessions, quizzes |
| HELPER_CACHE_SECONDS | 120 | 120 | identical rewrite/rerank calls are not repeated |
| LLM_PROVIDER | bullsai | **bullsai** | anything else stops production from starting |
| QUIZ_LLM_PROVIDER | unset | unset or bullsai | `anthropic` stops production from starting |
| BULLSAI_API_KEY | unset | **set** | gateway key (secret) |
| BULLSAI_BASE_URL | unset | **set, https** | gateway URL |
| BULLSAI_ALLOWED_HOSTS | unset | **set** | comma-separated host names; production refuses to start unless the host of `BULLSAI_BASE_URL` is listed exactly (no wildcard, no parent-domain match) and the URL is https |
| BULLSAI_MODEL | google/gemma-4-31B-it | default | main model |
| BULLSAI_REWRITE_MODEL | = BULLSAI_MODEL | default | helper model (follow-up rewrite, off-topic check) |
| BULLSAI_VERIFIER_MODEL | openai/gpt-oss-120b | default | quiz verifier and audit |
| BULLSAI_GRADER_MODEL | = BULLSAI_VERIFIER_MODEL, else openai/gpt-oss-120b | default | model that grades every Ask answer. Production refuses a name that is not a BullsAI model (a URL, `claude-...`, `gpt-4o`, `o3`, or a name without `vendor/model`) |
| GRADER_MODE | label | label or block | `off` no grading; `label` grade, badge, queue non-passes, always show the answer; `block` replace an answer that fails. A typo is refused in production |
| GRADER_ON_ERROR | show_unverified | show_unverified | what a grader timeout or error does **in block mode** (`block` replaces the answer). Label mode always shows the answer marked "could not be checked" |
| GRADER_TIMEOUT_S | 20 | 20 | seconds one grader call may take |
| GRADER_MAX_REGEN | 1 | 1 | rewrites of an answer that has an unsupported sentence (0 = never) |
| GRADER_PROMPT_VERSION | g1 | g1 | change when `src/grader.py` PROMPT changes; in the cache key and the logs |
| GRADER_CACHE_DAYS | 7 | 7 | how long an identical grade is reused (`data/grader_cache.db`) |
| GUIDE_JUDGE_MODEL | = the grader model | default | model for the Guide station judge (`main` = the main answering model, as before) |
| NOTES_VERIFY_MODEL | = BULLSAI_VERIFIER_MODEL | default | model for the notes manager's fact-check VERIFY pass; the check pass stays on the main model (`main` = as before) |
| BULLSAI_ALLOWED_MODELS | unset | optional | comma-separated allowlist; production also requires the grader, judge and verifier models to be in it |
| GATEWAY_MAX_INFLIGHT | 24 (**placeholder until BullsAI confirms the real per-key limit**) | from BullsAI | model requests in flight to the gateway, for the whole process (ask, grader, rerank, guide, quiz, notes); per worker when there are several. The load test (docs/LOAD_TEST.md) needed about 16 for 100 students: 8 gave busy and p95 49 s, 24 gave p95 25 s. Never above BullsAI's real limit (16 against a limit of 8: 22% of asks failed on 429) |
| QUIZ_MAX_INFLIGHT | 2 | 2 | the most that quiz builds and the notes fact-check may hold together, so they can never fill the gateway |
| GATEWAY_QUEUE_TIMEOUT_S | 15 | 15 | how long one request may wait for a gateway slot or for an ask place; then 503 `busy` |
| ASK_MAX_CONCURRENT | 24 (placeholder, same reason) | equal to GATEWAY_MAX_INFLIGHT | questions being answered at once (the async gate in front of the worker threads). The worker thread pool is this + 32. An ask holds one gateway slot at a time, so a gate smaller than the limiter leaves slots unused |
| ASK_TOTAL_DEADLINE_S | 45 | 45 | the clock of one question for its OPTIONAL steps: no grading call starts with less than 3 s left, no rewrite with less than 20 s left, and a started call is cut to what is left; then the answer is shown "unverified" per `GRADER_ON_ERROR` |
| ASK_HARD_DEADLINE_S | 75 | 75 | a hard cap on the WHOLE ask request, answer path included. On expiry: 503 `{"error": "busy", "message": "This is taking longer than usual. Please try again."}` with `Retry-After: 10` and `request_id`. The worker thread cannot be killed: it is marked abandoned, saves nothing and gives its ask place back when it really ends. **nginx's read timeout for `/api/ask` must be higher (90 s) and the front end's abort lower (about 85 s)** so the 503 JSON, not a proxy 504, reaches the student (set in Steps 9 and 6) |
| LLM_READ_TIMEOUT_S | 60 | 60 | how long one gateway reply may take (connect timeout stays 10 s) |
| LLM_RETRY_BASE_S | 0.5 | 0.5 | base of the jittered backoff before the one retry |
| GATEWAY_DAILY_CALL_SOFT_CAP | unset | optional | a WARNING is logged once a day when the day's gateway calls reach it; shown in the professor stats |
| GATEWAY_DAILY_CALL_HARD_CAP | unset (off) | optional | when reached, quiz builds and the notes fact-check stop (503 `daily_limit`); Ask and Guide keep working |
| RATE_ASK_PER_MIN / RATE_ASK_PER_HOUR | 6 / 120 | 6 / 120 | per USER (not address) limits on `/ask`; 0 turns one off; professors exempt; 429 with Retry-After |
| RATE_QUIZ_PER_HOUR | 6 | 6 | per user quiz builds per hour (and at most one running build per user) |
| RATE_GUIDE_PER_MIN | 10 | 10 | per user Guide check / explain / body-tip calls per minute |
| ANSWER_CACHE | on | on | exact-match cache of CHECKED answers (`data/answer_cache.db`); `off` disables it |
| ANSWER_CACHE_DAYS | 7 | 7 | how long a cached answer is reused |
| EMBED_DEVICE | cpu | cpu | device of the bge-small embedding model |
| EMBED_THREADS | 2 | 2 | torch CPU threads for embedding |
| WEB_CONCURRENCY, UVICORN_WORKERS | unset | unset / 1 | only read to log a WARNING when more than one worker is asked for |
| ANATOVISION_GATEWAY_USAGE_PATH, ANATOVISION_RATELIMIT_PATH, ANATOVISION_ANSWER_CACHE_PATH | data/gateway_usage.db, data/ratelimit.db, data/answer_cache.db | same | the new SQLite files (all WAL) |
| PUBLISH_WINDOW | empty (always) | e.g. `18:00-07:00` | when notes may be published without `override` |
| PUBLISH_TZ | America/New_York | America/New_York | the time zone of `PUBLISH_WINDOW` |
| INDEX_CHECK_SECONDS | 10 | 10 | how often a request compares the index version with the one its worker loaded |
| INDEX_VERSIONING | off | (production converts at start) | `on` converts `data/index` into `index_versions/v1` + the pointer at startup in development too |
| JUDGE_MODEL | openai/gpt-oss-120b | - | guide-to-lecture mapping script only |
| BULLSAI_THINKING | default | default | `off` sends thinking disabled |
| BULLSAI_REASONING_EFFORT | unset | unset | low / medium / high |
| BULLSAI_RERANK_MODEL | BAAI/bge-reranker-v2-m3 | default | local reranker name |
| RERANK | on | on | rerank the top passages |
| WEB_FALLBACK | on (development) / **off when APP_ENV=production** | **on for the Nov 2026 class: requested by Dr. Inglis** (`deploy/docker/env.production.template` ships `on`); `off` for no outside traffic | trusted-web fallback (Wikipedia + NLM MeSH/MedlinePlus) when notes, guides and OpenStax found nothing; only anatomy keywords leave the server |
| WEB_ALLOW_WIKIPEDIA | on | on (set explicitly) | Wikipedia as a web source (the only site flag; `src/web_sources.py:33`, helper `_flag` at :47) |
| TAVILY_API_KEY | unset | **unset** | outside search service; production refuses it unless `WEB_FALLBACK_TAVILY_OK=1` |
| WEB_FALLBACK_TAVILY_OK | unset | unset | explicit approval for Tavily |
| NEW_REVISION_FLAGS | show | show | show or hide AI flags on revised notes |
| FAST_BRIEF_FIX | on | on | brief-answer repair shortcut |
| READY_CHECK_GATEWAY | unset | optional 1 | make `/api/ready` also ask the gateway |
| REQUEST_LOG | on | on | JSON request lines |
| API_TIMING_LOG | unset | **unset** | file path; records question text |
| LLM_MODEL, REWRITE_MODEL, QUIZ_GEN_MODEL, QUIZ_VERIFIER_MODEL | unset | unset | Anthropic only; unreachable in production |
| LLM_EFFORT | medium | - | fact-check script only |
| VITE_USE_MOCK | unset (dev: true) | **unset** | front-end BUILD setting: a production build FAILS if it is set (the mock exists only in development builds; in production it is compiled out) |
| VITE_API_URL (also VITE_API_BASE) | "" | "" | front-end BUILD setting: empty = the page's own origin (nginx serves the app and /api together). An absolute URL fails the build unless `VITE_ALLOW_CROSS_ORIGIN_API=1` is set on purpose |
| VITE_ASK_TIMEOUT_MS, VITE_API_TIMEOUT_MS | 85000, 15000 | 85000, 15000 | front-end BUILD settings: the browser's wait before it gives up (ms): /ask, model-backed Guide calls and uploads / everything else. Keep the first at or below nginx's `proxy_read_timeout` (90 s) |

## Production checklist
- [ ] `APP_ENV=production`, `API_COOKIE_SECURE=1`, `ANATOVISION_DEMO=0`, HTTPS in front, one uvicorn worker with `--proxy-headers --forwarded-allow-ips=127.0.0.1`.
- [ ] `BULLSAI_API_KEY` and `BULLSAI_BASE_URL` set; no `TAVILY_API_KEY`; no `ANTHROPIC_API_KEY` in the server's environment or `.env`.
- [ ] The accounts (`data/app_state.db`) are real (or bootstrap variables set once, then removed); the old JSON state files are migrated (`scripts/migrate_to_sqlite.py`, marker present); `inglis`, `student1`, `student2` removed (`python -m src.auth remove-demo`); production will not start while they exist.
- [ ] `data/` copied to the server by hand (index, processed notes, users); never from git.
- [ ] `/api/ready` returns 200; `/api/docs` returns 404; a request shows `X-Request-ID`.
- [ ] `API_TIMING_LOG` unset; the log is shipped or rotated.
- [ ] Front end built with `npm run build` and no `VITE_USE_MOCK` (the build refuses otherwise); the last line of its output says `dist ok`.
- [ ] `WEB_FALLBACK` is off by default in production; the class template turns it ON because Dr. Inglis asked for it (Nov 2026), Tavily stays unset (it sends only anatomy keywords to Wikipedia / NCBI, never student names; set `off` if no outside traffic is wanted).

## To remove after launch (guarded now, not deleted)
These are unreachable when `APP_ENV=production` (`src/llm.py`: `production()`, `provider()`):
- `src/llm.py:80-81` Anthropic model names in `default_model()`; `:87-88` `rewrite_model()` branch; `:100-102` `make_client()` Anthropic client; `:179` and `:314` Anthropic-shaped client branches; `:123` the Anthropic billing message; `:326` `QUIZ_DEFAULT_ANTHROPIC`; `:334-341` the Anthropic quiz backend in `quiz_backend()`; `:346` `_QUIZ_CLIENT`.
- `anthropic` in `requirements-dev.txt`; the env vars `LLM_MODEL`, `REWRITE_MODEL`, `QUIZ_GEN_MODEL`, `QUIZ_VERIFIER_MODEL`, `QUIZ_LLM_PROVIDER=anthropic`.
- The `ANTHROPIC_API_KEY` line in the local `.env` should be revoked at the provider and deleted (name only noted here; its value is never printed).


## Privacy, voice and credits (Step 6B)
- **Privacy page** (`/privacy`, no sign-in needed) and a first-use notice (once per user per browser). Retention days are read from `GET /api/meta` (`chat_retention_days`, `question_log_retention_days`), never typed into the page. Contact: build-time `VITE_PRIVACY_CONTACT` (default "your course instructor"). Links to Privacy and Credits are on the login page, the sidebar and both info pages. The draft text is `docs/PRIVACY_NOTICE_DRAFT.md` (**DRAFT - pending UBIT and Dr. Inglis approval**).
- **Wording still to be decided (UBIT / Dr. Inglis):**
  1. Who exactly "your instructors" are (Dr. Inglis only, or teaching assistants and UBIT administrators too).
  2. What BullsAI keeps of the prompts and answers, and for how long. The notice only says questions are "sent to the university's AI service".
  3. Whether to say that the instructors' question log shows the student's username (it does).
  4. The retention figures (the defaults are 90 and 90 days) and how a student can ask for earlier deletion beyond deleting a chat.
  5. Whether questions and chats count as education records (FERPA) and what that requires the notice to say.
  6. The web fallback (Wikipedia / NLM keywords): code default OFF in production, ON in the class deployment (Dr. Inglis, Nov 2026); the sentence appears only when `web_fallback` is true.
  7. Voice: "recognised on your device" relies on the browser's on-device speech engine (Chrome's `processLocally`); Chrome may download a language pack first. Browsers without that API (Safari today) get no voice input.
  8. The contact line is a placeholder. The notice is remembered per browser, not server-side, so it shows again on a new browser.
- **Voice input** is opt-in (off by default, switch on the Privacy page and next to the mic). It uses the Web Speech API with `processLocally`; if the browser cannot prove recognition runs on the device, the mic is disabled with "Voice input isn't available privately in this browser. Type your question instead." and nothing falls back to cloud recognition. No audio goes to the backend (a unit test greps the voice code for network calls).
- **Credits** (`/credits`): the books come from `data/raw/open_text/ATTRIBUTION.md`, the libraries from `frontend/package.json` and `requirements.txt`, through `npm run credits` (runs in the build; output `frontend/src/generated/credits.json`, committed because `data/` is not in the repository).
- **Needs attribution check** (no licence or source is recorded for these in the data):
  - the lecture notes themselves (`data/processed/sections.jsonl`, 618 sections): author Dr. Inglis, no licence field; confirm permission to deploy and the credit line;
  - the dissection guides and the pictures cropped from their slides (`data/processed/guide_chunks.jsonl`, `guide_images/`): no source or licence recorded for the figures; the guides may contain images from published atlases;
  - the notes' `readings` lines cite Netter's Clinical Anatomy and Moore (page and plate numbers only, not reproduced), and some say "Images - Netter, plates ...": check whether any Netter plate appears in the notes or guides;
  - Wikipedia pages, when the web fallback is on: CC BY-SA 4.0 is shown with each source (the web fallback is on in the class deployment).

## Exam-secure check (Step 6B, read-only audit; no leak found)
Checked by reading the code and locked in with `tests/test_exam_secure.py` (6 tests) next to the older `tests/test_question_bank.py` and `tests/test_notes_manager.py`:
- **Question bank:** never indexed, so `/ask`, search, citations, the Guide and chat history cannot return a bank question. A student quiz takes bank questions only from `integrate.bank_candidates` (status approved AND use practice, re-checked with the CURRENT status on every quiz); draft, retired, imported and exam-secure rows are never served, and an AI question whose bank row is exam-secure, retired or instructor-made is not reused (`ai_item_ok`).
- **Models:** exam-secure texts are used only for a local word-overlap check (`secure_texts`, `SECURE_SIMILARITY`); no prompt contains them (the test captures every prompt of a quiz build and searches for the secret markers). The style examples are approved practice questions only.
- **Notes and guides:** a document reaches the index and the Guide only when it is PUBLISHED. Upload and preview build a staged copy; publish swaps it in; archive removes the sections, chunks and the guide-map entry again (the Guide list, stations and slide images all read the published map, so an archived or unpublished guide id is not served). An unpublished document has no grant.
- **Scope:** `/ask` narrows the grants to the lectures picked and never widens them; the quiz and Guide re-check access on every call; chat history, guide sessions and quiz history are per user in SQL; the student-report flags are write-only for students; every `/api/admin/*` route is 403 for students (`test_students_get_403_on_every_instructor_endpoint`).
- **Not a leak, but worth knowing:** the notes themselves have no per-lecture "exam-secure" flag in the data; exam-secure applies to bank questions. Rendered guide slide images (`data/processed/guide_images/`) stay on disk after an archive AND after a purge (purge deletes the managed copies, not the renders); they are only reachable through the published guide map, so students cannot open them, but a purge does not remove them from the server.

## Production build guards (Step 6B)
`npm run build` in `frontend/` runs `prebuild` (`scripts/check-build-env.ts`, then `gen-credits.ts`), `tsc -b`, `vite build` (`build.sourcemap` is false) and `postbuild` (`scripts/check-dist.ts`). The build fails when:
- `VITE_USE_MOCK` is set to anything (process environment, `.env`, `.env.production`, `.env.production.local`; a developer's git-ignored `.env.local` only gets a warning, because the production bundle ignores it: `USE_MOCK` is `import.meta.env.DEV && ...`, so `mock.ts` and its demo accounts are compiled out);
- `VITE_API_URL` / `VITE_API_BASE` is an absolute URL (another origin) and `VITE_ALLOW_CROSS_ORIGIN_API=1` is not set. The allowed default is empty: same origin;
- dist/ contains a `.map` file or a `sourceMappingURL`, a demo string (`student1`, `student2`, the `inglis` username, the mock's session key and passwords, "DEMO"), a font/CDN/analytics host (Google Fonts, jsDelivr, unpkg, cdnjs, Google Analytics and similar), or an `index.html` with an inline script, an inline event handler or anything loaded from another origin.
Fonts are bundled (`@fontsource-variable/*`), so the page loads nothing from another host. The check lists every other host named in the bundle: today only text inside libraries and links shown as text (bit.ly, redux.js.org, redux-toolkit.js.org, reactjs.org, reactrouter.com, www.w3.org namespaces, github.com in a library message, creativecommons.org and openstax.org on the Credits page); none is requested by the page. Tests: `frontend/unit/buildguards.test.ts` (a failing and a passing case for each guard, and a real production build).
Production frontend variables, exactly: none required. Optional: `VITE_PRIVACY_CONTACT`, `VITE_ASK_TIMEOUT_MS`, `VITE_API_TIMEOUT_MS`, and `VITE_ALLOW_CROSS_ORIGIN_API` (+ an absolute `VITE_API_URL`) only for a deliberate cross-origin deployment.


## Load test (Step 7)
`docs/LOAD_TEST.md` has the method, the scenarios (100 students steady, lab-start bursts, 200 and 400 students, a 30-minute soak, five failure injections, a pessimistic grader), the pass/fail numbers, what the fake gateway does not model, and how to rerun against the real gateway with a small budget. Everything runs against a local fake BullsAI and a throw-away data folder (`scripts/loadtest/`, `.venv/bin/python -m scripts.loadtest.run <profile>`); Locust is in `requirements-dev.txt` only.
Settings recommended by the evidence: **one uvicorn worker** (two workers gave a slower p95 and twice the memory because each worker has its own limiter and its own copy of the index and model; if you run N, divide `GATEWAY_MAX_INFLIGHT` and `ASK_MAX_CONCURRENT` by N), `GATEWAY_MAX_INFLIGHT = ASK_MAX_CONCURRENT = 24` until BullsAI states its real limit (then set both to that number or to what the class needs below it), `GATEWAY_QUEUE_TIMEOUT_S=15`, `ASK_TOTAL_DEADLINE_S=45` and `ASK_HARD_DEADLINE_S=75` unchanged. SQLite's busy timeout needed no change (no "database is locked" in any run). Quota sizing: one ask is about 3.4 BullsAI calls with cold caches (4.0 with a pessimistic grader, 2.0 with the answer, grader and helper caches warm).
