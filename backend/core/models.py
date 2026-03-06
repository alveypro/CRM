from django.db import models
from django.contrib.auth.models import User


class TimestampedModel(models.Model):
    created_at = models.DateTimeField("创建时间", auto_now_add=True, help_text="记录创建时间")
    updated_at = models.DateTimeField("更新时间", auto_now=True, help_text="记录最后更新时间")

    class Meta:
        abstract = True


class Tenant(TimestampedModel):
    name = models.CharField("租户名称", max_length=200)
    slug = models.CharField("租户标识", max_length=50, unique=True)
    country = models.CharField("国家", max_length=100, default="China")
    active = models.BooleanField("是否启用", default=True)

    def __str__(self) -> str:
        return self.name

    class Meta:
        verbose_name = "租户"
        verbose_name_plural = "租户"


class Organization(TimestampedModel):
    tenant = models.ForeignKey(Tenant, verbose_name="租户", on_delete=models.CASCADE)
    name = models.CharField("组织名称", max_length=200)
    code = models.CharField("组织编码", max_length=50, blank=True)
    region = models.CharField("区域", max_length=100, blank=True)

    def __str__(self) -> str:
        return self.name

    class Meta:
        verbose_name = "组织"
        verbose_name_plural = "组织"


class Agent(TimestampedModel):
    STATUS_TYPES = [
        ("active", "有效"),
        ("suspended", "暂停"),
    ]
    ROLE_TYPES = [
        ("full", "全功能代理商"),
        ("sales", "仅销售/营销"),
        ("service", "仅售后服务"),
        ("mixed", "销售+部分售后"),
    ]
    SERVICE_RESP_TYPES = [
        ("agent", "代理商负责售后"),
        ("xinnai", "新奈负责售后"),
        ("shared", "共同负责"),
    ]
    tenant = models.ForeignKey(Tenant, verbose_name="租户", on_delete=models.SET_NULL, null=True, blank=True)
    name = models.CharField("名称", max_length=200, unique=True, help_text="代理商公司或机构名称")
    status = models.CharField("状态", max_length=50, choices=STATUS_TYPES, default="active", help_text="有效/暂停")
    role_type = models.CharField("代理商类型", max_length=20, choices=ROLE_TYPES, default="full", help_text="业务角色类型")
    service_responsibility = models.CharField(
        "售后责任",
        max_length=20,
        choices=SERVICE_RESP_TYPES,
        default="agent",
        help_text="售后由谁负责",
    )
    service_scope = models.CharField("售后范围", max_length=200, blank=True, help_text="产品/地区/事项范围")
    handoff_required = models.BooleanField("是否需转交新奈", default=False, help_text="该代理商工单是否需转交新奈")
    agent_code = models.CharField(
        "代理商编号",
        max_length=50,
        unique=True,
        null=True,
        blank=True,
        help_text="统一编号（唯一）",
    )
    contact_name = models.CharField("联系人", max_length=100, blank=True, help_text="主要联系人姓名")
    contact_phone = models.CharField("联系电话", max_length=50, blank=True, help_text="可联系手机号/座机")
    contact_email = models.EmailField("联系邮箱", blank=True, help_text="可联系邮箱")
    country = models.CharField("国家", max_length=100, default="China", help_text="国家/地区，如 China")
    region = models.CharField("地区", max_length=100, blank=True, help_text="省/市/区")
    address = models.CharField("详细地址", max_length=200, blank=True, help_text="街道/门牌等详细地址")

    def __str__(self) -> str:
        return self.name

    class Meta:
        verbose_name = "代理商"
        verbose_name_plural = "代理商"


class Customer(TimestampedModel):
    CUSTOMER_TYPES = [
        ("terminal", "终端客户"),
        ("agent", "代理商"),
    ]

    tenant = models.ForeignKey(Tenant, verbose_name="租户", on_delete=models.SET_NULL, null=True, blank=True)
    name = models.CharField("名称", max_length=200, help_text="客户/机构名称")
    customer_type = models.CharField("客户类型", max_length=20, choices=CUSTOMER_TYPES, help_text="终端客户/代理商")
    contact_name = models.CharField("联系人", max_length=100, blank=True, help_text="主要联系人姓名")
    contact_phone = models.CharField("联系电话", max_length=50, blank=True, help_text="可联系手机号/座机")
    contact_email = models.EmailField("联系邮箱", blank=True, help_text="可联系邮箱")
    country = models.CharField("国家", max_length=100, default="China", help_text="国家/地区")
    region = models.CharField("地区", max_length=100, blank=True, help_text="省/市/区")
    address = models.CharField("详细地址", max_length=200, blank=True, help_text="街道/门牌等详细地址")
    agent = models.ForeignKey(Agent, verbose_name="代理商", on_delete=models.SET_NULL, null=True, blank=True, help_text="归属代理商（如有）")

    def __str__(self) -> str:
        return self.name

    class Meta:
        verbose_name = "客户"
        verbose_name_plural = "客户"


class Device(TimestampedModel):
    tenant = models.ForeignKey(Tenant, verbose_name="租户", on_delete=models.SET_NULL, null=True, blank=True)
    name = models.CharField("名称", max_length=200, help_text="产品名称，如呼吸机")
    model = models.CharField("型号", max_length=100, help_text="产品型号")
    sn = models.CharField("设备SN", max_length=100, unique=True, help_text="设备序列号")
    ship_date = models.DateField("出库日期", null=True, blank=True, help_text="以新奈出库记录为准")
    first_use_date = models.DateField("首次使用日期", null=True, blank=True, help_text="设备首次投入使用日期")
    install_address = models.CharField("安装地址", max_length=200, blank=True, help_text="设备安装地点")
    warranty_months = models.PositiveIntegerField("保修期（月）", default=12, help_text="默认保修月数")

    @property
    def warranty_end_date(self):
        base = self.ship_date or self.first_use_date
        if not base:
            return None
        import datetime as _dt
        month = base.month - 1 + self.warranty_months
        year = base.year + month // 12
        month = month % 12 + 1
        day = min(base.day, [31, 29 if year % 4 == 0 and (year % 100 != 0 or year % 400 == 0) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month - 1])
        return _dt.date(year, month, day)

    @property
    def is_in_warranty(self):
        end = self.warranty_end_date
        if not end:
            return None
        import datetime as _dt
        return _dt.date.today() <= end

    def __str__(self) -> str:
        return f"{self.model}-{self.sn}"

    class Meta:
        verbose_name = "设备"
        verbose_name_plural = "设备"


