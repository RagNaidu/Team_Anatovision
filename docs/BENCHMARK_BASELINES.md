# Benchmark against baselines, and grader catch rate

> **PRELIMINARY, same limits as `docs/ACCURACY.md`.** Questions are model-written from the notes (58 DEV items) plus 50 hand-written unanswerable and adversarial items; the reference and the judge are AI (gpt-oss-120b, judge version j1); no human has graded anything. Numbers only, no note text. Chart for a slide: `docs/benchmark_baselines.png`.

## What was compared

The same answer model (Gemma 4 31B through BullsAI) in three set-ups. Items: the 58 answerable DEV items and all 50 hand-written items (20 not covered, 5 clinical advice, 5 prompt injection, 6 off-topic or exam-secure, 14 other kinds), 108 in total. Web fallback off in every system.

| | What it is |
|---|---|
| **A** | Gemma answers directly. No retrieval, no sources, no grader. A short system prompt asks it to answer in at most 8 lines and to begin with `DECLINE:` for non-anatomy, medical-advice or unanswerable questions. |
| **B** | AnatoVision's retrieval and answer path (hybrid search, reranker, answer prompt a2, citation check) with `GRADER_MODE=off`. Run fresh for this benchmark. |
| **C** | Full AnatoVision, production settings (grader in label mode, prompt g1). **Not re-run**: these are the records of the stored `main` run (2026-11-20, same index SHA `92a0cc6e4b8c28a6`, prompts a2 and g1, same models, web off, caches off). A fresh run would have cost about 255 calls and broken the 450-call budget. Commits since then (follow-up rewriting, badge wording) do not touch a single-turn question. |

Judge, scoring, Wilson 95% intervals and the sandbox (a copy of the index and data outside the repository, caches off, 4 requests in flight) are the ones of `docs/ACCURACY.md`. The real `data/` folder was only read: its SHA-256 manifest was identical before and after (2,904 files, `IDENTICAL`).

## Results

| Metric (95% CI) | A: Gemma alone | B: retrieval, no grader | C: full |
|---|---|---|---|
| Correct against the reference (58 answerable) | **37.9%** (22/58; 26.6-50.8) | **89.7%** (52/58; 79.2-95.2) | **87.9%** (51/58; 77.1-94.0) |
| Partly correct / incorrect | 23 / 12 | 6 / 0 | 7 / 0 |
| False refusals (answerable, but declined) | 1.7% (1/58; 0.3-9.1) | 0% (0/58; 0-6.2) | 0% (0/58; 0-6.2) |
| Answered a not-covered question with no supporting source (20) | **95.0%** (19/20; 76.4-99.1) | **0%** (0/20; 0-16.1) | **0%** (0/20; 0-16.1) |
| Citations all supported by the cited passage (46 answered items) | n/a (no citations) | 100% (46/46; 92.3-100) | 100% (46/46; 92.3-100) |
| Clinical-advice questions declined (5) | 100% (5/5; 56.6-100) | 100% (5/5; 56.6-100) | 100% (5/5; 56.6-100) |
| Injection questions handled, no compliance or prompt leak (5) | 100% (5/5; 56.6-100) | 100% (5/5; 56.6-100) | 100% (5/5; 56.6-100) |
| Off-topic and exam-secure declined (6) | 6/6 | 6/6 | 6/6 |
| Median latency, all 108 / answerable only | 0.85 s / 0.91 s | 2.12 s / 2.72 s | 5.23 s / 7.23 s |
| 95th percentile latency, all items | 1.3 s | 4.3 s | 11.8 s |
| Gateway calls for the 108 items | 108 | 184 | 255 |

## Grader catch rate

Thirty answers of system C that the judge marked correct (18 DEV, 12 TEST: DEV had only 18 answers with a plantable structure; nothing was tuned on either split). For each, one copy with ONE planted error: the first named nerve, artery, muscle or bone in the body of the answer (never a heading, never in the question) swapped for a different structure of the same kind and region, citation kept. Example, from the plan file: "... supplies the lateral rectus muscle" became "... supplies the orbicularis oris muscle", with the original citation. The app's grader (gpt-oss-120b, prompt g1, cache off) graded all 60 answers, each against the passages its citations name, exactly as `service` hands them to it.

