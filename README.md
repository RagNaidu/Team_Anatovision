# AnatoVision

An AI study and lab assistant for Dr. Stuart Inglis's anatomy course (Jacobs School of Medicine and Biomedical Sciences, University at Buffalo). Built by Team AnatoVision for CDA 650, Fall 2026.

Students ask anatomy questions and get answers taken from Dr. Inglis's lecture notes and dissection guides, with a citation on every line. If the notes don't cover a question, the assistant checks OpenStax, then Wikipedia (labelled as such). If nothing supports an answer, it says so instead of guessing. A second model checks each answer against the passages it cites.

**Project book:** [docs/AnatoVision_Project_Book.pdf](docs/AnatoVision_Project_Book.pdf) (problem, data, every experiment, results, and step-by-step replication). LaTeX source: [docs/project_book/](docs/project_book/).

Team: Rangisetti Sai Raghavendra, Anirudh Ramesh, Saandeepa Gopal Koppula Yeddula. Client: Dr. Stuart D. Inglis. Faculty adviser: Adithya Narayanan. Deployment support: Professor Sam (Saverio Marrazzo).

## How an answer is made

```
student question
  -> follow-up rewritten into a full question ("what is inside it?" keeps its subject)
  -> hybrid search: BM25 keywords + bge-small-en-v1.5 embeddings (Chroma), reranked by bge-reranker-v2-m3
  -> source order: Dr. Inglis's corrections > his notes and dissection guides > OpenStax > Wikipedia (labelled)
  -> Gemma 4 31B writes the answer from those passages only, with citations
  -> gpt-oss-120b grades each claim against its cited passage (badge + review queue)
  -> answer, sources, and a warning where needed
```

All model calls go through UB's BullsAI gateway.

## Results (details in the book, Section 9)

| Test | Result |
|---|---|
| Agreement with the notes, 58 questions (AI judge) | Gemma alone 37.9%, retrieval 89.7%, full system 87.9% |
| Questions not covered by the notes, answered with no source (20) | Gemma alone 19 of 20, full system 0 of 20 |
| Citations supported by the cited passage | 46 of 46 |
| Planted errors caught by the grader | 30 of 30, 0 false alarms on 30 clean answers |
| Correct passage ranked first (58 questions) | 60% meaning search alone, 84% hybrid + reranker |
| Live answers through BullsAI (29 asks) | median 14.7 s one at a time, 21.4 s six at a time, 0 errors |
| Simulated load (fake gateway) | 100 students for 30 min with 0 errors; 400 students sheds load as "busy, try again" and recovers in 1 to 2 min |
| Automated tests | backend 1,741 passed, 9 skipped; frontend unit tests pass |

The questions were written by a model from the notes and judged by a model; no faculty review of the answers yet.

## What's in this repository

| Path | What it is |
|---|---|
| `app_api/` | FastAPI backend (routes, accounts, sessions) |
| `src/` | Retrieval, answering, grader, fact-checker, quiz, ingestion |
| `frontend/` | React + Vite web app |
| `data/` | Course data and the search index (see [data/README.md](data/README.md)) |
| `deploy/docker/`, `docker-compose.yml` | Docker images, nginx config, data loader, tunnel script |
| `scripts/` | Build, import, check and benchmark scripts |
| `eval/` | Benchmark question sets, run records, load-test results |
| `reports/` | Fact-check results, data inventories, check reports |
| `tests/` | Backend tests (no key or network needed) |
| `docs/` | Project book, setup, deployment, benchmarks |
| `app/` | The earlier Streamlit version ([docs/README_STREAMLIT.md](docs/README_STREAMLIT.md)) |

## Run it

You need a BullsAI key, and you need to be on UB's network or VPN (the gateway refuses other addresses). Nothing else is secret: the data and index are already in `data/`.

**Option A, Docker (how it is deployed).** Full guide: [docs/DEPLOY_DOCKER.md](docs/DEPLOY_DOCKER.md). Laptop + tunnel routine: [docs/CLASS_DAY_LAPTOP.md](docs/CLASS_DAY_LAPTOP.md).

```bash
git clone --branch deploy-hardening https://github.com/RagNaidu/Team_Anatovision.git
cd Team_Anatovision
cp deploy/docker/env.production.template .env.production     # put the BullsAI key here
docker compose -p anatovision --env-file .env.production build
deploy/docker/load_data.sh                                     # copies data/ into the Docker volume and checks it
docker compose -p anatovision --env-file .env.production up -d
docker compose -p anatovision --env-file .env.production exec backend python tools/bootstrap_professor.py inglis
```

**Option B, local development.** Full guide: [docs/SETUP.md](docs/SETUP.md). Python 3.11+ (built with 3.12), Node 20.19+ or 22+.

```bash
python3 -m venv .venv && source .venv/bin/activate      # Windows: .\.venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                     # add BULLSAI_API_KEY and BULLSAI_BASE_URL
python scripts/test_bullsai.py                           # checks the gateway
uvicorn app_api.main:app --port 8000                     # prints demo passwords for inglis / student1 / student2 once

# second terminal
cd frontend
npm ci
echo "VITE_USE_MOCK=false" > .env.local
npm run dev                                              # http://localhost:5173
```

**Tests**

```bash
python -m pytest -q                       # backend, no key or network needed
cd frontend && npm run build && npm run test:unit
```

## Rebuilding the knowledge base

Only needed if the source documents change. See the book, Section 13:

```bash
python -I src/ingest/openstax.py
python scripts/revision_build.py all
python scripts/revision_swap.py swap
python scripts/guide_images_build.py
```

## Documentation

- [docs/AnatoVision_Project_Book.pdf](docs/AnatoVision_Project_Book.pdf): the project book
- [docs/SETUP.md](docs/SETUP.md): new machine, local development
- [docs/DEPLOY_DOCKER.md](docs/DEPLOY_DOCKER.md): server deployment; [docs/DEPLOY.md](docs/DEPLOY.md): settings reference
- [docs/CLASS_DAY_LAPTOP.md](docs/CLASS_DAY_LAPTOP.md): running the laptop + tunnel setup
- [docs/ACCURACY.md](docs/ACCURACY.md), [docs/BENCHMARK_BASELINES.md](docs/BENCHMARK_BASELINES.md), [docs/BENCHMARK_LIVE.md](docs/BENCHMARK_LIVE.md), [docs/BENCHMARK_DOCKER.md](docs/BENCHMARK_DOCKER.md), [docs/LOAD_TEST.md](docs/LOAD_TEST.md): evaluation
- [docs/api_contract.md](docs/api_contract.md), [docs/openapi.json](docs/openapi.json): API
- [PROGRESS.md](PROGRESS.md): development log

## Status and next steps

- Live at https://drstuart.gansonstreet.com while the laptop and tunnel are running. The DigitalOcean server can't reach BullsAI yet; UBIT needs to allow its address.
- Permanent UB hosting is waiting on UB Software Approval (Spring 2027 estimate).
- Still to do: faculty review of answers and quiz items, a student pilot, the step-by-step Guide mode, and Phase 3 (anatomy images).

## Data and licences

Dr. Inglis's lecture notes, dissection guides and question bank belong to him and the university; they are included for this course submission and should not be reused without his permission. OpenStax *Anatomy and Physiology 2e* is CC BY-NC-SA 4.0 (attribution in `data/raw/open_text/`). No student accounts, chats, quiz attempts or question logs are in this repository, and no API keys.