class WorkOrder(TimestampedModel):
    SOURCE_TYPES = [
        ("terminal", "终端"),
        ("agent", "代理商"),
    ]
    STATUS_TYPES = [
        ("new", "新建"),
        ("triage", "初判"),
        ("warranty", "保修判定"),
        ("repair", "维修处理中"),
        ("closed", "已关闭"),
    ]
    PRIORITY_TYPES = [
        ("low", "低"),
        ("medium", "中"),
        ("high", "高"),
        ("urgent", "紧急"),
    ]
    INITIAL_JUDGEMENT_TYPES = [
        ("usage", "使用问题"),
        ("device", "设备问题"),
        ("unknown", "不确定"),
        ("other", "其他"),
    ]
    WARRANTY_STATUS_TYPES = [
        ("in", "保内"),
        ("out", "过保"),
        ("unknown", "未知"),
    ]
    RESPONSIBLE_PARTY_TYPES = [
        ("agent", "代理商"),
        ("xinnai", "新奈"),
        ("unknown", "未知"),
        ("other", "其他"),
    ]
    COMPLAINT_LEVEL_TYPES = [
        ("low", "低"),
        ("medium", "中"),
        ("high", "高"),
        ("critical", "紧急"),
    ]
    CLOSE_METHOD_TYPES = [
        ("phone", "电话确认"),
        ("wechat", "微信确认"),
        ("email", "邮件确认"),
        ("onsite", "现场确认"),
        ("other", "其他"),
    ]
    REPORT_CHANNEL_TYPES = [
        ("phone", "电话"),
        ("wechat", "微信"),
        ("email", "邮件"),
        ("onsite", "现场"),
        ("other", "其他"),
    ]

    tenant = models.ForeignKey(Tenant, verbose_name="租户", on_delete=models.SET_NULL, null=True, blank=True)
    work_order_no = models.CharField("工单号", max_length=50, unique=True, help_text="系统自动生成")
    source = models.CharField("报修来源", max_length=20, choices=SOURCE_TYPES, help_text="终端/代理商")
    status = models.CharField("状态", max_length=20, choices=STATUS_TYPES, default="new", help_text="工单流转状态")
    priority = models.CharField("优先级", max_length=20, choices=PRIORITY_TYPES, default="medium", help_text="低/中/高/紧急")
    report_channel = models.CharField(
        "报修渠道",
        max_length=50,
        choices=REPORT_CHANNEL_TYPES,
        blank=True,
        help_text="电话/微信/邮件/现场/其他",
    )
    customer = models.ForeignKey(Customer, verbose_name="客户", on_delete=models.SET_NULL, null=True, blank=True, help_text="关联客户")
    agent = models.ForeignKey(Agent, verbose_name="代理商", on_delete=models.SET_NULL, null=True, blank=True, help_text="关联代理商")
    device = models.ForeignKey(Device, verbose_name="设备", on_delete=models.SET_NULL, null=True, blank=True, help_text="关联设备")
    contact_name = models.CharField("联系人", max_length=100, help_text="报修联系人姓名")
    contact_phone = models.CharField("联系电话", max_length=50, help_text="报修联系人电话")
    contact_email = models.EmailField("联系邮箱", blank=True, help_text="报修联系人邮箱")
    product_name = models.CharField("产品名称", max_length=200, blank=True, help_text="产品名称")
    product_model = models.CharField("产品型号", max_length=100, blank=True, help_text="产品型号")
    device_sn = models.CharField("设备SN", max_length=100, blank=True, help_text="设备序列号")
    ship_date = models.DateField("出库日期", null=True, blank=True, help_text="以出库记录为准")
    first_use_date = models.DateField("首次使用日期", null=True, blank=True, help_text="首次使用日期")
    issue_date = models.DateField("问题发生日期", null=True, blank=True, help_text="问题发生时间")
    report_date = models.DateField("报修日期", null=True, blank=True, help_text="报修申请日期")
    description = models.TextField("问题描述", help_text="客户原话/症状描述")
    error_code = models.CharField("报警/错误代码", max_length=50, blank=True, help_text="如有错误码请填写")
    affects_therapy = models.BooleanField("是否影响治疗", default=False, help_text="是否影响患者治疗")
    still_in_use = models.BooleanField("是否仍在使用", default=False, help_text="设备是否仍在使用")
    connected_to_patient = models.BooleanField("发生时是否连接患者", default=False, help_text="故障发生时是否连接患者")
    injury_flag = models.BooleanField("是否造成人身伤害", default=False, help_text="是否造成伤害")
    initial_judgement = models.CharField(
        "代理商初判",
        max_length=50,
        choices=INITIAL_JUDGEMENT_TYPES,
        blank=True,
        help_text="代理商初步判断类型",
    )
    suggest_escalation = models.BooleanField("是否建议升级新奈", default=False, help_text="是否建议升级新奈支持")
    warranty_status = models.CharField(
        "保修状态",
        max_length=20,
        choices=WARRANTY_STATUS_TYPES,
        blank=True,
        help_text="保内/过保/未知",
    )
    responsible_party = models.CharField(
        "责任主体",
        max_length=50,
        choices=RESPONSIBLE_PARTY_TYPES,
        blank=True,
        help_text="责任归属",
    )
    handler = models.CharField("当前处理人", max_length=100, blank=True, help_text="当前跟进人员")
    first_response_at = models.DateTimeField("首次响应时间", null=True, blank=True, help_text="首次响应时间")
    closed_at = models.DateTimeField("关闭时间", null=True, blank=True, help_text="工单关闭时间")
    close_method = models.CharField(
        "关闭方式",
        max_length=50,
        choices=CLOSE_METHOD_TYPES,
        blank=True,
        help_text="关闭确认方式",
    )
    complaint_flag = models.BooleanField("是否投诉", default=False, help_text="是否发生投诉")
    complaint_level = models.CharField(
        "投诉等级",
        max_length=50,
        choices=COMPLAINT_LEVEL_TYPES,
        blank=True,
        help_text="投诉严重等级",
    )
    escalation_to = models.CharField("升级对象", max_length=100, blank=True, help_text="升级对象/负责人")
    handoff_required = models.BooleanField("是否需转交新奈", default=False, help_text="是否需要转交新奈处理")
    handoff_at = models.DateTimeField("转交时间", null=True, blank=True)
    handoff_by = models.CharField("转交人", max_length=100, blank=True)
    handoff_note = models.CharField("转交备注", max_length=200, blank=True)

    def __str__(self) -> str:
        return self.work_order_no

    @staticmethod
    def allowed_transitions() -> dict:
        return {
            # Strict SOP path: new -> triage -> warranty -> repair -> closed
            "new": {"triage"},
            "triage": {"warranty"},
            "warranty": {"repair"},
            "repair": {"closed"},
            "closed": set(),
        }

    def can_transition(self, next_status: str) -> bool:
        return next_status in self.allowed_transitions().get(self.status, set())

    class Meta:
        verbose_name = "工单"
        verbose_name_plural = "工单"
        indexes = [
            models.Index(fields=["status", "created_at"], name="wo_status_created_idx"),
            models.Index(fields=["agent", "status"], name="wo_agent_status_idx"),
            models.Index(fields=["device_sn", "created_at"], name="wo_sn_created_idx"),
        ]



class WorkOrderAttachment(TimestampedModel):
    CATEGORY_TYPES = [
        ("fault", "故障"),
        ("image", "图片"),
        ("report", "报告"),
        ("other", "其他"),
    ]
    tenant = models.ForeignKey(Tenant, verbose_name="租户", on_delete=models.SET_NULL, null=True, blank=True)
    work_order = models.ForeignKey(WorkOrder, verbose_name="工单", on_delete=models.CASCADE)
    file = models.FileField("附件", upload_to="work_orders/%Y/%m/%d")
    filename = models.CharField("文件名", max_length=200, blank=True)
    uploaded_by = models.CharField("上传人", max_length=100, blank=True)
    attachment_category = models.CharField("附件类型", max_length=20, choices=CATEGORY_TYPES, default="other")

    class Meta:
        verbose_name = "工单附件"
        verbose_name_plural = "工单附件"

