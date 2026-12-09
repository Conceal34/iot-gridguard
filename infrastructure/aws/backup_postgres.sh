#!/usr/bin/env bash
set -euo pipefail

BACKUP_DIR="${1:-./backups}"
mkdir -p "${BACKUP_DIR}"
TIMESTAMP="$(date -u +%Y%m%d_%H%M%S)"
OUT_FILE="${BACKUP_DIR}/gridguard_${TIMESTAMP}.sql.gz"

docker compose -f infrastructure/docker-compose.yml exec -T db \
  pg_dump -U "${POSTGRES_USER:-gridguard}" "${POSTGRES_DB:-gridguard}" | gzip > "${OUT_FILE}"

echo "Saved PostgreSQL backup to ${OUT_FILE}"
