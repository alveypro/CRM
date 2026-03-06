#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"

BACKEND_PORT=8000
FRONTEND_PORT=5510
BACKEND_PID_FILE=/tmp/xinnai-backend.pid
FRONTEND_PID_FILE=/tmp/xinnai-frontend.pid
BACKEND_LOG=/tmp/xinnai-backend.log
FRONTEND_LOG=/tmp/xinnai-frontend.log

check_port() {
  local port="$1"
  if lsof -ti "tcp:${port}" >/dev/null 2>&1; then
    echo "port ${port} is already in use:"
    lsof -i ":${port}" | sed -n '1,5p'
    return 1
  fi
}

start_backend() {
  check_port "${BACKEND_PORT}"
  python3 backend/manage.py migrate
  nohup python3 backend/manage.py runserver "127.0.0.1:${BACKEND_PORT}" --noreload >"${BACKEND_LOG}" 2>&1 &
  echo $! >"${BACKEND_PID_FILE}"
}

start_frontend() {
  check_port "${FRONTEND_PORT}"
  nohup python3 -m http.server "${FRONTEND_PORT}" --directory "${ROOT_DIR}/static" >"${FRONTEND_LOG}" 2>&1 &
  echo $! >"${FRONTEND_PID_FILE}"
}

seed_demo() {
  python3 backend/manage.py seed_demo_users --password "Admin123!"
  python3 backend/manage.py seed_synaire_demo --count 30
}

start_backend
start_frontend
seed_demo

echo "Backend URL : http://127.0.0.1:${BACKEND_PORT}/zh-hans/admin/"
echo "Frontend URL: http://127.0.0.1:${FRONTEND_PORT}/index.html"
echo "Demo users  : admin/xinnai/engineer/cs/agent"
echo "Demo passwd : Admin123!"
echo "Logs        : ${BACKEND_LOG} , ${FRONTEND_LOG}"