class DispatchRule(TimestampedModel):
    ROLE_TYPES = [
        ("engineer", "工程师"),
        ("cs", "客服"),
    ]
    PRIORITY_TYPES = [
        ("low", "低"),
        ("medium", "中"),
        ("high", "高"),
        ("urgent", "紧急"),
    ]
    TEAM_SCOPE_TYPES = [
        ("xinnai", "新奈团队"),
        ("agent", "代理商团队"),
        ("both", "均可"),
    ]
    tenant = models.ForeignKey(Tenant, verbose_name="租户", on_delete=models.SET_NULL, null=True, blank=True)
    region = models.CharField("区域", max_length=100, help_text="省/市/区")
    role = models.CharField("角色", max_length=20, choices=ROLE_TYPES, help_text="分派给谁")
    handler_name = models.CharField("处理人", max_length=100, help_text="处理人姓名")
    product_model = models.CharField("产品型号", max_length=100, blank=True, help_text="匹配型号（可选）")
    priority = models.CharField(
        "优先级",
        max_length=20,
        choices=PRIORITY_TYPES,
        blank=True,
        help_text="匹配优先级（可选）",
    )
    team_scope = models.CharField(
        "团队范围",
        max_length=20,
        choices=TEAM_SCOPE_TYPES,
        default="both",
        help_text="新奈/代理商/均可",
    )
    active = models.BooleanField("是否启用", default=True)
    current_load = models.PositiveIntegerField("当前负载", default=0, help_text="用于均衡分派")

    class Meta:
        verbose_name = "自动分派规则"
        verbose_name_plural = "自动分派规则"


class WarrantyDecision(TimestampedModel):
    RESULT_TYPES = [
        ("in", "保内"),
        ("out", "过保"),
    ]
    tenant = models.ForeignKey(Tenant, verbose_name="租户", on_delete=models.SET_NULL, null=True, blank=True)
    work_order = models.ForeignKey(WorkOrder, verbose_name="工单", on_delete=models.CASCADE)
    ship_date = models.DateField("出库日期", null=True, blank=True, help_text="以出库记录为准")
    warranty_months = models.PositiveIntegerField("保修期（月）", default=12, help_text="默认保修月数")
    warranty_end_date = models.DateField("保修期截止日期", null=True, blank=True, help_text="系统计算或人工填写")
    decision_date = models.DateField("判定日期", null=True, blank=True, help_text="保修判定日期")
    result = models.CharField("判定结果", max_length=20, choices=RESULT_TYPES, help_text="保内/过保")
    basis = models.CharField("判定依据", max_length=200, blank=True, help_text="判定依据说明")
    decided_by = models.CharField("判定人", max_length=100, blank=True, help_text="最终判定人")

    class Meta:
        verbose_name = "保修判定"
        verbose_name_plural = "保修判定"


class RepairReport(TimestampedModel):
    REPAIR_TYPES = [
        ("remote", "远程"),
        ("onsite", "现场"),
        ("return", "返修"),
    ]
    TEST_RESULT_TYPES = [
        ("pass", "通过"),
        ("fail", "失败"),
        ("pending", "待确认"),
    ]
    TEST_METHOD_TYPES = [
        ("functional", "功能测试"),
        ("burnin", "老化测试"),
        ("self", "自检"),
        ("other", "其他"),
    ]
    tenant = models.ForeignKey(Tenant, verbose_name="租户", on_delete=models.SET_NULL, null=True, blank=True)
    work_order = models.ForeignKey(WorkOrder, verbose_name="工单", on_delete=models.CASCADE)
    repair_type = models.CharField("维修类型", max_length=20, choices=REPAIR_TYPES, help_text="远程/现场/返修")
    fault_confirmed = models.BooleanField("故障确认", default=False, help_text="是否确认故障")
    root_cause = models.TextField("故障原因分析", blank=True, help_text="故障根因说明")
    action = models.TextField("维修措施说明", blank=True, help_text="处理措施/步骤")
    part_replaced = models.BooleanField("是否更换配件", default=False, help_text="是否发生配件更换")
    part_name = models.CharField("更换配件名称", max_length=100, blank=True, help_text="更换配件名称")
    part_no = models.CharField("更换配件编号", max_length=100, blank=True, help_text="更换配件编号")
    part_sn = models.CharField("更换配件SN", max_length=100, blank=True, help_text="更换配件序列号")
    test_method = models.CharField(
        "测试方式",
        max_length=200,
        choices=TEST_METHOD_TYPES,
        blank=True,
        help_text="功能/老化/自检/其他",
    )
    test_result = models.CharField(
        "测试结果",
        max_length=100,
        choices=TEST_RESULT_TYPES,
        blank=True,
        help_text="通过/失败/待确认",
    )
    finished_at = models.DateField("维修完成日期", null=True, blank=True, help_text="完成维修日期")
    engineer = models.CharField("维修工程师", max_length=100, blank=True, help_text="执行维修工程师")
    confirm_by = models.CharField("客户/代理商确认人", max_length=100, blank=True, help_text="确认人姓名")
    confirm_date = models.DateField("确认日期", null=True, blank=True, help_text="确认日期")

    class Meta:
        verbose_name = "维修服务单"
        verbose_name_plural = "维修服务单"


class RepairPart(TimestampedModel):
    """Individual replaced part within a RepairReport (supports multi-part)."""
    repair_report = models.ForeignKey("RepairReport", verbose_name="维修服务单", on_delete=models.CASCADE, related_name="parts")
    part_name = models.CharField("配件名称", max_length=100, help_text="更换配件名称")
    part_no = models.CharField("配件编号", max_length=100, blank=True, help_text="配件编号")
    part_sn = models.CharField("配件SN", max_length=100, blank=True, help_text="配件序列号")
    quantity = models.PositiveIntegerField("数量", default=1)

    class Meta:
        verbose_name = "维修更换配件"
        verbose_name_plural = "维修更换配件"


class PartRequest(TimestampedModel):
    APPROVAL_TYPES = [
        ("pending", "待审批"),
        ("approved", "已通过"),
        ("rejected", "已拒绝"),
    ]
    DECISION_TYPES = [
        ("agree", "同意"),
        ("reject", "拒绝"),
        ("return", "退回补充"),
    ]
    tenant = models.ForeignKey(Tenant, verbose_name="租户", on_delete=models.SET_NULL, null=True, blank=True)
    work_order = models.ForeignKey(WorkOrder, verbose_name="工单", on_delete=models.CASCADE, help_text="关联工单（必填）")
    request_group = models.CharField("申请组号", max_length=50, blank=True, db_index=True, help_text="同一批次多配件申请的组号")
    device_sn = models.CharField("设备SN", max_length=100, blank=True, help_text="设备序列号")
    part_name = models.CharField("配件名称", max_length=100, help_text="申请更换的配件名称")
    quantity = models.PositiveIntegerField("申请数量", default=1, help_text="本次申请数量")
    part_no = models.CharField("配件编号", max_length=100, blank=True, help_text="配件编号")
    fault_desc = models.CharField("故障描述", max_length=200, blank=True, help_text="相关故障现象")
    change_reason = models.CharField("更换原因", max_length=200, blank=True, help_text="更换原因说明")
    warranty_flag = models.BooleanField("是否保内", default=True, help_text="保修期内/外")
    decision = models.CharField(
        "审批结论",
        max_length=50,
        choices=DECISION_TYPES,
        blank=True,
        help_text="审批结论",
    )
    decided_by = models.CharField("审批人", max_length=100, blank=True, help_text="审批人姓名")
    decision_date = models.DateField("审批日期", null=True, blank=True, help_text="审批日期")
    remark = models.CharField("备注", max_length=200, blank=True, help_text="补充说明")
    approval_status = models.CharField("审批状态", max_length=20, choices=APPROVAL_TYPES, default="pending", help_text="审批通过后将锁定主要字段")
    approval_by = models.CharField("审批人", max_length=100, blank=True, help_text="审批人姓名")
    approval_at = models.DateTimeField("审批时间", null=True, blank=True, help_text="审批时间")
    approval_note = models.CharField("审批备注", max_length=200, blank=True, help_text="审批备注")

    class Meta:
        verbose_name = "配件申请"
        verbose_name_plural = "配件申请"


