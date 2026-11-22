#!/usr/bin/env bash
# READ-ONLY look at the droplet before anything is installed. It changes NOTHING: no file, no container, no network, no nginx setting.
#   ssh USER@DROPLET 'bash -s' < deploy/docker/preflight_droplet.sh
#   (optional first argument: the host port you plan to use, default 18082:   ... 'bash -s -- 18083' < deploy/docker/preflight_droplet.sh)
# Commands used: docker version / ps / network ls / volume ls / info, free, df, nproc, ss, nginx -t (a syntax test; it writes nothing), cat /etc/os-release, id. Anything that needs
# sudo is tried with `sudo -n` (never asks for a password, never hangs) and is reported as "needs sudo" if it cannot run.
PORT="${1:-18082}"
say() { printf '\n== %s\n' "$*"; }

say "who and where"
id -un; hostname; . /etc/os-release 2>/dev/null && echo "$PRETTY_NAME"; echo "cpus: $(nproc)"
say "docker"
if command -v docker >/dev/null 2>&1; then
  docker version --format 'client {{.Client.Version}}, server {{.Server.Version}} ({{.Server.Os}}/{{.Server.Arch}})' 2>&1 | head -3
  docker compose version 2>&1 | head -1
  echo "-- running containers (names only):"; docker ps --format '{{.Names}}' 2>&1 | sort
  echo "-- networks:"; docker network ls --format '{{.Name}}' 2>&1 | sort | tr '\n' ' '; echo
  if docker network ls --format '{{.Name}}' 2>/dev/null | grep -qx web; then echo "network 'web': EXISTS (do not remove it)"; else echo "network 'web': MISSING (create it with: docker network create web   -- only if it is missing)"; fi
  echo "-- volumes (names only):"; docker volume ls --format '{{.Name}}' 2>&1 | sort | tr '\n' ' '; echo
  if docker volume ls --format '{{.Name}}' 2>/dev/null | grep -qx anatovision_data; then echo "volume anatovision_data: EXISTS (holds our data; never delete it)"; else echo "volume anatovision_data: not there yet (normal before the first install)"; fi
  echo "-- containers already named anatovision*:"; docker ps -a --format '{{.Names}}' 2>/dev/null | grep '^anatovision' || echo "(none)"
  echo "-- docker storage in use:"; docker system df 2>&1 | head -6
else
  echo "docker: NOT FOUND for this user"
fi
say "memory and disk"
free -h 2>&1
df -h / /var/lib/docker 2>&1 | sort -u
say "listening ports (ss -tlnp)"
if sudo -n true 2>/dev/null; then sudo -n ss -tlnp 2>&1; else echo "(needs sudo for process names; showing the addresses only)"; ss -tln 2>&1; fi
say "is host port $PORT free?"
if ss -tln 2>/dev/null | awk '{print $4}' | grep -qE "[:.]$PORT\$"; then echo "port $PORT is IN USE: choose another number and set ANATOVISION_HOST_PORT"; else echo "port $PORT is free"; fi
say "nginx (syntax test only: writes nothing)"
if command -v nginx >/dev/null 2>&1; then
  nginx -v 2>&1
  if sudo -n true 2>/dev/null; then
    TEST_OUT=$(sudo -n nginx -t 2>&1)
    printf '%s\n' "$TEST_OUT"
    if printf '%s\n' "$TEST_OUT" | grep -qi "conflicting server name"; then
      echo "WARNING: nginx reports a 'conflicting server name'. Two server blocks use the same name and the FIRST one wins, so a second block of ours would never be served."
      printf '%s\n' "$TEST_OUT" | grep -i "conflicting server name"
    else
      echo "no 'conflicting server name' warning"
    fi
  else
    echo "nginx -t: needs sudo (run: sudo nginx -t, and look for 'conflicting server name')"
  fi
  echo "-- enabled sites (names only):"; ls /etc/nginx/sites-enabled/ /etc/nginx/conf.d/ 2>/dev/null
  say "is drstuart.gansonstreet.com already configured in nginx? (read-only)"
  if sudo -n true 2>/dev/null; then
    echo "-- files that mention drstuart:"; sudo -n grep -rln drstuart /etc/nginx/ 2>/dev/null || echo "(none)"
    echo "-- server_name lines (file view of the running configuration):"; sudo -n nginx -T 2>/dev/null | grep -n "server_name.*drstuart" || echo "(none)"
    echo "-- the existing server block(s) for it, for you to show the instructor (certificate file names appear; keys are never printed):"
    sudo -n nginx -T 2>/dev/null | awk '/^[ \t]*server[ \t]*\{/ && !inb {inb=1; depth=0; buf=""} inb {buf=buf $0 "\n"; n=gsub(/\{/,"{"); m=gsub(/\}/,"}"); depth+=n-m; if (depth<=0) {inb=0; if (buf ~ /server_name[^;]*drstuart/) printf "%s\n", buf}}'
    echo "-- does a certificate already cover drstuart? (names only; certbot itself is not run)"
    CERT_OUT=$(sudo -n sh -c 'for c in /etc/letsencrypt/live/*/cert.pem; do if openssl x509 -noout -ext subjectAltName -in "$c" 2>/dev/null | grep -q drstuart; then echo "covered by: $c"; openssl x509 -noout -enddate -in "$c"; fi; done' 2>/dev/null)
    if [ -n "$CERT_OUT" ]; then printf '%s\n' "$CERT_OUT"; else echo "no Let's Encrypt certificate found that names drstuart (or it could not be read): ask the instructor before running certbot"; fi
  else
    echo "needs sudo: run   sudo grep -rln drstuart /etc/nginx/   and   sudo nginx -T 2>/dev/null | grep -n \"server_name.*drstuart\""
  fi
else
  echo "nginx: not installed on the host (the Docker nginx may be in use)"
fi
say "can this user run docker?"
id -nG | tr ' ' '\n' | grep -x docker >/dev/null && echo "yes: member of the docker group" || echo "not in the docker group (docker may still work through sudo)"
printf '\nDone. Nothing was changed.\n'
