# Accuracy evaluation: how to rerun after Dr. Inglis's questions and labels arrive

The method and the current (PRELIMINARY) numbers are in `docs/ACCURACY.md`. Everything that holds note text lives under `eval/accuracy/` (git-ignored). Run from the repo root with `.venv/bin/python -m scripts.accuracy <subcommand>`. Nothing here changes the app.

**Real gateway calls.** `build-set` (the synthetic part), `run` and `judge` call the BullsAI gateway. Each call (retries and rerank requests included) is counted in `eval/accuracy/budget.db` against a hard cap of 2,000 (`--cap` lowers it); the run stops cleanly at the cap and resumes later. Use low concurrency (`GATEWAY_MAX_INFLIGHT=4` is set by the harness), run under `caffeinate -i`, and never print `.env`. Step 8 used 1,109 calls (expected 1,300). Every other subcommand (`retrieval`, `score`, `sweep`, `label-sheet`, `import-labels`, `kappa`, `report`, `import-anchors`) is local and free.

## 1. Anchors from Dr. Inglis
1. Give him `eval/accuracy/golden/anchors_template.csv` (columns: question, expected_key_points, source_lecture_and_page, answerable yes/no, difficulty, notes; separate key points with `;`). Ask for 30 or more, including some the notes do not answer (`answerable = no`).
2. `python -m scripts.accuracy import-anchors path/to/his.csv` merges them into `eval/accuracy/golden/anchors.jsonl`. A question already present is not added twice, existing items keep their id and their dev/test split, new ones are split evenly inside their stratum.
3. Run only the new items: `python -m scripts.accuracy run --run-id main --split dev --sources anchor` (and later `--split test`, once). The run resumes: items that already have a result are skipped. Then `judge`, `retrieval` is synthetic-only, `score`, `sweep`, `report`.

The configuration stamp (models, prompt versions, `MIN_COSINE`, index checksum, caches) is checked on every resume. If any of it changed (a new index after a notes publish, a new prompt), use a new `--run-id` and rerun everything; do not mix runs. Rule: dev for analysis, test once per final configuration.

## 2. Review of the synthetic questions
He fills `eval/accuracy/for_inglis/review_synthetic.csv` (reasonable student question Y/N; reference answer correct Y/N/edit; an edited answer; comments). Save it in the same place and run `report`: the report then prints the numbers **with and without** the items he rejected. (`build_set.read_review` reads it; an edited reference replaces the model's for the next `judge` run, which must then be redone for those ids: delete their rows from `runs/main/judge.jsonl`.)

## 3. Human labels for the grader
1. The blind sheets exist: `eval/accuracy/for_inglis/grader_label_sheet.csv` and the teammate copy `eval/accuracy/for_teammates/grader_label_sheet_teammates.csv` (60 DEV answers; pass / fix / fail; the grader's verdict is not on them; the key is `runs/main/label_key.jsonl`). The 30-answer correctness sample is `for_inglis/review_correctness_sample.csv` (and a teammate copy).
2. Each rater saves the filled CSV. Import each one under a name: `python -m scripts.accuracy import-labels filled.csv --rater inglis` (and `--rater teammate1`).
3. `python -m scripts.accuracy kappa` prints, per rater, Cohen's kappa with a bootstrap 95% interval, the confusion matrix (rows human, columns grader), FAIL recall and precision, and the pass-vs-not-pass kappa; with two raters it also prints their agreement with each other. `report` uses `labels_inglis.jsonl` for the criteria table when it exists (otherwise the first rater file alphabetically).
4. Thresholds (the plan): kappa >= 0.7 keeps label mode; kappa >= 0.8 **and** FAIL recall >= 0.9 before any blocking mode is considered. The grader gave almost no FAIL on DEV, so FAIL recall needs a sheet with more non-pass answers: rerun `label-sheet` after a run on harder (anchor) questions, which fills the non-pass slots first.
5. Do not compute a kappa between the grader and another model. The report says "labels needed" until a human label exists.

## 4. After a change to the app
- A prompt change (answer a3, grader g2): set `GRADER_PROMPT_VERSION`, run under a new `--run-id` (DEV first), compare on DEV, and run TEST once for the final choice.
- A `MIN_COSINE` change: `sweep` needs no calls; confirm with one DEV and one TEST end-to-end run.
- A notes publish changes the index: new `--run-id`; the synthetic items point at chunk ids and may need `build-set` again (delete `golden/synthetic_raw.jsonl` and `synthetic.jsonl` to regenerate, 150 to 170 calls).

## 5. Reading the results
`python -m scripts.accuracy report --run-id main` rewrites `docs/ACCURACY.md` from the template `scripts/accuracy/ACCURACY_TEMPLATE.md` (static text: method, criteria comments, findings, limitations) and the data. Edit the template, not the generated file. The generator emits numbers and ids only; a test (`tests/test_accuracy_report.py`) feeds it sentinel note text and fails if any comes out. Write `eval/accuracy/data_safety.txt` (the output of `python -m scripts.loadtest.manifest compare eval/accuracy/data_manifest_before.txt`) before `report` to include the before/after check of `data/`.
