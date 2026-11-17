# Deploying AnatoVision (December, about 100 students)

Status: started in Step 2 of the deployment hardening. Later steps add capacity, storage and the server recipe. Nothing here needs the real BullsAI gateway to be read.

## What is deployed, and what is not
Deployed: the JSON API (`app_api/` with `src/`) behind HTTPS, and the built React app (`frontend/`, `npm run build`, with `VITE_USE_MOCK=false` at build time, served from the same origin as `/api`).
**NOT deployed:**
- the legacy Streamlit app in `app/` (and `streamlit`, `pandas`: only in `requirements-dev.txt`). It never runs on the server.
- `scripts/`, `tests/`, `eval/`, the Playwright tests, and any Anthropic code path (see "To remove after launch").
- Dr. Inglis's originals and every file under `data/` or `reports/`: they are never in git; they are copied to the server by hand.

## Run it (one process, behind a reverse proxy on the same machine)
```
APP_ENV=production .venv/bin/uvicorn app_api.main:app --host 127.0.0.1 --port 8000 \
    --proxy-headers --forwarded-allow-ips=127.0.0.1
```
- `--proxy-headers --forwarded-allow-ips=127.0.0.1` is required. The login limiter (`LOGIN_IP_MAX` failures per client address in 5 minutes) uses the client address; without these flags every student looks like the proxy (127.0.0.1) and a few wrong passwords lock EVERYONE out. The proxy (nginx) must send `X-Forwarded-For` (set, not appended from the client) and may send `X-Request-ID`. Never put an address you do not control in `--forwarded-allow-ips`.
- Use exactly ONE uvicorn worker. Login lockouts, ask progress and quiz jobs live in the memory of that process (documented in `docs/deploy/BASELINE.md`). A second worker splits them.
- Install with `pip install -r requirements.lock` (exact versions, made on macOS: check torch for Linux) or `pip install -r requirements.txt`.

## What happens at start
1. `APP_ENV=production` runs the settings check. It refuses to start, naming every unsafe variable (never a value), unless:
   `LLM_PROVIDER` is `bullsai` or unset; `QUIZ_LLM_PROVIDER` is `bullsai` or unset; `API_COOKIE_SECURE=1`; `ANATOVISION_DEMO=0`;
   `BULLSAI_API_KEY` and `BULLSAI_BASE_URL` are set; `TAVILY_API_KEY` is unset (or `WEB_FALLBACK_TAVILY_OK=1`).
2. `/api/docs`, `/api/redoc` and `/api/openapi.json` return 404.
3. One log line `startup_config` with the effective, non-secret settings (keys only as `set`/`unset`, the gateway only as its host name).
4. Accounts: `data/users.json` is used if it exists. If it does not, production creates **no demo accounts and prints no password**: it needs `BOOTSTRAP_PROFESSOR_USERNAME` and `BOOTSTRAP_PROFESSOR_PASSWORD` (at least 10 characters) for the first start, creates that ONE professor, and then both variables must be removed. The professor adds students in the app. If `users.json` still holds `inglis`, `student1` or `student2`, **production refuses to start** and names them. Create the real professor with `NEW_PW='...' python -m src.auth create-professor <username> --password-env NEW_PW`, then run `python -m src.auth remove-demo` (it refuses to leave the file without a professor). Passwords are read from the environment variable and never printed.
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
- Cost per answer, worst case: 1 grader call (2 if the model returns bad JSON once) + 1 rewrite (up to 3 calls inside it) + 1 re-grade (2). Typical: 1 grader call. A cache (`data/grader_cache.db`, WAL, 7 days) answers a repeated identical request without a call; it is keyed on the question, the cited passages with a hash of their text, the answer, the grader model and `GRADER_PROMPT_VERSION`, so publishing a change to a note invalidates the old grades by itself.
- A grader call is `grader.call_model` (one function, 20 s timeout, temperature 0, no client retry): the shared gateway limiter of the next step wraps that function.
- Logs: the request line of `POST /api/ask` carries `grade`, `grade_regens`, `grader_ms`, `grader_cache_hit` (never text). `GET /api/admin/stats` has the grade counts of the last 7 days.
- Other checks no longer let the main model mark its own work: the Guide station judge (`GUIDE_JUDGE_MODEL`, default the grader model), the notes manager's fact-check verify pass (`NOTES_VERIFY_MODEL`, default `BULLSAI_VERIFIER_MODEL`), and the Guide "Explain simply" text (graded in label mode only: a badge and a queue entry, never blocked, step order checked). The Quiz already uses two blind solves plus a `gpt-oss-120b` audit and is unchanged; in production it cannot use Anthropic (`llm.quiz_backend` ignores `QUIZ_LLM_PROVIDER=anthropic` there and startup refuses it).
- Turn it off with `GRADER_MODE=off`. Start with `label`; use `block` only after the instructor has looked at the queue.

## Environment variables
Prod = the value to use in production. "-" = no production value needed. Secrets are set in the server's environment or `.env` (never committed, never logged).

