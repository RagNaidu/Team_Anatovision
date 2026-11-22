# AnatoVision front end: build the React app, then serve it with nginx on :8080 (the instructor's proxy owns 80/443). Build context: the repository root.
#   docker compose build frontend
# The build runs `npm run build` with NO VITE_* variable: the production guards (frontend/scripts/check-build-env.ts, check-dist.ts) fail the build if the mock or a
# cross-origin API would be compiled in, and the API is the page's own origin (/api), which this nginx forwards to the backend container.
FROM node:24-alpine AS build
WORKDIR /build
# gen-credits.ts reads ../requirements.txt; ../data/raw/open_text/ATTRIBUTION.md is not in git, so the tracked src/generated/credits.json is kept (its documented behaviour).
COPY requirements.txt /build/requirements.txt
COPY frontend/package.json frontend/package-lock.json /build/frontend/
WORKDIR /build/frontend
RUN npm ci --no-audit --no-fund
COPY frontend /build/frontend
RUN npm run build

FROM nginx:1.27-alpine
RUN rm -f /etc/nginx/conf.d/default.conf
COPY deploy/docker/frontend-nginx.conf /etc/nginx/conf.d/anatovision.conf
COPY deploy/docker/frontend-security-headers.inc /etc/nginx/anatovision-headers.inc
COPY --from=build /build/frontend/dist /usr/share/nginx/html
# nginx:alpine runs as root only for the master process and drops to the "nginx" user for workers; listening on 8080 needs no privilege.
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=4s --start-period=10s --retries=3 CMD wget -q -O /dev/null http://127.0.0.1:8080/healthz || exit 1
