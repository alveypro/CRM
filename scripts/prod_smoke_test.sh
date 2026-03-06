#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${1:-}"
if [[ -z "${BASE_URL}" ]]; then
  echo "usage: $0 https://crm.example.com"
  exit 1
fi

BASE_URL="${BASE_URL%/}"

echo "[1/5] public homepage"
curl -fsS "${BASE_URL}/" >/dev/null

echo "[2/5] internal crm workspace"
curl -fsS "${BASE_URL}/crm" >/dev/null

echo "[3/5] public h5 page"
curl -fsS "${BASE_URL}/h5-report.html" >/dev/null

echo "[4/5] api dashboard auth check (expect 401/403/200)"
status=$(curl -s -o /tmp/xinnai_dashboard_resp.txt -w '%{http_code}' "${BASE_URL}/api/dashboard/")
if [[ "${status}" != "401" && "${status}" != "403" && "${status}" != "200" ]]; then
  echo "unexpected /api/dashboard/ status: ${status}"
  cat /tmp/xinnai_dashboard_resp.txt
  exit 1
fi

echo "[5/5] admin login page"
status_admin=$(curl -s -o /tmp/xinnai_admin_resp.txt -w '%{http_code}' "${BASE_URL}/zh-hans/admin/login/")
if [[ "${status_admin}" != "200" ]]; then
  echo "unexpected admin status: ${status_admin}"
  exit 1
fi

echo "smoke test passed for ${BASE_URL}"
