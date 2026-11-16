# Removing Dr. Inglis's notes from the GitHub remote

Repo: `RagNaidu/Team_Anatovision`. Status: **DONE.** The purge was force-pushed to `Rag-Pipeline` (`20e626b` -> `50ed97e`) and `agentic-pipeline` (`bcc9cee` -> `5240a9e`); `ui-scroll-shell-and-voice-input` was not touched (`b288a8e`). A fresh mirror clone shows 0 matching paths on every branch and in all history, and `20e626b` is no longer in it.

## What is on the remote (checked 2026-11-16)
Remote branches: `Rag-Pipeline` (default), `agentic-pipeline`, `ui-scroll-shell-and-voice-input`. `origin/main` was already deleted by the owner. No remote tags. (A local-only tag `backup-before-rewrite` exists on one laptop; it is not on GitHub.)
The notes arrived in commit `20e626b` ("complete anatomy project", 2026-10-01). Counts of matching paths at the tips: Rag-Pipeline 46, agentic-pipeline 290, ui-scroll-shell-and-voice-input 1 (only `app/assets/favicon.png`, a code asset). 291 matching paths across all history.

## Purge paths (`/tmp/purge-paths.txt`)
```
public/documents/                 31 files: lecture .docx, comment .docx, parts .json, a .zip
review-output/                    12 files: lecture .docx with comments, a .zip, Review_Index.txt
data/                             data/lectures.json, data/findings.json
archives/                         sites-source-snapshot.zip
agentic-pipeline/data/            dissection_guides_map.json
agentic-pipeline/reports/         fact-check, quiz, guide and live-eval reports, plus 243 UI screenshots
agentic-pipeline/tests/scripts/   guide transcripts built from Lecture 09
```
Not purged: all code, `favicon.png`, `.env.example` files (no real keys found in history).
Side effect: the old Next.js app on `Rag-Pipeline` read `data/lectures.json` and `public/documents/`, so it will no longer build with real content. That is intended.

Screenshots: 16_notes_library and 17_notes_upload_and_factcheck_cost show only lecture titles and file names. 05_sources_pane_highlight (and every Q&A, Guide and review-queue shot, such as 11_professor_review_queue_start_here) shows note text and fact-check quotes. The whole screenshot folder is purged.

## Dry run results (in `/tmp/anatovision-clean.git`)
- Size 26 MB -> 1.3 MB.
- Matching paths left, on every branch tip and across all history: 0.
- `ui-scroll-shell-and-voice-input` tip is `b288a8e8b974789088f7d11aac43ebfdac9f8665` before and after (identical, 16 commits).
- `Rag-Pipeline` tip becomes `50ed97e`, `agentic-pipeline` tip becomes `5240a9e`; both histories are rewritten (all commits get new hashes).
- Backup of the untouched remote: `~/anatovision-backup-YYYYMMDD.git` (mirror, 26 MB, 3 branches, 0 tags). Keep it private and off GitHub; it still contains the notes.

## Commands for the real run (Phase B, only after "go cleanup")
```
# 0. Re-check nothing new was pushed since the dry run; if it was, redo the dry run.
git ls-remote https://github.com/RagNaidu/Team_Anatovision.git

# 1. Fresh mirror and rewrite
rm -rf /tmp/anatovision-clean.git
git clone --mirror https://github.com/RagNaidu/Team_Anatovision.git /tmp/anatovision-clean.git
cd /tmp/anatovision-clean.git
~/.venvs/gfr/bin/git-filter-repo --invert-paths --paths-from-file /tmp/purge-paths.txt --force
git reflog expire --expire=now --all && git gc --prune=now --aggressive

# 2. Push only the branches that changed (needs a remote URL: filter-repo removes "origin")
git remote add origin https://github.com/RagNaidu/Team_Anatovision.git
git push --force origin Rag-Pipeline agentic-pipeline
```
Choice: per-branch force pushes, not `git push --force --mirror`. A mirror push would try to write GitHub's read-only `refs/pull/*`, delete any remote branch we did not clone (for example a teammate's new branch), and re-push the unchanged `ui-scroll-shell-and-voice-input` for no reason. That branch is identical, so it is left alone.

