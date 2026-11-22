# AnatoVision backend (FastAPI, one uvicorn worker). Build context: the repository root.
#   docker compose build backend            (on the droplet's docker context: the droplet is x86_64, so the image is linux/amd64)
# Nothing secret and no data is baked in: no .env, no data/, no reports/, no tests, no .git (see backend.Dockerfile.dockerignore).
# The embedding model (BAAI/bge-small-en-v1.5) IS baked in at build time, so a container never downloads anything from Hugging Face when it starts.
# The reranker (BULLSAI_RERANK_MODEL) is a remote BullsAI call, not a local model: nothing to download for it.
FROM python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HF_HOME=/opt/hf \
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1

# libgomp1: the OpenMP runtime the CPU build of torch needs. libglib2.0-0: opencv (guide pictures). tzdata: the publish window time zone (PUBLISH_TZ). Nothing else.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libgomp1 libglib2.0-0 tzdata \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# 1. Python packages (exact versions, CPU-only torch). This layer is rebuilt only when the lock file changes.
COPY requirements.linux.lock /tmp/requirements.linux.lock
# On the droplet (x86_64) the lock is used exactly as it is. On an ARM machine (a Mac used only to try the images locally) the "+cpu" label does not exist for ARM wheels, so
# it is dropped from the torch line: same version, the CPU build the ARM index calls plain 2.x.
RUN if [ "$(uname -m)" = "x86_64" ]; then cp /tmp/requirements.linux.lock /tmp/req.txt; \
    else sed -E 's/^(torch==[0-9.]+)\+cpu$/\1/' /tmp/requirements.linux.lock > /tmp/req.txt; fi \
 && pip install -r /tmp/req.txt && rm -f /tmp/req.txt

# 2. The embedding model, downloaded once, here. HF_HUB_OFFLINE is switched off for this one command only.
ARG EMBED_MODEL=BAAI/bge-small-en-v1.5
RUN HF_HUB_OFFLINE=0 TRANSFORMERS_OFFLINE=0 python -c "from sentence_transformers import SentenceTransformer; m = SentenceTransformer('${EMBED_MODEL}', device='cpu'); print('embedding model ok, dimension', m.get_sentence_embedding_dimension())" \
 && du -sh /opt/hf

# 3. The code (small, changes often: last).
COPY app_api /app/app_api
COPY src /app/src
COPY deploy/docker/tools /app/tools

# 4. A non-root user. /data is the named volume (docker copies this folder's ownership into a new, empty volume). /app/data and /app/reports are links into it, because the
#    code finds its files at <repository>/data and <repository>/reports.
RUN groupadd --system --gid 10001 app \
 && useradd --system --uid 10001 --gid app --home-dir /app --shell /usr/sbin/nologin app \
 && mkdir -p /data/reports /data/backups \
 && ln -s /data /app/data \
 && ln -s /data/reports /app/reports \
 && chown -R app:app /data \
 && chown -h app:app /app/data /app/reports \
 && chmod -R a-w /app/app_api /app/src /app/tools /opt/hf

USER app
ENV APP_ENV=production \
    TZ=UTC
VOLUME ["/data"]
EXPOSE 8000

# /api/health answers even when every worker is busy (no database, no model). start-period: the search index and the model load in the background after this.
HEALTHCHECK --interval=15s --timeout=5s --start-period=40s --retries=3 \
  CMD python -c "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4).status == 200 else 1)"

# ONE worker: two were slower and used twice the memory (docs/LOAD_TEST.md). The proxy headers are read by app_api/clientip.py (TRUSTED_PROXY_CIDRS), so uvicorn's own
# --proxy-headers is switched off: a single, tested way to find the real client address.
CMD ["uvicorn", "app_api.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-proxy-headers", "--no-server-header", "--log-level", "info"]
