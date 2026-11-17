# State migration: five JSON files -> `data/app_state.db`

Why: these files were updated by read-modify-write with no lock, so two concurrent writers could lose each other's change (a flag, a decision, a grant, a password,
a settings change). Everything now lives in ONE SQLite database, `data/app_state.db` (`ANATOVISION_APP_STATE_PATH`), opened only through `src/sqlite_util.py`
(WAL, `synchronous=NORMAL`, `busy_timeout=5000`, `foreign_keys=ON`). Every read-modify-write is one `BEGIN IMMEDIATE` transaction (`src/appstate.py`).

## The five files and their tables

| Old file | Table | Real columns | Everything else |
|---|---|---|---|
| `data/flags.jsonl` | `flags` | `id` (= the flag number `#n`, AUTOINCREMENT, never reused), `key` (UNIQUE, the dedupe key), `type`, `status`, `ts` | `data` JSON = the whole flag |
| `data/verified_fixes.jsonl` | `verified_fixes` | `seq` (order), `id` (UNIQUE `vf-0001`), `lecture`, `breadcrumb`, `decision` | `data` JSON |
| `data/users.json` | `users` | `seq`, `username` (UNIQUE), `name`, `role`, `salt`, `hash`, `allowed_lectures` (JSON list), `must_change_password` | `extra` JSON |
| `data/question_log.jsonl` | `question_log` | `id`, `ts`, `kind`, `user`, `mode`, `status` | `data` JSON = the whole entry |
| `data/settings.json` | `settings` | `key` | `value` JSON |
| (new) | `schema_version` | `version`, `applied`, `note` (the migration marker is a row whose note starts `migrated_from_json`) | |
| (new) | `versions` | `name`, `n`: a change counter per table the hot path caches (`users`, `fixes`) | |

`data` always holds the complete record, so a reader gets back exactly the dict that was stored and callers did not change. The database file is created with mode 0600.

## Behaviour that matters
- **Same function signatures.** `qa.append_flag(entry, key)`, `verified.resolve/unresolve/list_open/load_fixes`, `review.*`, `auth.*`, `usage.log_event/read_log/load_settings/save_settings` keep their names and results. New helpers: `verified.flags_numbered()`, `read_flags()`, `get_flag(n)`, `update_fixes(fn)`, `auth.update_users(fn)`, `auth.dump_users(path)`, `auth.has_users()`, `usage.prune_log(days)`.
- **No lost updates.** `append_flag` dedupes on the UNIQUE key inside a write transaction (no whole-file read). `resolve` and `unresolve` change `flags` and `verified_fixes` in ONE transaction: a failure in the middle leaves nothing half applied; two simultaneous decisions take turns (the second gets "already resolved"). Grants, password changes, new accounts, `remove-demo`, `create-professor`, settings and the notes manager's grants are single transactions that touch only their own rows.
- **Hot path.** `auth.get_user` (every authenticated request) reads one number, the `users` change counter, from a long-lived per-thread read connection, and re-reads the table only when the counter moved. Every writer bumps it in the same transaction, so a password change, grant or removal by a professor is seen at the next request in every worker. `qa.load_context()` keys its cache on the `fixes` counter plus the mtime of the fact-check files.
- **Flag numbers** (`#n`, `sr-<n>`, `ac-<n>`) are the row ids and survive the migration.
- **Startup never migrates.** Production refuses to start while any old file exists (non-empty) and the marker row is missing, with instructions. Development logs a WARNING (`legacy_state_not_migrated`) and does NOT seed the demo accounts over an unmigrated `users.json`.
- The old files are never read by the app after this change, never edited, never deleted.

## The migration (explicit, by the operator)
```
.venv/bin/python scripts/migrate_to_sqlite.py --dry-run     # shows the counts; writes nothing to the real database
.venv/bin/python scripts/migrate_to_sqlite.py               # does it
```
Idempotent. It copies the originals to `data/archive/pre_sqlite_<date>/` first, inserts everything in one transaction, reads the tables back and compares the row count
and a SHA-256 of the content of every table with the old files (any difference rolls back), then writes the marker. A second run only re-verifies. It refuses to run over a
database that already holds rows without a marker. Rollback = stop the app, move `data/app_state.db*` away; the original files and the backup are untouched.

