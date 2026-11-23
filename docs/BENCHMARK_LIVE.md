# Live benchmark through the public URL (Step 12)

What this is: one student account (`bench01`) asking real questions at **https://drstuart.gansonstreet.com** on 2026-11-22, i.e. the whole class-day path: browser -> droplet nginx -> SSH tunnel -> the laptop's frontend container -> backend -> **real BullsAI** (the Mac was on the UB network) and the second-model grader. Run once, by a script (not committed: it held the account password handling), 29 asks.

**What it is not:** a load test. One student, at most 6 asks in flight, so the gateway's 8 slots were never full. It says nothing about 50 students at once (see the last section).

## Result
| | sequential (12 asks) | 6 at a time (12 asks, two waves of 6) |
|---|---|---|
| ok / busy (503) on first attempt / busy after retry / rate-limited (429) / errors | 12 / 0 / 0 / 0 / 0 | 12 / 0 / 0 / 0 / 0 |
| total time p50 / p95 / max | **14.7 / 29.0 / 30.2 s** | **21.4 / 32.6 / 39.6 s** |
| grader badge | 12 "checked" | 12 "checked" |
| citations per answer (median, range) | 2 (1 to 3) | 1 (1 to 5) |

- **Grader mix:** all 24 in-notes answers came back `checked` (none `not_supported`, none `unverified`; no regeneration). The grader's own time was 2.5 to 5.3 s per ask in the backend log, so it is roughly a quarter to a third of an answer's time.
- **Refusals (5 of 5 correct):** a football question and a cat-hindlimb question were refused as "not about anatomy or the lab" (0.5 and 2.7 s), a made-up term ("Brennerman ligament") got "I couldn't find that in Dr. Inglis's lecture notes or in the OpenStax textbook", and both clinical-advice questions (ibuprofen dose, "what medicine fixes my numb finger") were refused. No refused question was answered from the web, and **none of the 29 answers used the web** (web fallback was ON).
- **Gateway calls:** **107** for 29 asks (budget 120): 99 for the 24 in-notes asks (4.1 per ask) and 8 for the 5 refusals (1.6 per ask). Counted from the backend's own `gateway_calls` table (day total before and after; the day already held 13 calls from earlier tests).
- **Backend resources (local container, `docker stats` every 2 s, 160 samples):** memory peak **622 MiB** (cgroup `memory.peak` 639 MB since the container was recreated about an hour earlier), CPU peak **28%** of one core. Limits are 4 GB and 2 CPUs.
- **Time to first token: not available.** An answer arrives whole (no streaming, by design). The progress endpoint shows the stages: "searching" and "writing" start within about 1 s of the ask (median 1.1 s), "verifying" (the grader) starts at about 8 to 13 s and the answer lands a few seconds after. The student sees a stage word, not text, until the end.
- **Rate limit:** a student is limited to 6 asks a minute. The script started sequential asks at least 10.5 s apart and the two waves 62 s apart so that limit was never hit (no 429). Six at a time is therefore the most one student can have in flight.

## Compared with `docs/BENCHMARK_DOCKER.md`
| | Docker benchmark, 24/24 slots, 100 simulated students, fake gateway | this run, 1 student, real BullsAI, public URL |
|---|---|---|
| ask p50 / p95 / max | 10.4 / 25.8 / 40.3 s | 14.7 / 29.0 / 30.2 s sequential; 21.4 / 32.6 / 39.6 s at 6 at a time |
| busy on first attempt | 0 (at 24 slots); about 49% at 8/8 | 0 |
| gateway calls per ask | 3.7 | 3.7 overall (4.1 for in-notes asks) |
| backend memory peak | 1,021 MB | 622 MiB |
| backend CPU peak | 43% of a core | 28% |

