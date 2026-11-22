# Putting AnatoVision on the shared Docker droplet (click by click)

Written for a first deployment. Every command is typed in the Terminal on **your Mac**, in the repository folder, unless it says "on the droplet". Nothing here needs to be installed on the droplet except what the instructor already has (Docker, nginx, certbot).

**How it fits together.** The droplet is shared. The instructor runs ONE nginx container that owns ports 80 and 443 and sends each host name to the right app over a Docker network called `web`. We add three containers that join that network and publish **no ports**:

```
browser --https--> instructor's nginx (80/443) --web network--> anatovision-frontend:8080 (nginx + the page) --> anatovision-backend:8000 (the app)
                                                                                                         \--> BullsAI gateway (outbound)
named volume anatovision_data  ->  /data inside backend and backup   (index, parsed notes, guide pictures, accounts, chats, backups)
```

Files: `docker-compose.yml`, `deploy/docker/` (Dockerfiles, nginx config, `env.production.template`, `load_data.sh`, `tools/`), `requirements.linux.lock`. Measured behaviour: `docs/BENCHMARK_DOCKER.md`. The other, older ways to deploy are in `docs/DEPLOY.md` (its environment-variable table applies here too).

## Part 0. What you need from the instructor (ask first)
1. **SSH access** to the droplet as a user who may run `docker` (a member of the `docker` group). Your public key added to that user.
2. **A host name** for the site (for example `anatovision.example.edu`) whose DNS record points at the droplet. Call it HOSTNAME below.
3. **Confirmation that the Docker network is called `web`** and that their nginx container is on it (`docker network ls` on the droplet shows it). If it has another name, change the two `web` entries at the bottom of `docker-compose.yml` (`name:`).
4. **Their agreement to add our server block** (`deploy/docker/nginx_server_block.conf`) and to run certbot for HOSTNAME (Part 7). Send them the file.
5. **How much memory the droplet has** and how much of it the other apps use. The backend is limited to 3 GB in `docker-compose.yml` (`mem_limit`); `docs/BENCHMARK_DOCKER.md` says what it really used.
6. **From UBIT (BullsAI):** the gateway URL, the key, the allowed number of requests **in flight** for the key, and whether the gateway only accepts connections from certain addresses (then UBIT needs the droplet's public IP: it is on the droplet's page at digitalocean.com, or ask the instructor).

## Part 1. Install the Docker command on your Mac (once)
You only need the Docker *command* and the Compose plugin to drive the droplet. You do not need Docker Desktop or any virtual machine for that.
```
brew install docker docker-compose
docker --version && docker compose version
```
(If you already have Docker Desktop, skip this.) Compose is found as a plugin: if `docker compose version` says "not a docker command", run `mkdir -p ~/.docker/cli-plugins && ln -sfn $(brew --prefix)/opt/docker-compose/bin/docker-compose ~/.docker/cli-plugins/docker-compose`.