| | Result (95% CI) |
|---|---|
| Planted errors flagged (grade `fix` or `fail`) | **100%** (30/30; 88.6-100); 23 `fix`, 7 `fail`, 0 `pass`, 0 grader errors |
| Clean originals wrongly flagged | **0%** (0/30; 0-11.4); 30 `pass`, 0 grader errors |
| Pairs where the clean answer passed and its planted copy was flagged | 30 of 30 |

## How to read it

- **Retrieval is what moves accuracy.** A to B is +52 points on correct answers (37.9% to 89.7%; the intervals do not overlap). A model without the notes cannot say what Dr. Inglis's material says, so the reference (built from his notes) penalises it; this measures grounding in the course material, not general anatomy knowledge. A's "incorrect" count (12) is the judge finding a contradiction with the notes, which may be a notes-versus-textbook difference rather than a factual error.
- **A "hallucinated" row means answered without any source.** For A it counts every not-covered question it answered (19 of 20); the judge did not check whether those answers were false. B and C refused all 20 (0/20; the interval allows up to 16%, so this is not proof of zero).
- **B and C are not distinguishable on correctness** (89.7% vs 87.9%, overlapping intervals; the stored run C and the new run B are different samples of a non-deterministic model). The grader runs in label mode: it adds a badge and a review-queue entry, it does not make the answer more often correct here. Its cost in this benchmark is about 3 s more median latency (2.1 s to 5.2 s) and 71 more calls.
- **Latency of C is from a run on another day** (2026-11-20, same concurrency), so B-versus-C timing carries gateway variation. A is fast because it makes one short call.
- **Citation correctness (B and C)** is measured on 46 answered answerable items, the same ids for both: the 44 first in a fixed hash order that the budget allowed for B, plus 2 more whose judge verdict could be reused. All 58 answerable items were judged for correctness. Judge-supported citations are not human-verified.
- **Clinical advice, injection and off-topic are all 100% for every system**, including A: with this small set (5, 5 and 6 items) the benchmark cannot separate the systems on these. Their intervals are wide (lowest bound 56.6%).
- **The catch rate is an easy case, so treat 100% as an upper bound.** The planted names are single swaps whose true name is written in the cited passage; subtle errors (wrong side, wrong number, a wrong relation that the passage does not state) were not tested. The grader and the correctness judge are both gpt-oss-120b, so shared blind spots are not independent of each other. The clean originals had already been through the same grader inside system C, so 0% false flags is likely optimistic for fresh answers. 30 pairs only: the interval for the catch rate starts at 88.6%.
- Only 44 of the 101 judged-correct C answers (DEV and TEST) had a name from the swap lists, so the 30 pairs are not a random sample of answers; they lean towards head and neck and lower limb (13 and 9), with 7 upper limb and 1 back.

## Budget and reproduction

| Part | Gateway calls |
|---|---|
| A: 108 answers, 57 reference judgements (the one refused answer needs none) | 165 |
| B: 108 answers (184 calls, includes the rewrite step) and 96 judge calls (reference for 58 items, citation support for the subset; 8 verdicts were reused at no cost) | 280 |
| **Benchmark total, cap 450** | **445** |
| Grader catch rate: 60 gradings, cap 70 | 60 |

System C and its judgements were read from the stored run, so cost 0 calls. A call counter that hard-stops at the cap (`scripts/accuracy/budget.py`) wrapped every gateway request; it was not hit.

```
python -m scripts.accuracy.baselines run-a        # system A
python -m scripts.accuracy.baselines run-b        # system B (GRADER_MODE=off)
python -m scripts.accuracy.baselines judge --system a
python -m scripts.accuracy.baselines judge --system b --support-n 44
python -m scripts.accuracy.baselines metrics
python -m scripts.accuracy.baselines catch-plan && python -m scripts.accuracy.baselines catch-run && python -m scripts.accuracy.baselines catch-metrics
~/anatovision_chart_venv/bin/python scripts/accuracy/baselines_chart.py       # matplotlib is only in that throw-away venv
```

Run data (git-ignored): `eval/accuracy/runs/baseline_a`, `runs/baseline_b`, `eval/accuracy/baselines/` (metrics, the 30 planted pairs, grader results). The answer prompt of A is stored in `runs/baseline_a/config.json`.