class PartReturn(TimestampedModel):
    INSPECTION_TYPES = [
        ("pass", "合格"),
        ("fail", "不合格"),
    ]
    RETURN_METHOD_TYPES = [
        ("express", "快递"),
        ("onsite", "上门"),
        ("self", "自送"),
        ("other", "其他"),
    ]
    tenant = models.ForeignKey(Tenant, verbose_name="租户", on_delete=models.SET_NULL, null=True, blank=True)
    work_order = models.ForeignKey(WorkOrder, verbose_name="工单", on_delete=models.CASCADE)
    part_name = models.CharField("旧件名称", max_length=100, help_text="返还旧件名称")
    part_sn = models.CharField("旧件SN", max_length=100, blank=True, help_text="旧件序列号")
    return_date = models.DateField("返还日期", null=True, blank=True, help_text="旧件返还日期")
    return_method = models.CharField(
        "返还方式",
        max_length=50,
        choices=RETURN_METHOD_TYPES,
        blank=True,
        help_text="快递/上门/自送/其他",
    )
    inspection_result = models.CharField("验收结果", max_length=50, choices=INSPECTION_TYPES, blank=True, help_text="合格/不合格")
    inspector = models.CharField("验收人", max_length=100, blank=True, help_text="验收人姓名")
    remark = models.CharField("备注", max_length=200, blank=True, help_text="备注说明")

    class Meta:
        verbose_name = "旧件返还"
        verbose_name_plural = "旧件返还"


class SmsCode(TimestampedModel):
    PURPOSE_TYPES = [
        ("public_report", "报修"),
    ]
    phone = models.CharField("手机号", max_length=50)
    code = models.CharField("验证码", max_length=10)
    purpose = models.CharField("用途", max_length=50, choices=PURPOSE_TYPES, default="public_report")
    expires_at = models.DateTimeField("过期时间")
    used_at = models.DateTimeField("使用时间", null=True, blank=True)

    class Meta:
        verbose_name = "短信验证码"
        verbose_name_plural = "短信验证码"
        indexes = [
            models.Index(fields=["phone", "purpose", "created_at"])
        ]


class SmsSendTask(TimestampedModel):
    STATUS_TYPES = [
        ("pending", "待发送"),
        ("sent", "已发送"),
        ("failed", "失败"),
    ]
    phone = models.CharField("手机号", max_length=50)
    message = models.CharField("短信内容", max_length=200)
    provider = models.CharField("通道", max_length=50, default="")
    status = models.CharField("状态", max_length=20, choices=STATUS_TYPES, default="pending")
    retries = models.PositiveIntegerField("重试次数", default=0)
    last_error = models.CharField("错误", max_length=200, blank=True)
    next_retry_at = models.DateTimeField("下次重试时间", null=True, blank=True)

    class Meta:
        verbose_name = "短信发送任务"
        verbose_name_plural = "短信发送任务"


class PerformanceWeight(TimestampedModel):
    tenant = models.ForeignKey(Tenant, verbose_name="租户", on_delete=models.SET_NULL, null=True, blank=True)
    sla_weight = models.FloatField("SLA权重", default=0.4)
    complaint_weight = models.FloatField("投诉权重", default=0.3)
    close_weight = models.FloatField("结案时长权重", default=0.3)
    max_close_hours = models.PositiveIntegerField("结案时长上限(小时)", default=168)
    active = models.BooleanField("是否启用", default=True)

    class Meta:
        verbose_name = "绩效权重"
        verbose_name_plural = "绩效权重"



class AuditLog(TimestampedModel):
    TARGET_TYPES = [
        ("Agent", "代理商"),
        ("Customer", "客户"),
        ("Device", "设备"),
        ("WorkOrder", "工单"),
        ("WarrantyDecision", "保修判定"),
        ("RepairReport", "维修服务单"),
        ("PartRequest", "配件申请"),
        ("PartReturn", "旧件返还"),
        ("Complaint", "投诉"),
        ("Authorization", "授权"),
        ("TrainingRecord", "培训记录"),
        ("RMARecord", "返修/换机/DOA"),
        ("KnowledgeArticle", "知识库"),
        ("NotificationLog", "通知日志"),
        ("AdverseEventReport", "不良事件"),
        ("ElectronicSignature", "电子签核"),
        ("CapaCase", "CAPA"),
        ("CapaEvidence", "CAPA证据"),
        ("RecallAction", "召回"),
        ("UdiTraceEvent", "UDI追溯"),
        ("ControlledDocument", "受控文件"),
        ("System", "系统"),
    ]
    tenant = models.ForeignKey(Tenant, verbose_name="租户", on_delete=models.SET_NULL, null=True, blank=True)
    actor = models.CharField("操作者", max_length=100, blank=True, help_text="执行操作的人")
    action = models.CharField("动作", max_length=50, help_text="create/update/approve等")
    target_type = models.CharField(
        "对象类型",
        max_length=50,
        choices=TARGET_TYPES,
        help_text="操作对象模型",
    )
    target_id = models.CharField("对象ID", max_length=50, help_text="对象ID")
    detail = models.TextField("详情", blank=True, help_text="操作说明")
    before = models.TextField("修改前", blank=True, help_text="修改前字段快照")
    after = models.TextField("修改后", blank=True, help_text="修改后字段快照")

    class Meta:
        verbose_name = "审计日志"
        verbose_name_plural = "审计日志"
        indexes = [
            models.Index(fields=["target_type", "target_id", "created_at"], name="audit_target_created_idx"),
            models.Index(fields=["action", "created_at"], name="audit_action_created_idx"),
        ]


