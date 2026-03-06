#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"

VENV_PYTHON="${VENV_PYTHON:-/opt/xinnai/venv/bin/python}"
BACKEND_ENV_FILE="${BACKEND_ENV_FILE:-/opt/xinnai/env/backend.env}"
RUN_ACCEPTANCE="${RUN_ACCEPTANCE:-0}"

if [[ ! -f "${BACKEND_ENV_FILE}" ]]; then
  echo "[ERROR] missing env file: ${BACKEND_ENV_FILE}"
  exit 1
fi

if [[ ! -x "${VENV_PYTHON}" ]]; then
  echo "[ERROR] python executable not found: ${VENV_PYTHON}"
  exit 1
fi

set -a
# shellcheck disable=SC1090
source "${BACKEND_ENV_FILE}"
set +a

echo "[1/6] install dependencies"
"${VENV_PYTHON}" -m pip install -r backend/requirements.txt

echo "[2/6] migrate database"
"${VENV_PYTHON}" backend/manage.py migrate --noinput

echo "[3/6] collect static files"
"${VENV_PYTHON}" backend/manage.py collectstatic --noinput

echo "[4/6] django deploy checks"
"${VENV_PYTHON}" backend/manage.py check --deploy

echo "[5/6] quick tests"
"${VENV_PYTHON}" backend/manage.py test core.tests.WorkOrderSopPathTests core.tests.ReturnRequestTests --keepdb -v 1
if [[ "${RUN_ACCEPTANCE}" == "1" ]]; then
  scripts/run_acceptance_tests.sh
fi

echo "[6/6] restart services"
sudo systemctl daemon-reload
sudo systemctl restart xinnai-crm-backend.service
sudo systemctl restart xinnai-enterprise-jobs.timer
sudo systemctl status --no-pager xinnai-crm-backend.service | sed -n '1,12p'
sudo systemctl status --no-pager xinnai-enterprise-jobs.timer | sed -n '1,12p'

echo "release finished"
