# Draft: GitHub Support request (to be sent by the repo owner)

Send at https://support.github.com/contact (category: Sensitive data removal / "Removing sensitive data from a repository").
Send it only after the force push has been done and verified. DRAFT: fill the bracketed parts, then send.

---

**Subject:** Please purge cached views and hidden pull-request refs for old commits in RagNaidu/Team_Anatovision

Hello GitHub Support,

I am the owner of the repository `RagNaidu/Team_Anatovision`. The repository was public from about 2026-10-02 until [DATE it was made private]. During that time it held copyrighted university course material (lecture notes as Word and PDF files, and derived data and screenshots) that should not have been published. The repository is now private.

On [DATE of force push] I rewrote the history with git-filter-repo and force-pushed the branches `Rag-Pipeline` and `agentic-pipeline`, removing these paths from all history:
`public/documents/`, `review-output/`, `data/`, `archives/`, `agentic-pipeline/data/`, `agentic-pipeline/reports/`, `agentic-pipeline/tests/scripts/`.

The old commits that contained the material were:
- `20e626b909bebb0b096a54733c58003a3d07c6d3` ("complete anatomy project", 2026-10-01), the commit that added it, and every commit that descends from it on `Rag-Pipeline`
- `bcc9ceedbfdc31e504b62c3aafb9ea7109d56f01` (2026-10-27, tip of `agentic-pipeline` before the rewrite)

Because old commits can stay reachable on GitHub after a force push, please:
1. Remove the cached views of these commits, and any cached copies of the removed files, so they can no longer be opened by commit URL or raw URL.
2. Remove or detach any hidden `refs/pull/*` references that still point to these commits, and run garbage collection on the repository and on any repositories in its fork network.
3. Tell me whether any forks exist in the fork network. As of [DATE] the public API showed 0 forks, 0 stars and 0 watchers.
4. Confirm when the old objects are no longer reachable.

New branch tips for reference: `Rag-Pipeline` [NEW HASH], `agentic-pipeline` [NEW HASH].

Thank you,
[Owner name], [GitHub username RagNaidu]
