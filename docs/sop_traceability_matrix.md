# SOP 流程可追溯矩阵（呼吸机售后）

## 目标
把业务 SOP 要求映射到系统功能与自动化测试，确保不是“能点通”，而是“可审计、可复现、可验证”。

## 主流程矩阵
| SOP步骤 | 系统模块/API | 关键角色 | 自动化验证 |
|---|---|---|---|
| 报修受理与建单 | `POST /api/work-orders/` | `cs/agent/xinnai` | `core.tests.WorkOrderSopPathTests.test_mainline_from_create_to_close_with_gates` |
| 初判与分派 | `PATCH /api/work-orders/{id}/`（`new->triage`）+ 分派规则 | `engineer/xinnai` | `core.tests.WorkOrderSopPathTests.test_mainline_from_create_to_close_with_gates` |
| 保修判定 | `POST /api/warranty-decisions/` | `xinnai/admin` | `core.tests.WorkOrderSopPathTests.test_mainline_from_create_to_close_with_gates` |
| 维修记录与确认 | `POST /api/repair-reports/` | `engineer/xinnai` | `core.tests.WorkOrderSopPathTests.test_mainline_from_create_to_close_with_gates` |
| 关单前资料门禁 | `GET /api/work-orders/{id}/closure_check/` | `engineer/xinnai` | `core.tests.WorkOrderSopPathTests.test_mainline_from_create_to_close_with_gates` |
| 关单执行 | `PATCH /api/work-orders/{id}/`（`repair->closed`） | `xinnai/admin` | `core.tests.WorkOrderSopPathTests.test_mainline_from_create_to_close_with_gates` |
| 同设备历史追溯 | `GET /api/work-orders/{id}/history/` | `engineer/xinnai` | `core.tests.WorkOrderSopPathTests.test_mainline_from_create_to_close_with_gates` |

## 合规与风险扩展矩阵
| SOP步骤 | 系统模块/API | 关键角色 | 自动化验证 |
|---|---|---|---|
| 不良事件上报 | `POST /api/adverse-event-reports/` + `submit/mark_reported` | `xinnai/admin` | `core.tests.AdverseEventFlowTests` |
| 监管核查与导出 | `regulatory_check` + `regulatory_export` | `xinnai/admin` | `core.tests.AdverseEventFlowTests` |
| 受控文件生命周期 | `controlled-documents` + `submit_review/approve_effective/obsolete/clone_version` | `xinnai/admin` | `core.tests.ComplianceEnhancementTests.test_controlled_document_lifecycle` |
| CAPA立案/验证/关单 | `POST /api/capa-cases/` + `close_case` | `xinnai/admin` | `core.tests.CapaRecallUdiFlowTests` |
| CAPA证据与电子签核 | `POST /api/capa-evidences/` + `POST /api/electronic-signatures/` | `xinnai/admin` | `core.tests.CapaRecallUdiFlowTests` |
| 签核完整性校验 | `GET /api/electronic-signatures/verify_integrity/` | `xinnai/admin` | `core.tests.CapaRecallUdiFlowTests` |
| 召回范围生成与导出 | `generate_scope` + `scope_export` | `xinnai/admin` | `core.tests.CapaRecallUdiFlowTests` |
| CAPA到期提醒 | `manage.py run_enterprise_jobs` | `system/admin` | `core.tests.CapaReminderJobTests` |
| 授权审批培训门禁 | `PATCH /api/authorizations/{id}/` + `compliance_check` | `xinnai/admin` | `core.tests.ComplianceEnhancementTests.test_authorization_requires_training_before_approval` |

## 当前规则要点
- 工单状态不可逆回退：`repair -> triage` 会被拒绝。
- 关单必须具备：保修判定、维修服务单、确认信息、关闭方式；若存在投诉，需审批并关闭。
- 工程师/客服不可直接关单，关单仅允许 `xinnai/admin`。
