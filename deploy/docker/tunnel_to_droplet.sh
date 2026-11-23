#!/usr/bin/env bash
# Keep an SSH reverse tunnel open from THIS computer to the droplet, so the droplet's nginx can reach the AnatoVision stack that runs here:
#
#     droplet 127.0.0.1:18083  ---ssh tunnel--->  this computer 127.0.0.1:18082  (the frontend container of the local stack)
#
# Used on class days when BullsAI answers only on the UB network (the droplet's address is blocked). The droplet's nginx for drstuart.gansonstreet.com then proxies to
# 127.0.0.1:18083 (docs/CLASS_DAY_LAPTOP.md). Nothing here opens a port to the internet: both ends are loopback addresses.
#
#   deploy/docker/tunnel_to_droplet.sh            start (Ctrl+C stops it; it keeps this computer awake with caffeinate while it runs)
#
# It reconnects by itself when the Wi-Fi drops (ssh gives up after 3 missed 30-second keepalives = about 90 s, then this loop starts it again). One log line per
# (re)connect and per drop. Overrides (environment): DROPLET (default deploy@159.203.143.149), REMOTE_PORT (18083), LOCAL_PORT (18082).
set -u
DROPLET="${DROPLET:-deploy@159.203.143.149}"
REMOTE_PORT="${REMOTE_PORT:-18083}"
LOCAL_PORT="${LOCAL_PORT:-18082}"

# keep the computer awake for as long as this script runs (re-run itself once under caffeinate)
if [ -z "${TUNNEL_CAFFEINATED:-}" ] && command -v caffeinate >/dev/null 2>&1; then
  export TUNNEL_CAFFEINATED=1
  exec caffeinate -dimsu "$0" "$@"
fi

log() { printf '%s tunnel: %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"; }
child=""
stop() { log "stopping (Ctrl+C)"; [ -n "$child" ] && kill "$child" 2>/dev/null; wait 2>/dev/null; exit 0; }
trap stop INT TERM

attempt=0; delay=5
while true; do
  attempt=$((attempt + 1))
  log "connecting to $DROPLET: droplet 127.0.0.1:$REMOTE_PORT -> this computer 127.0.0.1:$LOCAL_PORT (attempt $attempt)"
  started=$(date +%s)
  ssh -N -o BatchMode=yes -o ServerAliveInterval=30 -o ServerAliveCountMax=3 -o ExitOnForwardFailure=yes -o ConnectTimeout=15 \
      -R "127.0.0.1:$REMOTE_PORT:127.0.0.1:$LOCAL_PORT" "$DROPLET" &
  child=$!
  sleep 4
  if kill -0 "$child" 2>/dev/null; then
    log "tunnel is up (ssh pid $child)"
    delay=5
  fi
  wait "$child"; code=$?
  child=""
  lived=$(( $(date +%s) - started ))
  if [ "$lived" -lt 6 ]; then                      # it never came up: a wrong address, a refused key, or the remote port is already taken
    delay=$(( delay < 60 ? delay * 2 : 60 ))
    log "tunnel could not start (ssh exit $code; is port $REMOTE_PORT already used on the droplet, or the network down?)"
  else
    delay=5
    log "tunnel dropped after ${lived}s (ssh exit $code)"
  fi
  log "reconnecting in ${delay}s"
  sleep "$delay" &
  child=$!
  wait "$child"
  child=""
done
