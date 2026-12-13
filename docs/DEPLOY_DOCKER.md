# Putting AnatoVision on the shared Docker droplet (click by click)

Written for a first deployment. Every command is typed in the Terminal on **your Mac**, in the repository folder, unless it says "on the droplet". Nothing here needs to be installed on the droplet except what the instructor already has (Docker, nginx, certbot).

> ## 🛑 NEVER ON THE SHARED DROPLET
> The droplet runs **another team's live app** (inglis.gansonstreet.com). Nothing below may touch it. Never run:
> - `docker system prune`, `docker image prune -a`, `docker volume prune`, `docker network prune`, or any `prune` at all (they delete things that belong to the other app);
> - `docker rm -f`, `docker stop`, `docker restart`, `docker kill` on any container whose name does **not** start with `anatovision`;
> - `docker compose down` (or any compose command) **outside this folder**, or without `-p anatovision`; never `down -v`; never `docker volume rm` / `docker network rm`;
> - edits to **another site's** nginx file (the only nginx block we may change is the existing one for `drstuart.gansonstreet.com`, and only with the instructor's OK, Part 7A), or `nginx` restarts: always `sudo nginx -t` first and `sudo systemctl **reload**` only if it says "test is successful" and prints no "conflicting server name" warning;
> - anything that opens or changes ports 80 or 443 directly (the host nginx owns them): we only ever publish `127.0.0.1:18082`.
>
> **Before EVERY command:** look at `docker context show`. The helper `dc` in Part 2 prints it for you and always adds `-p anatovision`. If you are not sure what a command will touch, stop and ask.

**How it fits together.** The droplet (4 vCPU / 32 GB, Ubuntu 24.04) is shared. There are **two setups**, and this guide works with both:
- **Tonight (host nginx):** the droplet still runs the old setup: an nginx installed on the host, proxying to apps on `127.0.0.1` ports. Our frontend container publishes **one** port, on the loopback address only (`127.0.0.1:18082`), and the existing host-nginx block for `drstuart.gansonstreet.com` is changed to forward to it (Part 7A).
- **Later (Docker nginx cutover):** one nginx container owns 80/443 and reaches apps over a Docker network called `web`. At that point the single `ports:` line in `docker-compose.yml` is deleted and the instructor's nginx uses the alias `anatovision-frontend:8080` (Part 7B). Our compose file already joins `web` with that alias.

```
tonight:   browser --https--> host nginx (80/443) --> 127.0.0.1:18082 --> anatovision-frontend (nginx + the page) --> anatovision-backend:8000 --> BullsAI (outbound)
later:     browser --https--> instructor's nginx container (80/443) --web network--> anatovision-frontend:8080 --> anatovision-backend:8000
named volume anatovision_data  ->  /data inside backend and backup   (index, parsed notes, guide pictures, accounts, chats, backups)
```
Resource caps (the other app must not feel us): backend 2 CPUs and 4 GB, frontend 0.5 CPU and 256 MB, backup 0.25 CPU and 256 MB. Every name we create starts with `anatovision` (project, containers, volume).

Files: `docker-compose.yml`, `deploy/docker/` (Dockerfiles, nginx configs, `env.production.template`, `load_data.sh`, `preflight_droplet.sh`, `host_nginx_drstuart.conf`, `nginx_server_block.conf`, `tools/`), `requirements.linux.lock`. Measured behaviour: `docs/BENCHMARK_DOCKER.md`. Older ways to deploy: `docs/DEPLOY.md` (its environment-variable table applies here too).

