#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"

python3 backend/manage.py test core.tests.RolePermissionTests   core.tests.RoleWorkflowTests   core.tests.StatusTransitionTests   core.tests.ClosureRequirementTests   core.tests.AttachmentPermissionTests   core.tests.SmsCodeFlowTests   core.tests.SmsRateLimitTests
