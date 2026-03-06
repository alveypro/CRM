#!/bin/bash
set -e

BACKEND_PID=/tmp/xinnai-backend.pid
STATIC_PID=/tmp/xinnai-static.pid

if [ -f "$BACKEND_PID" ]; then
  if kill -0 "$(cat "$BACKEND_PID")" 2>/dev/null; then
    kill "$(cat "$BACKEND_PID")" || true
    echo "Backend stopped."
  fi
  rm -f "$BACKEND_PID"
fi

if [ -f "$STATIC_PID" ]; then
  if kill -0 "$(cat "$STATIC_PID")" 2>/dev/null; then
    kill "$(cat "$STATIC_PID")" || true
    echo "Static server stopped."
  fi
  rm -f "$STATIC_PID"
fi
