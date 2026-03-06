#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"

mkdir -p docs/benchmarks
TS="$(date +%Y%m%d_%H%M%S)"

SQLITE_JSON="docs/benchmarks/sqlite_${TS}.json"
SQLITE_LOG="docs/benchmarks/sqlite_${TS}.log"
PG_JSON="docs/benchmarks/postgres_${TS}.json"
PG_LOG="docs/benchmarks/postgres_${TS}.log"
REPORT_MD="docs/benchmarks/db_compare_${TS}.md"

CONCURRENCY="${CONCURRENCY:-20}"
REQUESTS="${REQUESTS:-1500}"
FUZZ="${FUZZ:-500}"
RUN_PG="${RUN_PG:-0}"

echo "[1/3] Run SQLite baseline benchmark..."
DB_ENGINE=sqlite python3 backend/manage.py run_stress_tests \
  --concurrency "${CONCURRENCY}" \
  --requests "${REQUESTS}" \
  --fuzz "${FUZZ}" \
  --json-out "${SQLITE_JSON}" > "${SQLITE_LOG}" 2>&1

if [[ "${RUN_PG}" == "1" ]]; then
  echo "[2/3] Run PostgreSQL benchmark..."
  DB_ENGINE=postgres python3 backend/manage.py run_stress_tests \
    --concurrency "${CONCURRENCY}" \
    --requests "${REQUESTS}" \
    --fuzz "${FUZZ}" \
    --json-out "${PG_JSON}" > "${PG_LOG}" 2>&1

  echo "[3/3] Generate comparison report..."
  python3 backend/manage.py generate_db_benchmark_report \
    --sqlite-json "${SQLITE_JSON}" \
    --postgres-json "${PG_JSON}" \
    --output "${REPORT_MD}"
else
  echo "[2/3] Skip PostgreSQL benchmark (RUN_PG=0)."
  echo "[3/3] Generate baseline report (SQLite only)..."
  python3 backend/manage.py generate_db_benchmark_report \
    --sqlite-json "${SQLITE_JSON}" \
    --output "${REPORT_MD}"
fi

echo "done"
echo "sqlite_json: ${SQLITE_JSON}"
echo "postgres_json: ${PG_JSON}"
echo "report: ${REPORT_MD}"
