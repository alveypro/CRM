# 生产上线与迭代手册（阿里云 ECS）

## 0. 当前结论
- 当前系统可进入小范围生产试运行。
- 完整上线前请先切换 PostgreSQL，并完成备份恢复演练与监控告警配置。

## 1. 推荐架构
- ECS (Ubuntu 22.04/Alibaba Cloud Linux 3)
- Nginx: 提供 HTTPS、静态前端、反向代理 `/api/`
- Gunicorn + Django: 后端 API 与 Admin
- PostgreSQL 14+
- Redis 6+
- systemd: 托管后端和定时任务

## 2. 上线准入清单
- [ ] 域名已解析到 ECS 公网 IP（A 记录）
- [ ] 443/80/22 安全组放行
- [ ] SSL 证书已就绪（Let's Encrypt 或阿里云证书）
- [ ] PostgreSQL 已创建库与用户
- [ ] Redis 已可访问
- [ ] `backend.env` 已填写并保存到服务器
- [ ] `scripts/prod_release.sh` 执行成功
- [ ] `scripts/prod_smoke_test.sh https://你的域名` 通过
- [ ] `scripts/run_acceptance_tests.sh` 在生产镜像环境至少执行一次
- [ ] 数据备份 + 恢复演练通过

## 3. 首次部署步骤（服务器）

### 3.1 安装系统依赖
```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip nginx postgresql redis-server
```

### 3.2 创建运行用户与目录
```bash
sudo useradd -m -s /bin/bash xinnai || true
sudo mkdir -p /opt/xinnai /opt/xinnai/env
sudo chown -R xinnai:xinnai /opt/xinnai
```

### 3.3 上传项目
- 将当前仓库同步到 `/opt/xinnai/xinnai-crm`
- 建议后续切换到 Git 仓库，保障版本可追溯

### 3.4 Python 虚拟环境
```bash
sudo -u xinnai python3 -m venv /opt/xinnai/venv
sudo -u xinnai /opt/xinnai/venv/bin/pip install -U pip
```

### 3.5 数据库初始化
```sql
CREATE DATABASE xinnai_crm;
CREATE USER xinnai WITH PASSWORD 'replace-db-password';
GRANT ALL PRIVILEGES ON DATABASE xinnai_crm TO xinnai;
```

### 3.6 环境变量
```bash
sudo cp /opt/xinnai/xinnai-crm/deploy/env/backend.env.example /opt/xinnai/env/backend.env
sudo chown xinnai:xinnai /opt/xinnai/env/backend.env
sudo chmod 600 /opt/xinnai/env/backend.env
sudo vim /opt/xinnai/env/backend.env
```

### 3.7 配置 systemd
```bash
sudo cp /opt/xinnai/xinnai-crm/deploy/systemd/xinnai-crm-backend.service /etc/systemd/system/
sudo cp /opt/xinnai/xinnai-crm/deploy/systemd/xinnai-enterprise-jobs.service /etc/systemd/system/
sudo cp /opt/xinnai/xinnai-crm/deploy/systemd/xinnai-enterprise-jobs.timer /etc/systemd/system/
```

### 3.8 配置 Nginx
1. 复制 `deploy/nginx/xinnai-crm.conf.template`
2. 替换占位符：域名、证书路径、应用路径
3. 启用配置并重载

```bash
sudo nginx -t
sudo systemctl restart nginx
```

### 3.9 发布并启动
```bash
cd /opt/xinnai/xinnai-crm
sudo -u xinnai BACKEND_ENV_FILE=/opt/xinnai/env/backend.env VENV_PYTHON=/opt/xinnai/venv/bin/python scripts/prod_release.sh
sudo systemctl enable --now xinnai-crm-backend.service
sudo systemctl enable --now xinnai-enterprise-jobs.timer
```

### 3.10 验证
```bash
cd /opt/xinnai/xinnai-crm
scripts/prod_smoke_test.sh https://crm.your-domain.com
```

## 4. 迭代更新流程（每次发版）
1. 本地开发完成并通过：`scripts/run_acceptance_tests.sh`
2. 打版本（建议语义化版本，如 `v2026.02.23-1`）
3. 同步代码到服务器
4. 服务器执行：`scripts/prod_release.sh`
5. 执行：`scripts/prod_smoke_test.sh`
6. 观察 30 分钟日志与错误率后发布公告

## 5. 回滚流程
1. 保留每次发布包（例如 `/opt/xinnai/releases/<version>`）
2. 回滚到上一个稳定版本目录
3. 执行 `scripts/prod_release.sh`（不做 schema 回退时仅代码回退）
4. 如涉及破坏性迁移，必须提前准备数据库回滚脚本

## 6. 运维基线
- 日志查看：`journalctl -u xinnai-crm-backend.service -f`
- 定时任务状态：`systemctl status xinnai-enterprise-jobs.timer`
- 建议告警：5xx 比率、接口 P95、磁盘剩余、PostgreSQL 连接数
- 每日备份：数据库全量 + media 目录

## 7. 风险提示
- 当前项目目录不是 Git 仓库，建议立即迁移到远程 Git 托管。
- 若继续使用 SQLite，不建议承载正式生产并发。
