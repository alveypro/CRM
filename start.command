#!/bin/bash
set -e

cd /Users/mac/Desktop/新奈/xinnai-crm || exit 1

BACKEND_LOG=/tmp/xinnai-backend.log
STATIC_LOG=/tmp/xinnai-static.log
BACKEND_PID=/tmp/xinnai-backend.pid
STATIC_PID=/tmp/xinnai-static.pid

start_backend() {
  nohup python3 backend/manage.py runserver 127.0.0.1:8000 --noreload > "$BACKEND_LOG" 2>&1 &
  echo $! > "$BACKEND_PID"
}

start_static() {
  nohup python3 -m http.server 5510 --directory /Users/mac/Desktop/新奈/xinnai-crm/static > "$STATIC_LOG" 2>&1 &
  echo $! > "$STATIC_PID"
}

if [ -f "$BACKEND_PID" ] && kill -0 "$(cat "$BACKEND_PID")" 2>/dev/null; then
  echo "Backend already running."
else
  start_backend
fi

if [ -f "$STATIC_PID" ] && kill -0 "$(cat "$STATIC_PID")" 2>/dev/null; then
  echo "Static server already running."
else
  start_static
fi

echo "Backend: http://127.0.0.1:8000/zh-hans/admin/"
echo "Static:  http://127.0.0.1:5510/index.html"
echo "Logs:    $BACKEND_LOG , $STATIC_LOG"