## Every reader and writer of the five files (found by searching `src/`, `app_api/`, `scripts/`, `app/`, `tests/`, `docs/`, `conftest.py` at commit 1002868)

Code that read or wrote the files, and what happened to it (18 files, all converted):

| File | Role | Now |
|---|---|---|
| `src/verified.py` | read+write flags and fixes (`read_jsonl/write_jsonl`, resolve, unresolve, list_open, load_fixes) | converted: one transaction each |
| `src/review.py` | read flags (decisions, open conflicts, student reports), write (ensure_flag, close_flag/close_report) | converted |
| `src/modes/qa.py` | `append_flag` (read the whole file to dedupe, then append); `load_context` (fixes file mtime) | converted: UNIQUE key; counter |
| `src/student_report.py`, `src/grader.py` | write flags through `qa.append_flag` | unchanged (same function) |
| `src/notes_manager.py` | rewrote `verified_fixes.jsonl` (`_recheck_fixes`), rewrote `users.json` for grants (`_grant`, `_ungrant`), copied `users.json` into a swap backup | converted: `verified.update_fixes`, `auth.update_users`, `auth.dump_users` |
| `src/auth.py` | read+write `users.json` (load/save, set_allowed_lectures, add_student, set_password, remove_demo, create_professor, seeding, get_user cache) | converted |
| `src/usage.py` | read+write `question_log.jsonl`, `settings.json` | converted |
| `app_api/routers/admin.py` | read flags by position, close reports and answer checks | converted: `flags_numbered`, `review.close_flag` |
| `app_api/routers/system.py`, `app_api/startup.py` | `/api/ready` and the production checks looked at `users.json` | converted: `auth.has_users()`, `appstate.legacy_problem()` |
| `app_api/routers/auth.py`, `deps.py`, `ask.py`, `guide.py` | call `auth.*`, `usage.*` | unchanged (functions) |
| `scripts/revision_swap.py` | rewrote grants in `users.json` (the v2 swap, already done) | converted to `auth.load_users/save_users` |
| `scripts/api_sandbox.py`, `sandbox_main.py`, `live_ask.py`, `guide_images_live_check.py`, `concurrency_probe.py` | redirected the five paths to a temp folder | converted: they set `appstate.DB_PATH` instead |
| `scripts/notes_dry_run.py`, `quiz_all_lectures_check.py`, `bank_live_check.py` | list the live files they must not change (hash/backup) | `data/app_state.db` added to their lists |
| `app/` (the legacy Streamlit app) | **no direct file reads** (two docstrings mention `users.json`); it calls `auth`, `usage`, `review`, `verified` | works unchanged against the database; it is never deployed |
| `scripts/migrate_to_sqlite.py`, `src/appstate.py` | the only code that reads the old files | new |

Tests that touched the files (22 files: `conftest.py`, `test_api`, `test_app`, `test_access`, `test_auth`, `test_brief`, `test_deploy_hardening`, `test_grader`, `test_guide_images`,
`test_notes_manager`, `test_part3`, `test_part4`, `test_question_bank`, `test_quiz_ui`, `test_review`, `test_search`, `test_service`, `test_stage1`, `test_step4`, `test_student_safe`, `test_verified`,
`test_concurrency`): fixtures now get an isolated `app_state.db` from `conftest.py`; assertions that read the jsonl files read `verified.read_flags()` / `load_fixes()` instead; `tests/state_fakes.py`
seeds rows. Not converted: none. Left as legacy path constants only (`auth.USERS_PATH`, `verified.FLAGS_PATH/FIXES_PATH`, `usage.QUESTION_LOG_PATH/SETTINGS_PATH`): they name the OLD files for
the migration and for old tools; nothing in the app reads them.