class Complaint(TimestampedModel):
    LEVEL_TYPES = [
        ("low", "低"),
        ("medium", "中"),
        ("high", "高"),
        ("critical", "紧急"),
    ]
    STATUS_TYPES = [
        ("open", "未关闭"),
        ("closed", "已关闭"),
    ]
    tenant = models.ForeignKey(Tenant, verbose_name="租户", on_delete=models.SET_NULL, null=True, blank=True)
    work_order = models.ForeignKey(WorkOrder, verbose_name="工单", on_delete=models.CASCADE, help_text="关联工单（必填）")
    level = models.CharField("投诉等级", max_length=50, choices=LEVEL_TYPES, help_text="低/中/高/紧急")
    description = models.TextField("投诉描述", blank=True, help_text="客户投诉内容")
    status = models.CharField("状态", max_length=50, choices=STATUS_TYPES, default="open", help_text="未关闭/已关闭")
    owner = models.CharField("负责人", max_length=100, blank=True, help_text="投诉负责人")
    closed_at = models.DateTimeField("关闭时间", null=True, blank=True, help_text="关闭时间")
    approval_status = models.CharField("审批状态", max_length=20, choices=PartRequest.APPROVAL_TYPES, default="pending", help_text="审批通过后将锁定主要字段")
    approval_by = models.CharField("审批人", max_length=100, blank=True, help_text="审批人姓名")
    approval_at = models.DateTimeField("审批时间", null=True, blank=True, help_text="审批时间")
    approval_note = models.CharField("审批备注", max_length=200, blank=True, help_text="审批备注")

    class Meta:
        verbose_name = "投诉"
        verbose_name_plural = "投诉"


class TrainingRecord(TimestampedModel):
    tenant = models.ForeignKey(Tenant, verbose_name="租户", on_delete=models.SET_NULL, null=True, blank=True)
    agent = models.ForeignKey(Agent, verbose_name="代理商", on_delete=models.CASCADE)
    course_name = models.CharField("课程名称", max_length=200, help_text="培训课程名称")
    score = models.PositiveIntegerField("分数", default=0, help_text="培训成绩")
    RESULT_TYPES = [
        ("pass", "合格"),
        ("fail", "不合格"),
    ]
    result = models.CharField("结果", max_length=50, choices=RESULT_TYPES, blank=True, help_text="合格/不合格")
    trained_at = models.DateField("培训日期", null=True, blank=True, help_text="培训日期")
    trainer = models.CharField("培训讲师", max_length=100, blank=True, help_text="讲师姓名")

    class Meta:
        verbose_name = "培训记录"
        verbose_name_plural = "培训记录"


class Authorization(TimestampedModel):
    AUTH_TYPES = [
        ("repair", "维修授权"),
        ("parts", "配件授权"),
        ("service", "服务授权"),
    ]
    STATUS_TYPES = [
        ("active", "有效"),
        ("suspended", "暂停"),
    ]
    tenant = models.ForeignKey(Tenant, verbose_name="租户", on_delete=models.SET_NULL, null=True, blank=True)
    agent = models.ForeignKey(Agent, verbose_name="代理商", on_delete=models.CASCADE, help_text="授权对象代理商")
    authorization_type = models.CharField("授权类型", max_length=50, choices=AUTH_TYPES, help_text="维修/配件/服务授权")
    status = models.CharField("状态", max_length=50, choices=STATUS_TYPES, default="active", help_text="有效/暂停")
    valid_from = models.DateField("有效期开始", null=True, blank=True, help_text="授权生效日期")
    valid_to = models.DateField("有效期结束", null=True, blank=True, help_text="授权到期日期")
    note = models.CharField("备注", max_length=200, blank=True, help_text="补充说明")
    approval_status = models.CharField("审批状态", max_length=20, choices=PartRequest.APPROVAL_TYPES, default="pending", help_text="审批通过后将锁定主要字段")
    approval_by = models.CharField("审批人", max_length=100, blank=True, help_text="审批人姓名")
    approval_at = models.DateTimeField("审批时间", null=True, blank=True, help_text="审批时间")
    approval_note = models.CharField("审批备注", max_length=200, blank=True, help_text="审批备注")

    class Meta:
        verbose_name = "授权"
        verbose_name_plural = "授权"


class UserProfile(TimestampedModel):
    ORG_SCOPE_TYPES = [
        ("xinnai", "新奈"),
        ("agent", "代理商"),
    ]
    ROLE_TYPES = [
        ("xinnai", "新奈"),
        ("admin", "管理员"),
        ("agent", "代理商"),
        ("engineer", "工程师"),
        ("cs", "客服"),
    ]

    tenant = models.ForeignKey(Tenant, verbose_name="租户", on_delete=models.SET_NULL, null=True, blank=True)
    user = models.OneToOneField(User, verbose_name="用户", on_delete=models.CASCADE)
    org_scope = models.CharField("组织属性", max_length=20, choices=ORG_SCOPE_TYPES, default="xinnai", help_text="新奈/代理商")
    role = models.CharField("角色", max_length=20, choices=ROLE_TYPES, default="xinnai", help_text="用户身份角色")
    agent = models.ForeignKey(Agent, verbose_name="代理商", on_delete=models.SET_NULL, null=True, blank=True, help_text="代理商用户所属代理商")

    def __str__(self) -> str:
        return f"{self.user.username}({self.role})"

    class Meta:
        verbose_name = "用户角色"
        verbose_name_plural = "用户角色"


class RMARecord(TimestampedModel):
    RMA_TYPES = [
        ("rma", "返修"),
        ("swap", "换机"),
        ("doa", "DOA"),
    ]
    STATUS_TYPES = [
        ("open", "处理中"),
        ("closed", "已关闭"),
    ]
    tenant = models.ForeignKey(Tenant, verbose_name="租户", on_delete=models.SET_NULL, null=True, blank=True)
    work_order = models.ForeignKey(WorkOrder, verbose_name="工单", on_delete=models.CASCADE)
    rma_type = models.CharField("类型", max_length=50, choices=RMA_TYPES, help_text="返修/换机/DOA")
    reason = models.CharField("原因", max_length=200, blank=True, help_text="返修/换机原因")
    status = models.CharField("状态", max_length=50, choices=STATUS_TYPES, default="open", help_text="处理中/已关闭")
    shipped_at = models.DateField("发货日期", null=True, blank=True, help_text="发出日期")
    received_at = models.DateField("收货日期", null=True, blank=True, help_text="收到日期")
    closed_at = models.DateField("关闭日期", null=True, blank=True, help_text="关闭日期")

    class Meta:
        verbose_name = "返修/换机/DOA"
        verbose_name_plural = "返修/换机/DOA"


