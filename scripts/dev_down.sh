#!/usr/bin/env bash
set -euo pipefail

BACKEND_PORT=8000
FRONTEND_PORT=5510
BACKEND_PID_FILE=/tmp/xinnai-backend.pid
FRONTEND_PID_FILE=/tmp/xinnai-frontend.pid

stop_by_pid_file() {
  local file="$1"
  if [ -f "${file}" ]; then
    local pid
    pid="$(cat "${file}")"
    if [ -n "${pid}" ] && kill -0 "${pid}" >/dev/null 2>&1; then
      kill -9 "${pid}" >/dev/null 2>&1 || true
    fi
    rm -f "${file}"
  fi
}

stop_by_port() {
  local port="$1"
  local pids
  pids="$(lsof -ti "tcp:${port}" || true)"
  if [ -n "${pids}" ]; then
    echo "${pids}" | xargs kill -9 >/dev/null 2>&1 || true
  fi
}

stop_by_pid_file "${BACKEND_PID_FILE}"
stop_by_pid_file "${FRONTEND_PID_FILE}"
stop_by_port "${BACKEND_PORT}"
stop_by_port "${FRONTEND_PORT}"

echo "Stopped backend:${BACKEND_PORT} and frontend:${FRONTEND_PORT}"
