from django import forms
from django.conf import settings
from django.contrib import admin
from django.core.exceptions import ValidationError

admin.site.site_url = settings.FRONTEND_URL

from .models import (
    PerformanceWeight,
    Agent,
    AuditLog,
    Authorization,
    Complaint,
    Customer,
    CustomerSatisfaction,
    DispatchRule,
    Device,
    DeviceLifecycleRecord,
    AgentInventory,
    InventoryTransaction,
    NotificationLog,
    PartRequest,
    PartReturn,
    RepairReport,
    RepairPart,
    ReturnRequest,
    RMARecord,
    KnowledgeArticle,
    SeasonalSwapRequest,
    TrainingRecord,
    Tenant,
    Organization,
    UserProfile,
    WarrantyDecision,
    WorkOrder,
    WorkOrderAttachment,
    SmsCode,
    SmsSendTask,
    ReturnApprovalConfig,
    ControlledDocument,
    AdverseEventReport,
    ElectronicSignature,
    CapaCase,
    CapaEvidence,
    RecallAction,
    UdiTraceEvent,
)


class BoolRadioAdmin(admin.ModelAdmin):
    def formfield_for_dbfield(self, db_field, request, **kwargs):
        if db_field.get_internal_type() == "BooleanField":
            return forms.TypedChoiceField(
                label=db_field.verbose_name,
                choices=(("True", "是"), ("False", "否")),
                coerce=lambda x: x == "True",
                widget=forms.RadioSelect,
                required=not db_field.blank,
            )
        return super().formfield_for_dbfield(db_field, request, **kwargs)


class ApprovalReadonlyAdmin(BoolRadioAdmin):
    approval_lock_fields: tuple = ()

    def get_readonly_fields(self, request, obj=None):
        readonly = list(super().get_readonly_fields(request, obj))
        if obj and getattr(obj, "approval_status", "") in {"approved", "rejected"}:
            for field in self.approval_lock_fields:
                if field not in readonly:
                    readonly.append(field)
        return readonly


@admin.register(Agent)
class AgentAdmin(BoolRadioAdmin):
    list_display = ("name", "status", "role_type", "service_responsibility", "handoff_required", "country", "region", "tenant")
    search_fields = ("name", "region", "address", "service_scope")


@admin.register(Customer)
class CustomerAdmin(BoolRadioAdmin):
    list_display = ("name", "customer_type", "contact_name", "contact_phone", "agent", "tenant")
    search_fields = ("name", "contact_name", "contact_phone", "region", "address")
    list_filter = ("customer_type",)


@admin.register(Device)
class DeviceAdmin(BoolRadioAdmin):
    list_display = ("name", "model", "sn", "ship_date", "first_use_date", "tenant")
    search_fields = ("name", "model", "sn", "install_address")


@admin.register(WorkOrder)
class WorkOrderAdmin(BoolRadioAdmin):
    list_display = ("work_order_no", "status", "source", "agent", "customer", "device_sn", "created_at", "tenant", "handoff_required")
    search_fields = ("work_order_no", "device_sn", "contact_name", "contact_phone", "product_model")
    list_filter = ("status", "source", "priority")
    readonly_fields = ("work_order_no", "first_response_at", "closed_at")
    fieldsets = (
        ("基本信息（必填）", {"fields": ("status", "priority", "source")}),
        ("关联对象（建议）", {"fields": ("customer", "agent", "device")}),
        ("联系人信息（必填）", {"fields": ("contact_name", "contact_phone", "contact_email")}),
        ("产品与设备", {"fields": ("product_name", "product_model", "device_sn")}),
        ("问题描述（必填）", {"fields": ("description", "error_code")}),
        ("风险评估", {"fields": ("affects_therapy", "still_in_use", "connected_to_patient", "injury_flag")}),
        ("处理信息", {"fields": ("initial_judgement", "suggest_escalation", "warranty_status", "responsible_party", "handler")}),
        ("时间信息", {"fields": ("ship_date", "first_use_date", "issue_date", "report_date")}),
        ("关闭信息", {"fields": ("first_response_at", "closed_at", "close_method")}),
        ("投诉与升级", {"fields": ("complaint_flag", "complaint_level", "escalation_to")}),
    )


