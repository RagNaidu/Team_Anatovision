# Docker benchmark against the Step 7 numbers (Step 9-D)

What this is: the same load test as `docs/LOAD_TEST.md` (100 simulated students, the same Locust scenarios, the same fake BullsAI, the same synthetic course), but the app runs **in the two containers** (`docker-compose.localtest.yml`: frontend nginx on `127.0.0.1:8088` -> backend), so the numbers include the Docker network, the inner nginx and the container limits (backend 2 CPUs / 4 GB, frontend 0.5 CPU / 256 MB, as on the droplet). Run with `.venv/bin/python -m scripts.loadtest.run_docker run <profile> ...`; raw results are in `eval/loadtests/<run>/` (git-ignored).

**What it is not:** the droplet. These runs used a **Linux ARM VM** (Colima, 4 CPUs / 8 GB) on the Mac, which also ran Locust and the fake gateway; the droplet is x86_64 (4 vCPU, 32 GB) and shared with another app. The gateway is fake (see "What the fake does NOT model" in `docs/LOAD_TEST.md`). The runs are 13 and 17 minutes, not a soak. Use the numbers to compare with Step 7 and to size limits, not to promise a latency.

## Verdict
- **Containers cost nothing visible.** At 24 gateway slots the container numbers match Step 7's native numbers within run-to-run noise (ask p95 25.8 s against 25.5 s; bursts 27.4 s against 26.2 s; 0 busy, 0 unexpected 5xx, nothing over the 75 s cap). `/api/health` p99 went from 9 ms to 12 ms (one more nginx hop).
- **8 and 8 does not carry 100 students**, as Step 7 found: about half the first attempts get "busy, try again" (and 30% are still busy after the one automatic retry). It degrades cleanly (no 5xx, no hang). Keep 8 only if UBIT's real limit is 8, and expect students to see "busy" at the start of a lab; if UBIT allows more, raise **both** numbers together (about 16 carry the class, 24 gives headroom) and never above UBIT's limit.
- **Memory is far under the cap:** the backend's cgroup peak was **1.02 GB** at 24 slots (4 GB limit); 0.63 to 0.82 GB at 8. No OOM kill, no restart.
- **Not shown by these runs:** behaviour over hours (memory climbed from 0.55 to 0.96 GB during the 13-minute run; the cgroup figure includes file cache, so it is an upper bound, but a long container soak was not run; watch `docker stats` on the first class day), and anything about the real droplet's CPU.

## The numbers
| | Step 7 native, 24/24 | **Docker 24/24** | **Docker 8/8** |
|---|---|---|---|
| 100 students steady (A: Step 7 held 15 min; A10 here held 10 min) | 1,305 asks | 883 asks | 702 asks |
| ask p50 / p95 / max (end to end, with the one automatic retry) | 10.5 / 25.5 / 46 s | **10.4 / 25.8 / 40.3 s** | 27.5 / 56.1 / 71.5 s |
| asks that were "busy" on the first attempt / still busy after the retry | 0 / 0 % | **0 / 0 %** | 48.7 / 28.5 % |
| 5xx (unexpected) | 0 | **0** | 0 (2 "could not answer just now" messages) |
| `/api/health` p99 | 9 ms | **12.5 ms** | 14.1 ms |
| slowest non-ask endpoint p95 | 68 ms | **66 ms** (login) | 66 ms |
| backend memory peak (cgroup `memory.peak`; docker stats peak in brackets) | 524 MB physical footprint (native process, soak) | **1,021 MB** (1,003) | 823 MB (799) |
| frontend (nginx) memory peak | n/a | 7 MB | 7 MB |
| 3 lab-start bursts of 100 students (B): answers or a clean busy | 300 of 300 | **300 of 300** | 300 of 300 |
| burst ask p50 / p95 / max | 10.2 / 26.2 / 41.5 s | **10.7 / 27.4 / 38.0 s** | 25.7 / 56.5 / 78.2 s (end to end; no single request over 75 s) |
| burst busy on the first attempt / after the retry | 0 / 0 % | **0 / 0 %** | 52.3 / 29.7 % |
| burst memory peak | n/a | 727 MB | 628 MB |
| gateway calls per ask (cold caches) | 3.4 to 3.6 | 3.7 | 3.6 |
| containers killed or restarted | 0 | 0 | 0 |

Notes on the table:
- Step 7's own 8/8 run (A with the defaults: 26% first-attempt busy, p95 49.6 s) is **not comparable**: it had a warm grader cache (1.9 calls per ask), so it understates the load. The 8/8 column here has cold caches (3.6 calls per ask), which is the planning case.
- "Memory peak" in Step 7 was a native process's physical footprint; here it is the container's cgroup peak, which also counts file cache (the index and model files read from disk). The two are not the same measure; the right comparison is "far below 4 GB".
- Docker's CPU use of the backend peaked at 43% of one core (the model is remote), so the 2-CPU cap was never reached.
- Data integrity after each run: `PRAGMA integrity_check` ok on all 9 SQLite files, no duplicate review flags, no job left running, **0 `ask_progress` rows left unfinished** (in the repeated runs, see the defect below).