class ReturnRequest(TimestampedModel):
    CHANNEL_TYPES = [
        ("ecommerce", "电商"),
        ("offline", "线下"),
        ("agent", "代理商"),
        ("other", "其他"),
    ]
    REASON_TYPES = [
        ("no_reason", "无理由退货"),
        ("quality", "质量问题"),
        ("damage", "运输破损"),
        ("wrong", "发错/少件"),
        ("other", "其他"),
    ]
    STATUS_TYPES = [
        ("pending", "待审核"),
        ("approved", "已同意"),
        ("rejected", "已拒绝"),
        ("returning", "退货中"),
        ("received", "已收货"),
        ("inspected", "已检验"),
        ("refunded", "已退款"),
        ("closed", "已关闭"),
    ]
    tenant = models.ForeignKey(Tenant, verbose_name="租户", on_delete=models.SET_NULL, null=True, blank=True)
    work_order = models.ForeignKey(WorkOrder, verbose_name="关联工单", on_delete=models.SET_NULL, null=True, blank=True)
    rma_record = models.ForeignKey(RMARecord, verbose_name="关联RMA", on_delete=models.SET_NULL, null=True, blank=True)
    customer = models.ForeignKey(Customer, verbose_name="客户", on_delete=models.SET_NULL, null=True, blank=True)
    agent = models.ForeignKey(Agent, verbose_name="代理商", on_delete=models.SET_NULL, null=True, blank=True)
    device = models.ForeignKey(Device, verbose_name="设备", on_delete=models.SET_NULL, null=True, blank=True)
    order_no = models.CharField("订单号", max_length=100, blank=True, help_text="电商/线下订单号；同一租户内唯一")
    channel = models.CharField("渠道", max_length=20, choices=CHANNEL_TYPES, default="ecommerce", help_text="退货来源渠道")
    reason = models.CharField("退货原因", max_length=20, choices=REASON_TYPES, default="no_reason", help_text="退货原因类型")
    description = models.CharField("原因说明", max_length=200, blank=True, help_text="详细说明/补充原因")
    status = models.CharField("状态", max_length=20, choices=STATUS_TYPES, default="pending", help_text="按流程推进，不可跳过")
    approved_by = models.CharField("审批人", max_length=100, blank=True, help_text="审批人姓名/账号")
    approved_at = models.DateTimeField("审批时间", null=True, blank=True, help_text="审批通过/拒绝时间")
    return_tracking_no = models.CharField("退货运单号", max_length=100, blank=True, help_text="退货物流单号")
    received_at = models.DateTimeField("收货时间", null=True, blank=True, help_text="收到退货的时间")
    inspection_result = models.CharField("检验结果", max_length=50, blank=True, help_text="检验结论/问题描述")
    refund_amount = models.DecimalField("退款金额", max_digits=10, decimal_places=2, default=0, help_text="实际退款金额")
    refunded_at = models.DateTimeField("退款时间", null=True, blank=True, help_text="完成退款时间")
    refund_status = models.CharField("退款状态", max_length=20, choices=[("pending", "待退款"), ("done", "已退款")], default="pending", help_text="退款进度状态")
    refund_ref_no = models.CharField("退款流水号", max_length=100, blank=True, default="", help_text="退款流水号，退款时必填")
    note = models.CharField("备注", max_length=200, blank=True, help_text="补充说明")
    restock_quantity = models.PositiveIntegerField("入库数量", default=0, help_text="退回后入库数量")
    restock_item_type = models.CharField(
        "入库物料类型",
        max_length=20,
        choices=[("demo", "样机"), ("device", "设备"), ("part", "配件")],
        blank=True,
        help_text="退货入库物料类型",
    )
    restock_name = models.CharField("入库物料名称", max_length=200, blank=True, help_text="如：滤网/主机")
    restock_model = models.CharField("入库物料型号", max_length=100, blank=True, help_text="型号/规格")
    restock_sn = models.CharField("入库物料SN", max_length=100, blank=True, help_text="单件 SN（可选）")

    class Meta:
        verbose_name = "退货/退款申请"
        verbose_name_plural = "退货/退款申请"
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "order_no"],
                name="uniq_return_order_no_per_tenant",
                condition=models.Q(order_no__isnull=False) & ~models.Q(order_no=""),
            ),
            models.UniqueConstraint(
                fields=["tenant", "refund_ref_no"],
                name="uniq_return_ref_no_per_tenant",
                condition=models.Q(refund_ref_no__isnull=False) & ~models.Q(refund_ref_no=""),
            ),
        ]


class ReturnApprovalConfig(TimestampedModel):
    ROLE_TYPES = [
        ("xinnai", "新奈"),
        ("admin", "管理员"),
        ("cs", "客服"),
        ("engineer", "工程师"),
    ]
    tenant = models.ForeignKey(Tenant, verbose_name="租户", on_delete=models.SET_NULL, null=True, blank=True)
    channel = models.CharField("渠道", max_length=20, choices=ReturnRequest.CHANNEL_TYPES, blank=True)
    reason = models.CharField("原因", max_length=20, choices=ReturnRequest.REASON_TYPES, blank=True)
    min_amount = models.DecimalField("最小金额", max_digits=10, decimal_places=2, default=0)
    max_amount = models.DecimalField("最大金额", max_digits=10, decimal_places=2, default=999999)
    required_role = models.CharField("审批角色", max_length=20, choices=ROLE_TYPES, default="admin")
    active = models.BooleanField("是否启用", default=True)
    timeout_hours = models.PositiveIntegerField("审批超时小时", default=48)

    class Meta:
        verbose_name = "退货审批配置"
        verbose_name_plural = "退货审批配置"

class KnowledgeArticle(TimestampedModel):
    STATUS_TYPES = [
        ("draft", "草稿"),
        ("published", "已发布"),
    ]
    tenant = models.ForeignKey(Tenant, verbose_name="租户", on_delete=models.SET_NULL, null=True, blank=True)
    title = models.CharField("标题", max_length=200, help_text="知识库条目标题")
    category = models.CharField("分类", max_length=100, blank=True, help_text="故障分类/产品线")
    tags = models.CharField("标签", max_length=200, blank=True, help_text="用逗号分隔")
    content = models.TextField("内容", help_text="处理步骤/解决方案")
    status = models.CharField("状态", max_length=20, choices=STATUS_TYPES, default="draft")
    related_model = models.CharField("关联型号", max_length=100, blank=True, help_text="适用设备型号")
    related_error_code = models.CharField("错误代码", max_length=50, blank=True, help_text="相关错误码")
    related_keywords = models.CharField("关键词", max_length=200, blank=True, help_text="用于推荐，逗号分隔")

    class Meta:
        verbose_name = "知识库"
        verbose_name_plural = "知识库"


class ControlledDocument(TimestampedModel):
    STATUS_TYPES = [
        ("draft", "草稿"),
        ("review", "评审中"),
        ("effective", "生效"),
        ("obsolete", "作废"),
    ]
    tenant = models.ForeignKey(Tenant, verbose_name="租户", on_delete=models.SET_NULL, null=True, blank=True)
    doc_no = models.CharField("文件编号", max_length=100, unique=True)
    title = models.CharField("标题", max_length=200)
    category = models.CharField("类别", max_length=100, blank=True)
    version = models.CharField("版本", max_length=30, default="v1.0")
    status = models.CharField("状态", max_length=20, choices=STATUS_TYPES, default="draft")
    owner = models.CharField("文件负责人", max_length=100, blank=True)
    change_summary = models.TextField("变更摘要", blank=True)
    effective_date = models.DateField("生效日期", null=True, blank=True)
    approved_by = models.CharField("批准人", max_length=100, blank=True)
    approved_at = models.DateTimeField("批准时间", null=True, blank=True)
    superseded_by = models.ForeignKey(
        "self",
        verbose_name="被替代版本",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="superseded_docs",
    )

    class Meta:
        verbose_name = "受控文件"
        verbose_name_plural = "受控文件"


class CustomerSatisfaction(TimestampedModel):
    STATUS_TYPES = [
        ("pending", "待回访"),
        ("done", "已完成"),
    ]
    tenant = models.ForeignKey(Tenant, verbose_name="租户", on_delete=models.SET_NULL, null=True, blank=True)
    work_order = models.ForeignKey(WorkOrder, verbose_name="工单", on_delete=models.CASCADE)
    score = models.PositiveIntegerField("满意度评分", default=5, help_text="1-5分")
    feedback = models.TextField("客户反馈", blank=True)
    follow_up_required = models.BooleanField("是否需要回访", default=False)
    follow_up_date = models.DateField("回访日期", null=True, blank=True)
    follow_up_owner = models.CharField("回访负责人", max_length=100, blank=True)
    status = models.CharField("状态", max_length=20, choices=STATUS_TYPES, default="pending")
    remind_at = models.DateTimeField("回访提醒时间", null=True, blank=True)
    reminded = models.BooleanField("是否已提醒", default=False)

    class Meta:
        verbose_name = "客户满意度/回访"
        verbose_name_plural = "客户满意度/回访"