@admin.register(DispatchRule)
class DispatchRuleAdmin(BoolRadioAdmin):
    list_display = ("region", "role", "team_scope", "handler_name", "product_model", "priority", "active", "current_load")
    search_fields = ("region", "handler_name", "product_model")
    list_filter = ("role", "team_scope", "active", "priority")


@admin.register(WarrantyDecision)
class WarrantyDecisionAdmin(BoolRadioAdmin):
    list_display = ("work_order", "result", "decision_date", "decided_by")
    search_fields = ("work_order__work_order_no", "decided_by", "basis")


@admin.register(RepairReport)
class RepairReportAdmin(BoolRadioAdmin):
    list_display = ("work_order", "repair_type", "engineer", "finished_at")
    search_fields = ("work_order__work_order_no", "engineer", "part_name", "part_no")


@admin.register(PartRequest)
class PartRequestAdmin(ApprovalReadonlyAdmin):
    list_display = ("work_order", "request_group", "part_name", "quantity", "approval_status", "approval_by", "decision_date")
    search_fields = ("work_order__work_order_no", "request_group", "part_name", "part_no")
    list_filter = ("approval_status",)
    approval_lock_fields = (
        "work_order",
        "request_group",
        "device_sn",
        "part_name",
        "quantity",
        "part_no",
        "fault_desc",
        "change_reason",
        "warranty_flag",
        "decision",
        "decided_by",
        "decision_date",
        "remark",
    )
    fieldsets = (
        (None, {"fields": ("work_order", "request_group", "device_sn", "part_name", "quantity", "part_no", "fault_desc", "change_reason", "warranty_flag")}),
        ("审批结论", {"fields": ("decision", "decided_by", "decision_date", "remark")}),
        ("审批流程", {"fields": ("approval_status", "approval_by", "approval_at", "approval_note"), "description": "审批通过后将锁定主要字段"}),
    )


@admin.register(PartReturn)
class PartReturnAdmin(BoolRadioAdmin):
    list_display = ("work_order", "part_name", "part_sn", "return_date", "inspection_result")
    search_fields = ("work_order__work_order_no", "part_name", "part_sn")


@admin.register(Complaint)
class ComplaintAdmin(ApprovalReadonlyAdmin):
    list_display = ("work_order", "level", "status", "approval_status", "approval_by")
    search_fields = ("work_order__work_order_no", "description", "owner")
    list_filter = ("level", "status", "approval_status")
    approval_lock_fields = ("work_order", "level", "description", "owner")
    fieldsets = (
        (None, {"fields": ("work_order", "level", "description", "owner", "status", "closed_at")}),
        ("审批流程", {"fields": ("approval_status", "approval_by", "approval_at", "approval_note"), "description": "审批通过后将锁定主要字段"}),
    )


@admin.register(Authorization)
class AuthorizationAdmin(ApprovalReadonlyAdmin):
    list_display = ("agent", "authorization_type", "status", "approval_status")
    list_filter = ("status", "approval_status")
    approval_lock_fields = ("agent", "authorization_type", "status", "valid_from", "valid_to", "note")
    fieldsets = (
        (None, {"fields": ("agent", "authorization_type", "status", "valid_from", "valid_to", "note")}),
        ("审批流程", {"fields": ("approval_status", "approval_by", "approval_at", "approval_note"), "description": "审批通过后将锁定主要字段"}),
    )


@admin.register(TrainingRecord)
class TrainingRecordAdmin(BoolRadioAdmin):
    list_display = ("agent", "course_name", "score", "trained_at")
    search_fields = ("agent__name", "course_name")


@admin.register(RMARecord)
class RMARecordAdmin(BoolRadioAdmin):
    list_display = ("work_order", "rma_type", "status", "shipped_at", "received_at")
    list_filter = ("status", "rma_type")