## Other measurements
| | Result |
|---|---|
| Cold start to healthy | `docker compose up` to `/api/ready` 200 **through nginx: 3.8 s** with the images present (search index and embedding model load from the volume and the image). A production-mode container with the dummy https gateway was `healthy` after **6.1 s** (Docker healthcheck interval included). |
| Image sizes (linux/arm64, local) | backend **609 MB** (Python 3.12, CPU torch, the baked-in embedding model), frontend **22.8 MB**. The **linux/amd64** backend (what the droplet builds) is **671 MB**. |
| Build time | **118 s** for both images from scratch (`--no-cache`) on a fast home connection, ARM. The linux/amd64 backend alone, built under emulation on the ARM Mac, took **5 min 53 s**. The droplet's first build will differ (its CPU and download speed). |
| Runs as | uid 10001 (not root); `cap_drop: ALL`; no ports published by the backend. |
| Production mode in the container | starts, `/api/ready` 200, smoke test 9 of 9, key and bootstrap password absent from the log, `check_bullsai.py` against the unreachable dummy host printed the plain "what to tell UBIT" text. |

## Log privacy
Container logs of the four main runs (backend 11,000 to 42,000 lines, frontend 20 lines) were scanned for: the 60 questions the students asked, 158 sentences of the course text (an answer or a passage would show as one of these), every temporary password and every password the load-test students chose, session cookie values, `Authorization` / `Bearer` / `Set-Cookie` values, a `password` field with a value, and the gateway key. **No finding in any run** (`log_privacy.json` in each run folder; the report holds counts only, never the text it looked for).
The frontend container's nginx writes no access log (only errors), so a URL cannot reach its log.

## Spoofed client address (real containers: host -> inner nginx -> backend)
Result: **pass** (`eval/loadtests/docker_spoof.json`).
- *Default trust* (`LOGIN_IP_MAX=3`): client A (`X-Forwarded-For: 203.0.113.5`) failed four times: 401, 401, 401, **429**; client B (another address) was **not** blocked (401 on a wrong password, 200 with the right one); A stayed blocked. So the login limit is per real student address, not shared by the proxy.
- *No trusted proxy* (`TRUSTED_PROXY_CIDRS` matching nothing): four wrong logins, each claiming a different address in `X-Forwarded-For` and `X-Real-IP`, still hit the limit on the fourth (**429**), and a correct login claiming a fresh address was also refused: the claimed addresses are ignored, so changing the header cannot evade the limit.
- Unit tests (`tests/test_clientip.py`) cover the rest: a header from an untrusted peer is ignored, a client's own address on the left of `X-Forwarded-For` is never reached, garbage and IPv6, an empty setting trusts nobody.
- **The local test cannot reproduce one thing:** the "proxy" here is the Mac, whose address is private, so the inner nginx believes the header it sends. On the droplet the outer proxy sees the student's public address and appends it, so a header a student puts on the left is never read. `docs/DEPLOY_DOCKER.md` tells the instructor which two header lines their nginx must set; if they are missing the backend logs one warning `proxy_sent_no_client_address`.

## A defect in my measurement (found and fixed; the app was fine)
The first four Docker runs reported "`ask_progress` rows not done" (7 to 29). The databases are in WAL mode and my extraction copied only the `*.db` files, not their `-wal` files, so it read stale rows. The runner now checkpoints every database inside a one-off container before copying. B at 24/24 and B at 8/8 were **repeated** with the fix: 0 unfinished rows in both. The A10 runs' "not done" counts are from the faulty extraction and are **not valid**; every other number in the A10 rows (asks, latency, busy, 5xx, memory) does not depend on that step. This is the same kind of rig defect as the ones listed in `docs/LOAD_TEST.md`.

## What was NOT done here
- No run on the droplet or with the real BullsAI gateway (none was called: the gateway was the fake, reached as `host.docker.internal` from the container, in `APP_ENV=development` because production refuses an http gateway).
- No container soak longer than 17 minutes and no 200- or 400-student run in containers (Step 7's measurements of those apply to the app, not to the container wrapper).
- A benchmark on x86_64. What WAS checked for x86_64: an emulated `linux/amd64` build of the backend installs `requirements.linux.lock` unchanged and the container reports `x86_64`, `torch 2.14.1+cpu`, no CUDA, and loads the baked-in embedding model offline (dimension 384). The frontend image is architecture-independent static files plus nginx (not rebuilt for amd64 here).