class DeviceLifecycleRecord(TimestampedModel):
    STAGE_TYPES = [
        ("install", "安装"),
        ("inspect", "巡检"),
        ("maintain", "保养"),
        ("retire", "退役"),
    ]
    tenant = models.ForeignKey(Tenant, verbose_name="租户", on_delete=models.SET_NULL, null=True, blank=True)
    device = models.ForeignKey(Device, verbose_name="设备", on_delete=models.CASCADE)
    stage = models.CharField("阶段", max_length=20, choices=STAGE_TYPES)
    record_date = models.DateField("记录日期", null=True, blank=True)
    engineer = models.CharField("工程师", max_length=100, blank=True)
    note = models.TextField("说明", blank=True)
    next_due_date = models.DateField("下次提醒日期", null=True, blank=True)

    class Meta:
        verbose_name = "设备生命周期记录"
        verbose_name_plural = "设备生命周期记录"


class NotificationLog(TimestampedModel):
    CHANNEL_TYPES = [
        ("email", "邮件"),
        ("sms", "短信"),
        ("wecom", "企业微信"),
        ("system", "系统通知"),
    ]
    tenant = models.ForeignKey(Tenant, verbose_name="租户", on_delete=models.SET_NULL, null=True, blank=True)
    channel = models.CharField("通知渠道", max_length=20, choices=CHANNEL_TYPES, default="system")
    target = models.CharField("通知对象", max_length=200, blank=True, help_text="邮箱/手机号/用户")
    message = models.TextField("通知内容")
    STATUS_TYPES = [
        ("queued", "待发送"),
        ("sent", "已发送"),
        ("failed", "失败"),
    ]
    status = models.CharField("发送状态", max_length=50, choices=STATUS_TYPES, default="queued")
    RELATED_TYPES = [
        ("WorkOrder", "工单"),
        ("CustomerSatisfaction", "满意度/回访"),
        ("Complaint", "投诉"),
        ("PartRequest", "配件申请"),
        ("Authorization", "授权"),
        ("System", "系统"),
    ]
    related_type = models.CharField("关联类型", max_length=50, choices=RELATED_TYPES, blank=True)
    related_id = models.CharField("关联ID", max_length=50, blank=True)

    class Meta:
        verbose_name = "通知日志"
        verbose_name_plural = "通知日志"


class AgentInventory(TimestampedModel):
    ITEM_TYPES = [
        ("demo", "样机"),
        ("device", "设备"),
        ("part", "配件"),
    ]
    STATUS_TYPES = [
        ("available", "可用"),
        ("reserved", "已占用"),
        ("consumed", "已消耗"),
    ]
    tenant = models.ForeignKey(Tenant, verbose_name="租户", on_delete=models.SET_NULL, null=True, blank=True)
    agent = models.ForeignKey(Agent, verbose_name="代理商", on_delete=models.CASCADE)
    item_type = models.CharField("物料类型", max_length=20, choices=ITEM_TYPES)
    name = models.CharField("物料名称", max_length=200)
    model = models.CharField("型号", max_length=100, blank=True)
    sn = models.CharField("序列号", max_length=100, blank=True)
    quantity = models.PositiveIntegerField("数量", default=1)
    status = models.CharField("状态", max_length=20, choices=STATUS_TYPES, default="available")
    note = models.CharField("备注", max_length=200, blank=True)

    class Meta:
        verbose_name = "代理商库存"
        verbose_name_plural = "代理商库存"


class InventoryTransaction(TimestampedModel):
    ACTION_TYPES = [
        ("issue", "发放"),
        ("return", "归还"),
        ("consume", "消耗"),
        ("transfer", "调拨"),
    ]
    tenant = models.ForeignKey(Tenant, verbose_name="租户", on_delete=models.SET_NULL, null=True, blank=True)
    agent = models.ForeignKey(Agent, verbose_name="代理商", on_delete=models.CASCADE)
    item_type = models.CharField("物料类型", max_length=20, choices=AgentInventory.ITEM_TYPES)
    name = models.CharField("物料名称", max_length=200)
    model = models.CharField("型号", max_length=100, blank=True)
    sn = models.CharField("序列号", max_length=100, blank=True)
    quantity = models.IntegerField("数量", default=1)
    action = models.CharField("操作类型", max_length=20, choices=ACTION_TYPES)
    note = models.CharField("备注", max_length=200, blank=True)

    class Meta:
        verbose_name = "库存流转"
        verbose_name_plural = "库存流转"


class SeasonalSwapRequest(TimestampedModel):
    STATUS_TYPES = [
        ("pending", "待审批"),
        ("approved", "已通过"),
        ("rejected", "已拒绝"),
        ("completed", "已完成"),
    ]
    tenant = models.ForeignKey(Tenant, verbose_name="租户", on_delete=models.SET_NULL, null=True, blank=True)
    customer = models.ForeignKey(Customer, verbose_name="客户", on_delete=models.SET_NULL, null=True, blank=True)
    agent = models.ForeignKey(Agent, verbose_name="代理商", on_delete=models.SET_NULL, null=True, blank=True)
    device = models.ForeignKey(Device, verbose_name="设备", on_delete=models.SET_NULL, null=True, blank=True)
    from_model = models.CharField("原型号", max_length=100)
    to_model = models.CharField("更换型号", max_length=100)
    reason = models.CharField("原因", max_length=200, blank=True)
    status = models.CharField("状态", max_length=20, choices=STATUS_TYPES, default="pending")
    approved_by = models.CharField("审批人", max_length=100, blank=True)
    approved_at = models.DateTimeField("审批时间", null=True, blank=True)
    note = models.CharField("备注", max_length=200, blank=True)

    class Meta:
        verbose_name = "季节性换机申请"
        verbose_name_plural = "季节性换机申请"


class AdverseEventReport(TimestampedModel):
    LEVEL_TYPES = [
        ("general", "一般"),
        ("serious", "严重"),
        ("critical", "危急"),
    ]
    STATUS_TYPES = [
        ("draft", "草稿"),
        ("submitted", "已提交"),
        ("reviewing", "审核中"),
        ("reported", "已上报"),
        ("closed", "已关闭"),
    ]
    AUTHORITY_TYPES = [
        ("nmpa", "NMPA"),
        ("fda", "FDA"),
        ("other", "其他"),
    ]
    tenant = models.ForeignKey(Tenant, verbose_name="租户", on_delete=models.SET_NULL, null=True, blank=True)
    work_order = models.ForeignKey(WorkOrder, verbose_name="工单", on_delete=models.CASCADE)
    event_no = models.CharField("事件编号", max_length=50, unique=True)
    level = models.CharField("事件等级", max_length=20, choices=LEVEL_TYPES, default="general")
    patient_impact = models.BooleanField("是否影响患者", default=False)
    injury_flag = models.BooleanField("是否造成人身伤害", default=False)
    event_date = models.DateField("事件日期", null=True, blank=True)
    description = models.TextField("事件描述", blank=True)
    immediate_action = models.TextField("即时措施", blank=True)
    reported_to_authority = models.BooleanField("是否已上报监管", default=False)
    authority = models.CharField("监管机构", max_length=20, choices=AUTHORITY_TYPES, default="nmpa")
    authority_report_no = models.CharField("监管上报编号", max_length=100, blank=True)
    reporter_facility = models.CharField("上报机构", max_length=200, blank=True)
    patient_outcome = models.CharField("患者结局", max_length=200, blank=True)
    device_operator = models.CharField("设备操作者", max_length=100, blank=True)
    template_profile = models.CharField("监管模板", max_length=20, choices=AUTHORITY_TYPES, default="nmpa")
    report_deadline = models.DateField("上报截止日期", null=True, blank=True)
    reported_at = models.DateTimeField("上报时间", null=True, blank=True)
    status = models.CharField("状态", max_length=20, choices=STATUS_TYPES, default="draft")
    submitted_by = models.CharField("提交人", max_length=100, blank=True)
    submitted_at = models.DateTimeField("提交时间", null=True, blank=True)

    class Meta:
        verbose_name = "不良事件"
        verbose_name_plural = "不良事件"


