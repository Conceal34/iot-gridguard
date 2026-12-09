#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
ENV_FILE="${REPO_ROOT}/.env"

if [[ -f "${ENV_FILE}" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "${ENV_FILE}"
  set +a
fi

BACKUP_DIR="${1:-${REPO_ROOT}/backups}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-14}"
mkdir -p "${BACKUP_DIR}"
TIMESTAMP="$(date -u +%Y%m%d_%H%M%S)"
OUT_FILE="${BACKUP_DIR}/gridguard_${TIMESTAMP}.sql.gz"
TMP_FILE="${OUT_FILE}.tmp"

COMPOSE_ARGS=(-f "${REPO_ROOT}/infrastructure/docker-compose.yml")
if [[ -f "${ENV_FILE}" ]]; then
  COMPOSE_ARGS=(--env-file "${ENV_FILE}" "${COMPOSE_ARGS[@]}")
fi

if docker compose "${COMPOSE_ARGS[@]}" exec -T db \
  pg_dump -U "${POSTGRES_USER:-gridguard}" "${POSTGRES_DB:-gridguard}" | gzip > "${TMP_FILE}"; then
  mv "${TMP_FILE}" "${OUT_FILE}"
  chmod 600 "${OUT_FILE}"
  find "${BACKUP_DIR}" -maxdepth 1 -type f -name 'gridguard_*.sql.gz' -mtime "+${RETENTION_DAYS}" -delete
  echo "Saved PostgreSQL backup to ${OUT_FILE}"
else
  rm -f "${TMP_FILE}"
  echo "ERROR: PostgreSQL backup failed." >&2
  exit 1
fi
