#!/usr/bin/env bash
# Copy the MINIMUM data the running app needs into the Docker volume "anatovision_data", over whatever docker context is active (works with the droplet's remote context:
# the files are streamed through `docker run --rm -i -v anatovision_data:/data alpine tar x`, nothing needs to exist on the droplet's disk first).
#
#   deploy/docker/load_data.sh --dry-run                    show what would be copied and how big it is (no docker needed)
#   deploy/docker/load_data.sh --stage-only /tmp/stage      build the folder that would be sent and its checksum list, send nothing (no docker needed)
#   docker compose stop backend backup                       (the app must not be running while the index is replaced)
#   deploy/docker/load_data.sh                              copy, then compare SHA-256 lists local against volume
#
# Options:  --source DIR (default <repo>/data)   --reports DIR (default <repo>/reports)   --volume NAME (default anatovision_data)   --yes (do not ask)
#           --overwrite-marks (replace guide_annotations.db in the volume; by default it is copied only if the volume has none)   --force (even if the backend is running)
#
# WHAT IS COPIED (the minimum; measured by running the app on exactly this and nothing more, see docs/DEPLOY_DOCKER.md):
#   index_versions/<current>/ + the "index" link   the search index (Chroma + chunks.jsonl); the app searches this
#   processed/sections.jsonl                        the lecture notes, parsed (catalog, trust, access, citations)
#   processed/openstax_sections.jsonl, openstax_url_check.json   the open textbook sections and which of its links were checked
#   processed/guide_chunks.jsonl, guide_slides.jsonl, guide_cache/   the dissection guides, parsed, and the notes-sample Guide cards
#   processed/guide_images/                          pre-rendered guide pictures (crops, thumbnails, the whole slides for instructors only)
#   dissection_guides_map.json                       which guide belongs to which lecture
#   reports/factcheck_all.json  -> /data/reports/    the review queue and the "under review" lines
#   guide_annotations.db                             the instructor's guide image marks (drafts), consistent copy made with sqlite3 .backup
# WHAT IS NOT COPIED, on purpose:
#   raw/ (Dr. Inglis's original Word/PowerPoint files and zips: NOT needed to run; the app reads only the parsed copies above. They are needed only to rebuild the index or
#         re-render guide pictures, which is done on the Mac, and by the Notes manager for a file the instructor uploads (that file is stored in the volume then))
#   accounts, chats, sessions, quizzes, question bank, question log, rate limits, caches, notes_manager.db (made fresh on the droplet: the Mac's hold test and demo data and
#         the three demo accounts, which production refuses to start with)
#   archive/, staging_v2/, processed/revised, processed/text, processed/audit_cache, index.lock, users.json
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
SRC="$REPO/data"; REPORTS="$REPO/reports"; VOLUME="anatovision_data"; STAGE=""; DRY=0; YES=0; OVERWRITE_MARKS=0; FORCE=0
IMAGE="alpine:3.20"; UID_APP=10001

while [ $# -gt 0 ]; do
  case "$1" in
    --source) SRC="$2"; shift 2;;
    --reports) REPORTS="$2"; shift 2;;
    --volume) VOLUME="$2"; shift 2;;
    --stage-only) STAGE="$2"; shift 2;;
    --dry-run) DRY=1; shift;;
    --yes) YES=1; shift;;
    --overwrite-marks) OVERWRITE_MARKS=1; shift;;
    --force) FORCE=1; shift;;
    -h|--help) sed -n '2,32p' "$0"; exit 0;;
    *) echo "unknown option: $1 (try --help)" >&2; exit 2;;
  esac
done

die() { echo "ERROR: $*" >&2; exit 1; }
mb() { du -sk "$1" | awk '{printf "%.1f MB", $1/1024}'; }