class ElectronicSignature(TimestampedModel):
    TARGET_TYPES = [
        ("AdverseEventReport", "不良事件"),
        ("WorkOrder", "工单"),
        ("CapaCase", "CAPA"),
        ("ReturnRequest", "退货退款"),
        ("Complaint", "投诉"),
    ]
    SIGN_TYPES = [
        ("submit", "提交签核"),
        ("review", "审核签核"),
        ("approve", "批准签核"),
        ("close", "关闭签核"),
    ]
    tenant = models.ForeignKey(Tenant, verbose_name="租户", on_delete=models.SET_NULL, null=True, blank=True)
    target_type = models.CharField("目标类型", max_length=50, choices=TARGET_TYPES)
    target_id = models.CharField("目标ID", max_length=50)
    sign_type = models.CharField("签核类型", max_length=20, choices=SIGN_TYPES, default="submit")
    signer_name = models.CharField("签核人", max_length=100)
    signer_role = models.CharField("签核角色", max_length=50, blank=True)
    sign_reason = models.CharField("签核原因", max_length=200, blank=True)
    ip_address = models.CharField("签核IP", max_length=100, blank=True)
    user_agent = models.CharField("终端信息", max_length=300, blank=True)
    prev_hash = models.CharField("前序摘要", max_length=128, blank=True)
    sign_hash = models.CharField("签核摘要", max_length=128, blank=True)
    record_hash = models.CharField("记录摘要", max_length=128, blank=True)
    signed_at = models.DateTimeField("签核时间", null=True, blank=True)
    note = models.CharField("备注", max_length=200, blank=True)

    class Meta:
        verbose_name = "电子签核"
        verbose_name_plural = "电子签核"


class CapaCase(TimestampedModel):
    STATUS_TYPES = [
        ("open", "进行中"),
        ("verified", "已验证"),
        ("closed", "已关闭"),
    ]
    tenant = models.ForeignKey(Tenant, verbose_name="租户", on_delete=models.SET_NULL, null=True, blank=True)
    work_order = models.ForeignKey(WorkOrder, verbose_name="工单", on_delete=models.SET_NULL, null=True, blank=True)
    adverse_event = models.ForeignKey(AdverseEventReport, verbose_name="不良事件", on_delete=models.SET_NULL, null=True, blank=True)
    capa_no = models.CharField("CAPA编号", max_length=50, unique=True)
    root_cause = models.TextField("根因分析", blank=True)
    corrective_action = models.TextField("纠正措施", blank=True)
    preventive_action = models.TextField("预防措施", blank=True)
    owner = models.CharField("责任人", max_length=100, blank=True)
    due_date = models.DateField("截止日期", null=True, blank=True)
    status = models.CharField("状态", max_length=20, choices=STATUS_TYPES, default="open")
    verified_by = models.CharField("验证人", max_length=100, blank=True)
    verified_at = models.DateTimeField("验证时间", null=True, blank=True)

    class Meta:
        verbose_name = "CAPA"
        verbose_name_plural = "CAPA"


class CapaEvidence(TimestampedModel):
    tenant = models.ForeignKey(Tenant, verbose_name="租户", on_delete=models.SET_NULL, null=True, blank=True)
    capa_case = models.ForeignKey(CapaCase, verbose_name="CAPA", on_delete=models.CASCADE)
    file = models.FileField("附件", upload_to="capa/%Y/%m/%d/")
    filename = models.CharField("文件名", max_length=200, blank=True)
    uploaded_by = models.CharField("上传人", max_length=100, blank=True)
    note = models.CharField("备注", max_length=200, blank=True)

    class Meta:
        verbose_name = "CAPA证据"
        verbose_name_plural = "CAPA证据"


class RecallAction(TimestampedModel):
    LEVEL_TYPES = [
        ("advisory", "建议通知"),
        ("limited", "限定召回"),
        ("full", "全面召回"),
    ]
    STATUS_TYPES = [
        ("draft", "草稿"),
        ("approved", "已批准"),
        ("executing", "执行中"),
        ("completed", "已完成"),
    ]
    tenant = models.ForeignKey(Tenant, verbose_name="租户", on_delete=models.SET_NULL, null=True, blank=True)
    recall_no = models.CharField("召回编号", max_length=50, unique=True)
    level = models.CharField("召回等级", max_length=20, choices=LEVEL_TYPES, default="advisory")
    reason = models.TextField("召回原因", blank=True)
    affected_model = models.CharField("影响型号", max_length=100, blank=True)
    affected_batch = models.CharField("影响批次", max_length=100, blank=True)
    status = models.CharField("状态", max_length=20, choices=STATUS_TYPES, default="draft")
    approved_by = models.CharField("批准人", max_length=100, blank=True)
    approved_at = models.DateTimeField("批准时间", null=True, blank=True)
    completed_at = models.DateTimeField("完成时间", null=True, blank=True)

    class Meta:
        verbose_name = "召回行动"
        verbose_name_plural = "召回行动"


class UdiTraceEvent(TimestampedModel):
    EVENT_TYPES = [
        ("manufacture", "生产"),
        ("ship", "出库"),
        ("install", "装机"),
        ("service", "服务"),
        ("repair", "维修"),
        ("swap", "换机"),
        ("recall", "召回"),
        ("scrap", "报废"),
    ]
    tenant = models.ForeignKey(Tenant, verbose_name="租户", on_delete=models.SET_NULL, null=True, blank=True)
    device = models.ForeignKey(Device, verbose_name="设备", on_delete=models.CASCADE)
    work_order = models.ForeignKey(WorkOrder, verbose_name="工单", on_delete=models.SET_NULL, null=True, blank=True)
    recall_action = models.ForeignKey(RecallAction, verbose_name="召回行动", on_delete=models.SET_NULL, null=True, blank=True)
    event_type = models.CharField("事件类型", max_length=20, choices=EVENT_TYPES)
    event_time = models.DateTimeField("事件时间", null=True, blank=True)
    location = models.CharField("地点", max_length=200, blank=True)
    operator = models.CharField("执行人", max_length=100, blank=True)
    note = models.CharField("备注", max_length=200, blank=True)

    class Meta:
        verbose_name = "UDI追溯事件"
        verbose_name_plural = "UDI追溯事件"