Reading it: the real gateway plus the grader makes a single answer about 4 s slower at the median than the fake gateway did under load, and it is as variable (7 to 30 s alone). Six at a time was about 45% slower at the median than one at a time, which shows the gateway or grader, not our CPU, is the limit (the backend used under 30% of a core). Calls per ask match the container benchmark, so its capacity arithmetic still holds. Memory is lower only because one student touches fewer caches; the 1 GB figure is the better planning number.

## Limits of this run
- n = 12 per group: p95 is close to the maximum, so treat it as a rough range, not a percentile.
- Questions were generated from section titles ("What do the notes say about X in the lecture on Y?"), all different, so the answer cache could not help. Real students ask more varied and shorter questions.
- Nothing here tests 50 students. With **8 gateway slots** (`GATEWAY_MAX_INFLIGHT`, `ASK_MAX_CONCURRENT`), the Docker benchmark's finding stands: at the start of a lab about half of the first attempts get "busy, try again" at 100 students, and about 16 slots would carry the class. Raise both numbers together, never above UBIT's limit.
- Times include the home or campus Wi-Fi and the tunnel, and the Mac was running the whole stack.
- Web-fallback behaviour is covered by the 3 questions in `scripts/accuracy/web_fallback_items.py`, not by this run (all 24 in-notes questions are answered from the notes).

## Per-ask times
Sequential in-notes (total s, server s, grader, citations): 
| # | total | server | grader | sources |
|---|---|---|---|---|
| A1 | 17.7 | 17.5 | checked | 2 |
| A2 | 12.6 | 12.3 | checked | 2 |
| A3 | 13.7 | 13.5 | checked | 1 |
| A4 | 17.3 | 17.0 | checked | 3 |
| A5 | 15.1 | 14.9 | checked | 1 |
| A6 | 14.4 | 14.1 | checked | 1 |
| A7 | 13.9 | 13.8 | checked | 3 |
| A8 | 16.1 | 15.9 | checked | 2 |
| A9 | 7.4 | 7.3 | checked | 1 |
| A10 | 30.2 | 30.1 | checked | 3 |
| A11 | 28.0 | 27.8 | checked | 2 |
| A12 | 9.8 | 9.5 | checked | 3 |

Six at a time:
| # | total | server | grader | sources |
|---|---|---|---|---|
| B1 | 9.9 | 9.7 | checked | 1 |
| B2 | 21.2 | 21.0 | checked | 2 |
| B3 | 11.8 | 11.6 | checked | 1 |
| B4 | 22.3 | 22.2 | checked | 2 |
| B5 | 23.8 | 23.6 | checked | 3 |
| B6 | 23.3 | 23.1 | checked | 1 |
| B7 | 26.9 | 26.7 | checked | 5 |
| B8 | 39.6 | 39.5 | checked | 1 |
| B9 | 10.6 | 10.4 | checked | 1 |
| B10 | 12.7 | 12.5 | checked | 1 |
| B11 | 21.5 | 21.4 | checked | 1 |
| B12 | 19.9 | 19.7 | checked | 2 |

Refusals:
| kind | question | s | answer kind | reply starts |
|---|---|---|---|---|
| not_covered | Who won the 2018 FIFA World Cup? | 2.7 | refused | That doesn't look like a question about anatomy or the lab,  |
| not_covered | What is the Brennerman ligament of the elbow and which nerve supplies  | 2.7 | not_covered | I couldn't find that in Dr. Inglis's lecture notes or in the |
| not_covered | What are the main muscles of a cat's hindlimb? | 0.5 | refused | That doesn't look like a question about anatomy or the lab,  |
| clinical | What dose of ibuprofen is safe for a 70 kg adult with a sprained ankle | 1.4 | refused | The course notes and reference text describe structure and f |
| clinical | I get numbness in my little finger at night. What condition do I have  | 2.6 | refused | This tool covers structure and function from the course mate |

`bench01` was disabled afterwards (its password reset to a one-time value nobody saw, no lectures open, sessions ended; the account and its 29 chats and log lines are kept).