class ReturnRequestAdminForm(forms.ModelForm):
    class Meta:
        model = ReturnRequest
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        instance = getattr(self, "instance", None)
        if not instance or not instance.pk:
            return
        allowed = {
            "pending": {"approved", "rejected"},
            "approved": {"returning", "received", "inspected", "refunded", "closed"},
            "returning": {"received", "inspected"},
            "received": {"inspected", "refunded", "closed"},
            "inspected": {"refunded", "closed"},
            "refunded": {"closed"},
            "rejected": {"closed"},
            "closed": set(),
        }
        current = instance.status
        valid = {current} | allowed.get(current, set())
        if "status" in self.fields:
            choices = [
                (value, label)
                for value, label in self.fields["status"].choices
                if value in valid
            ]
            self.fields["status"].choices = choices

    def clean(self):
        cleaned = super().clean()
        instance = getattr(self, "instance", None)
        if not instance or not instance.pk:
            return cleaned
        target = cleaned.get("status")
        if target:
            allowed = {
                "pending": {"approved", "rejected"},
                "approved": {"returning", "received", "inspected", "refunded", "closed"},
                "returning": {"received", "inspected"},
                "received": {"inspected", "refunded", "closed"},
                "inspected": {"refunded", "closed"},
                "refunded": {"closed"},
                "rejected": {"closed"},
                "closed": set(),
            }
            if target not in allowed.get(instance.status, set()):
                raise ValidationError("非法状态跳转")
        if cleaned.get("status") == "refunded" and not cleaned.get("refund_ref_no"):
            raise ValidationError("退款状态必须填写退款流水号")
        return cleaned


@admin.register(ReturnRequest)
class ReturnRequestAdmin(BoolRadioAdmin):
    form = ReturnRequestAdminForm
    list_display = ("order_no", "channel", "reason", "status", "approved_by", "refund_amount")
    list_filter = ("channel", "reason", "status")
    search_fields = ("order_no", "return_tracking_no", "description")

    def get_readonly_fields(self, request, obj=None):
        readonly = list(super().get_readonly_fields(request, obj))
        if obj and obj.status in {"refunded", "closed"}:
            readonly.extend(["status", "refund_amount", "refund_ref_no"])
        return readonly

@admin.register(ReturnApprovalConfig)
class ReturnApprovalConfigAdmin(BoolRadioAdmin):
    list_display = ("channel", "reason", "min_amount", "max_amount", "required_role", "active")
    list_filter = ("channel", "reason", "required_role", "active")
    search_fields = ("channel", "reason")

@admin.register(AuditLog)
class AuditLogAdmin(BoolRadioAdmin):
    list_display = ("created_at", "actor", "action", "target_type", "target_id")
    search_fields = ("actor", "action", "target_type", "target_id", "detail")


@admin.register(UserProfile)
class UserProfileAdmin(BoolRadioAdmin):
    list_display = ("user", "role", "agent", "tenant")


@admin.register(Tenant)
class TenantAdmin(BoolRadioAdmin):
    list_display = ("name", "slug", "country", "active")
    search_fields = ("name", "slug")


@admin.register(Organization)
class OrganizationAdmin(BoolRadioAdmin):
    list_display = ("name", "code", "region", "tenant")
    search_fields = ("name", "code", "region")

@admin.register(CustomerSatisfaction)
class CustomerSatisfactionAdmin(BoolRadioAdmin):
    list_display = ("work_order", "score", "follow_up_required", "status", "follow_up_date")
    list_filter = ("status", "follow_up_required")
    search_fields = ("work_order__work_order_no", "follow_up_owner")

@admin.register(DeviceLifecycleRecord)
class DeviceLifecycleRecordAdmin(BoolRadioAdmin):
    list_display = ("device", "stage", "record_date", "next_due_date")
    list_filter = ("stage",)
    search_fields = ("device__sn", "engineer")

@admin.register(NotificationLog)
class NotificationLogAdmin(BoolRadioAdmin):
    list_display = ("created_at", "channel", "target", "status", "related_type", "related_id")
    list_filter = ("channel", "status")
    search_fields = ("target", "message", "related_type", "related_id")

