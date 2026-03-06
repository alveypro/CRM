import datetime as dt
import random
import string

from django.core.management.base import BaseCommand
from django.utils import timezone
from django.db import transaction

from core.models import (
    Agent,
    Customer,
    Device,
    DispatchRule,
    WorkOrder,
    WarrantyDecision,
    RepairReport,
    PartRequest,
    Complaint,
    Authorization,
    RMARecord,
    CustomerSatisfaction,
    Tenant,
)

MODELS = [
    "A20",
    "A20 Plus",
    "ST25 Auto",
    "ST30 Auto for Her",
    "ST35 Auto",
    "ST25",
    "ST25 Pro",
    "ST30",
    "ST30 Pro",
    "ST30 Max",
]


def _rand_sn(prefix):
    suffix = "".join(random.choices(string.ascii_uppercase + string.digits, k=6))
    return f"{prefix}-{suffix}"


class Command(BaseCommand):
    help = "Seed Synaire demo data with realistic workflows."

    def add_arguments(self, parser):
        parser.add_argument("--count", type=int, default=30, help="number of work orders")
        parser.add_argument("--tenant-slug", default="default", help="tenant slug")

    def handle(self, *args, **options):
        count = options["count"]
        tenant_slug = options["tenant_slug"]
        tenant, _ = Tenant.objects.get_or_create(
            slug=tenant_slug, defaults={"name": "Default Tenant", "country": "China", "active": True}
        )

        with transaction.atomic():
            agent, _ = Agent.objects.get_or_create(
                tenant=tenant,
                name="Synaire 代理商-华东",
                defaults={
                    "status": "active",
                    "country": "China",
                    "region": "浙江",
                    "address": "杭州滨江示例路 1 号",
                },
            )

            for rule in [
                ("浙江", "cs", "客服A", "", "medium"),
                ("浙江", "engineer", "工程师A", "ST30", "high"),
                ("上海", "cs", "客服B", "", "medium"),
                ("上海", "engineer", "工程师B", "ST30", "urgent"),
            ]:
                region, role, handler_name, product_model, priority = rule
                DispatchRule.objects.get_or_create(
                    tenant=tenant,
                    region=region,
                    role=role,
                    handler_name=handler_name,
                    product_model=product_model,
                    priority=priority,
                    defaults={"team_scope": "both", "active": True, "current_load": 0},
                )

            # create customers + devices
            customers = []
            devices = []
            for i in range(max(5, count // 5)):
                customer = Customer.objects.create(
                    tenant=tenant,
                    name=f"Synaire 客户-{i+1}",
                    customer_type="terminal",
                    contact_name=f"联系人{i+1}",
                    contact_phone=f"1380000{1000+i}",
                    contact_email=f"c{i+1}@example.com",
                    country="China",
                    region="浙江",
                    address=f"杭州市示例地址{i+1}号",
                    agent=agent,
                )
                customers.append(customer)
                model = random.choice(MODELS)
                device = Device.objects.create(
                    tenant=tenant,
                    name="呼吸机",
                    model=model,
                    sn=_rand_sn(model.replace(" ", "")),
                    ship_date=(timezone.now() - dt.timedelta(days=random.randint(30, 500))).date(),
                    first_use_date=(timezone.now() - dt.timedelta(days=random.randint(1, 300))).date(),
                    install_address=customer.address,
                    warranty_months=24,
                )
                devices.append(device)

            for i in range(count):
                customer = random.choice(customers)
                device = random.choice(devices)
                status = random.choice(["new", "triage", "warranty", "repair", "closed"])
                # ensure closed has docs
                if status == "closed":
                    pass
                for _ in range(5):
                    work_order_no = f"WO-{timezone.now().strftime('%Y%m%d')}-{random.randint(1000,9999)}-{random.randint(100,999)}"
                    if not WorkOrder.objects.filter(work_order_no=work_order_no).exists():
                        break
                work_order = WorkOrder.objects.create(
                    tenant=tenant,
                    work_order_no=work_order_no,
                    source="terminal",
                    status=status,
                    priority=random.choice(["low", "medium", "high", "urgent"]),
                    close_method="phone" if status == "closed" else "",
                    customer=customer,
                    agent=agent,
                    device=device,
                    contact_name=customer.contact_name,
                    contact_phone=customer.contact_phone,
                    contact_email=customer.contact_email,
                    product_name=device.name,
                    product_model=device.model,
                    device_sn=device.sn,
                    ship_date=device.ship_date,
                    first_use_date=device.first_use_date,
                    report_date=timezone.now().date(),
                    description=random.choice([
                        "设备无法启动",
                        "出现错误码E01",
                        "噪音异常",
                        "压力不足",
                    ]),
                )

                # warranty decision for later stages
                if status in {"warranty", "repair", "closed"}:
                    WarrantyDecision.objects.create(
                        tenant=tenant,
                        work_order=work_order,
                        ship_date=device.ship_date,
                        warranty_months=device.warranty_months,
                        warranty_end_date=device.ship_date + dt.timedelta(days=730),
                        decision_date=timezone.now().date(),
                        result="in" if random.random() > 0.3 else "out",
                        basis="自动计算",
                        decided_by="系统",
                    )

                # repair report for repair/closed
                if status in {"repair", "closed"}:
                    RepairReport.objects.create(
                        tenant=tenant,
                        work_order=work_order,
                        repair_type=random.choice(["remote", "onsite", "return"]),
                        fault_confirmed=True,
                        root_cause="电源板故障",
                        action="更换电源板并复测",
                        part_replaced=True,
                        part_name="电源板",
                        part_no=_rand_sn("PWR"),
                        test_method="functional",
                        test_result="pass",
                        finished_at=timezone.now().date(),
                        engineer="工程师A",
                        confirm_by="客户确认",
                        confirm_date=timezone.now().date(),
                    )

                # part request
                if random.random() > 0.5:
                    PartRequest.objects.create(
                        tenant=tenant,
                        work_order=work_order,
                        device_sn=device.sn,
                        part_name="滤网",
                        part_no=_rand_sn("FLT"),
                        change_reason="耗材更换",
                        warranty_flag=True,
                        approval_status=random.choice(["pending", "approved", "rejected"]),
                    )

                # complaint
                if random.random() > 0.7:
                    Complaint.objects.create(
                        tenant=tenant,
                        work_order=work_order,
                        level=random.choice(["low", "medium", "high"]),
                        description="客户反馈响应较慢",
                        status="closed",
                        approval_status="approved",
                        owner="客服A",
                        closed_at=timezone.now(),
                    )

                # authorization
                if random.random() > 0.6:
                    Authorization.objects.create(
                        tenant=tenant,
                        agent=agent,
                        authorization_type="repair",
                        status="active",
                        approval_status="approved",
                    )

                # rma record
                if random.random() > 0.6:
                    RMARecord.objects.create(
                        tenant=tenant,
                        work_order=work_order,
                        rma_type=random.choice(["rma", "swap", "doa"]),
                        reason="质量问题",
                        status="closed",
                        shipped_at=timezone.now().date(),
                        received_at=timezone.now().date(),
                        closed_at=timezone.now().date(),
                    )

                # satisfaction
                if status == "closed":
                    CustomerSatisfaction.objects.create(
                        tenant=tenant,
                        work_order=work_order,
                        score=random.choice([3, 4, 5]),
                        feedback="服务满意",
                        follow_up_required=False,
                        status="done",
                    )

        self.stdout.write(self.style.SUCCESS(f"seeded Synaire demo data: work_orders={count}"))