Verify afterwards with a brand-new clone: zero matching paths on every branch and in `git log --all`, and `ui-scroll-shell-and-voice-input` still at `b288a8e`.

## Who must run the push
The repo owner (RagNaidu), or anyone with admin rights. Force-pushing the default branch `Rag-Pipeline` needs either no branch protection or "allow force pushes" for admins. If it is rejected, the owner must temporarily allow force pushes on that branch (or the work is done by them), then turn protection back on. We do not change protection settings ourselves.

## What teammates must do afterwards
1. Delete their old clone. Re-clone from GitHub.
2. Never push from an old clone, and never merge or rebase old branches onto the new ones. Doing so brings the notes back.
3. Anyone with unpushed work: export it as patches (`git format-patch`) and apply them in the new clone. Do not copy `data/`, `reports/`, `public/documents/` or `review-output/` over.
4. Keep Dr. Inglis's files only in local, git-ignored folders.

## If the repo was public
- **When:** created 2026-10-02 02:23 UTC; last push 2026-11-11 23:51 UTC. The API does not show when it became public. It was public on 2026-11-16, when the owner began making it private. Assume public for the whole period from first push (2026-10-02) to 2026-11-16, about 6 weeks.
- **Forks:** `forks_count` 0 (empty fork list), 0 stars, 0 watchers, checked on 2026-11-16 before the repo went private. Forks and stargazers cannot be listed after the repo is private. Ask the owner to confirm in Settings, Insights, Forks.
- **Not removable by us:** clones or downloads already made by anyone, search-engine and web-archive copies, and any copy GitHub cached. We have no way to detect these.
- **GitHub Support request** (owner submits, at https://support.github.com/contact, "Sensitive data removal" / "Removing sensitive data from a repository"):
  1. Say the repo, `RagNaidu/Team_Anatovision`, held copyrighted course material that was exposed by mistake and that history was rewritten with git-filter-repo on the date of the force push.
  2. Give the first bad commit (`20e626b`) and the purged paths above.
  3. Ask them to run garbage collection on the repo and to remove cached views of the old commits and any `refs/pull/*` refs that still reach them (check Pull requests for any that existed; none were seen).
  4. Ask whether any forks or network members exist.
  5. Keep the repo private until they confirm.
- **Tell Dr. Inglis** that his notes were publicly readable for that period; it is his decision whether to take further steps.
- **Other places to check:** CI logs and artifacts under `.github/`, any Cloudflare/Pages deployment built from this repo (`wrangler.json` is present), and old deployed copies of `public/documents/`.

## Residual risk after the purge
`agentic-pipeline/CLAUDE.md`, `PROGRESS.md`, `README.md` and `tests/` stay on the remote. They mention Dr. Inglis, lecture titles and some short test fixtures, but contain no lecture text found by our checks. Review them before the repo is made public again (it should stay private).


## Never push (local refs that still hold the old history)
On the laptop in `~/Desktop/anatovision` after the cleanup:
- Local branch `agentic-pipeline` still points at the OLD `bcc9cee` and contains `20e626b`. Never push it. Delete it (`git branch -D agentic-pipeline`) or reset it to `origin/agentic-pipeline`. Its stale worktree entry (`git worktree prune`) is under the Claude scratchpad.
- Reflog entries and unreachable objects for `20e626b` remain in `.git` until `git reflog expire --expire=now --all && git gc --prune=now`.
- `~/anatovision-backup-20261116.git` is the full pre-purge mirror. It holds the notes. Never add it as a remote, never push from it, keep it out of cloud sync and GitHub.
- `/tmp/anatovision-clean.git` and `/tmp/verify-clone` are clean copies (safe), but the clean one has `origin` set for the push; delete both when done.
- Local `main` was reset to `origin/Rag-Pipeline` (clean). The old local `main` tip is kept as the local tag `backup-before-rewrite` (`e23cbeb`); it does not contain the notes, but never push tags (`git push --tags` is forbidden here).
- Any teammate clone made before the push also holds the old history (see "What teammates must do afterwards").