## Part 0. What you need (and what is already known)
Known: droplet 4 vCPU / 32 GB, Ubuntu 24.04, shared; our host name will be **drstuart.gansonstreet.com** (it already resolves to the droplet; **pending the instructor's confirmation**: do not change nginx until they confirm); the host nginx is 1.24.
Ask or get:
1. **SSH access** to the droplet as a user who may run `docker` (member of the `docker` group) and may use `sudo` for nginx and certbot (or someone who can run those two steps for you).
2. **The instructor's OK** for the host name and for changing the `location` part of the **existing** nginx block for `drstuart.gansonstreet.com` (Part 7A).
3. **From UBIT (BullsAI):** the gateway URL, the key, the allowed number of requests **in flight** for the key, and whether the gateway only accepts connections from certain addresses (then UBIT needs the droplet's public IP, shown on the droplet's page at digitalocean.com).

## Part 1. Install the Docker command on your Mac (once)
You only need the Docker *command* and the Compose plugin to drive the droplet; no Docker Desktop and no virtual machine for that.
```
brew install docker docker-compose
mkdir -p ~/.docker/cli-plugins && ln -sfn $(brew --prefix)/opt/docker-compose/bin/docker-compose ~/.docker/cli-plugins/docker-compose
docker --version && docker compose version
```
(If you already have Docker Desktop, skip this.)

## Part 2. Point your Docker command at the droplet, and look before you touch (a "docker context")
1. Check you can log in:  `ssh YOURUSER@DROPLET_IP "docker ps --format '{{.Names}}'"`  (it lists the other app's containers: names only, do not touch them).
2. Create the context (a saved name for "the Docker on that machine"):
```
docker context create droplet --docker "host=ssh://YOURUSER@DROPLET_IP"
docker context use droplet
docker context show          # must print: droplet
```
3. **The read-only pre-flight** (changes nothing; prints Docker and Compose versions, container names, free memory and disk, listening ports, whether port 18082 is free, whether the network `web` exists, `nginx -t` with any "conflicting server name" warning, the existing nginx block for `drstuart`, whether a certificate covers it):
```
ssh YOURUSER@DROPLET_IP 'bash -s' < deploy/docker/preflight_droplet.sh
```
Read it. If it says port 18082 is IN USE, pick another number and use it everywhere below as `ANATOVISION_HOST_PORT` (and in the snippet's `proxy_pass` line). Check it yourself too: `ssh YOURUSER@DROPLET_IP "sudo ss -tlnp | grep 18082"` must print **nothing**.
4. **The helper for every compose command.** Put this in your Terminal session (or in `~/.zshrc`). It prints the context each time and always uses the project name `anatovision` and our settings file:
```
dc() { echo "[docker context: $(docker context show)]"; docker compose -p anatovision --env-file .env.production "$@"; }
```
Everything below that says `dc ...` is a compose command run with it, from the repository folder. Read the `[docker context: ...]` line before you press Enter on anything that changes things: it must say `droplet` (not `default`, not something else).
5. **The `web` network.** `docker-compose.yml` joins an existing network called `web` (the later Docker-nginx setup uses it). The pre-flight says whether it exists. **Only if it is MISSING**: `docker network create web`. If it exists, do nothing. Never remove it (other apps may use it).

> With a remote context the images are **built on the droplet**, volumes live on the droplet, and the settings file is read on **your Mac** and sent to the droplet when a container is created. Nothing is bind-mounted from a folder, because `./folder` would mean a folder on the droplet.

## Part 3. The settings file (the only place a secret goes)
```
cp deploy/docker/env.production.template .env.production
chmod 600 .env.production
```
Open `.env.production` in an editor and fill in the three lines marked FILL IN: `BULLSAI_API_KEY`, `BULLSAI_BASE_URL`, and `BULLSAI_ALLOWED_HOSTS` (the host name of the URL, nothing else: `gateway.example.edu`). `ANATOVISION_HOST_PORT=18082` is the loopback port of Part 2; change it only if the pre-flight said 18082 is taken. `GATEWAY_MAX_INFLIGHT=8` and `ASK_MAX_CONCURRENT=8` are the safe starting numbers; raise **both to the same number** only after UBIT tells you the key's in-flight limit, and never above it.
`.env.production` is git-ignored. Never paste it into a chat or an email. If a key leaks, ask UBIT for a new one.

## Part 4. Build the images (on the droplet; the first time takes several minutes)
```
dc build
docker images | grep anatovision
```
If you are updating an existing install, first keep the old images for a rollback (Part 10). The build installs the exact Python packages (`requirements.linux.lock`, CPU-only torch), downloads the small search model **into the image** (so a running container never downloads anything), and builds the web page. No data, no `.env`, no tests are in the images. Building uses the droplet's CPU for a while; do it outside class time.

## Part 5. Put the data in the volume
The app needs the search index, the parsed notes, the guide pictures and the fact-check report. They are in `data/` in git (see `data/README.md`) but **not in the images**. About **308 MB** in total (`deploy/docker/load_data.sh --dry-run` shows the list). The original Word and PowerPoint files are **not** needed to run.
1. See what will be sent (nothing is copied): `deploy/docker/load_data.sh --dry-run`
2. Make sure our app is not running: `dc stop backend backup` (on the very first install there is nothing to stop). This stops **only** our two containers.
3. Send it: `deploy/docker/load_data.sh`   (it prints the Docker context and asks `y`). It streams the files through `docker run --rm -i -v anatovision_data:/data alpine tar x`, sets the owner, and then **compares a SHA-256 of every file here against the volume on the droplet**. The last line must say `VERIFIED`. (It creates only the volume `anatovision_data` and a short-lived `alpine` container.)
4. Later, to change only the notes after a revision: build the new index on the Mac, stop our backend, and run the script again. It will not replace `guide_annotations.db` (the instructor's marks) unless you add `--overwrite-marks`.

The Mac's own accounts, chats, quizzes and demo logins are **not** copied: production starts with a fresh, empty set and refuses to start with the demo accounts.

## Part 6. Start it
```
dc up -d
dc ps
```
`dc ps` should show `anatovision-backend`, `anatovision-frontend` and `anatovision-backup`, all `Up`, the first two `healthy` after about a minute (the backend loads the search index and the model first). Look at the log: `dc logs --tail 40 backend`. A line `startup_config` means the settings passed. If the app refuses to start, the log names the setting (never its value).

**Create the first professor** (once; nothing is written to a file, the password is typed and not shown):
```
dc exec -it backend python tools/bootstrap_professor.py inglis
```
**Check the path to BullsAI** (no model request, no cost):
```
dc exec backend python tools/check_bullsai.py
```
It tests DNS, the TCP connection and TLS and, if something fails, prints **WHAT TO TELL UBIT** in plain sentences. When those pass, `... check_bullsai.py --request` sends ONE tiny real request to prove the key works.

**Check the whole stack** from inside:
```
dc exec backend python tools/smoke_test.py
```
(add `--real-ask` to also sign in as a test student and ask one real question: about 3 gateway requests). It must end with `N of N checks passed`.

**Check it from the droplet's own loopback** (the same door the host nginx will use): `ssh YOURUSER@DROPLET_IP "curl -s http://127.0.0.1:18082/api/health"` prints `{"status":"ok"}`.

## Part 7. Connect it to the internet
### 7A. Tonight: the host nginx (only after the instructor confirms the host name)
**Important fact:** the host nginx **already has** a server block for `drstuart.gansonstreet.com` (today it answers `302` from `/` to `/ask_inglis_professor/` and then `502`), with a TLS certificate. A **second** block with the same `server_name` does **not** fail: `nginx -t` only prints a warning ("conflicting server name ... ignored"), the old block wins, and our site would silently not be served. So we **do not add a file**. With the instructor's OK we change the `location` part of that **existing** block and keep its `listen 443` and certificate lines. `deploy/docker/host_nginx_drstuart.conf` is a reference snippet (the `location /` to paste), not a file to install; its header repeats these steps.
0. **Pre-flight** (read-only; ran in Part 2). Its nginx section prints any "conflicting server name" warning, the files that mention `drstuart`, the existing block and whether a certificate covers the name.
1. **Find and show the existing block** (read-only). Show the output to the instructor:
```
sudo grep -rln drstuart /etc/nginx/
sudo nginx -T 2>/dev/null | grep -n "server_name.*drstuart"
```
Open the file the first command lists (if it is a link in `sites-enabled`, edit the real file: `readlink -f` on the link shows it). Note its `listen` lines, `ssl_certificate` lines and every `location`, `return` and `rewrite`.
2. **Port free?** `sudo ss -tlnp | grep 18082` prints nothing (else choose another number and change both the snippet's `proxy_pass` and `ANATOVISION_HOST_PORT`).
3. **Back up** (a copy outside `/etc/nginx`; nothing changes): `sudo cp -a /etc/nginx /root/nginx-backup-$(date +%Y%m%d-%H%M%S)`
4. **Only with the instructor's OK, edit THAT existing block** (no other file, no other server block):
   - remove the `/` to `/ask_inglis_professor/` redirect (the `return 302` or `rewrite` line) and the `location` blocks for `/ask_inglis_professor`;
   - make `location /` the one in `deploy/docker/host_nginx_drstuart.conf` (proxy to `127.0.0.1:18082`, the three `proxy_set_header` lines for address and scheme, buffering off, 300 s timeouts) and add `client_max_body_size 64m;` inside the server block once;
   - **keep** the existing `listen 443 ssl` lines, the `ssl_certificate` and `ssl_certificate_key` lines and any http-to-https redirect.
5. **Test. Both must be true, otherwise stop and roll back:**
```
sudo nginx -t 2>&1 | tee /tmp/nginx-test.txt      # the last line must say: test is successful
grep -i "conflicting server name" /tmp/nginx-test.txt      # must print NOTHING
```
6. **Reload, never restart** (only if step 5 passed): `sudo systemctl reload nginx`
7. Check it answers: `curl -sk --resolve drstuart.gansonstreet.com:443:127.0.0.1 https://drstuart.gansonstreet.com/api/health` prints `{"status":"ok"}`.
8. **Certificate: skip certbot** unless the existing one does not cover the name. Check with `sudo certbot certificates` (look for `drstuart.gansonstreet.com` under "Domains" and a future expiry; the pre-flight also reports this). Only if it is missing, ask the instructor first (`sudo certbot --nginx -d drstuart.gansonstreet.com --dry-run` changes nothing).
9. Open `https://drstuart.gansonstreet.com` and sign in as the professor.

**Rollback (the other site is not affected):** put back the one file you edited from the step-3 backup (same path under the backup folder), then test and reload:
```
sudo cp -a /root/nginx-backup-<folder from step 3>/<path inside /etc/nginx> /etc/nginx/<path inside /etc/nginx>
sudo nginx -t && sudo systemctl reload nginx
```
If `nginx -t` fails and you cannot see why, restore the whole backup (command in the snippet file's header). To take our page off the air without touching nginx: `docker stop anatovision-frontend` (the page then answers 502 for our name only).

### 7B. Later: the Docker nginx cutover (the instructor)
1. Make sure the network `web` exists (Part 2, step 5) and the instructor's nginx container is on it (`docker network inspect web` lists our two containers and theirs).
2. Delete the one `ports:` block of the `frontend` service in `docker-compose.yml`, then `dc up -d` (this recreates only our frontend; it no longer listens on the loopback).
3. Send the instructor `deploy/docker/nginx_server_block.conf` (replace HOSTNAME with `drstuart.gansonstreet.com`); they add it, run `nginx -t` and reload, and run `certbot --nginx -d drstuart.gansonstreet.com`.
4. The `drstuart.gansonstreet.com` block in the host nginx (edited in 7A) must stop serving the name, otherwise the name is served in two places: the instructor moves the name to the Docker nginx and removes or restores that block (the backup of 7A step 3 holds the original), then runs `nginx -t` (no "conflicting server name" warning) and reloads.
5. If the page says "The server is starting or restarting", wait a minute. A 502 or 504 from their nginx means it cannot reach `anatovision-frontend:8080`: check step 1.

## Part 8. Add the students and day-to-day commands
- **Class list** (CSV with `username,name,lectures`, up to 300 rows per file; the template is `frontend/public/students-template.csv`): in the web page, Admin > Students > Import, or from the Terminal:
```
dc exec -T backend python tools/roster_import.py --check < class.csv                 # preview only
dc exec -T backend python tools/roster_import.py < class.csv > passwords.csv         # creates the accounts
```
  `passwords.csv` holds one temporary password per student: keep it private, hand each student theirs, then delete the file (`rm -P passwords.csv`). Each student must choose a new password at the first sign-in.
- **Logs**: `dc logs --tail 100 -f backend`. Request lines hold the route, status and time; never a question, an answer, a password or a cookie.
- **Backups**: the `backup` container copies every database nightly (about 3 AM US Eastern in summer) into the volume, keeping 14. List: `dc exec backup ls /data/backups`. A copy right now: `dc exec backup python /app/tools/backup_loop.py --once`. Copy the newest one to your Mac now and then: `mkdir -p ~/anatovision_backups && docker run --rm -v anatovision_data:/data:ro alpine tar -cf - -C /data/backups . | tar -xf - -C ~/anatovision_backups/`.
- **Restart / stop (ours only)**: `dc restart backend`; `dc stop`. A restart waits for questions in flight (up to 40 s). Data is in the volume and survives restarts, rebuilds and reboots.
- **Disk**: `df -h /var/lib/docker` on the droplet and `docker system df` (read-only). Do **not** prune anything on this machine.

## Part 9. Prove that nothing of ours is open to the world (once, and after every change)
On the droplet:
```
sudo ss -tlnp
```
What you must see for us:
- **`127.0.0.1:18082`** (or your chosen port): the frontend, **loopback only**, shown as `docker-proxy`. It must **not** appear as `0.0.0.0:18082`, `*:18082` or `[::]:18082`.
- nothing for port 8000 (the backend publishes nothing), and no other new port.
- Port **22** (sshd) and **80/443** (the host nginx) are the old setup's, not ours.
Also: `docker ps --format '{{.Names}}  {{.Ports}}'`: only `anatovision-frontend` shows an arrow, and it starts with `127.0.0.1:`; the backend and backup show no arrow (a bare `8000/tcp` is only a note inside the container network).
From outside (your Mac, not the droplet): `curl -m 5 http://DROPLET_IP:18082/` and `curl -m 5 http://DROPLET_IP:8000/api/health` must both fail (refused or timeout).

## Part 10. Updating, and going back (rollback)
**Update the app (new code):**
1. On your Mac: `git pull` (or switch to the release branch). Run the tests: `.venv/bin/python -m pytest -q`.
2. Keep the old images (names start with `anatovision`): `docker tag anatovision-backend:latest anatovision-backend:previous && docker tag anatovision-frontend:latest anatovision-frontend:previous`.
3. `dc build && dc up -d` (about a minute with the app down while the backend restarts; build outside class time).
4. `dc exec backend python tools/smoke_test.py`.

**Roll back the code (same data):**
```
docker tag anatovision-backend:previous anatovision-backend:latest
docker tag anatovision-frontend:previous anatovision-frontend:latest
dc up -d --no-build --force-recreate
```
**Roll back data** (a database damaged by a bad day; this loses everything written after that backup): stop our app, put one database back, start:
```
dc stop backend backup
dc exec backup ls /data/backups                                   # (start it first with: dc start backup) choose a folder, for example 20261201-070000
docker run --rm -v anatovision_data:/data alpine sh -c 'cp /data/backups/20261201-070000/app_state.db /data/app_state.db && rm -f /data/app_state.db-wal /data/app_state.db-shm && chown 10001:10001 /data/app_state.db'
dc start backend backup
```
(Other databases the same way; the notes manager keeps its own copy of the index before every publish under `/data/archive/notes_swaps/`.)

**Take the site off the air at once** without touching data: `dc stop frontend` (the host nginx then answers 502 for our name only; the other site is unaffected).

## Class-day checklist
**The day before**
- [ ] `docker context show` says `droplet`; `dc ps`: three containers Up, backend and frontend healthy.
- [ ] `dc exec backend python tools/check_bullsai.py --request` passes (one real request).
- [ ] `dc exec backend python tools/smoke_test.py --real-ask` passes with a test student account.
- [ ] `GATEWAY_MAX_INFLIGHT` and `ASK_MAX_CONCURRENT` in `.env.production` equal the in-flight limit UBIT gave (or are 8 if you have no answer). Raised? Run `dc up -d` and the smoke test again.
- [ ] The class list is imported and every student has their temporary password.
- [ ] A fresh backup exists (newest folder in `/data/backups` is from last night) and a copy is on your Mac.
- [ ] `sudo ss -tlnp`: only `127.0.0.1:18082` is new (Part 9). `df -h` has at least 5 GB free; `free -h` shows plenty available for the other app too.
- [ ] The professor can sign in at `https://drstuart.gansonstreet.com` and open Admin > Review and one Guide with pictures.
**Class start**
- [ ] `dc logs -f --tail 20 backend` open in a window. Many lines with status 503 `busy` at the start mean the in-flight limit is lower than the class needs: students see "try again in a few seconds", nothing breaks. Do not raise the number above UBIT's limit.
- [ ] Tell students: if an answer says busy, wait ten seconds and press Try again.
**After class**
- [ ] `dc ps` still healthy; `docker stats --no-stream anatovision-backend anatovision-frontend` memory well under the caps (4 GB, 256 MB).
- [ ] Next morning: the nightly backup folder is there.
