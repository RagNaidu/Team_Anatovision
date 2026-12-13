# Setting up AnatoVision on a new machine

AnatoVision is a FastAPI backend (`app_api/`, with the logic in `src/`), a React front end (`frontend/`) and an older Streamlit app (`app/`).
This page gets a teammate from `git clone` to a running copy.

## What is in the repository, and what is not

The course data and the search index are in `data/` (see [data/README.md](../data/README.md)), so a clone has everything needed to run. Two things are not:

| Not in git | Why | How you get it |
|---|---|---|
| `.env` | Holds the BullsAI key. | Copy `.env.example` and add the key (step 2). |
| Student and runtime data under `data/` (accounts, chats, quizzes, sessions, question log, caches) | Student data, and machine-specific. | The app creates fresh, empty ones on first start. |
| `node_modules/`, `frontend/dist/`, `.venv/`, `__pycache__/`, test output | Rebuilt on your machine. | Steps 1 to 3. |

`.gitignore` still ignores `data/` as a whole so that student databases can never be added by accident; the course data was added on purpose with `git add -f` and is tracked from then on.

## 0. Get this version

```bash
git clone --branch deploy-hardening https://github.com/RagNaidu/Team_Anatovision.git
cd Team_Anatovision
```

`deploy-hardening` is the final version. It has its own history: `Rag-Pipeline` holds a different project (a Next.js app), so do not merge the two.

Versions this was built and tested with: Python 3.12 (3.11 or newer should work), Node 20.19+ or 22+, Google Chrome (for the Playwright tests).

## 1. Front end only (no data, no key)

This is enough to see and work on every screen. The front end answers from built-in sample data ("mock mode").

```bash
cd frontend
npm install
npm run dev            # http://localhost:5173
```

Sign in as `student1` or `inglis` (the instructor) with any password. Mock mode is the default; it is switched by `VITE_USE_MOCK` in `frontend/.env.local` (see `frontend/.env.example`).

## 2. Backend

From the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt     # the first run also downloads the local embedding model (BAAI/bge-small-en-v1.5, about 130 MB)

cp .env.example .env
```

Open `.env` and fill in `BULLSAI_API_KEY` and `BULLSAI_BASE_URL` (UB's BullsAI gateway: ask the owner for a key, one per person, never commit it). `BULLSAI_MODEL` is already set to `google/gemma-4-31B-it`. The other settings in `.env.example` have working defaults. No other provider key is needed.

## 3. The data

Nothing to do: `data/` comes with the clone. Check it is there:

```bash
ls data/processed/sections.jsonl data/processed/guide_chunks.jsonl data/index_versions/v1/chunks.jsonl
```

If `data/index` is not a link to `index_versions/v1` (a ZIP download on Windows can turn links into small text files), recreate it: `rm data/index && ln -s index_versions/v1 data/index` (Windows: delete the file `data\index` and run `mklink /D data\index index_versions\v1` in an administrator prompt, or copy the folder `index_versions\v1` to `data\index`).

## 4. Run the whole thing

Two terminals, both from the repository root unless stated.

```bash
# terminal 1: the API (http://localhost:8000, docs at /api/docs)
source .venv/bin/activate
uvicorn app_api.main:app --port 8000
```

On its first start with an empty install, the API prints generated demo passwords for `inglis` (instructor), `student1` and `student2` **once**. Copy them from that terminal. (To choose your own, set `DEMO_PROFESSOR_PASSWORD` and `DEMO_STUDENT_PASSWORD` before the first start.) The first start also warms the search index and takes about 10 seconds.

```bash
# terminal 2: the front end, talking to the real API
cd frontend
echo "VITE_USE_MOCK=false" > .env.local
npm run dev                  # http://localhost:5173 (the dev server forwards /api to port 8000)
```

Student accounts only see the lectures and guides granted to them. Sign in as `inglis` to grant access (Access screen), or see `docs/api_dev.md` for the sandbox script that runs the API on throw-away accounts.

The older Streamlit app still runs too: `streamlit run app/main.py` (see `README.md`).

## 5. Tests

```bash
# backend (from the repository root; about 2 minutes)
python -m pytest -q

# front end (from frontend/)
npm run build            # type-check and production build
npm run test:unit        # voice-input logic, node's built-in test runner
npm run test:e2e         # Playwright in mock mode; needs Google Chrome installed, starts its own dev server on port 5174
```

The backend tests use temporary copies for everything they write; they never change your `data/` files, and they need no BullsAI key and no network (last full run: 1,741 passed, 9 skipped). Tests that read the real notes and index use the files in `data/`. The front-end tests do not need it.

## Things that are easy to get wrong

- Do not commit `.env` or any student/runtime file under `data/` (accounts, chats, quizzes, sessions, logs, caches). `.gitignore` blocks them; only use `git add -f` for course data, never for those.
- Streamlit and the API read the same `data/` files; do not run two copies against one `data/` folder while testing something that writes.
- The Vite dev server does not pick up `.env.local` changes until you restart it.
