import datetime as dt

from django.contrib.auth.models import User
from unittest.mock import patch
from django.core.management import call_command
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase as DjangoTestCase
from django.test import override_settings
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient as DRFAPIClient

from .models import (
    Agent,
    AgentInventory,
    InventoryTransaction,
    ReturnRequest,
    SmsCode,
    WorkOrderAttachment,
    SmsSendTask,
    NotificationLog,
    WorkOrder,
    Tenant,
    UserProfile,
    CapaCase,
    ControlledDocument,
    RecallAction,
    UdiTraceEvent,
)


class APIClient(DRFAPIClient):
    def generic(self, method, path, data="", content_type="application/octet-stream", secure=False, **extra):
        if "HTTP_AUTHORIZATION" not in extra and "HTTP_X_ROLE" in extra:
            role = (extra.get("HTTP_X_ROLE") or "").strip() or "xinnai"
            agent_id = (extra.get("HTTP_X_AGENT_ID") or "").strip()
            tenant_slug = (extra.get("HTTP_X_TENANT_SLUG") or "default").strip() or "default"
            tenant, _ = Tenant.objects.get_or_create(slug=tenant_slug, defaults={"name": tenant_slug})
            username = f"api_{role}_{agent_id or 'na'}_{tenant_slug}"
            user, created = User.objects.get_or_create(username=username)
            if created:
                user.set_password("Test123!")
                user.save(update_fields=["password"])
            profile, _ = UserProfile.objects.get_or_create(user=user, defaults={"role": role, "tenant": tenant})
            updated = False
            if profile.role != role:
                profile.role = role
                updated = True
            if profile.tenant_id != tenant.id:
                profile.tenant = tenant
                updated = True
            if role == "agent":
                agent = Agent.objects.filter(id=agent_id).first() if agent_id else None
                if profile.agent_id != (agent.id if agent else None):
                    profile.agent = agent
                    updated = True
            if updated:
                profile.save()
            token, _ = Token.objects.get_or_create(user=user)
            extra["HTTP_AUTHORIZATION"] = f"Token {token.key}"
        return super().generic(method, path, data=data, content_type=content_type, secure=secure, **extra)


class TestCase(DjangoTestCase):
    pass


class SmokeFlowTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(username="admin", password="Admin123!")
        tenant, _ = Tenant.objects.get_or_create(slug="default", defaults={"name": "Default Tenant"})
        self.profile = UserProfile.objects.create(user=self.user, role="xinnai", tenant=tenant)

    def test_full_flow(self):
        login_res = self.client.post(
            "/api/auth/login/",
            {"username": "admin", "password": "Admin123!"},
            format="json",
        )
        self.assertEqual(login_res.status_code, 200)
        token = login_res.data["token"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token}", HTTP_X_ACTOR="test")

        agent_res = self.client.post("/api/agents/", {"name": "测试代理商"}, format="json")
        self.assertEqual(agent_res.status_code, 201)
        agent_id = agent_res.data["id"]

        cust_res = self.client.post(
            "/api/customers/",
            {"name": "测试客户", "customer_type": "terminal", "agent": agent_id},
            format="json",
        )
        self.assertEqual(cust_res.status_code, 201)

        device_res = self.client.post(
            "/api/devices/",
            {"name": "呼吸机", "model": "XN-100", "sn": "SN-TEST-001"},
            format="json",
        )
        self.assertEqual(device_res.status_code, 201)

        wo_res = self.client.post(
            "/api/work-orders/",
            {
                "source": "terminal",
                "device": device_res.data["id"],
                "contact_name": "张三",
                "contact_phone": "13800000000",
                "device_sn": "SN-TEST-001",
                "description": "无法启动",
            },
            format="json",
        )
        self.assertEqual(wo_res.status_code, 201)
        work_order_id = wo_res.data["id"]

        part_res = self.client.post(
            "/api/part-requests/",
            {"work_order": work_order_id, "part_name": "电源板"},
            format="json",
        )
        self.assertEqual(part_res.status_code, 201)

        comp_res = self.client.post(
            "/api/complaints/",
            {"work_order": work_order_id, "level": "low", "description": "测试投诉"},
            format="json",
        )
        self.assertEqual(comp_res.status_code, 201)

        auth_res = self.client.post(
            "/api/authorizations/",
            {"agent": agent_id, "authorization_type": "repair"},
            format="json",
        )
        self.assertEqual(auth_res.status_code, 201)

        approve_part = self.client.patch(
            f"/api/part-requests/{part_res.data['id']}/",
            {"approval_status": "approved"},
            format="json",
        )
        self.assertEqual(approve_part.status_code, 200)

        approve_comp = self.client.patch(
            f"/api/complaints/{comp_res.data['id']}/",
            {"approval_status": "approved"},
            format="json",
        )
        self.assertEqual(approve_comp.status_code, 200)

        train_res = self.client.post(
            "/api/training-records/",
            {
                "agent": agent_id,
                "course_name": "维修授权培训",
                "score": 95,
                "result": "pass",
                "trained_at": "2026-02-20",
            },
            format="json",
        )
        self.assertEqual(train_res.status_code, 201)

        approve_auth = self.client.patch(
            f"/api/authorizations/{auth_res.data['id']}/",
            {"approval_status": "approved"},
            format="json",
        )
        self.assertEqual(approve_auth.status_code, 200)

        dashboard = self.client.get("/api/dashboard/")
        self.assertEqual(dashboard.status_code, 200)

        metrics = self.client.get("/api/metrics/management/?days=30")
        self.assertEqual(metrics.status_code, 200)
        self.assertIn("totals", metrics.data)

        agent_metrics = self.client.get("/api/metrics/agent/?days=30&agent_id=%s" % agent_id)
        self.assertEqual(agent_metrics.status_code, 200)
        self.assertIn("totals", agent_metrics.data)


class RolePermissionTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin = User.objects.create_user(username="admin", password="Admin123!")
        tenant, _ = Tenant.objects.get_or_create(slug="default", defaults={"name": "Default Tenant"})
        UserProfile.objects.create(user=self.admin, role="xinnai", tenant=tenant)

        tenant, _ = Tenant.objects.get_or_create(slug="default", defaults={"name": "Default Tenant"})
        self.agent = Agent.objects.create(name="测试代理商", status="active", country="China", tenant=tenant)
        self.device = self.client.post(
            "/api/devices/",
            {"name": "呼吸机", "model": "XN-100", "sn": "SN-ROLE-001"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        ).data

        self.work_order = self.client.post(
            "/api/work-orders/",
            {
                "source": "agent",
                "agent": self.agent.id,
                "device": self.device["id"],
                "contact_name": "李四",
                "contact_phone": "13800000001",
                "device_sn": "SN-ROLE-001",
                "description": "测试工单",
            },
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        ).data

    def test_agent_scope_and_restrictions(self):
        # agent can update allowed fields
        res = self.client.patch(
            f"/api/work-orders/{self.work_order['id']}/",
            {"description": "代理商补充描述"},
            format="json",
            HTTP_X_ROLE="agent",
            HTTP_X_AGENT_ID=str(self.agent.id),
            HTTP_X_ACTOR="agent-1",
        )
        self.assertEqual(res.status_code, 200)

        # agent cannot change status
        res = self.client.patch(
            f"/api/work-orders/{self.work_order['id']}/",
            {"status": "closed"},
            format="json",
            HTTP_X_ROLE="agent",
            HTTP_X_AGENT_ID=str(self.agent.id),
            HTTP_X_ACTOR="agent-1",
        )
        self.assertIn(res.status_code, [400, 403])

    def test_engineer_cs_limits(self):
        # engineer cannot close work order
        res = self.client.patch(
            f"/api/work-orders/{self.work_order['id']}/",
            {"status": "closed"},
            format="json",
            HTTP_X_ROLE="engineer",
            HTTP_X_ACTOR="eng-1",
        )
        self.assertEqual(res.status_code, 403)

    def test_engineer_can_create_warranty_decision(self):
        res = self.client.post(
            "/api/warranty-decisions/",
            {
                "work_order": self.work_order["id"],
                "result": "in",
                "decision_date": "2026-03-05",
                "decided_by": "eng-1",
            },
            format="json",
            HTTP_X_ROLE="engineer",
            HTTP_X_ACTOR="eng-1",
        )
        self.assertEqual(res.status_code, 201)

        # create complaint then try close with cs (should be forbidden)
        comp = self.client.post(
            "/api/complaints/",
            {"work_order": self.work_order["id"], "level": "low"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        ).data
        res = self.client.patch(
            f"/api/complaints/{comp['id']}/",
            {"status": "closed"},
            format="json",
            HTTP_X_ROLE="cs",
            HTTP_X_ACTOR="cs-1",
        )
        self.assertEqual(res.status_code, 403)

    def test_approval_permissions(self):
        # part request created
        part = self.client.post(
            "/api/part-requests/",
            {"work_order": self.work_order["id"], "part_name": "电源板"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        ).data

        # engineer cannot approve part request
        res = self.client.patch(
            f"/api/part-requests/{part['id']}/",
            {"approval_status": "approved"},
            format="json",
            HTTP_X_ROLE="engineer",
            HTTP_X_ACTOR="eng-1",
        )
        self.assertEqual(res.status_code, 403)


class StatusTransitionTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        tenant, _ = Tenant.objects.get_or_create(slug="default", defaults={"name": "Default Tenant"})
        self.agent = Agent.objects.create(name="代理商A", status="active", country="China", tenant=tenant)
        self.device = self.client.post(
            "/api/devices/",
            {"name": "呼吸机", "model": "XN-200", "sn": "SN-TRANS-001"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        ).data
        self.work_order = self.client.post(
            "/api/work-orders/",
            {
                "source": "terminal",
                "agent": self.agent.id,
                "device": self.device["id"],
                "contact_name": "王五",
                "contact_phone": "13800000002",
                "device_sn": "SN-TRANS-001",
                "description": "测试状态流转",
            },
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        ).data

    def test_invalid_transition(self):
        # Strict flow: new -> repair is blocked; new -> triage is allowed.
        res = self.client.patch(
            f"/api/work-orders/{self.work_order['id']}/",
            {"status": "repair"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(res.status_code, 400)

        res = self.client.patch(
            f"/api/work-orders/{self.work_order['id']}/",
            {"status": "triage"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(res.status_code, 200)

        res = self.client.patch(
            f"/api/work-orders/{self.work_order['id']}/",
            {"status": "new"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(res.status_code, 400)


class ClosureRequirementTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        tenant, _ = Tenant.objects.get_or_create(slug="default", defaults={"name": "Default Tenant"})
        self.agent = Agent.objects.create(name="代理商B", status="active", country="China", tenant=tenant)
        device = self.client.post(
            "/api/devices/",
            {"name": "呼吸机", "model": "XN-300", "sn": "SN-CLOSE-001"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        ).data
        self.work_order = self.client.post(
            "/api/work-orders/",
            {
                "source": "terminal",
                "agent": self.agent.id,
                "device": device["id"],
                "contact_name": "赵六",
                "contact_phone": "13800000003",
                "device_sn": "SN-CLOSE-001",
                "description": "关闭校验",
                "close_method": "phone",
            },
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        ).data

    def test_close_requires_docs(self):
        res = self.client.patch(
            f"/api/work-orders/{self.work_order['id']}/",
            {"status": "closed"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(res.status_code, 403)

        wd = self.client.post(
            "/api/warranty-decisions/",
            {"work_order": self.work_order["id"], "result": "in"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(wd.status_code, 201)
        self.client.patch(
            f"/api/work-orders/{self.work_order['id']}/",
            {"status": "triage"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.client.patch(
            f"/api/work-orders/{self.work_order['id']}/",
            {"status": "warranty"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )

        rr = self.client.post(
            "/api/repair-reports/",
            {
                "work_order": self.work_order["id"],
                "repair_type": "remote",
                "confirm_by": "客户A",
                "confirm_date": "2025-01-01",
            },
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(rr.status_code, 201)

        res = self.client.patch(
            f"/api/work-orders/{self.work_order['id']}/",
            {"status": "closed"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(res.status_code, 200)


class WarrantyDecisionRuleTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        device = self.client.post(
            "/api/devices/",
            {"name": "呼吸机", "model": "XN-WD-1", "sn": "SN-WD-001"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        ).data
        self.work_order = self.client.post(
            "/api/work-orders/",
            {
                "source": "terminal",
                "device": device["id"],
                "contact_name": "王五",
                "contact_phone": "13800000031",
                "device_sn": "SN-WD-001",
                "description": "保修自动计算",
            },
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        ).data

    def test_warranty_end_date_auto_calculated_from_ship_date_and_months(self):
        res = self.client.post(
            "/api/warranty-decisions/",
            {
                "work_order": self.work_order["id"],
                "ship_date": "2026-01-31",
                "warranty_months": 1,
                "result": "in",
            },
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.data.get("warranty_end_date"), "2026-02-28")


class ApprovalLockTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        device = self.client.post(
            "/api/devices/",
            {"name": "呼吸机", "model": "XN-400", "sn": "SN-LOCK-001"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        ).data
        self.work_order = self.client.post(
            "/api/work-orders/",
            {
                "source": "terminal",
                "device": device["id"],
                "contact_name": "钱七",
                "contact_phone": "13800000004",
                "device_sn": "SN-LOCK-001",
                "description": "审批锁定",
            },
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        ).data

    def test_part_request_locked_after_approval(self):
        part = self.client.post(
            "/api/part-requests/",
            {"work_order": self.work_order["id"], "part_name": "风机"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        ).data
        res = self.client.patch(
            f"/api/part-requests/{part['id']}/",
            {"approval_status": "approved"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(res.status_code, 200)

        res = self.client.patch(
            f"/api/part-requests/{part['id']}/",
            {"part_name": "主板"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(res.status_code, 403)


class KnowledgeBaseTests(TestCase):
    def setUp(self):
        self.client = APIClient()

    def test_create_article_requires_admin(self):
        res = self.client.post(
            "/api/knowledge-articles/",
            {"title": "故障排查", "content": "步骤1..."},
            format="json",
            HTTP_X_ROLE="engineer",
            HTTP_X_ACTOR="eng-1",
        )
        self.assertEqual(res.status_code, 403)

        res = self.client.post(
            "/api/knowledge-articles/",
            {"title": "故障排查", "content": "步骤1..."},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(res.status_code, 201)


class DispatchRuleTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        tenant, _ = Tenant.objects.get_or_create(slug="default", defaults={"name": "Default Tenant"})
        self.agent = Agent.objects.create(name="代理商C", status="active", country="China", region="浙江", tenant=tenant)
        self.device = self.client.post(
            "/api/devices/",
            {"name": "呼吸机", "model": "XN-500", "sn": "SN-DISP-001"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        ).data

    def test_auto_dispatch(self):
        rule = self.client.post(
            "/api/dispatch-rules/",
            {"region": "浙江", "role": "engineer", "handler_name": "工程师A", "active": True, "priority": "medium"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(rule.status_code, 201)

        wo = self.client.post(
            "/api/work-orders/",
            {
                "source": "agent",
                "agent": self.agent.id,
                "device": self.device["id"],
                "contact_name": "孙八",
                "contact_phone": "13800000005",
                "device_sn": "SN-DISP-001",
                "description": "测试自动分派",
                "priority": "medium",
            },
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(wo.status_code, 201)
        self.assertEqual(wo.data.get("handler"), "工程师A")


class SatisfactionLifecycleTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        device = self.client.post(
            "/api/devices/",
            {"name": "呼吸机", "model": "XN-600", "sn": "SN-LIFE-001"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        ).data
        self.device_id = device["id"]
        self.work_order = self.client.post(
            "/api/work-orders/",
            {
                "source": "terminal",
                "device": device["id"],
                "contact_name": "周九",
                "contact_phone": "13800000006",
                "device_sn": "SN-LIFE-001",
                "description": "回访测试",
            },
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        ).data

    def test_satisfaction_and_lifecycle(self):
        sat = self.client.post(
            "/api/customer-satisfactions/",
            {"work_order": self.work_order["id"], "score": 4, "status": "done"},
            format="json",
            HTTP_X_ROLE="cs",
            HTTP_X_ACTOR="cs-1",
        )
        self.assertEqual(sat.status_code, 201)

        life = self.client.post(
            "/api/device-lifecycle-records/",
            {"device": self.device_id, "stage": "install", "engineer": "工程师B"},
            format="json",
            HTTP_X_ROLE="engineer",
            HTTP_X_ACTOR="eng-1",
        )
        self.assertEqual(life.status_code, 201)


class NotificationAndKnowledgeTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        device = self.client.post(
            "/api/devices/",
            {"name": "呼吸机", "model": "XN-700", "sn": "SN-KB-001"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        ).data
        self.work_order = self.client.post(
            "/api/work-orders/",
            {
                "source": "terminal",
                "device": device["id"],
                "contact_name": "郑十",
                "contact_phone": "13800000007",
                "device_sn": "SN-KB-001",
                "description": "E01 报警",
                "product_model": "XN-700",
                "error_code": "E01",
            },
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        ).data

    def test_knowledge_recommend_for_workorder(self):
        article = self.client.post(
            "/api/knowledge-articles/",
            {
                "title": "E01处理",
                "content": "更换滤网",
                "status": "published",
                "related_error_code": "E01",
            },
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(article.status_code, 201)
        res = self.client.get(
            f"/api/work-orders/{self.work_order['id']}/knowledge/",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(res.status_code, 200)
        self.assertTrue(len(res.data) >= 1)

    def test_send_notification(self):
        res = self.client.post(
            "/api/notifications/send/",
            {"channel": "system", "message": "测试通知", "target": "admin"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(res.status_code, 200)


class EndToEndScenarioTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        tenant, _ = Tenant.objects.get_or_create(slug="default", defaults={"name": "Default Tenant"})
        self.agent = Agent.objects.create(name="代理商D", status="active", country="China", region="浙江", tenant=tenant)
        device = self.client.post(
            "/api/devices/",
            {"name": "呼吸机", "model": "XN-800", "sn": "SN-E2E-001"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        ).data
        self.device_id = device["id"]
        self.work_order = self.client.post(
            "/api/work-orders/",
            {
                "source": "agent",
                "agent": self.agent.id,
                "device": self.device_id,
                "contact_name": "陈一",
                "contact_phone": "13800000008",
                "device_sn": "SN-E2E-001",
                "description": "端到端测试",
                "priority": "medium",
                "product_model": "XN-800",
            },
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        ).data

    def test_agent_scope_list(self):
        res = self.client.get(
            "/api/work-orders/",
            HTTP_X_ROLE="agent",
            HTTP_X_AGENT_ID=str(self.agent.id),
            HTTP_X_ACTOR="agent-1",
        )
        self.assertEqual(res.status_code, 200)
        results = res.data.get('results', res.data) if isinstance(res.data, dict) else res.data
        self.assertTrue(any(item["id"] == self.work_order["id"] for item in results))

    def test_sla_overdue_flag(self):
        from django.utils import timezone
        import datetime as dt
        from .models import WorkOrder

        WorkOrder.objects.filter(id=self.work_order["id"]).update(
            created_at=timezone.now() - dt.timedelta(hours=80)
        )
        res = self.client.get("/api/work-orders/", HTTP_X_ROLE="xinnai", HTTP_X_ACTOR="xinnai")
        results = res.data.get('results', res.data) if isinstance(res.data, dict) else res.data
        item = next(x for x in results if x["id"] == self.work_order["id"])
        self.assertTrue(item["overdue"])
        self.assertEqual(item["sla_hours"], 48)

    def test_dispatch_load_balance(self):
        rule1 = self.client.post(
            "/api/dispatch-rules/",
            {"region": "浙江", "role": "engineer", "handler_name": "工程师1", "active": True},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        rule2 = self.client.post(
            "/api/dispatch-rules/",
            {"region": "浙江", "role": "engineer", "handler_name": "工程师2", "active": True},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(rule1.status_code, 201)
        self.assertEqual(rule2.status_code, 201)

        wo1 = self.client.post(
            "/api/work-orders/",
            {
                "source": "agent",
                "agent": self.agent.id,
                "device": self.device_id,
                "contact_name": "陈二",
                "contact_phone": "13800000009",
                "device_sn": "SN-E2E-001",
                "description": "负载测试1",
            },
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        wo2 = self.client.post(
            "/api/work-orders/",
            {
                "source": "agent",
                "agent": self.agent.id,
                "device": self.device_id,
                "contact_name": "陈三",
                "contact_phone": "13800000010",
                "device_sn": "SN-E2E-001",
                "description": "负载测试2",
            },
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertNotEqual(wo1.data.get("handler"), wo2.data.get("handler"))

    def test_followup_reminder_creates_log(self):
        from django.utils import timezone
        import datetime as dt

        sat = self.client.post(
            "/api/customer-satisfactions/",
            {
                "work_order": self.work_order["id"],
                "score": 3,
                "follow_up_required": True,
                "follow_up_date": (timezone.now() - dt.timedelta(days=1)).date().isoformat(),
            },
            format="json",
            HTTP_X_ROLE="cs",
            HTTP_X_ACTOR="cs-1",
        )
        self.assertEqual(sat.status_code, 201)
        res = self.client.post(
            "/api/follow-ups/run/",
            {},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(res.status_code, 200)


class InventoryAndSwapTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        tenant, _ = Tenant.objects.get_or_create(slug="default", defaults={"name": "Default Tenant"})
        self.agent = Agent.objects.create(name="代理商E", status="active", country="China", region="广东", tenant=tenant)
        self.device = self.client.post(
            "/api/devices/",
            {"name": "呼吸机", "model": "XN-900", "sn": "SN-INV-001"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        ).data

    def test_inventory_flow(self):
        inv = self.client.post(
            "/api/agent-inventories/",
            {
                "agent": self.agent.id,
                "item_type": "part",
                "name": "过滤器",
                "model": "F-100",
                "quantity": 10,
            },
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(inv.status_code, 201)

        tx = self.client.post(
            "/api/inventory-transactions/",
            {
                "agent": self.agent.id,
                "item_type": "part",
                "name": "过滤器",
                "model": "F-100",
                "quantity": -2,
                "action": "consume",
            },
            format="json",
            HTTP_X_ROLE="cs",
            HTTP_X_ACTOR="cs-1",
        )
        self.assertEqual(tx.status_code, 201)

    def test_seasonal_swap(self):
        swap = self.client.post(
            "/api/seasonal-swaps/",
            {
                "agent": self.agent.id,
                "device": self.device["id"],
                "from_model": "XN-900",
                "to_model": "XN-900W",
                "reason": "换季升级",
            },
            format="json",
            HTTP_X_ROLE="cs",
            HTTP_X_ACTOR="cs-1",
        )
        self.assertEqual(swap.status_code, 201)


class ReturnRequestTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        device = self.client.post(
            "/api/devices/",
            {"name": "呼吸机", "model": "XN-910", "sn": "SN-RET-001"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        ).data
        self.device_id = device["id"]

    def test_return_flow(self):
        req = self.client.post(
            "/api/return-requests/",
            {
                "order_no": "ORD-001",
                "channel": "ecommerce",
                "reason": "no_reason",
                "device": self.device_id,
            },
            format="json",
            HTTP_X_ROLE="cs",
            HTTP_X_ACTOR="cs-1",
        )
        self.assertEqual(req.status_code, 201)

        approve = self.client.patch(
            f"/api/return-requests/{req.data['id']}/",
            {"status": "approved"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(approve.status_code, 200)


class ReturnApprovalConfigTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        device = self.client.post(
            "/api/devices/",
            {"name": "呼吸机", "model": "XN-920", "sn": "SN-RET-002"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        ).data
        self.device_id = device["id"]

    def test_approval_role_enforced(self):
        cfg = self.client.post(
            "/api/return-approval-configs/",
            {"channel": "ecommerce", "reason": "no_reason", "min_amount": 0, "max_amount": 999999, "required_role": "cs"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(cfg.status_code, 201)

        req = self.client.post(
            "/api/return-requests/",
            {"order_no": "ORD-002", "channel": "ecommerce", "reason": "no_reason", "device": self.device_id},
            format="json",
            HTTP_X_ROLE="cs",
            HTTP_X_ACTOR="cs-1",
        )
        self.assertEqual(req.status_code, 201)

        # engineer should not approve when required_role=cs
        approve = self.client.patch(
            f"/api/return-requests/{req.data['id']}/",
            {"status": "approved"},
            format="json",
            HTTP_X_ROLE="engineer",
            HTTP_X_ACTOR="eng-1",
        )
        self.assertEqual(approve.status_code, 403)


class ReturnRestockTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        tenant, _ = Tenant.objects.get_or_create(slug="default", defaults={"name": "Default Tenant"})
        self.agent = Agent.objects.create(name="代理商F", status="active", country="China", tenant=tenant)

    def test_restock_on_received(self):
        inv = self.client.post(
            "/api/agent-inventories/",
            {"agent": self.agent.id, "item_type": "part", "name": "滤网", "model": "F-200", "quantity": 0},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(inv.status_code, 201)

        req = self.client.post(
            "/api/return-requests/",
            {
                "order_no": "ORD-003",
                "channel": "ecommerce",
                "reason": "no_reason",
                "agent": self.agent.id,
                "restock_quantity": 2,
                "restock_item_type": "part",
                "restock_name": "滤网",
                "restock_model": "F-200",
            },
            format="json",
            HTTP_X_ROLE="cs",
            HTTP_X_ACTOR="cs-1",
        )
        self.assertEqual(req.status_code, 201)

        approve = self.client.patch(
            f"/api/return-requests/{req.data['id']}/",
            {"status": "approved"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(approve.status_code, 200)

        upd = self.client.patch(
            f"/api/return-requests/{req.data['id']}/",
            {"status": "received"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(upd.status_code, 200)

        inv_list = self.client.get("/api/agent-inventories/", HTTP_X_ROLE="xinnai", HTTP_X_ACTOR="xinnai")
        results = inv_list.data.get('results', inv_list.data) if isinstance(inv_list.data, dict) else inv_list.data
        item = next(x for x in results if x["name"] == "滤网")
        self.assertEqual(item["quantity"], 2)


class AdditionalFlowTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        tenant, _ = Tenant.objects.get_or_create(slug="default", defaults={"name": "Default Tenant"})
        self.agent = Agent.objects.create(name="代理商G", status="active", country="China", region="江苏", tenant=tenant)
        device = self.client.post(
            "/api/devices/",
            {"name": "呼吸机", "model": "XN-930", "sn": "SN-AD-001"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        ).data
        self.device_id = device["id"]
        self.work_order = self.client.post(
            "/api/work-orders/",
            {
                "source": "agent",
                "agent": self.agent.id,
                "device": self.device_id,
                "contact_name": "测试",
                "contact_phone": "13800000011",
                "device_sn": "SN-AD-001",
                "description": "异常场景测试",
            },
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        ).data

    def test_agent_cannot_update_other_agent_scope(self):
        res = self.client.patch(
            f"/api/work-orders/{self.work_order['id']}/",
            {"description": "非法修改"},
            format="json",
            HTTP_X_ROLE="agent",
            HTTP_X_AGENT_ID="999",
            HTTP_X_ACTOR="agent-x",
        )
        self.assertIn(res.status_code, [403, 404])

    def test_return_request_approval_role_mismatch(self):
        req = self.client.post(
            "/api/return-requests/",
            {"order_no": "ORD-004", "channel": "ecommerce", "reason": "no_reason"},
            format="json",
            HTTP_X_ROLE="cs",
            HTTP_X_ACTOR="cs-2",
        )
        self.assertEqual(req.status_code, 201)

        approve = self.client.patch(
            f"/api/return-requests/{req.data['id']}/",
            {"status": "approved"},
            format="json",
            HTTP_X_ROLE="engineer",
            HTTP_X_ACTOR="eng-2",
        )
        self.assertEqual(approve.status_code, 403)

    def test_close_requires_documents(self):
        res = self.client.patch(
            f"/api/work-orders/{self.work_order['id']}/",
            {"status": "closed"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(res.status_code, 403)

    def test_part_request_requires_device(self):
        wo = self.client.post(
            "/api/work-orders/",
            {
                "source": "terminal",
                "contact_name": "测试",
                "contact_phone": "13800000012",
                "device_sn": "",
                "description": "无设备工单",
            },
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(wo.status_code, 201)
        part = self.client.post(
            "/api/part-requests/",
            {"work_order": wo.data["id"], "part_name": "电源板"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(part.status_code, 400)


class EdgeCaseTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        tenant, _ = Tenant.objects.get_or_create(slug="default", defaults={"name": "Default Tenant"})
        self.agent = Agent.objects.create(name="代理商H", status="active", country="China", tenant=tenant)

    def test_duplicate_return_order_no(self):
        req1 = self.client.post(
            "/api/return-requests/",
            {"order_no": "ORD-DUP", "channel": "ecommerce", "reason": "no_reason"},
            format="json",
            HTTP_X_ROLE="cs",
            HTTP_X_ACTOR="cs-3",
        )
        self.assertEqual(req1.status_code, 201)

        req2 = self.client.post(
            "/api/return-requests/",
            {"order_no": "ORD-DUP", "channel": "ecommerce", "reason": "no_reason"},
            format="json",
            HTTP_X_ROLE="cs",
            HTTP_X_ACTOR="cs-3",
        )
        self.assertIn(req2.status_code, [400, 403])

    def test_inventory_cannot_be_negative(self):
        inv = self.client.post(
            "/api/agent-inventories/",
            {"agent": self.agent.id, "item_type": "part", "name": "阀门", "quantity": 1},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(inv.status_code, 201)

        tx = self.client.post(
            "/api/inventory-transactions/",
            {
                "agent": self.agent.id,
                "item_type": "part",
                "name": "阀门",
                "quantity": -5,
                "action": "consume",
            },
            format="json",
            HTTP_X_ROLE="cs",
            HTTP_X_ACTOR="cs-4",
        )
        self.assertEqual(tx.status_code, 403)

    def test_double_approval_blocked(self):
        req = self.client.post(
            "/api/return-requests/",
            {"order_no": "ORD-DOUBLE", "channel": "ecommerce", "reason": "no_reason"},
            format="json",
            HTTP_X_ROLE="cs",
            HTTP_X_ACTOR="cs-5",
        )
        self.assertEqual(req.status_code, 201)
        first = self.client.patch(
            f"/api/return-requests/{req.data['id']}/",
            {"status": "approved"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(first.status_code, 200)

        second = self.client.patch(
            f"/api/return-requests/{req.data['id']}/",
            {"status": "approved"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(second.status_code, 403)

    def test_inventory_double_consume_blocked(self):
        inv = self.client.post(
            "/api/agent-inventories/",
            {"agent": self.agent.id, "item_type": "part", "name": "阀门", "quantity": 1},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(inv.status_code, 201)

        first = self.client.post(
            "/api/inventory-transactions/",
            {
                "agent": self.agent.id,
                "item_type": "part",
                "name": "阀门",
                "quantity": -1,
                "action": "consume",
            },
            format="json",
            HTTP_X_ROLE="cs",
            HTTP_X_ACTOR="cs-4",
        )
        self.assertEqual(first.status_code, 201)

        second = self.client.post(
            "/api/inventory-transactions/",
            {
                "agent": self.agent.id,
                "item_type": "part",
                "name": "阀门",
                "quantity": -1,
                "action": "consume",
            },
            format="json",
            HTTP_X_ROLE="cs",
            HTTP_X_ACTOR="cs-4",
        )
        self.assertEqual(second.status_code, 403)
        self.assertEqual(InventoryTransaction.objects.filter(name="阀门").count(), 1)

class AdvancedEdgeCaseTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        tenant, _ = Tenant.objects.get_or_create(slug="default", defaults={"name": "Default Tenant"})
        self.agent = Agent.objects.create(name="代理商I", status="active", country="China", tenant=tenant)

    def test_approval_timeout(self):
        cfg = self.client.post(
            "/api/return-approval-configs/",
            {"channel": "ecommerce", "reason": "no_reason", "min_amount": 0, "max_amount": 999999, "required_role": "cs", "timeout_hours": 1},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(cfg.status_code, 201)

        req = self.client.post(
            "/api/return-requests/",
            {"order_no": "ORD-TIMEOUT", "channel": "ecommerce", "reason": "no_reason"},
            format="json",
            HTTP_X_ROLE="cs",
            HTTP_X_ACTOR="cs-6",
        )
        self.assertEqual(req.status_code, 201)

        ReturnRequest.objects.filter(id=req.data["id"]).update(created_at=timezone.now() - dt.timedelta(hours=2))
        approve = self.client.patch(
            f"/api/return-requests/{req.data['id']}/",
            {"status": "approved"},
            format="json",
            HTTP_X_ROLE="cs",
            HTTP_X_ACTOR="cs-6",
        )
        self.assertEqual(approve.status_code, 403)

    def test_refund_duplicate_blocked(self):
        req = self.client.post(
            "/api/return-requests/",
            {"order_no": "ORD-REFUND", "channel": "ecommerce", "reason": "no_reason", "refund_amount": "199.00"},
            format="json",
            HTTP_X_ROLE="cs",
            HTTP_X_ACTOR="cs-7",
        )
        self.assertEqual(req.status_code, 201)

        approve = self.client.patch(
            f"/api/return-requests/{req.data['id']}/",
            {"status": "approved"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(approve.status_code, 200)

        first = self.client.patch(
            f"/api/return-requests/{req.data['id']}/",
            {"status": "refunded", "refund_ref_no": "RF-DOUBLE"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(first.status_code, 200)

        second = self.client.patch(
            f"/api/return-requests/{req.data['id']}/",
            {"status": "refunded", "refund_ref_no": "RF-DOUBLE"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(second.status_code, 403)

    def test_refund_requires_ref_no_and_unique(self):
        req1 = self.client.post(
            "/api/return-requests/",
            {"order_no": "ORD-REF-001", "channel": "ecommerce", "reason": "no_reason", "refund_amount": "99.00"},
            format="json",
            HTTP_X_ROLE="cs",
            HTTP_X_ACTOR="cs-10",
        )
        self.assertEqual(req1.status_code, 201)

        approve1 = self.client.patch(
            f"/api/return-requests/{req1.data['id']}/",
            {"status": "approved"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(approve1.status_code, 200)

        missing_ref = self.client.patch(
            f"/api/return-requests/{req1.data['id']}/",
            {"status": "refunded"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(missing_ref.status_code, 403)

        ok_ref = self.client.patch(
            f"/api/return-requests/{req1.data['id']}/",
            {"status": "refunded", "refund_ref_no": "RF-001"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(ok_ref.status_code, 200)

        req2 = self.client.post(
            "/api/return-requests/",
            {"order_no": "ORD-REF-002", "channel": "ecommerce", "reason": "no_reason", "refund_amount": "59.00"},
            format="json",
            HTTP_X_ROLE="cs",
            HTTP_X_ACTOR="cs-11",
        )
        self.assertEqual(req2.status_code, 201)

        approve2 = self.client.patch(
            f"/api/return-requests/{req2.data['id']}/",
            {"status": "approved"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(approve2.status_code, 200)

        dup_ref = self.client.patch(
            f"/api/return-requests/{req2.data['id']}/",
            {"status": "refunded", "refund_ref_no": "RF-001"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertIn(dup_ref.status_code, [400, 403])

    def test_restock_idempotent_on_multiple_status_updates(self):
        inv = self.client.post(
            "/api/agent-inventories/",
            {"agent": self.agent.id, "item_type": "part", "name": "滤芯", "model": "F-300", "quantity": 0},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(inv.status_code, 201)

        req = self.client.post(
            "/api/return-requests/",
            {
                "order_no": "ORD-RESTOCK",
                "channel": "ecommerce",
                "reason": "no_reason",
                "agent": self.agent.id,
                "restock_quantity": 2,
                "restock_item_type": "part",
                "restock_name": "滤芯",
                "restock_model": "F-300",
            },
            format="json",
            HTTP_X_ROLE="cs",
            HTTP_X_ACTOR="cs-8",
        )
        self.assertEqual(req.status_code, 201)

        approve = self.client.patch(
            f"/api/return-requests/{req.data['id']}/",
            {"status": "approved"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(approve.status_code, 200)

        received = self.client.patch(
            f"/api/return-requests/{req.data['id']}/",
            {"status": "received"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(received.status_code, 200)

        inspected = self.client.patch(
            f"/api/return-requests/{req.data['id']}/",
            {"status": "inspected"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(inspected.status_code, 200)

        tx_count = InventoryTransaction.objects.filter(note=f"return_request:{req.data['id']}").count()
        self.assertEqual(tx_count, 1)

        inv_item = AgentInventory.objects.get(agent=self.agent, name="滤芯", model="F-300")
        self.assertEqual(inv_item.quantity, 2)

    def test_concurrent_approval_conflict(self):
        req = self.client.post(
            "/api/return-requests/",
            {"order_no": "ORD-CONFLICT", "channel": "ecommerce", "reason": "no_reason"},
            format="json",
            HTTP_X_ROLE="cs",
            HTTP_X_ACTOR="cs-9",
        )
        self.assertEqual(req.status_code, 201)

        approve = self.client.patch(
            f"/api/return-requests/{req.data['id']}/",
            {"status": "approved"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(approve.status_code, 200)

        reject = self.client.patch(
            f"/api/return-requests/{req.data['id']}/",
            {"status": "rejected"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(reject.status_code, 403)

    def test_auto_timeout_flow(self):
        cfg = self.client.post(
            "/api/return-approval-configs/",
            {"channel": "ecommerce", "reason": "no_reason", "min_amount": 0, "max_amount": 999999, "required_role": "cs", "timeout_hours": 1},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(cfg.status_code, 201)

        req = self.client.post(
            "/api/return-requests/",
            {"order_no": "ORD-AUTO", "channel": "ecommerce", "reason": "no_reason"},
            format="json",
            HTTP_X_ROLE="cs",
            HTTP_X_ACTOR="cs-12",
        )
        self.assertEqual(req.status_code, 201)

        ReturnRequest.objects.filter(id=req.data["id"]).update(created_at=timezone.now() - dt.timedelta(hours=2))
        run = self.client.post(
            "/api/return-requests/auto_timeout/",
            {},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(run.status_code, 200)
        self.assertEqual(run.data["updated"], 1)

        item = ReturnRequest.objects.get(id=req.data["id"])
        self.assertEqual(item.status, "rejected")

    def test_invalid_status_transition_blocked(self):
        req = self.client.post(
            "/api/return-requests/",
            {"order_no": "ORD-INVALID", "channel": "ecommerce", "reason": "no_reason"},
            format="json",
            HTTP_X_ROLE="cs",
            HTTP_X_ACTOR="cs-13",
        )
        self.assertEqual(req.status_code, 201)

        bad = self.client.patch(
            f"/api/return-requests/{req.data['id']}/",
            {"status": "refunded", "refund_ref_no": "RF-BAD"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        )
        self.assertEqual(bad.status_code, 403)


class FakeRedis:
    def __init__(self):
        self.store = {}
    def ping(self):
        return True
    def get(self, key):
        return self.store.get(key)
    def setex(self, key, ttl, value):
        self.store[key] = value
    def delete(self, key):
        if key in self.store:
            del self.store[key]


class SmsCodeFlowTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.fake_redis = FakeRedis()

    def test_public_send_code_and_report(self):
        with patch('core.views.public._get_redis', return_value=self.fake_redis):
            res = self.client.post(
                '/api/public/send_code/',
                {'contact_phone': '13800009999'},
                format='json',
            )
            self.assertEqual(res.status_code, 200)
            # code stored in redis
            code = self.fake_redis.get('sms:code:13800009999')
            self.assertTrue(code)

            res2 = self.client.post(
                '/api/public/report/',
                {
                    'contact_name': '测试用户',
                    'contact_phone': '13800009999',
                    'sms_code': code,
                    'description': '无法启动',
                    'device_sn': 'SN-SMS-001',
                },
                format='multipart',
            )
            self.assertEqual(res2.status_code, 200)

    def test_sms_cleanup(self):
        SmsCode.objects.create(
            phone='13800001111',
            code='000000',
            purpose='public_report',
            expires_at=timezone.now() - dt.timedelta(minutes=10),
        )
        call_command('run_enterprise_jobs', actor='test')
        self.assertEqual(SmsCode.objects.count(), 0)

    def test_public_report_auto_binds_agent_by_device_sn(self):
        tenant, _ = Tenant.objects.get_or_create(slug='default', defaults={'name': 'Default Tenant'})
        agent = Agent.objects.create(name='SN归属代理商', status='active', country='China', tenant=tenant)
        device = self.client.post(
            '/api/devices/',
            {'name': '呼吸机', 'model': 'SN-AUTO-900', 'sn': 'SN-AUTO-001'},
            format='json',
            HTTP_X_ROLE='xinnai',
            HTTP_X_ACTOR='qa-sn',
        ).data
        self.client.post(
            '/api/work-orders/',
            {
                'source': 'agent',
                'agent': agent.id,
                'device': device['id'],
                'contact_name': '历史用户',
                'contact_phone': '13800008881',
                'device_sn': 'SN-AUTO-001',
                'description': '历史工单用于SN归属',
            },
            format='json',
            HTTP_X_ROLE='xinnai',
            HTTP_X_ACTOR='qa-sn',
        )

        with patch('core.views.public._get_redis', return_value=self.fake_redis):
            self.client.post('/api/public/send_code/', {'contact_phone': '13800008882'}, format='json')
            code = self.fake_redis.get('sms:code:13800008882')
            res = self.client.post(
                '/api/public/report/',
                {
                    'contact_name': '终端用户',
                    'contact_phone': '13800008882',
                    'sms_code': code,
                    'description': '终端直报，按SN自动归属',
                    'device_sn': 'SN-AUTO-001',
                },
                format='multipart',
            )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data.get('agent_id'), agent.id)
        self.assertEqual(res.data.get('dispatch_mode'), 'auto_by_sn')
        self.assertEqual(res.data.get('responsible_party'), 'agent')

    def test_public_report_unmatched_sn_goes_to_xinnai_pool(self):
        with patch('core.views.public._get_redis', return_value=self.fake_redis):
            self.client.post('/api/public/send_code/', {'contact_phone': '13800008883'}, format='json')
            code = self.fake_redis.get('sms:code:13800008883')
            res = self.client.post(
                '/api/public/report/',
                {
                    'contact_name': '终端用户',
                    'contact_phone': '13800008883',
                    'sms_code': code,
                    'description': 'SN未命中',
                    'device_sn': 'SN-NOT-FOUND-001',
                },
                format='multipart',
            )
        self.assertEqual(res.status_code, 200)
        self.assertIsNone(res.data.get('agent_id'))
        self.assertEqual(res.data.get('dispatch_mode'), 'xinnai_manual_assign')
        self.assertEqual(res.data.get('responsible_party'), 'xinnai')

    @override_settings(PUBLIC_REPORT_REQUIRE_SMS=False)
    def test_public_status_supports_phone_only_query(self):
        create_res = self.client.post(
            '/api/public/report/',
            {
                'contact_name': '手机号查询用户',
                'contact_phone': '13800007770',
                'description': '仅手机号查询测试',
                'device_sn': 'SN-PHONE-ONLY-001',
            },
            format='multipart',
        )
        self.assertEqual(create_res.status_code, 200)

        status_res = self.client.get('/api/public/status/?contact_phone=13800007770')
        self.assertEqual(status_res.status_code, 200)
        self.assertEqual(status_res.data.get('contact_phone'), '13800007770')


class AttachmentPermissionTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        tenant, _ = Tenant.objects.get_or_create(slug='default', defaults={'name': 'Default Tenant'})
        self.agent1 = Agent.objects.create(name='代理商1', status='active', country='China', tenant=tenant)
        self.agent2 = Agent.objects.create(name='代理商2', status='active', country='China', tenant=tenant)
        device = self.client.post(
            '/api/devices/',
            {'name': '呼吸机', 'model': 'XN-500', 'sn': 'SN-ATT-001'},
            format='json',
            HTTP_X_ROLE='xinnai',
            HTTP_X_ACTOR='xinnai',
        ).data
        self.work_order = self.client.post(
            '/api/work-orders/',
            {
                'source': 'agent',
                'agent': self.agent1.id,
                'device': device['id'],
                'contact_name': '测试',
                'contact_phone': '13800000005',
                'device_sn': 'SN-ATT-001',
                'description': '附件测试',
            },
            format='json',
            HTTP_X_ROLE='xinnai',
            HTTP_X_ACTOR='xinnai',
        ).data

    def test_attachment_permissions(self):
        file = SimpleUploadedFile('test.txt', b'hello', content_type='text/plain')
        res = self.client.post(
            f"/api/work-orders/{self.work_order['id']}/upload_attachment/",
            {'files': [file], 'attachment_category': 'report'},
            format='multipart',
            HTTP_X_ROLE='xinnai',
            HTTP_X_ACTOR='xinnai',
        )
        self.assertEqual(res.status_code, 200)

        # agent1 can list attachments
        res2 = self.client.get(
            f"/api/work-orders/{self.work_order['id']}/attachments/",
            HTTP_X_ROLE='agent',
            HTTP_X_AGENT_ID=str(self.agent1.id),
            HTTP_X_ACTOR='agent-1',
        )
        self.assertEqual(res2.status_code, 200)
        attachment_id = res2.data[0]['id']

        # agent2 should be forbidden
        res3 = self.client.get(
            f"/api/work-orders/{self.work_order['id']}/attachments/",
            HTTP_X_ROLE='agent',
            HTTP_X_AGENT_ID=str(self.agent2.id),
            HTTP_X_ACTOR='agent-2',
        )
        self.assertIn(res3.status_code, [403, 404])

        # agent2 download forbidden
        res4 = self.client.get(
            f"/api/work-orders/{self.work_order['id']}/attachments/{attachment_id}/download/",
            HTTP_X_ROLE='agent',
            HTTP_X_AGENT_ID=str(self.agent2.id),
            HTTP_X_ACTOR='agent-2',
        )
        self.assertIn(res4.status_code, [403, 404])


class SmsRateLimitTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.fake_redis = FakeRedis()

    def test_send_rate_limit(self):
        with patch('core.views.public._get_redis', return_value=self.fake_redis):
            for _ in range(6):
                res = self.client.post(
                    '/api/public/send_code/',
                    {'contact_phone': '13800001234'},
                    format='json',
                )
            self.assertEqual(res.status_code, 429)


class RoleWorkflowTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        tenant, _ = Tenant.objects.get_or_create(slug='default', defaults={'name': 'Default Tenant'})
        self.agent = Agent.objects.create(name='代理商R', status='active', country='China', tenant=tenant)
        device = self.client.post(
            '/api/devices/',
            {'name': '呼吸机', 'model': 'XN-600', 'sn': 'SN-ROLEFLOW-001'},
            format='json',
            HTTP_X_ROLE='xinnai',
            HTTP_X_ACTOR='xinnai',
        ).data
        self.work_order = self.client.post(
            '/api/work-orders/',
            {
                'source': 'agent',
                'agent': self.agent.id,
                'device': device['id'],
                'contact_name': '测试人',
                'contact_phone': '13800000006',
                'device_sn': 'SN-ROLEFLOW-001',
                'description': '角色流程测试',
                'close_method': 'phone',
            },
            format='json',
            HTTP_X_ROLE='xinnai',
            HTTP_X_ACTOR='xinnai',
        ).data

    def test_agent_update_allowed_fields(self):
        res = self.client.patch(
            f"/api/work-orders/{self.work_order['id']}/",
            {'description': '代理商补充'},
            format='json',
            HTTP_X_ROLE='agent',
            HTTP_X_AGENT_ID=str(self.agent.id),
            HTTP_X_ACTOR='agent-1',
        )
        self.assertEqual(res.status_code, 200)

    def test_engineer_create_repair(self):
        self.client.patch(
            f"/api/work-orders/{self.work_order['id']}/",
            {'status': 'triage'},
            format='json',
            HTTP_X_ROLE='engineer',
            HTTP_X_ACTOR='eng-1',
        )
        self.client.patch(
            f"/api/work-orders/{self.work_order['id']}/",
            {'status': 'warranty'},
            format='json',
            HTTP_X_ROLE='engineer',
            HTTP_X_ACTOR='eng-1',
        )
        res = self.client.post(
            '/api/repair-reports/',
            {
                'work_order': self.work_order['id'],
                'repair_type': 'remote',
                'confirm_by': '客户B',
                'confirm_date': '2025-01-01',
            },
            format='json',
            HTTP_X_ROLE='engineer',
            HTTP_X_ACTOR='eng-1',
        )
        self.assertEqual(res.status_code, 201)

    def test_admin_can_close_after_docs(self):
        self.client.patch(
            f"/api/work-orders/{self.work_order['id']}/",
            {'status': 'triage'},
            format='json',
            HTTP_X_ROLE='xinnai',
            HTTP_X_ACTOR='xinnai',
        )
        self.client.patch(
            f"/api/work-orders/{self.work_order['id']}/",
            {'status': 'warranty'},
            format='json',
            HTTP_X_ROLE='xinnai',
            HTTP_X_ACTOR='xinnai',
        )
        self.client.post(
            '/api/warranty-decisions/',
            {'work_order': self.work_order['id'], 'result': 'in'},
            format='json',
            HTTP_X_ROLE='xinnai',
            HTTP_X_ACTOR='xinnai',
        )
        self.client.post(
            '/api/repair-reports/',
            {
                'work_order': self.work_order['id'],
                'repair_type': 'remote',
                'confirm_by': '客户B',
                'confirm_date': '2025-01-01',
            },
            format='json',
            HTTP_X_ROLE='xinnai',
            HTTP_X_ACTOR='xinnai',
        )
        res = self.client.patch(
            f"/api/work-orders/{self.work_order['id']}/",
            {'status': 'closed'},
            format='json',
            HTTP_X_ROLE='xinnai',
            HTTP_X_ACTOR='xinnai',
        )
        self.assertEqual(res.status_code, 200)


class CsFlowTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        tenant, _ = Tenant.objects.get_or_create(slug='default', defaults={'name': 'Default Tenant'})
        self.agent = Agent.objects.create(name='代理商CS', status='active', country='China', tenant=tenant)
        device = self.client.post(
            '/api/devices/',
            {'name': '呼吸机', 'model': 'XN-700', 'sn': 'SN-CS-001'},
            format='json',
            HTTP_X_ROLE='xinnai',
            HTTP_X_ACTOR='xinnai',
        ).data
        self.work_order = self.client.post(
            '/api/work-orders/',
            {
                'source': 'terminal',
                'agent': self.agent.id,
                'device': device['id'],
                'contact_name': '客服测试',
                'contact_phone': '13800000007',
                'device_sn': 'SN-CS-001',
                'description': '客服流程测试',
                'close_method': 'phone',
            },
            format='json',
            HTTP_X_ROLE='xinnai',
            HTTP_X_ACTOR='xinnai',
        ).data

    def test_cs_cannot_close(self):
        res = self.client.patch(
            f"/api/work-orders/{self.work_order['id']}/",
            {'status': 'closed'},
            format='json',
            HTTP_X_ROLE='cs',
            HTTP_X_ACTOR='cs-1',
        )
        self.assertIn(res.status_code, [400, 403])

    def test_cs_can_update_contact(self):
        res = self.client.patch(
            f"/api/work-orders/{self.work_order['id']}/",
            {'contact_name': '客服更新', 'contact_phone': '13800000008'},
            format='json',
            HTTP_X_ROLE='cs',
            HTTP_X_ACTOR='cs-1',
        )
        self.assertEqual(res.status_code, 200)


class H5ReportFlowTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.fake_redis = FakeRedis()

    def test_full_h5_flow_with_attachment(self):
        with patch('core.views.public._get_redis', return_value=self.fake_redis):
            res = self.client.post(
                '/api/public/send_code/',
                {'contact_phone': '13800005555'},
                format='json',
            )
            self.assertEqual(res.status_code, 200)
            code = self.fake_redis.get('sms:code:13800005555')
            self.assertTrue(code)

            file = SimpleUploadedFile('photo.jpg', b'img', content_type='image/jpeg')
            res2 = self.client.post(
                '/api/public/report/',
                {
                    'contact_name': 'H5用户',
                    'contact_phone': '13800005555',
                    'sms_code': code,
                    'description': 'H5报修',
                    'device_sn': 'SN-H5-001',
                    'files': [file],
                },
                format='multipart',
            )
            self.assertEqual(res2.status_code, 200)

            wo = WorkOrder.objects.filter(contact_phone='13800005555').first()
            self.assertIsNotNone(wo)
            # attachment exists
            self.assertTrue(WorkOrderAttachment.objects.filter(work_order=wo).exists())


class OverdueNotifyTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        tenant, _ = Tenant.objects.get_or_create(slug='default', defaults={'name': 'Default Tenant'})
        self.agent = Agent.objects.create(name='代理商SLA', status='active', country='China', tenant=tenant)
        device = self.client.post(
            '/api/devices/',
            {'name': '呼吸机', 'model': 'XN-800', 'sn': 'SN-SLA-001'},
            format='json',
            HTTP_X_ROLE='xinnai',
            HTTP_X_ACTOR='xinnai',
        ).data
        self.work_order = self.client.post(
            '/api/work-orders/',
            {
                'source': 'terminal',
                'agent': self.agent.id,
                'device': device['id'],
                'contact_name': 'SLA用户',
                'contact_phone': '13800000009',
                'device_sn': 'SN-SLA-001',
                'description': 'SLA测试',
                'priority': 'urgent',
            },
            format='json',
            HTTP_X_ROLE='xinnai',
            HTTP_X_ACTOR='xinnai',
        ).data
        # force overdue
        WorkOrder.objects.filter(id=self.work_order['id']).update(
            created_at=timezone.now() - dt.timedelta(hours=24)
        )

    def test_overdue_notification_created(self):
        call_command('run_enterprise_jobs', actor='test')
        self.assertTrue(NotificationLog.objects.filter(related_type='WorkOrder', related_id=str(self.work_order['id'])).exists())


class AgentFullFlowTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.fake_redis = FakeRedis()
        tenant, _ = Tenant.objects.get_or_create(slug='default', defaults={'name': 'Default Tenant'})
        self.agent = Agent.objects.create(name='代理商Full', status='active', country='China', tenant=tenant)
        device = self.client.post(
            '/api/devices/',
            {'name': '呼吸机', 'model': 'XN-900', 'sn': 'SN-AGENT-001'},
            format='json',
            HTTP_X_ROLE='xinnai',
            HTTP_X_ACTOR='xinnai',
        ).data
        self.work_order = self.client.post(
            '/api/work-orders/',
            {
                'source': 'agent',
                'agent': self.agent.id,
                'device': device['id'],
                'contact_name': '代理商用户',
                'contact_phone': '13800000010',
                'device_sn': 'SN-AGENT-001',
                'description': '代理商全流程',
                'close_method': 'phone',
            },
            format='json',
            HTTP_X_ROLE='xinnai',
            HTTP_X_ACTOR='xinnai',
        ).data

    def test_agent_flow_with_attachment_and_close(self):
        # agent uploads attachment
        file = SimpleUploadedFile('agent.txt', b'agent', content_type='text/plain')
        res = self.client.post(
            f"/api/work-orders/{self.work_order['id']}/upload_attachment/",
            {'files': [file], 'attachment_category': 'report'},
            format='multipart',
            HTTP_X_ROLE='agent',
            HTTP_X_AGENT_ID=str(self.agent.id),
            HTTP_X_ACTOR='agent-1',
        )
        self.assertEqual(res.status_code, 200)

        # agent creates part request
        part = self.client.post(
            '/api/part-requests/',
            {'work_order': self.work_order['id'], 'part_name': '滤网'},
            format='json',
            HTTP_X_ROLE='agent',
            HTTP_X_AGENT_ID=str(self.agent.id),
            HTTP_X_ACTOR='agent-1',
        )
        self.assertEqual(part.status_code, 201)

        # admin approves part
        res = self.client.patch(
            f"/api/part-requests/{part.data['id']}/",
            {'approval_status': 'approved'},
            format='json',
            HTTP_X_ROLE='xinnai',
            HTTP_X_ACTOR='xinnai',
        )
        self.assertEqual(res.status_code, 200)

        # admin creates warranty + repair
        wd = self.client.post(
            '/api/warranty-decisions/',
            {'work_order': self.work_order['id'], 'result': 'in'},
            format='json',
            HTTP_X_ROLE='xinnai',
            HTTP_X_ACTOR='xinnai',
        )
        self.assertEqual(wd.status_code, 201)
        self.client.patch(
            f"/api/work-orders/{self.work_order['id']}/",
            {'status': 'triage'},
            format='json',
            HTTP_X_ROLE='xinnai',
            HTTP_X_ACTOR='xinnai',
        )
        self.client.patch(
            f"/api/work-orders/{self.work_order['id']}/",
            {'status': 'warranty'},
            format='json',
            HTTP_X_ROLE='xinnai',
            HTTP_X_ACTOR='xinnai',
        )

        rr = self.client.post(
            '/api/repair-reports/',
            {
                'work_order': self.work_order['id'],
                'repair_type': 'remote',
                'confirm_by': '客户确认',
                'confirm_date': '2025-01-01',
            },
            format='json',
            HTTP_X_ROLE='xinnai',
            HTTP_X_ACTOR='xinnai',
        )
        self.assertEqual(rr.status_code, 201)

        # admin closes
        res = self.client.patch(
            f"/api/work-orders/{self.work_order['id']}/",
            {'status': 'closed'},
            format='json',
            HTTP_X_ROLE='xinnai',
            HTTP_X_ACTOR='xinnai',
        )
        self.assertEqual(res.status_code, 200)


class SmsRetryTests(TestCase):
    def setUp(self):
        self.client = APIClient()

    def test_sms_retry_flow(self):
        task = SmsSendTask.objects.create(
            phone='13800006666',
            message='test',
            provider='mock',
            status='failed',
            retries=0,
            next_retry_at=timezone.now() - dt.timedelta(minutes=1),
        )
        with patch('core.notifications.send_notification', return_value=(False, 'fail')):
            call_command('run_enterprise_jobs', actor='test')
        task.refresh_from_db()
        self.assertGreaterEqual(task.retries, 1)
        self.assertEqual(task.status, 'failed')


class CrossTenantTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.tenant1, _ = Tenant.objects.get_or_create(slug='t1', defaults={'name': 'T1'})
        self.tenant2, _ = Tenant.objects.get_or_create(slug='t2', defaults={'name': 'T2'})
        self.agent1 = Agent.objects.create(name='AgentT1', status='active', country='China', tenant=self.tenant1)
        self.agent2 = Agent.objects.create(name='AgentT2', status='active', country='China', tenant=self.tenant2)
        device = self.client.post(
            '/api/devices/',
            {'name': '呼吸机', 'model': 'XN-1000', 'sn': 'SN-TEN-001'},
            format='json',
            HTTP_X_ROLE='xinnai',
            HTTP_X_ACTOR='xinnai',
        ).data
        self.work_order = self.client.post(
            '/api/work-orders/',
            {
                'source': 'agent',
                'agent': self.agent1.id,
                'device': device['id'],
                'contact_name': '跨租户',
                'contact_phone': '13800000011',
                'device_sn': 'SN-TEN-001',
                'description': '跨租户测试',
            },
            format='json',
            HTTP_X_ROLE='xinnai',
            HTTP_X_ACTOR='xinnai',
        ).data

    def test_agent_cross_tenant_denied(self):
        res = self.client.get(
            f"/api/work-orders/{self.work_order['id']}/",
            HTTP_X_ROLE='agent',
            HTTP_X_AGENT_ID=str(self.agent2.id),
            HTTP_X_ACTOR='agent-2',
        )
        self.assertIn(res.status_code, [403, 404])

    def test_tenant_slug_isolation(self):
        device = self.client.post(
            '/api/devices/',
            {'name': '主机', 'model': 'XN-2000', 'sn': 'SN-TEN-2000'},
            format='json',
            HTTP_X_ROLE='xinnai',
            HTTP_X_ACTOR='xinnai',
            HTTP_X_TENANT_SLUG='t1',
        ).data
        wo_t1 = self.client.post(
            '/api/work-orders/',
            {
                'source': 'agent',
                'agent': self.agent1.id,
                'device': device['id'],
                'contact_name': 'T1用户',
                'contact_phone': '13800000021',
                'device_sn': 'SN-TEN-2000',
                'description': 'T1 only',
            },
            format='json',
            HTTP_X_ROLE='xinnai',
            HTTP_X_ACTOR='xinnai',
            HTTP_X_TENANT_SLUG='t1',
        )
        self.assertEqual(wo_t1.status_code, 201)

        list_t2 = self.client.get(
            '/api/work-orders/',
            HTTP_X_ROLE='xinnai',
            HTTP_X_ACTOR='xinnai',
            HTTP_X_TENANT_SLUG='t2',
        )
        self.assertEqual(list_t2.status_code, 200)
        results = list_t2.data.get('results', list_t2.data) if isinstance(list_t2.data, dict) else list_t2.data
        self.assertTrue(all(str(item.get('id')) != str(wo_t1.data.get('id')) for item in results))


class AgentScopeIsolationTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        tenant, _ = Tenant.objects.get_or_create(slug="default", defaults={"name": "Default Tenant"})
        self.agent1 = Agent.objects.create(name="代理商A1", status="active", country="China", tenant=tenant)
        self.agent2 = Agent.objects.create(name="代理商A2", status="active", country="China", tenant=tenant)
        device1 = self.client.post(
            "/api/devices/",
            {"name": "设备1", "model": "XN-A1", "sn": "SN-A1-001"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        ).data
        device2 = self.client.post(
            "/api/devices/",
            {"name": "设备2", "model": "XN-A2", "sn": "SN-A2-001"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        ).data
        self.wo1 = self.client.post(
            "/api/work-orders/",
            {
                "source": "agent",
                "agent": self.agent1.id,
                "device": device1["id"],
                "contact_name": "A1用户",
                "contact_phone": "13810000001",
                "device_sn": "SN-A1-001",
                "description": "A1工单",
            },
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        ).data
        self.wo2 = self.client.post(
            "/api/work-orders/",
            {
                "source": "agent",
                "agent": self.agent2.id,
                "device": device2["id"],
                "contact_name": "A2用户",
                "contact_phone": "13810000002",
                "device_sn": "SN-A2-001",
                "description": "A2工单",
            },
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        ).data
        self.part1 = self.client.post(
            "/api/part-requests/",
            {"work_order": self.wo1["id"], "device_sn": "SN-A1-001", "part_name": "滤网", "fault_desc": "堵塞", "change_reason": "损坏"},
            format="json",
            HTTP_X_ROLE="agent",
            HTTP_X_AGENT_ID=str(self.agent1.id),
            HTTP_X_ACTOR="agent-a1",
        ).data
        self.client.post(
            "/api/part-requests/",
            {"work_order": self.wo2["id"], "device_sn": "SN-A2-001", "part_name": "风机", "fault_desc": "异响", "change_reason": "磨损"},
            format="json",
            HTTP_X_ROLE="agent",
            HTTP_X_AGENT_ID=str(self.agent2.id),
            HTTP_X_ACTOR="agent-a2",
        )
        self.client.post(
            "/api/part-returns/",
            {"work_order": self.wo1["id"], "part_name": "滤网"},
            format="json",
            HTTP_X_ROLE="agent",
            HTTP_X_AGENT_ID=str(self.agent1.id),
            HTTP_X_ACTOR="agent-a1",
        )
        self.client.post(
            "/api/part-returns/",
            {"work_order": self.wo2["id"], "part_name": "风机"},
            format="json",
            HTTP_X_ROLE="agent",
            HTTP_X_AGENT_ID=str(self.agent2.id),
            HTTP_X_ACTOR="agent-a2",
        )
        self.client.post(
            "/api/rma-records/",
            {"work_order": self.wo1["id"], "rma_type": "rma", "reason": "测试A1"},
            format="json",
            HTTP_X_ROLE="agent",
            HTTP_X_AGENT_ID=str(self.agent1.id),
            HTTP_X_ACTOR="agent-a1",
        )
        self.client.post(
            "/api/rma-records/",
            {"work_order": self.wo2["id"], "rma_type": "rma", "reason": "测试A2"},
            format="json",
            HTTP_X_ROLE="agent",
            HTTP_X_AGENT_ID=str(self.agent2.id),
            HTTP_X_ACTOR="agent-a2",
        )

    def test_agent_create_work_order_forced_to_self_agent(self):
        res = self.client.post(
            "/api/work-orders/",
            {
                "source": "agent",
                "agent": self.agent2.id,
                "contact_name": "越权",
                "contact_phone": "13810000003",
                "device_sn": "SN-HACK-001",
                "description": "尝试越权建单",
            },
            format="json",
            HTTP_X_ROLE="agent",
            HTTP_X_AGENT_ID=str(self.agent1.id),
            HTTP_X_ACTOR="agent-a1",
        )
        self.assertEqual(res.status_code, 403)

        res2 = self.client.post(
            "/api/work-orders/",
            {
                "source": "agent",
                "contact_name": "A1新建",
                "contact_phone": "13810000004",
                "device_sn": "SN-A1-NEW",
                "description": "正常建单",
            },
            format="json",
            HTTP_X_ROLE="agent",
            HTTP_X_AGENT_ID=str(self.agent1.id),
            HTTP_X_ACTOR="agent-a1",
        )
        self.assertEqual(res2.status_code, 201)
        self.assertEqual(res2.data.get("agent"), self.agent1.id)

    def test_agent_cannot_create_part_request_for_other_agent_order(self):
        res = self.client.post(
            "/api/part-requests/",
            {
                "work_order": self.wo2["id"],
                "device_sn": "SN-A2-001",
                "part_name": "越权配件",
                "fault_desc": "测试",
                "change_reason": "测试",
            },
            format="json",
            HTTP_X_ROLE="agent",
            HTTP_X_AGENT_ID=str(self.agent1.id),
            HTTP_X_ACTOR="agent-a1",
        )
        self.assertEqual(res.status_code, 403)

    def test_agent_list_only_own_part_request_part_return_and_rma(self):
        part_res = self.client.get(
            "/api/part-requests/",
            HTTP_X_ROLE="agent",
            HTTP_X_AGENT_ID=str(self.agent1.id),
            HTTP_X_ACTOR="agent-a1",
        )
        self.assertEqual(part_res.status_code, 200)
        part_rows = part_res.data.get("results", part_res.data) if isinstance(part_res.data, dict) else part_res.data
        self.assertEqual(len(part_rows), 1)
        self.assertEqual(part_rows[0]["work_order"], self.wo1["id"])

        return_res = self.client.get(
            "/api/part-returns/",
            HTTP_X_ROLE="agent",
            HTTP_X_AGENT_ID=str(self.agent1.id),
            HTTP_X_ACTOR="agent-a1",
        )
        self.assertEqual(return_res.status_code, 200)
        return_rows = return_res.data.get("results", return_res.data) if isinstance(return_res.data, dict) else return_res.data
        self.assertEqual(len(return_rows), 1)
        self.assertEqual(return_rows[0]["work_order"], self.wo1["id"])

        rma_res = self.client.get(
            "/api/rma-records/",
            HTTP_X_ROLE="agent",
            HTTP_X_AGENT_ID=str(self.agent1.id),
            HTTP_X_ACTOR="agent-a1",
        )
        self.assertEqual(rma_res.status_code, 200)
        rma_rows = rma_res.data.get("results", rma_res.data) if isinstance(rma_res.data, dict) else rma_res.data
        self.assertEqual(len(rma_rows), 1)
        self.assertEqual(rma_rows[0]["work_order"], self.wo1["id"])


class WorkflowOwnershipTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        tenant, _ = Tenant.objects.get_or_create(slug="default", defaults={"name": "Default Tenant"})
        self.agent = Agent.objects.create(name="流程代理商", status="active", country="China", tenant=tenant)
        self.xinnai_handoff_agent = Agent.objects.create(
            name="升级代理商",
            status="active",
            country="China",
            tenant=tenant,
            service_responsibility="xinnai",
        )
        self.device = self.client.post(
            "/api/devices/",
            {"name": "主机", "model": "FLOW-900", "sn": "SN-FLOW-001"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-flow",
        ).data

    def test_agent_can_finish_own_workflow_end_to_end(self):
        wo = self.client.post(
            "/api/work-orders/",
            {
                "source": "agent",
                "agent": self.agent.id,
                "device": self.device["id"],
                "contact_name": "代理商用户",
                "contact_phone": "13818880001",
                "device_sn": "SN-FLOW-001",
                "product_model": "FLOW-900",
                "description": "代理商自主闭环",
                "close_method": "phone",
            },
            format="json",
            HTTP_X_ROLE="agent",
            HTTP_X_AGENT_ID=str(self.agent.id),
            HTTP_X_ACTOR="agent-flow",
        )
        self.assertEqual(wo.status_code, 201)
        wid = wo.data["id"]

        triage = self.client.patch(
            f"/api/work-orders/{wid}/",
            {"status": "triage"},
            format="json",
            HTTP_X_ROLE="agent",
            HTTP_X_AGENT_ID=str(self.agent.id),
            HTTP_X_ACTOR="agent-flow",
        )
        self.assertEqual(triage.status_code, 200)

        wd = self.client.post(
            "/api/warranty-decisions/",
            {"work_order": wid, "result": "in"},
            format="json",
            HTTP_X_ROLE="agent",
            HTTP_X_AGENT_ID=str(self.agent.id),
            HTTP_X_ACTOR="agent-flow",
        )
        self.assertEqual(wd.status_code, 201)

        to_warranty = self.client.patch(
            f"/api/work-orders/{wid}/",
            {"status": "warranty"},
            format="json",
            HTTP_X_ROLE="agent",
            HTTP_X_AGENT_ID=str(self.agent.id),
            HTTP_X_ACTOR="agent-flow",
        )
        self.assertEqual(to_warranty.status_code, 200)

        repair = self.client.post(
            "/api/repair-reports/",
            {
                "work_order": wid,
                "repair_type": "remote",
                "action": "完成处理",
                "test_result": "pass",
                "confirm_by": "代理商客户",
                "confirm_date": timezone.now().date().isoformat(),
            },
            format="json",
            HTTP_X_ROLE="agent",
            HTTP_X_AGENT_ID=str(self.agent.id),
            HTTP_X_ACTOR="agent-flow",
        )
        self.assertEqual(repair.status_code, 201)

        close = self.client.patch(
            f"/api/work-orders/{wid}/",
            {"status": "closed", "close_method": "phone"},
            format="json",
            HTTP_X_ROLE="agent",
            HTTP_X_AGENT_ID=str(self.agent.id),
            HTTP_X_ACTOR="agent-flow",
        )
        self.assertEqual(close.status_code, 200)
        self.assertEqual(close.data["status"], "closed")

    def test_agent_cannot_progress_escalated_work_order(self):
        wo = self.client.post(
            "/api/work-orders/",
            {
                "source": "agent",
                "agent": self.xinnai_handoff_agent.id,
                "device": self.device["id"],
                "contact_name": "升级用户",
                "contact_phone": "13818880002",
                "device_sn": "SN-FLOW-001",
                "product_model": "FLOW-900",
                "description": "需升级新奈",
            },
            format="json",
            HTTP_X_ROLE="agent",
            HTTP_X_AGENT_ID=str(self.xinnai_handoff_agent.id),
            HTTP_X_ACTOR="agent-escalate",
        )
        self.assertEqual(wo.status_code, 201)
        wid = wo.data["id"]

        blocked = self.client.patch(
            f"/api/work-orders/{wid}/",
            {"status": "triage"},
            format="json",
            HTTP_X_ROLE="agent",
            HTTP_X_AGENT_ID=str(self.xinnai_handoff_agent.id),
            HTTP_X_ACTOR="agent-escalate",
        )
        self.assertEqual(blocked.status_code, 403)

class AdverseEventFlowTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        tenant, _ = Tenant.objects.get_or_create(slug="default", defaults={"name": "Default Tenant"})
        self.agent = Agent.objects.create(name="AE-代理商", status="active", country="China", tenant=tenant)
        device = self.client.post(
            "/api/devices/",
            {"name": "呼吸机", "model": "AE-900", "sn": "SN-AE-001"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        ).data
        self.work_order = self.client.post(
            "/api/work-orders/",
            {
                "source": "agent",
                "agent": self.agent.id,
                "device": device["id"],
                "contact_name": "AE用户",
                "contact_phone": "13800008888",
                "device_sn": "SN-AE-001",
                "description": "治疗中断",
                "injury_flag": True,
            },
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        ).data

    def test_create_submit_and_sign_adverse_event(self):
        create_res = self.client.post(
            "/api/adverse-event-reports/",
            {
                "work_order": self.work_order["id"],
                "level": "serious",
                "patient_impact": True,
                "injury_flag": True,
                "description": "设备告警导致治疗中断",
                "immediate_action": "更换备用机并持续监测",
            },
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-ae",
        )
        self.assertEqual(create_res.status_code, 201)
        self.assertTrue(create_res.data.get("event_no", "").startswith("AER-"))

        submit_res = self.client.post(
            f"/api/adverse-event-reports/{create_res.data['id']}/submit/",
            {},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-ae",
        )
        self.assertEqual(submit_res.status_code, 200)
        self.assertEqual(submit_res.data["status"], "submitted")

        check_res = self.client.get(
            f"/api/adverse-event-reports/{create_res.data['id']}/regulatory_check/",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-ae",
        )
        self.assertEqual(check_res.status_code, 200)
        self.assertIn("deadline", check_res.data)
        self.assertIn("required_fields", check_res.data)

        sign_res = self.client.post(
            "/api/electronic-signatures/",
            {
                "target_type": "AdverseEventReport",
                "target_id": str(create_res.data["id"]),
                "sign_type": "submit",
                "sign_reason": "监管上报前签核确认",
                "note": "提交监管上报前签核",
                "password": "Test123!",
            },
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-ae",
        )
        self.assertEqual(sign_res.status_code, 201)
        self.assertTrue(bool(sign_res.data.get("sign_hash")))

        report_res = self.client.post(
            f"/api/adverse-event-reports/{create_res.data['id']}/mark_reported/",
            {"authority": "nmpa", "authority_report_no": "NMPA-2026-001"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-ae",
        )
        self.assertEqual(report_res.status_code, 200)
        self.assertEqual(report_res.data["status"], "reported")

        tpl_res = self.client.get(
            f"/api/adverse-event-reports/{create_res.data['id']}/regulatory_template/",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-ae",
        )
        self.assertEqual(tpl_res.status_code, 200)
        self.assertIn("profile", tpl_res.data)
        self.assertIn("required_fields", tpl_res.data)

        export_res = self.client.get(
            f"/api/adverse-event-reports/{create_res.data['id']}/regulatory_export/",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-ae",
        )
        self.assertEqual(export_res.status_code, 200)
        self.assertIn("text/csv", export_res["Content-Type"])
        self.assertIn("AER-", export_res.content.decode("utf-8"))


class CapaRecallUdiFlowTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        tenant, _ = Tenant.objects.get_or_create(slug="default", defaults={"name": "Default Tenant"})
        self.agent = Agent.objects.create(name="CRU-代理商", status="active", country="China", tenant=tenant)
        self.device = self.client.post(
            "/api/devices/",
            {"name": "呼吸机", "model": "CRU-100", "sn": "SN-CRU-001"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        ).data
        self.work_order = self.client.post(
            "/api/work-orders/",
            {
                "source": "agent",
                "agent": self.agent.id,
                "device": self.device["id"],
                "contact_name": "CRU用户",
                "contact_phone": "13800007777",
                "device_sn": "SN-CRU-001",
                "description": "异常告警",
            },
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="xinnai",
        ).data

    def test_capa_recall_udi_chain(self):
        ae = self.client.post(
            "/api/adverse-event-reports/",
            {
                "work_order": self.work_order["id"],
                "level": "serious",
                "description": "临床中断事件",
            },
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-cru",
        ).data

        capa_res = self.client.post(
            "/api/capa-cases/",
            {
                "work_order": self.work_order["id"],
                "adverse_event": ae["id"],
                "root_cause": "主板批次风险",
                "corrective_action": "更换主板",
                "preventive_action": "批次加严测试",
                "owner": "质量经理",
            },
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-cru",
        )
        self.assertEqual(capa_res.status_code, 201)
        self.assertTrue(capa_res.data["capa_no"].startswith("CAPA-"))

        capa_verify = self.client.patch(
            f"/api/capa-cases/{capa_res.data['id']}/",
            {"status": "verified"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-cru",
        )
        self.assertEqual(capa_verify.status_code, 200)

        recall_res = self.client.post(
            "/api/recall-actions/",
            {
                "level": "limited",
                "reason": "主板批次风险",
                "affected_model": "CRU-100",
                "affected_batch": "CRU",
            },
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-cru",
        )
        self.assertEqual(recall_res.status_code, 201)
        self.assertTrue(recall_res.data["recall_no"].startswith("RECALL-"))

        recall_approve = self.client.patch(
            f"/api/recall-actions/{recall_res.data['id']}/",
            {"status": "approved"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-cru",
        )
        self.assertEqual(recall_approve.status_code, 200)

        scope_res = self.client.post(
            f"/api/recall-actions/{recall_res.data['id']}/generate_scope/",
            {"location": "上海仓"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-cru",
        )
        self.assertEqual(scope_res.status_code, 200)
        self.assertGreaterEqual(scope_res.data.get("matched", 0), 1)

        scope_export = self.client.get(
            f"/api/recall-actions/{recall_res.data['id']}/scope_export/",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-cru",
        )
        self.assertEqual(scope_export.status_code, 200)
        self.assertIn("text/csv", scope_export["Content-Type"])
        self.assertIn("SN-CRU-001", scope_export.content.decode("utf-8"))

        trace_res = self.client.post(
            "/api/udi-trace-events/",
            {
                "device": self.device["id"],
                "work_order": self.work_order["id"],
                "recall_action": recall_res.data["id"],
                "event_type": "recall",
                "location": "上海仓",
                "operator": "服务主管",
                "note": "召回登记完成",
            },
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-cru",
        )
        self.assertEqual(trace_res.status_code, 201)

        chain = self.client.get(
            f"/api/devices/{self.device['id']}/trace_chain/",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-cru",
        )
        self.assertEqual(chain.status_code, 200)
        self.assertGreaterEqual(len(chain.data.get("events", [])), 1)

        evidence_file = SimpleUploadedFile("capa.txt", b"verified evidence", content_type="text/plain")
        evidence_res = self.client.post(
            "/api/capa-evidences/",
            {"capa_case": capa_res.data["id"], "file": evidence_file, "note": "8D report"},
            format="multipart",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-cru",
        )
        self.assertEqual(evidence_res.status_code, 201)

        sign_res = self.client.post(
            "/api/electronic-signatures/",
            {
                "target_type": "CapaCase",
                "target_id": str(capa_res.data["id"]),
                "sign_type": "close",
                "sign_reason": "CAPA 关闭批准",
                "note": "CAPA close approval",
                "password": "Test123!",
            },
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-cru",
        )
        self.assertEqual(sign_res.status_code, 201)

        verify_res = self.client.get(
            "/api/electronic-signatures/verify_integrity/?target_type=CapaCase&target_id=%s" % capa_res.data["id"],
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-cru",
        )
        self.assertEqual(verify_res.status_code, 200)
        self.assertTrue(verify_res.data["ok"])

        close_res = self.client.post(
            f"/api/capa-cases/{capa_res.data['id']}/close_case/",
            {},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-cru",
        )
        self.assertEqual(close_res.status_code, 200)
        self.assertEqual(close_res.data["status"], "closed")


class SecurityAuthTests(DjangoTestCase):
    def setUp(self):
        self.client = DRFAPIClient()
        self.user = User.objects.create_user(username="secure_admin", password="Admin123!")
        tenant, _ = Tenant.objects.get_or_create(slug="default", defaults={"name": "Default Tenant"})
        UserProfile.objects.create(user=self.user, role="xinnai", tenant=tenant)

    def test_anonymous_dashboard_denied(self):
        res = self.client.get("/api/dashboard/")
        self.assertEqual(res.status_code, 401)

    def test_header_only_role_denied_when_legacy_disabled(self):
        res = self.client.get("/api/dashboard/", HTTP_X_ROLE="xinnai", HTTP_X_ACTOR="spoof")
        self.assertEqual(res.status_code, 401)

    def test_token_auth_allows_dashboard(self):
        login_res = self.client.post(
            "/api/auth/login/",
            {"username": "secure_admin", "password": "Admin123!"},
            format="json",
        )
        self.assertEqual(login_res.status_code, 200)
        token = login_res.data["token"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token}", HTTP_X_ACTOR="secure")
        res = self.client.get("/api/dashboard/")
        self.assertEqual(res.status_code, 200)


class UserAccountRoleAndPasswordTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.tenant, _ = Tenant.objects.get_or_create(slug="default", defaults={"name": "Default Tenant"})
        self.agent = Agent.objects.create(name="账号代理商", status="active", country="China", tenant=self.tenant)

    def test_create_agent_engineer_user_and_me_contains_scope(self):
        create_res = self.client.post(
            "/api/auth/users/",
            {
                "username": "agent_eng_u1",
                "password": "Admin123!",
                "role": "engineer",
                "org_scope": "agent",
                "agent_id": self.agent.id,
                "is_active": True,
            },
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-user",
        )
        self.assertEqual(create_res.status_code, 201)
        self.assertEqual(create_res.data["org_scope"], "agent")
        self.assertEqual(create_res.data["role"], "engineer")
        self.assertEqual(create_res.data["agent_id"], self.agent.id)

        login_res = self.client.post(
            "/api/auth/login/",
            {"username": "agent_eng_u1", "password": "Admin123!"},
            format="json",
        )
        self.assertEqual(login_res.status_code, 200)
        token = login_res.data["token"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token}", HTTP_X_ACTOR="agent-eng")
        me_res = self.client.get("/api/auth/me/")
        self.assertEqual(me_res.status_code, 200)
        self.assertEqual(me_res.data["org_scope"], "agent")
        self.assertEqual(me_res.data["role"], "engineer")

    def test_self_change_password_and_admin_reset_password(self):
        create_res = self.client.post(
            "/api/auth/users/",
            {
                "username": "pwd_user_1",
                "password": "Admin123!",
                "role": "cs",
                "org_scope": "xinnai",
                "is_active": True,
            },
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-user",
        )
        self.assertEqual(create_res.status_code, 201)
        uid = create_res.data["id"]

        login_user = self.client.post(
            "/api/auth/login/",
            {"username": "pwd_user_1", "password": "Admin123!"},
            format="json",
        )
        self.assertEqual(login_user.status_code, 200)
        token = login_user.data["token"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token}", HTTP_X_ACTOR="pwd-user")
        ch = self.client.post(
            "/api/auth/change-password/",
            {"old_password": "Admin123!", "new_password": "Admin456!"},
            format="json",
        )
        self.assertEqual(ch.status_code, 200)

        login_new = self.client.post(
            "/api/auth/login/",
            {"username": "pwd_user_1", "password": "Admin456!"},
            format="json",
        )
        self.assertEqual(login_new.status_code, 200)

        self.client.credentials()
        reset_res = self.client.post(
            f"/api/auth/users/{uid}/reset-password/",
            {"new_password": "Admin789!"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-admin",
        )
        self.assertEqual(reset_res.status_code, 200)
        login_reset = self.client.post(
            "/api/auth/login/",
            {"username": "pwd_user_1", "password": "Admin789!"},
            format="json",
        )
        self.assertEqual(login_reset.status_code, 200)

    def test_agent_scope_cannot_use_admin_role(self):
        res = self.client.post(
            "/api/auth/users/",
            {
                "username": "bad_scope_role",
                "password": "Admin123!",
                "role": "admin",
                "org_scope": "agent",
                "agent_id": self.agent.id,
            },
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-admin",
        )
        self.assertEqual(res.status_code, 400)


@override_settings(CAPA_REMIND_DAYS=3, CAPA_NOTIFY_CHANNELS=["system"])
class CapaReminderJobTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.tenant, _ = Tenant.objects.get_or_create(slug="default", defaults={"name": "Default Tenant"})

    def test_run_enterprise_jobs_creates_capa_due_reminder_once(self):
        capa = CapaCase.objects.create(
            tenant=self.tenant,
            capa_no="CAPA-JOB-001",
            owner="质量经理",
            due_date=timezone.now().date() + dt.timedelta(days=1),
            status="open",
        )
        call_command("run_enterprise_jobs", actor="test")
        self.assertTrue(
            NotificationLog.objects.filter(related_type="CapaCase", related_id=str(capa.id)).exists()
        )
        first_count = NotificationLog.objects.filter(related_type="CapaCase", related_id=str(capa.id)).count()

        call_command("run_enterprise_jobs", actor="test")
        second_count = NotificationLog.objects.filter(related_type="CapaCase", related_id=str(capa.id)).count()
        self.assertEqual(first_count, second_count)


class WorkOrderSopPathTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        tenant, _ = Tenant.objects.get_or_create(slug="default", defaults={"name": "Default Tenant"})
        self.agent = Agent.objects.create(name="SOP-代理商", status="active", country="China", tenant=tenant)
        self.customer = self.client.post(
            "/api/customers/",
            {"name": "SOP客户", "customer_type": "terminal", "agent": self.agent.id},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-sop",
        ).data
        self.device = self.client.post(
            "/api/devices/",
            {"name": "呼吸机", "model": "SOP-900", "sn": "SN-SOP-001"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-sop",
        ).data

    def _create_work_order(self, phone, desc):
        res = self.client.post(
            "/api/work-orders/",
            {
                "source": "agent",
                "agent": self.agent.id,
                "customer": self.customer["id"],
                "device": self.device["id"],
                "contact_name": "SOP用户",
                "contact_phone": phone,
                "device_sn": self.device["sn"],
                "description": desc,
                "close_method": "phone",
            },
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-sop",
        )
        self.assertEqual(res.status_code, 201)
        return res.data

    def test_mainline_from_create_to_close_with_gates(self):
        old_wo = self._create_work_order("13800009901", "旧工单，用于历史查询")
        wo = self._create_work_order("13800009902", "主流程工单")

        ready_check = self.client.get(
            f"/api/work-orders/{wo['id']}/closure_check/",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-sop",
        )
        self.assertEqual(ready_check.status_code, 200)
        self.assertFalse(ready_check.data["ready"])
        self.assertIn("保修判定", ready_check.data["missing"])
        self.assertIn("维修服务单", ready_check.data["missing"])

        agent_close = self.client.patch(
            f"/api/work-orders/{wo['id']}/",
            {"status": "closed"},
            format="json",
            HTTP_X_ROLE="agent",
            HTTP_X_AGENT_ID=str(self.agent.id),
            HTTP_X_ACTOR="qa-agent",
        )
        self.assertIn(agent_close.status_code, [400, 403])

        triage = self.client.patch(
            f"/api/work-orders/{wo['id']}/",
            {"status": "triage"},
            format="json",
            HTTP_X_ROLE="engineer",
            HTTP_X_ACTOR="qa-eng",
        )
        self.assertEqual(triage.status_code, 200)
        warranty = self.client.patch(
            f"/api/work-orders/{wo['id']}/",
            {"status": "warranty"},
            format="json",
            HTTP_X_ROLE="engineer",
            HTTP_X_ACTOR="qa-eng",
        )
        self.assertEqual(warranty.status_code, 200)
        repair = self.client.patch(
            f"/api/work-orders/{wo['id']}/",
            {"status": "repair"},
            format="json",
            HTTP_X_ROLE="engineer",
            HTTP_X_ACTOR="qa-eng",
        )
        self.assertEqual(repair.status_code, 200)

        engineer_close = self.client.patch(
            f"/api/work-orders/{wo['id']}/",
            {"status": "closed"},
            format="json",
            HTTP_X_ROLE="engineer",
            HTTP_X_ACTOR="qa-eng",
        )
        self.assertEqual(engineer_close.status_code, 403)

        no_doc_close = self.client.patch(
            f"/api/work-orders/{wo['id']}/",
            {"status": "closed"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-sop",
        )
        self.assertEqual(no_doc_close.status_code, 403)

        wd = self.client.post(
            "/api/warranty-decisions/",
            {"work_order": wo["id"], "result": "in", "basis": "SOP校验"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-sop",
        )
        self.assertEqual(wd.status_code, 201)
        rr = self.client.post(
            "/api/repair-reports/",
            {
                "work_order": wo["id"],
                "repair_type": "remote",
                "fault_confirmed": True,
                "root_cause": "传感器松动",
                "action": "固定并复测",
                "confirm_by": "代理商A",
                "confirm_date": "2026-02-21",
            },
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-sop",
        )
        self.assertEqual(rr.status_code, 201)

        ready_check2 = self.client.get(
            f"/api/work-orders/{wo['id']}/closure_check/",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-sop",
        )
        self.assertEqual(ready_check2.status_code, 200)
        self.assertTrue(ready_check2.data["ready"])

        close_res = self.client.patch(
            f"/api/work-orders/{wo['id']}/",
            {"status": "closed"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-sop",
        )
        self.assertEqual(close_res.status_code, 200)

        history_res = self.client.get(
            f"/api/work-orders/{wo['id']}/history/",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-sop",
        )
        self.assertEqual(history_res.status_code, 200)
        old_ids = {row["id"] for row in history_res.data.get("items", [])}
        self.assertIn(old_wo["id"], old_ids)

    def test_backward_transition_blocked(self):
        wo = self._create_work_order("13800009903", "状态回退校验")
        self.client.patch(
            f"/api/work-orders/{wo['id']}/",
            {"status": "triage"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-sop",
        )
        self.client.patch(
            f"/api/work-orders/{wo['id']}/",
            {"status": "warranty"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-sop",
        )
        to_repair = self.client.patch(
            f"/api/work-orders/{wo['id']}/",
            {"status": "repair"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-sop",
        )
        self.assertEqual(to_repair.status_code, 200)
        back = self.client.patch(
            f"/api/work-orders/{wo['id']}/",
            {"status": "triage"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-sop",
        )
        self.assertEqual(back.status_code, 400)


class ComplianceEnhancementTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.tenant, _ = Tenant.objects.get_or_create(slug="default", defaults={"name": "Default Tenant"})
        self.agent = Agent.objects.create(name="CMP-代理商", status="active", country="China", tenant=self.tenant)

    def test_controlled_document_lifecycle(self):
        create_res = self.client.post(
            "/api/controlled-documents/",
            {"title": "SOP-售后流程", "category": "SOP", "version": "v1.0", "owner": "质量经理"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-cmp",
        )
        self.assertEqual(create_res.status_code, 201)
        self.assertTrue(create_res.data["doc_no"].startswith("DOC-"))

        submit = self.client.post(
            f"/api/controlled-documents/{create_res.data['id']}/submit_review/",
            {},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-cmp",
        )
        self.assertEqual(submit.status_code, 200)
        self.assertEqual(submit.data["status"], "review")

        approve = self.client.post(
            f"/api/controlled-documents/{create_res.data['id']}/approve_effective/",
            {},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-cmp",
        )
        self.assertEqual(approve.status_code, 200)
        self.assertEqual(approve.data["status"], "effective")

        clone = self.client.post(
            f"/api/controlled-documents/{create_res.data['id']}/clone_version/",
            {"version": "v1.1", "change_summary": "修订流程细节"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-cmp",
        )
        self.assertEqual(clone.status_code, 200)
        self.assertEqual(clone.data["version"], "v1.1")
        self.assertEqual(ControlledDocument.objects.filter(id=clone.data["id"]).count(), 1)

    def test_authorization_requires_training_before_approval(self):
        no_train = self.client.post(
            "/api/authorizations/",
            {"agent": self.agent.id, "authorization_type": "repair"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-cmp",
        )
        self.assertEqual(no_train.status_code, 201)

        fail_approve = self.client.patch(
            f"/api/authorizations/{no_train.data['id']}/",
            {"approval_status": "approved"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-cmp",
        )
        self.assertEqual(fail_approve.status_code, 403)

        tr = self.client.post(
            "/api/training-records/",
            {
                "agent": self.agent.id,
                "course_name": "维修授权培训",
                "score": 92,
                "result": "pass",
                "trained_at": "2026-02-20",
                "trainer": "讲师A",
            },
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-cmp",
        )
        self.assertEqual(tr.status_code, 201)

        ok_approve = self.client.patch(
            f"/api/authorizations/{no_train.data['id']}/",
            {"approval_status": "approved"},
            format="json",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-cmp",
        )
        self.assertEqual(ok_approve.status_code, 200)

        check = self.client.get(
            f"/api/authorizations/{no_train.data['id']}/compliance_check/",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-cmp",
        )
        self.assertEqual(check.status_code, 200)
        self.assertTrue(check.data["valid_training"])

    def test_compliance_dashboard_endpoint(self):
        res = self.client.get(
            "/api/compliance/dashboard/",
            HTTP_X_ROLE="xinnai",
            HTTP_X_ACTOR="qa-cmp",
        )
        self.assertEqual(res.status_code, 200)
        self.assertIn("adverse", res.data)
        self.assertIn("capa", res.data)
        self.assertIn("authorization", res.data)
        self.assertIn("documents", res.data)
