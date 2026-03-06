# PostgreSQL 切换与压测方案

## 1. 目标
- 将当前开发默认 SQLite 改为可切换 SQLite/PostgreSQL。
- 通过同口径压测对比两种数据库在 CRM 业务路径下的性能差异。

## 2. 环境变量
使用以下变量启用 PostgreSQL：

```bash
export DB_ENGINE=postgres
export DB_NAME=xinnai_crm
export DB_USER=postgres
export DB_PASSWORD=postgres
export DB_HOST=127.0.0.1
export DB_PORT=5432
export DB_CONN_MAX_AGE=60
export DB_CONNECT_TIMEOUT=5
```

可选：

```bash
export DB_SSLMODE=prefer
```

## 3. 切换步骤
1. 安装依赖：`python3 -m pip install -r backend/requirements.txt`
2. 配置以上环境变量
3. 执行迁移：`python3 backend/manage.py migrate`
4. 启动服务：`python3 backend/manage.py runserver 127.0.0.1:8000 --noreload`

## 4. 基线压测与对比
一键脚本：

```bash
RUN_PG=1 CONCURRENCY=20 REQUESTS=1500 FUZZ=500 scripts/benchmark_db_compare.sh
```

输出文件：
- `docs/benchmarks/sqlite_*.json`
- `docs/benchmarks/postgres_*.json`
- `docs/benchmarks/db_compare_*.md`

## 5. 验证建议
- 切换后先跑：`scripts/run_acceptance_tests.sh`
- 再跑：`scripts/run_all_e2e_tests.sh`
- 最后执行压测对比并归档报告