| Name | Default | Prod | What it does |
|---|---|---|---|
| APP_ENV | development | **production** | production = startup checks, no CORS, no API docs, no Anthropic paths |
| API_COOKIE_SECURE | 0 | **1** | `Secure` flag on the session cookie |
| ANATOVISION_DEMO | 1 | **0** | 1 shows the "demo login" notice |
| LOGIN_IP_MAX | 20 | 20 | failed logins per client address in 5 minutes |
| BOOTSTRAP_PROFESSOR_USERNAME / _PASSWORD | unset | first start only | creates the first professor when users.json is missing; remove afterwards |
| DEMO_PROFESSOR_PASSWORD, DEMO_STUDENT_PASSWORD | unset | unset | development seeding only |
| ANATOVISION_USERS_PATH | data/users.json | data/users.json | accounts file |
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
| JUDGE_MODEL | openai/gpt-oss-120b | - | guide-to-lecture mapping script only |
| BULLSAI_THINKING | default | default | `off` sends thinking disabled |
| BULLSAI_REASONING_EFFORT | unset | unset | low / medium / high |
| BULLSAI_RERANK_MODEL | BAAI/bge-reranker-v2-m3 | default | local reranker name |
| RERANK | on | on | rerank the top passages |
| WEB_FALLBACK | on (development) / **off when APP_ENV=production** | off unless you decide otherwise | trusted-web fallback when nothing is found; set `WEB_FALLBACK=on` to turn it on in production on purpose |
| WEB_ALLOW_WIKIPEDIA | on | on | Wikipedia as a web source (the only site flag; `src/web_sources.py:33`, helper `_flag` at :47) |
| TAVILY_API_KEY | unset | **unset** | outside search service; production refuses it unless `WEB_FALLBACK_TAVILY_OK=1` |
| WEB_FALLBACK_TAVILY_OK | unset | unset | explicit approval for Tavily |
| NEW_REVISION_FLAGS | show | show | show or hide AI flags on revised notes |
| FAST_BRIEF_FIX | on | on | brief-answer repair shortcut |
| READY_CHECK_GATEWAY | unset | optional 1 | make `/api/ready` also ask the gateway |
| REQUEST_LOG | on | on | JSON request lines |
| API_TIMING_LOG | unset | **unset** | file path; records question text |
| LLM_MODEL, REWRITE_MODEL, QUIZ_GEN_MODEL, QUIZ_VERIFIER_MODEL | unset | unset | Anthropic only; unreachable in production |
| LLM_EFFORT | medium | - | fact-check script only |
| VITE_USE_MOCK, VITE_API_URL | true, "" | **false**, "" | front-end BUILD settings (mock data off, same origin) |

## Production checklist
- [ ] `APP_ENV=production`, `API_COOKIE_SECURE=1`, `ANATOVISION_DEMO=0`, HTTPS in front, one uvicorn worker with `--proxy-headers --forwarded-allow-ips=127.0.0.1`.
- [ ] `BULLSAI_API_KEY` and `BULLSAI_BASE_URL` set; no `TAVILY_API_KEY`; no `ANTHROPIC_API_KEY` in the server's environment or `.env`.
- [ ] `data/users.json` has real accounts (or bootstrap variables set once, then removed); `inglis`, `student1`, `student2` removed (`python -m src.auth remove-demo`); production will not start while they exist.
- [ ] `data/` copied to the server by hand (index, processed notes, users); never from git.
- [ ] `/api/ready` returns 200; `/api/docs` returns 404; a request shows `X-Request-ID`.
- [ ] `API_TIMING_LOG` unset; the log is shipped or rotated.
- [ ] Front end built with `VITE_USE_MOCK=false`.
- [ ] `WEB_FALLBACK` is off by default in production. Turn it on only deliberately (it sends only anatomy keywords to Wikipedia / NCBI, never student names; set `off` if no outside traffic is wanted).

## To remove after launch (guarded now, not deleted)
These are unreachable when `APP_ENV=production` (`src/llm.py`: `production()`, `provider()`):
- `src/llm.py:80-81` Anthropic model names in `default_model()`; `:87-88` `rewrite_model()` branch; `:100-102` `make_client()` Anthropic client; `:179` and `:314` Anthropic-shaped client branches; `:123` the Anthropic billing message; `:326` `QUIZ_DEFAULT_ANTHROPIC`; `:334-341` the Anthropic quiz backend in `quiz_backend()`; `:346` `_QUIZ_CLIENT`.
- `anthropic` in `requirements-dev.txt`; the env vars `LLM_MODEL`, `REWRITE_MODEL`, `QUIZ_GEN_MODEL`, `QUIZ_VERIFIER_MODEL`, `QUIZ_LLM_PROVIDER=anthropic`.
- The `ANTHROPIC_API_KEY` line in the local `.env` should be revoked at the provider and deleted (name only noted here; its value is never printed).
