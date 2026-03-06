# Xinnai After-Sales CRM

This repo defines the CRM system for Xinnai (呼吸机售后). It starts with a strict development system and a phased delivery plan.

## Goals
- Low-cost, private cloud deployment (single-tenant, compliant)
- PC + mobile web (H5) from day one
- Complete after-sales workflow with auditability
- Multi-country ready (China first)

## What is inside
- Product requirements and SOP mapping
- Role & permission model
- Data dictionary and ERD
- Development standards and milestones

Start here: docs/PRD.md

## Quickstart

Backend:
- `python3 -m pip install -r backend/requirements.txt`
- `python3 backend/manage.py migrate`
- `python3 backend/manage.py createsuperuser`
- `python3 backend/manage.py runserver 127.0.0.1:8000 --noreload`

Business frontend (static, no npm):
- `python3 -m http.server 5510 --directory /Users/mac/Desktop/新奈/xinnai-crm/static`
- Public homepage: `http://127.0.0.1:5510/portal.html`
- Internal CRM workspace: `http://127.0.0.1:5510/index.html` (production path should be `/crm`)

Optional one-click:
- Double click `start.command` to start both servers
- Double click `stop.command` to stop both servers

Developer quick bootstrap (recommended):
- `scripts/dev_up.sh`
- It will:
  - run migrations
  - create demo users (`admin/xinnai/engineer/cs/agent`, password `Admin123!`)
  - seed demo data
  - start backend on `127.0.0.1:8000`
  - start static frontend on `127.0.0.1:5510`
- stop services: `scripts/dev_down.sh`

Admin "查看站点" link:
- Defaults to `http://127.0.0.1:5510/portal.html`
- Override with env var `FRONTEND_URL`

Business frontend notes:
- 页面会根据角色显示不同功能区（需登录）
- 所有受保护接口必须使用 `Token` 鉴权（`Authorization: Token <token>`）；不再支持 `X-Role` 伪装权限
- 批量导入入口在业务前端，模板文件位于 `templates/`

## Enterprise Ops
- 运行企业级验收测试：`scripts/run_acceptance_tests.sh`
- 运行定时任务（超时审批/SLA提醒/CAPA到期提醒/回访提醒）：`scripts/run_enterprise_jobs.sh`
- 生成 IQ/OQ/PQ 验证包：`scripts/generate_validation_package.sh`
- 生成数据库压测对比报告：`RUN_PG=1 scripts/benchmark_db_compare.sh`
- 生产发布脚本：`scripts/prod_release.sh`
- 生产冒烟验证：`scripts/prod_smoke_test.sh https://crm.your-domain.com`
- 验收清单：`docs/enterprise_acceptance_checklist.md`
- SOP可追溯矩阵：`docs/sop_traceability_matrix.md`
- PostgreSQL 切换方案：`docs/postgresql_migration_plan.md`
- 生产上线手册：`docs/production_go_live_playbook.md`
- 角色操作手册：`docs/role_operations_guide.md`
- UI 使用指引：`docs/ui_guide.md`
- 角色权限矩阵：`docs/role_permission_matrix.md`

## Import Templates
CSV templates are in `templates/` for agents, customers, devices, and work orders.