# ---- 1. what is there -----------------------------------------------------------------------------------------------------------------------------------------------
[ -d "$SRC" ] || die "the data folder $SRC does not exist"
if [ -L "$SRC/index" ]; then INDEX_TARGET="$(readlink "$SRC/index")"; elif [ -d "$SRC/index" ]; then INDEX_TARGET="index"; else die "$SRC/index is missing (no search index)"; fi
case "$INDEX_TARGET" in /*|*..*) die "the index link points outside the data folder ($INDEX_TARGET)";; esac
[ -f "$SRC/$INDEX_TARGET/chunks.jsonl" ] && [ -d "$SRC/$INDEX_TARGET/chroma" ] || die "the index at $SRC/$INDEX_TARGET has no chunks.jsonl / chroma folder"

REQUIRED_FILES="processed/sections.jsonl processed/openstax_sections.jsonl processed/openstax_url_check.json processed/guide_chunks.jsonl processed/guide_slides.jsonl dissection_guides_map.json"
OPTIONAL_DIRS="processed/guide_cache processed/guide_images"
MISSING=""
for f in $REQUIRED_FILES; do [ -f "$SRC/$f" ] || MISSING="$MISSING $f"; done
[ -f "$REPORTS/factcheck_all.json" ] || MISSING="$MISSING reports/factcheck_all.json"
[ -z "$MISSING" ] || die "these files are missing, the app cannot run without them:$MISSING"

echo "Source data folder : $SRC"
echo "Reports folder     : $REPORTS"
echo "Index              : $SRC/$INDEX_TARGET  (link 'index' -> $INDEX_TARGET)"
echo
echo "Will be copied:"
printf '  %-52s %s\n' "$INDEX_TARGET/ (search index)" "$(mb "$SRC/$INDEX_TARGET")"
for f in $REQUIRED_FILES; do printf '  %-52s %s\n' "$f" "$(mb "$SRC/$f")"; done
for d in $OPTIONAL_DIRS; do [ -d "$SRC/$d" ] && printf '  %-52s %s\n' "$d/" "$(mb "$SRC/$d")" || printf '  %-52s %s\n' "$d/" "(not there: skipped)"; done
printf '  %-52s %s\n' "reports/factcheck_all.json" "$(mb "$REPORTS/factcheck_all.json")"
[ -f "$SRC/guide_annotations.db" ] && printf '  %-52s %s\n' "guide_annotations.db (consistent copy)" "$(mb "$SRC/guide_annotations.db")"
echo "Not copied: raw/ (the original notes and guides), accounts, chats, quizzes, question bank, logs, caches, archive/, staging_v2/, users.json"

TOTAL_KB=$(( $(du -sk "$SRC/$INDEX_TARGET" | awk '{print $1}') + $(du -sk "$REPORTS/factcheck_all.json" | awk '{print $1}') ))
for f in $REQUIRED_FILES; do TOTAL_KB=$(( TOTAL_KB + $(du -sk "$SRC/$f" | awk '{print $1}') )); done
for d in $OPTIONAL_DIRS; do [ -d "$SRC/$d" ] && TOTAL_KB=$(( TOTAL_KB + $(du -sk "$SRC/$d" | awk '{print $1}') )); done
[ -f "$SRC/guide_annotations.db" ] && TOTAL_KB=$(( TOTAL_KB + $(du -sk "$SRC/guide_annotations.db" | awk '{print $1}') ))
echo "Total: about $(( TOTAL_KB / 1024 )) MB"
[ "$DRY" = 1 ] && { echo "(dry run: nothing built, nothing sent)"; exit 0; }

# ---- 2. build the folder that is sent, in the layout of /data ------------------------------------------------------------------------------------------------------
WORK="$(mktemp -d "${TMPDIR:-/tmp}/anatovision-load.XXXXXX")"
if [ -n "$STAGE" ]; then mkdir -p "$STAGE"; [ -z "$(ls -A "$STAGE")" ] || die "--stage-only folder $STAGE is not empty"; else STAGE="$WORK/stage"; mkdir -p "$STAGE"; fi
trap '[ -n "${WORK:-}" ] && rm -rf "$WORK"' EXIT
CP="cp -R"; cp -c /dev/null "$WORK/.clonetest" 2>/dev/null && CP="cp -Rc"        # macOS/APFS: copy-on-write clones (instant, no extra disk)

mkdir -p "$STAGE/processed" "$STAGE/reports"
if [ "$INDEX_TARGET" = "index" ]; then $CP "$SRC/index" "$STAGE/index"; else mkdir -p "$STAGE/$(dirname "$INDEX_TARGET")"; $CP "$SRC/$INDEX_TARGET" "$STAGE/$INDEX_TARGET"; ln -s "$INDEX_TARGET" "$STAGE/index"; fi
for f in $REQUIRED_FILES; do mkdir -p "$STAGE/$(dirname "$f")"; $CP "$SRC/$f" "$STAGE/$f"; done
for d in $OPTIONAL_DIRS; do [ -d "$SRC/$d" ] && $CP "$SRC/$d" "$STAGE/$d"; done
$CP "$REPORTS/factcheck_all.json" "$STAGE/reports/factcheck_all.json"
WITH_MARKS=0
if [ -f "$SRC/guide_annotations.db" ]; then
  command -v sqlite3 >/dev/null || die "sqlite3 is needed to copy guide_annotations.db consistently (it is on every Mac); or move that file away"
  # Work on a copy: opening a WAL database (even to read) creates -shm/-wal files next to it, and the real data folder must stay exactly as it is.
  mkdir -p "$WORK/marks_src"; for ext in "" "-wal" "-shm"; do [ -f "$SRC/guide_annotations.db$ext" ] && cp "$SRC/guide_annotations.db$ext" "$WORK/marks_src/"; done
  rm -f "$STAGE/guide_annotations.db"
  sqlite3 "$WORK/marks_src/guide_annotations.db" ".backup '$STAGE/guide_annotations.db'"
  [ "$(sqlite3 "$STAGE/guide_annotations.db" 'PRAGMA integrity_check')" = "ok" ] || die "the copy of guide_annotations.db failed its integrity check"
  sqlite3 "$STAGE/guide_annotations.db" 'PRAGMA journal_mode=DELETE' >/dev/null      # one self-contained file: no -wal/-shm travels with it (the app switches it back to WAL itself)
  rm -f "$STAGE/guide_annotations.db-wal" "$STAGE/guide_annotations.db-shm"
  WITH_MARKS=1
fi
find "$STAGE" -name '._*' -delete -o -name '.DS_Store' -delete 2>/dev/null || true

LOCAL_SUMS="$WORK/local.sha256"
( cd "$STAGE" && find . -type f ! -name 'guide_annotations.db' | LC_ALL=C sort | while IFS= read -r p; do shasum -a 256 "$p"; done ) > "$LOCAL_SUMS"
echo
echo "Built the folder to send: $STAGE ($(mb "$STAGE"), $(wc -l < "$LOCAL_SUMS" | tr -d ' ') files + the marks database). Checksum list: $LOCAL_SUMS"
if [ -n "${STAGE_ONLY_KEEP:-}" ] || [ "$STAGE" != "$WORK/stage" ]; then
  cp "$LOCAL_SUMS" "$STAGE.sha256"; echo "Checksums saved next to it: $STAGE.sha256"
  [ "$WITH_MARKS" = 1 ] && ( cd "$STAGE" && shasum -a 256 ./guide_annotations.db ) >> "$STAGE.sha256"
  echo "(--stage-only: nothing was sent)"; trap - EXIT; rm -rf "$WORK"; exit 0
fi

# ---- 3. docker ------------------------------------------------------------------------------------------------------------------------------------------------------
command -v docker >/dev/null || die "docker is not installed here. Install Docker (or Colima) and create the droplet context (docs/DEPLOY_DOCKER.md, part 2)"
CONTEXT="$(docker context show 2>/dev/null || echo default)"
echo
echo "Docker context     : $CONTEXT"
echo "Target volume      : $VOLUME"
if [ "$FORCE" = 0 ] && [ -n "$(docker ps -q --filter name=anatovision-backend 2>/dev/null)" ]; then
  die "the backend container is running. Stop it first so the index is not replaced under it:  docker compose stop backend backup   (or use --force)"
fi
if [ "$YES" = 0 ]; then
  printf 'Copy about %s MB into volume "%s" on context "%s"? [y/N] ' "$(( TOTAL_KB / 1024 ))" "$VOLUME" "$CONTEXT"
  read -r ans; case "$ans" in y|Y|yes) ;; *) echo "Cancelled."; exit 1;; esac
fi
docker volume create "$VOLUME" >/dev/null

HAS_MARKS="$(docker run --rm -v "$VOLUME":/data:ro "$IMAGE" sh -c 'test -f /data/guide_annotations.db && echo yes || echo no')"
if [ "$WITH_MARKS" = 1 ] && [ "$HAS_MARKS" = yes ] && [ "$OVERWRITE_MARKS" = 0 ]; then
  echo "The volume already has guide_annotations.db (the instructor's marks may have been edited there): keeping it. Use --overwrite-marks to replace it."
  rm -f "$STAGE/guide_annotations.db"; WITH_MARKS=0
fi

echo "Streaming (this can take a few minutes over a remote context)..."
COPYFILE_DISABLE=1 tar -cf - -C "$STAGE" . | docker run --rm -i -v "$VOLUME":/data "$IMAGE" sh -c \
  "tar -xf - -o -C /data && mkdir -p /data/reports /data/backups && chown -R $UID_APP:$UID_APP /data && echo 'extracted, owner set to uid $UID_APP'"

# ---- 4. compare checksums: what we built against what is in the volume ------------------------------------------------------------------------------------------------
REMOTE_SUMS="$WORK/remote.sha256"
docker run --rm -v "$VOLUME":/data:ro "$IMAGE" sh -c "cd /data && find . -type f | LC_ALL=C sort | while IFS= read -r p; do sha256sum \"\$p\"; done" > "$REMOTE_SUMS"
[ "$WITH_MARKS" = 1 ] && ( cd "$STAGE" && shasum -a 256 ./guide_annotations.db ) >> "$LOCAL_SUMS"
echo
echo "Checksums: $(wc -l < "$LOCAL_SUMS" | tr -d ' ') files sent, $(wc -l < "$REMOTE_SUMS" | tr -d ' ') files now in the volume (the volume may hold more: files the app made)."
BAD="$(LC_ALL=C comm -23 <(LC_ALL=C sort "$LOCAL_SUMS") <(LC_ALL=C sort "$REMOTE_SUMS") | head -20)"
LINK="$(docker run --rm -v "$VOLUME":/data:ro "$IMAGE" readlink /data/index || true)"
if [ -n "$BAD" ]; then echo "MISMATCH (sent but missing or different in the volume):"; echo "$BAD"; exit 1; fi
[ "$LINK" = "$INDEX_TARGET" ] || die "the index link in the volume is '$LINK', expected '$INDEX_TARGET'"
echo "VERIFIED: every file sent is in the volume with the same SHA-256, and /data/index -> $LINK."
echo "Next: docker compose up -d   (docs/DEPLOY_DOCKER.md, part 6)"
