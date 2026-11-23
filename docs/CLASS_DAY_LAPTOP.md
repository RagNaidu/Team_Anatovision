# Class day on the laptop (BullsAI answers only on the UB network)
Students open https://drstuart.gansonstreet.com; the droplet's nginx sends them through an SSH tunnel to the stack on this Mac. Keep the Mac plugged in, awake, on UB Wi-Fi or the UB VPN.
1. Start Colima (once per boot): `colima start` (it needs about 8 GB; `colima status` says Running).
2. Start the stack, from the repo folder: `docker --context colima compose -p anatovision --env-file .env.production up -d`; wait until `docker --context colima ps` shows backend and frontend `healthy`.
3. Check BullsAI from here: `docker --context colima compose -p anatovision --env-file .env.production exec -T backend python tools/check_bullsai.py` (all [ok]; add `--request` for one tiny real call).
4. Start the tunnel in its own Terminal window and leave it open: `deploy/docker/tunnel_to_droplet.sh` (log line `tunnel is up`; it reconnects by itself; Ctrl+C stops it).
5. Check the public URL: `curl -s https://drstuart.gansonstreet.com/api/health` prints `{"status":"ok"}`; then sign in with a seat from ~/Desktop/anatovision_class_logins/.
6. Do not close the lid, switch networks, or stop Colima during class. If the tunnel drops it reconnects within about 2 minutes; students see a short "server is starting" page.
7. If the VPN or Wi-Fi drops: reconnect, then check step 3 and the tunnel log (step 4). If the laptop dies: students wait; nothing is lost, accounts and chats live in the Docker volume on the Mac.
8. After class: Ctrl+C the tunnel; `docker --context colima compose -p anatovision --env-file .env.production stop` (not `down -v`). Back up: the volume `anatovision_data` is the data.
9. Back to the droplet later (once UBIT allows its address 159.203.143.149): in the droplet's nginx block change `127.0.0.1:18083` to `127.0.0.1:18082` (deploy/docker/host_nginx_drstuart_tunnel.conf), `sudo nginx -t`, reload. Data made on the laptop does not move by itself.
10. Never run the laptop stack and the droplet stack against the same students at once: they have separate databases.

## If the tunnel never comes back ("tunnel could not start" in its log, public URL times out, but `curl http://127.0.0.1:18082/api/health` works here)
The Mac's side noticed the break and keeps retrying, but the droplet's sshd may still hold port 18083 for the dead session (nothing has told it the Mac is gone), so every new connection is refused (`ExitOnForwardFailure`). Check from the Mac:
`ssh deploy@159.203.143.149 'ss -tln | grep :18083; ps -o pid,etime,cmd -u deploy | grep "sshd: deploy" | grep -v notty'`
A line for 18083 while the tunnel window says "could not start" means a stale session: end that one old `sshd: deploy` process (the oldest one without `@notty`, the one that was started for the tunnel) with `ssh deploy@159.203.143.149 'kill <pid>'`, and the tunnel script reconnects by itself within about a minute (its waits are 5 to 60 s). Do not touch any other process on the droplet.