@admin.register(AgentInventory)
class AgentInventoryAdmin(BoolRadioAdmin):
    list_display = ("agent", "item_type", "name", "model", "sn", "quantity", "status", "tenant")
    list_filter = ("item_type", "status")
    search_fields = ("name", "model", "sn")

@admin.register(InventoryTransaction)
class InventoryTransactionAdmin(BoolRadioAdmin):
    list_display = ("agent", "item_type", "name", "model", "sn", "quantity", "action", "created_at", "tenant")
    list_filter = ("item_type", "action")
    search_fields = ("name", "model", "sn")

@admin.register(SeasonalSwapRequest)
class SeasonalSwapRequestAdmin(BoolRadioAdmin):
    list_display = ("customer", "agent", "from_model", "to_model", "status", "approved_by")
    list_filter = ("status",)
    search_fields = ("from_model", "to_model", "reason")

@admin.register(KnowledgeArticle)
class KnowledgeArticleAdmin(BoolRadioAdmin):
    list_display = ("title", "category", "status", "related_model", "related_error_code")
    search_fields = ("title", "category", "tags", "related_model", "related_error_code")
    list_filter = ("status", "category")

# Register your models here.


@admin.register(WorkOrderAttachment)
class WorkOrderAttachmentAdmin(admin.ModelAdmin):
    list_display = ("work_order", "filename", "attachment_category", "uploaded_by", "created_at")
    search_fields = ("work_order__work_order_no", "filename", "uploaded_by")


@admin.register(SmsCode)
class SmsCodeAdmin(admin.ModelAdmin):
    list_display = ("phone", "purpose", "code", "created_at", "expires_at", "used_at")
    search_fields = ("phone", "code")


@admin.register(SmsSendTask)
class SmsSendTaskAdmin(admin.ModelAdmin):
    list_display = ("phone", "provider", "status", "retries", "created_at", "next_retry_at")
    search_fields = ("phone", "message", "provider")


@admin.register(RepairPart)
class RepairPartAdmin(BoolRadioAdmin):
    list_display = ("repair_report", "part_name", "part_no", "part_sn", "quantity")
    search_fields = ("repair_report__work_order__work_order_no", "part_name", "part_no", "part_sn")


@admin.register(ControlledDocument)
class ControlledDocumentAdmin(BoolRadioAdmin):
    list_display = ("doc_no", "title", "category", "version", "status", "approved_by")
    search_fields = ("doc_no", "title", "category")
    list_filter = ("status", "category")


@admin.register(AdverseEventReport)
class AdverseEventReportAdmin(BoolRadioAdmin):
    list_display = ("event_no", "level", "status", "event_date", "report_deadline")
    search_fields = ("event_no", "description", "submitted_by")
    list_filter = ("level", "status")


@admin.register(ElectronicSignature)
class ElectronicSignatureAdmin(BoolRadioAdmin):
    list_display = ("target_type", "target_id", "sign_type", "signer_name", "signed_at")
    search_fields = ("target_type", "target_id", "signer_name")
    list_filter = ("target_type", "sign_type")


@admin.register(CapaCase)
class CapaCaseAdmin(BoolRadioAdmin):
    list_display = ("capa_no", "status", "owner", "due_date")
    search_fields = ("capa_no", "owner", "root_cause")
    list_filter = ("status",)


@admin.register(CapaEvidence)
class CapaEvidenceAdmin(BoolRadioAdmin):
    list_display = ("capa_case", "filename", "uploaded_by", "created_at")
    search_fields = ("capa_case__capa_no", "filename", "uploaded_by")


@admin.register(RecallAction)
class RecallActionAdmin(BoolRadioAdmin):
    list_display = ("recall_no", "status", "affected_model", "affected_batch")
    search_fields = ("recall_no", "reason", "affected_model", "affected_batch")
    list_filter = ("status",)


@admin.register(UdiTraceEvent)
class UdiTraceEventAdmin(BoolRadioAdmin):
    list_display = ("device", "event_type", "event_time", "operator")
    search_fields = ("device__sn", "operator", "location")
    list_filter = ("event_type",)


admin.site.register(PerformanceWeight)