## Part 2. Point your Docker command at the droplet (a "docker context")
1. Check you can log in:  `ssh YOURUSER@DROPLET_IP "docker ps"`  (it should list the instructor's containers).
2. Create the context (a saved name for "the Docker on that machine"):
```
docker context create droplet --docker "host=ssh://YOURUSER@DROPLET_IP"
docker context use droplet
```
3. Check it: `docker info | grep -E "Operating System|Architecture|Total Memory"`  should show the droplet (Linux, x86_64, its memory), and `docker network ls` should list `web`.
4. **From now on every `docker` and `docker compose` command in this guide runs on the droplet** (until you type `docker context use default`). To be sure what you are talking to: `docker context show`.

> With a remote context the images are **built on the droplet**, volumes live on the droplet, and `.env.production` is read on **your Mac** and sent to the droplet when a container is created. Nothing is bind-mounted from a folder, because `./folder` would mean a folder on the droplet.

## Part 3. The settings file (the only place a secret goes)
```
cp deploy/docker/env.production.template .env.production
chmod 600 .env.production
```
Open `.env.production` in an editor and fill in the three lines marked FILL IN: `BULLSAI_API_KEY`, `BULLSAI_BASE_URL`, and `BULLSAI_ALLOWED_HOSTS` (the host name of the URL, nothing else: `gateway.example.edu`). Leave the rest. `GATEWAY_MAX_INFLIGHT=8` and `ASK_MAX_CONCURRENT=8` are the safe starting numbers; raise **both to the same number** only after UBIT tells you the key's in-flight limit, and never above it.
`.env.production` is git-ignored. Never paste it into a chat or an email. If a key leaks, ask UBIT for a new one.

## Part 4. Build the images (on the droplet, about 10 to 20 minutes the first time)
```
docker compose build
docker images | grep anatovision
```
If you are updating an existing install, first keep the old images for a rollback (Part 10): `docker tag anatovision-backend:latest anatovision-backend:previous; docker tag anatovision-frontend:latest anatovision-frontend:previous`.
The build installs the exact Python packages (`requirements.linux.lock`, CPU-only torch), downloads the small search model **into the image** (so a running container never downloads anything), and builds the web page. No data, no `.env`, no tests are in the images.

## Part 5. Put the data in the volume
The app needs the search index, the parsed notes, the guide pictures and the fact-check report. They are **not in git and not in the images**. About **308 MB** in total (`deploy/docker/load_data.sh --dry-run` shows the list). The original Word and PowerPoint files are **not** needed to run.
1. See what will be sent (nothing is copied): `deploy/docker/load_data.sh --dry-run`
2. Make sure the app is not running: `docker compose stop backend backup` (on the very first install there is nothing to stop; the message "no such service" or "no container" is fine).
3. Send it: `deploy/docker/load_data.sh`   (answer `y`). It streams the files through `docker run --rm -i -v anatovision_data:/data alpine tar x`, sets the owner, and then **compares a SHA-256 of every file here against the volume on the droplet**. The last line must say `VERIFIED`.
4. Later, to change only the notes after a revision: build the new index on the Mac, stop the backend, and run the script again. It will not replace `guide_annotations.db` (the instructor's marks) unless you add `--overwrite-marks`.

The Mac's own accounts, chats, quizzes and demo logins are **not** copied: production starts with a fresh, empty set and refuses to start with the demo accounts.

## Part 6. Start it
```
docker compose up -d
docker compose ps
```
`docker compose ps` should show `anatovision-backend`, `anatovision-frontend` and `anatovision-backup`, all `Up`, the first two `healthy` after about a minute (the backend loads the search index and the model first). Look at the log: `docker compose logs --tail 40 backend`. A line `startup_config` means the settings passed. If the app refuses to start, the log names the setting (never its value).

**Create the first professor** (once; nothing is written to a file, the password is typed and not shown):
```
docker compose exec -it backend python tools/bootstrap_professor.py inglis
```

**Check the path to BullsAI** (no model request, no cost):
```
docker compose exec backend python tools/check_bullsai.py
```
It tests DNS, the TCP connection and TLS and, if something fails, prints **WHAT TO TELL UBIT** in plain sentences. When those pass, `... check_bullsai.py --request` sends ONE tiny real request to prove the key works.

**Check the whole stack** from inside:
```
docker compose exec backend python tools/smoke_test.py
```
(add `--real-ask` to also sign in as a test student and ask one real question: about 3 gateway requests). It must end with `N of N checks passed`.

## Part 7. Connect it to the internet (the instructor)
1. In DNS, HOSTNAME must point at the droplet (the instructor or the DNS owner does this).
2. Send the instructor `deploy/docker/nginx_server_block.conf`. They replace `HOSTNAME`, save it in their nginx's configuration folder, and reload: `docker exec <their nginx> nginx -t && docker exec <their nginx> nginx -s reload`.
3. The certificate: `certbot --nginx -d HOSTNAME` (or `--expand -d <existing names> -d HOSTNAME` if they keep one certificate for several sites). This adds the 443 part and the redirect.
4. Open `https://HOSTNAME` in a browser: the AnatoVision sign-in page. Sign in as the professor.
5. If the page says "The server is starting or restarting", wait a minute (the backend is still loading). If it is a 502 or 504 from the instructor's nginx, their block cannot reach `anatovision-frontend:8080`: `docker network inspect web` must list both our containers and their nginx.

## Part 8. Add the students and day-to-day commands
- **Class list** (CSV with `username,name,lectures`, up to 300 rows per file; the template is `frontend/public/students-template.csv`): in the web page, Admin > Students > Import, or from the Terminal:
```
docker compose exec -T backend python tools/roster_import.py --check < class.csv                 # preview only
docker compose exec -T backend python tools/roster_import.py < class.csv > passwords.csv         # creates the accounts
```
  `passwords.csv` holds one temporary password per student: keep it private, hand each student theirs, then delete the file (`rm -P passwords.csv`). Each student must choose a new password at the first sign-in.
- **Logs**: `docker compose logs --tail 100 -f backend`. Request lines hold the route, status and time; never a question, an answer, a password or a cookie.
- **Backups**: the `backup` container copies every database nightly (about 3 AM US Eastern in summer) into the volume, keeping 14. List: `docker compose exec backup ls /data/backups`. A copy right now: `docker compose exec backup python /app/tools/backup_loop.py --once`. Copy the newest one to your Mac now and then: `docker run --rm -v anatovision_data:/data:ro alpine tar -cf - -C /data/backups . | tar -xf - -C ~/anatovision_backups/` (create the folder first).
- **Restart / stop**: `docker compose restart backend`; `docker compose stop`. A restart waits for questions in flight (up to 40 s). Data is in the volume and survives `down`, rebuilds and reboots. **Never run `docker compose down -v` or `docker volume rm anatovision_data`: that deletes all accounts and chats.**
- **Disk**: `df -h /var/lib/docker` on the droplet and `docker system df`. Remove old build layers with `docker image prune` (not `docker system prune --volumes`).

## Part 9. Prove that no port is open to the world (do this once, and after every change)
On the droplet (the instructor runs it, or you in an SSH session):
```
sudo ss -tlnp
```
The **only** listening addresses that are not `127.0.0.x` or `::1` must be:
- port **22** (sshd),
- port **80** and **443** (the instructor's nginx, shown as `docker-proxy` or `nginx`).

It is **wrong** if you see 8000, 8080, 8088, 5173 or any other port for AnatoVision. Then look for a `ports:` line in the compose file you ran (`docker compose config | grep -n -A2 ports` prints nothing for the real file) and check you did not run `docker-compose.localtest.yml`. Also: `docker ps --format '{{.Names}}  {{.Ports}}'`: our three containers must show no `0.0.0.0:...->` arrow (a bare `8000/tcp` or `8080/tcp` is fine: that is only a note inside the container network).
From outside: `curl -m 5 http://DROPLET_IP:8000/api/health` and `...:8080/` must fail (connection refused or timeout).

## Part 10. Updating, and going back (rollback)
**Update the app (new code):**
1. On your Mac: `git pull` (or switch to the release branch). Run the tests: `.venv/bin/python -m pytest -q`.
2. Keep the old images: `docker tag anatovision-backend:latest anatovision-backend:previous && docker tag anatovision-frontend:latest anatovision-frontend:previous`.
3. `docker compose build && docker compose up -d` (about a minute of downtime while the backend restarts).
4. `docker compose exec backend python tools/smoke_test.py`.

**Roll back the code (same data):**
```
docker tag anatovision-backend:previous anatovision-backend:latest
docker tag anatovision-frontend:previous anatovision-frontend:latest
docker compose up -d --no-build --force-recreate
```
**Roll back data** (a database damaged by a bad day; this loses everything written after that backup): stop the app, put one database back, start:
```
docker compose stop backend
docker compose exec backup ls /data/backups                                   # choose a folder, for example 20261201-070000
docker run --rm -v anatovision_data:/data alpine sh -c 'cp /data/backups/20261201-070000/app_state.db /data/app_state.db && rm -f /data/app_state.db-wal /data/app_state.db-shm && chown 10001:10001 /data/app_state.db'
docker compose start backend
```
(Other databases the same way; the notes manager keeps its own copy of the index before every publish under `/data/archive/notes_swaps/`.)

**Take the site off the air at once** without touching data: `docker compose stop frontend` (the instructor's nginx then answers 502 for our name only).

## Class-day checklist
**The day before**
- [ ] `docker context show` says `droplet`; `docker compose ps`: three containers Up, backend and frontend healthy.
- [ ] `docker compose exec backend python tools/check_bullsai.py --request` passes (one real request).
- [ ] `docker compose exec backend python tools/smoke_test.py --real-ask` passes with a test student account.
- [ ] `GATEWAY_MAX_INFLIGHT` and `ASK_MAX_CONCURRENT` in `.env.production` equal the in-flight limit UBIT gave (or are 8 if you have no answer). Raised? Run `docker compose up -d` and the smoke test again.
- [ ] The class list is imported and every student has their temporary password.
- [ ] A fresh backup exists (`ls /data/backups` newest folder is from last night) and a copy is on your Mac.
- [ ] `sudo ss -tlnp` shows only 22, 80, 443 (Part 9). `df -h` has at least 5 GB free.
- [ ] The professor can sign in at `https://HOSTNAME` and open Admin > Review and one Guide with pictures.
**Class start**
- [ ] `docker compose logs -f --tail 20 backend` open in a window. Many lines with status 503 `busy` at the start mean the in-flight limit is lower than the class needs: students see "try again in a few seconds", nothing breaks. Do not raise the number above UBIT's limit.
- [ ] Tell students: if an answer says busy, wait ten seconds and press Try again.
**After class**
- [ ] `docker compose ps` still healthy; `docker stats --no-stream` memory well under 3 GB.
- [ ] Next morning: the nightly backup folder is there.
