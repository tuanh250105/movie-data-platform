#!/usr/bin/env bash
# =============================================================================
# Production Scheduled Refresh Wrapper (Linux VPS — cron / systemd timer)
# Loads TMDB_API_KEY & ADMIN_RELOAD_TOKEN from .env (never prints secrets),
# runs refresh_pipeline.py under exclusive OS file lock, and exits non-zero
# on failure so systemd/cron alerting triggers reliably.
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${PROJECT_ROOT}"

# Load environment variables safely without echoing secrets
if [[ -f "${PROJECT_ROOT}/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "${PROJECT_ROOT}/.env"
  set +a
fi

PYTHON_BIN="${PYTHON_BIN:-python3}"
ENGINE="${REFRESH_ENGINE:-duckdb}"
CRAWL_TARGET="${REFRESH_CRAWL_TARGET:-10}"
RELOAD_URL="${REFRESH_RELOAD_URL:-http://127.0.0.1:5000/api/admin/reload}"
EXTRA_ARGS=("$@")

echo "[$(date -u +"%Y-%m-%dT%H:%M:%SZ")] Starting scheduled refresh (engine=${ENGINE}, crawl_target=${CRAWL_TARGET})"

"${PYTHON_BIN}" src/pipeline/refresh_pipeline.py \
  --engine "${ENGINE}" \
  --crawl-target "${CRAWL_TARGET}" \
  --reload-url "${RELOAD_URL}" \
  "${EXTRA_ARGS[@]}"

echo "[$(date -u +"%Y-%m-%dT%H:%M:%SZ")] Scheduled refresh completed successfully."
