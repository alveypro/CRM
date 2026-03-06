import datetime as dt
import calendar
from django.conf import settings
from django.utils import timezone
from rest_framework import serializers

from .models import (
    Agent,
    AuditLog,
    Authorization,
    Complaint,
    Customer,
    CustomerSatisfaction,
    DispatchRule,
    Device,
    DeviceLifecycleRecord,
    NotificationLog,
    KnowledgeArticle,
    ControlledDocument,
    AgentInventory,
    InventoryTransaction,
    SeasonalSwapRequest,
    PartRequest,
    PartReturn,
    RepairReport,
    RepairPart,
    ReturnRequest,
    ReturnApprovalConfig,
    AdverseEventReport,
    ElectronicSignature,
    CapaCase,
    CapaEvidence,
    RecallAction,
    UdiTraceEvent,
    RMARecord,
    TrainingRecord,
    UserProfile,
    WarrantyDecision,
    WorkOrder,
    WorkOrderAttachment,
)

INTERNAL_FIELDS = {"tenant", "created_at", "updated_at"}


class AgentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Agent
        exclude = ["tenant"]
        read_only_fields = ["created_at", "updated_at"]


class AgentBriefSerializer(serializers.ModelSerializer):
    """Minimal agent info visible to agent-role users."""
    class Meta:
        model = Agent
        fields = ["id", "name", "region", "status", "agent_code", "role_type"]


class CustomerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Customer
        exclude = ["tenant"]
        read_only_fields = ["created_at", "updated_at"]


class DeviceSerializer(serializers.ModelSerializer):
    warranty_end_date = serializers.DateField(read_only=True)
    is_in_warranty = serializers.BooleanField(read_only=True)

    class Meta:
        model = Device
        exclude = ["tenant"]
        read_only_fields = ["created_at", "updated_at"]


class DispatchRuleSerializer(serializers.ModelSerializer):
    class Meta:
        model = DispatchRule
        exclude = ["tenant"]
        read_only_fields = ["created_at", "updated_at"]


class CustomerSatisfactionSerializer(serializers.ModelSerializer):
    class Meta:
        model = CustomerSatisfaction
        exclude = ["tenant"]
        read_only_fields = ["created_at", "updated_at"]


class DeviceLifecycleRecordSerializer(serializers.ModelSerializer):
    class Meta:
        model = DeviceLifecycleRecord
        exclude = ["tenant"]
        read_only_fields = ["created_at", "updated_at"]


class NotificationLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = NotificationLog
        exclude = ["tenant"]
        read_only_fields = ["created_at", "updated_at"]


class AgentInventorySerializer(serializers.ModelSerializer):
    class Meta:
        model = AgentInventory
        exclude = ["tenant"]
        read_only_fields = ["created_at", "updated_at"]


class InventoryTransactionSerializer(serializers.ModelSerializer):
    class Meta:
        model = InventoryTransaction
        exclude = ["tenant"]
        read_only_fields = ["created_at", "updated_at"]


class SeasonalSwapRequestSerializer(serializers.ModelSerializer):
    class Meta:
        model = SeasonalSwapRequest
        exclude = ["tenant"]
        read_only_fields = ["created_at", "updated_at"]


class WorkOrderSerializer(serializers.ModelSerializer):
    work_order_no = serializers.CharField(required=False)
    overdue = serializers.SerializerMethodField()
    sla_hours = serializers.SerializerMethodField()
    customer_name = serializers.CharField(source="customer.name", read_only=True)
    agent_name = serializers.CharField(source="agent.name", read_only=True)
    device_model_name = serializers.CharField(source="device.model", read_only=True)

    class Meta:
        model = WorkOrder
        exclude = ["tenant"]
        read_only_fields = ["created_at", "updated_at", "work_order_no"]
        extra_fields = ["overdue", "sla_hours"]

    def validate(self, attrs):
        # Status transition / role checks are enforced in WorkOrderViewSet.perform_update
        # so permission failures keep correct HTTP semantics (403 vs 400).
        return attrs

    def get_overdue(self, obj):
        if obj.status == "closed" or not obj.created_at:
            return False
        hours = self.get_sla_hours(obj)
        return obj.created_at < timezone.now() - dt.timedelta(hours=hours)

    def get_sla_hours(self, obj):
        default = settings.SLA_HOURS.get("medium", 48)
        return settings.SLA_HOURS.get(obj.priority or "medium", default)


class WorkOrderAttachmentSerializer(serializers.ModelSerializer):
    file_url = serializers.SerializerMethodField()

    class Meta:
        model = WorkOrderAttachment
        fields = ["id", "work_order", "filename", "uploaded_by", "attachment_category", "created_at", "file_url"]

    def get_file_url(self, obj):
        try:
            return obj.file.url
        except Exception:
            return ""

class WarrantyDecisionSerializer(serializers.ModelSerializer):
    class Meta:
        model = WarrantyDecision
        exclude = ["tenant"]
        read_only_fields = ["created_at", "updated_at"]

    def validate(self, attrs):
        instance = getattr(self, "instance", None)
        work_order = attrs.get("work_order")
        if not work_order and instance:
            work_order = instance.work_order
        has_device_ref = bool(getattr(work_order, "device_id", None))
        has_device_sn = bool((getattr(work_order, "device_sn", "") or "").strip())
        if work_order and not (has_device_ref or has_device_sn):
            raise serializers.ValidationError(
                {"work_order": "保修判定必须关联设备（device 或 device_sn）"}
            )
        ship_date = attrs.get("ship_date", getattr(instance, "ship_date", None))
        warranty_months = attrs.get("warranty_months", getattr(instance, "warranty_months", None))
        if ship_date and warranty_months:
            if int(warranty_months) <= 0:
                raise serializers.ValidationError({"warranty_months": "保修期（月）必须大于0"})
            month = ship_date.month - 1 + int(warranty_months)
            year = ship_date.year + month // 12
            month = month % 12 + 1
            day = min(ship_date.day, calendar.monthrange(year, month)[1])
            attrs["warranty_end_date"] = dt.date(year, month, day)
        return attrs


class RepairPartSerializer(serializers.ModelSerializer):
    class Meta:
        model = RepairPart
        fields = ["id", "repair_report", "part_name", "part_no", "part_sn", "quantity"]


class RepairReportSerializer(serializers.ModelSerializer):
    parts = RepairPartSerializer(many=True, read_only=True)

    class Meta:
        model = RepairReport
        exclude = ["tenant"]
        read_only_fields = ["created_at", "updated_at"]


class PartRequestSerializer(serializers.ModelSerializer):
    class Meta:
        model = PartRequest
        exclude = ["tenant"]
        read_only_fields = ["created_at", "updated_at"]

    def validate(self, attrs):
        work_order = attrs.get("work_order")
        has_device_ref = bool(getattr(work_order, "device_id", None))
        has_device_sn = bool((getattr(work_order, "device_sn", "") or "").strip())
        if work_order and not (has_device_ref or has_device_sn):
            raise serializers.ValidationError(
                {"work_order": "配件申请必须关联设备（device 或 device_sn）"}
            )
        return attrs


class PartReturnSerializer(serializers.ModelSerializer):
    class Meta:
        model = PartReturn
        exclude = ["tenant"]
        read_only_fields = ["created_at", "updated_at"]


class AuditLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = AuditLog
        fields = [
            "id", "actor", "action", "target_type", "target_id",
            "detail", "before", "after", "created_at",
        ]


class ComplaintSerializer(serializers.ModelSerializer):
    class Meta:
        model = Complaint
        exclude = ["tenant"]
        read_only_fields = ["created_at", "updated_at"]


class TrainingRecordSerializer(serializers.ModelSerializer):
    class Meta:
        model = TrainingRecord
        exclude = ["tenant"]
        read_only_fields = ["created_at", "updated_at"]


class AuthorizationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Authorization
        exclude = ["tenant"]
        read_only_fields = ["created_at", "updated_at"]


class RMARecordSerializer(serializers.ModelSerializer):
    class Meta:
        model = RMARecord
        exclude = ["tenant"]
        read_only_fields = ["created_at", "updated_at"]


class UserProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = UserProfile
        fields = ["id", "user", "org_scope", "role", "agent", "created_at"]
        read_only_fields = ["created_at"]


class ReturnRequestSerializer(serializers.ModelSerializer):
    refund_ref_no = serializers.CharField(required=False, allow_blank=True, default="")

    class Meta:
        model = ReturnRequest
        exclude = ["tenant"]
        read_only_fields = ["created_at", "updated_at"]
        validators = []


class ReturnApprovalConfigSerializer(serializers.ModelSerializer):
    class Meta:
        model = ReturnApprovalConfig
        exclude = ["tenant"]
        read_only_fields = ["created_at", "updated_at"]

class KnowledgeArticleSerializer(serializers.ModelSerializer):
    class Meta:
        model = KnowledgeArticle
        exclude = ["tenant"]
        read_only_fields = ["created_at", "updated_at"]


class ControlledDocumentSerializer(serializers.ModelSerializer):
    class Meta:
        model = ControlledDocument
        exclude = ["tenant"]
        read_only_fields = ["created_at", "updated_at"]
        extra_kwargs = {
            "doc_no": {"required": False},
            "status": {"required": False},
            "approved_by": {"required": False, "allow_blank": True},
            "approved_at": {"required": False, "allow_null": True},
        }


class AdverseEventReportSerializer(serializers.ModelSerializer):
    class Meta:
        model = AdverseEventReport
        exclude = ["tenant"]
        read_only_fields = ["created_at", "updated_at"]
        extra_kwargs = {
            "event_no": {"required": False},
            "status": {"required": False},
            "template_profile": {"required": False},
            "submitted_by": {"required": False, "allow_blank": True},
            "submitted_at": {"required": False, "allow_null": True},
        }


class ElectronicSignatureSerializer(serializers.ModelSerializer):
    class Meta:
        model = ElectronicSignature
        exclude = ["tenant"]
        read_only_fields = ["created_at", "updated_at"]
        extra_kwargs = {
            "signer_name": {"required": False, "allow_blank": True},
            "signer_role": {"required": False, "allow_blank": True},
            "sign_reason": {"required": False, "allow_blank": True},
            "ip_address": {"required": False, "allow_blank": True},
            "user_agent": {"required": False, "allow_blank": True},
            "prev_hash": {"required": False, "allow_blank": True},
            "sign_hash": {"required": False, "allow_blank": True},
            "record_hash": {"required": False, "allow_blank": True},
            "signed_at": {"required": False, "allow_null": True},
        }


class CapaCaseSerializer(serializers.ModelSerializer):
    class Meta:
        model = CapaCase
        exclude = ["tenant"]
        read_only_fields = ["created_at", "updated_at"]
        extra_kwargs = {
            "capa_no": {"required": False},
            "verified_by": {"required": False, "allow_blank": True},
            "verified_at": {"required": False, "allow_null": True},
        }


class CapaEvidenceSerializer(serializers.ModelSerializer):
    class Meta:
        model = CapaEvidence
        exclude = ["tenant"]
        read_only_fields = ["created_at", "updated_at"]
        extra_kwargs = {
            "filename": {"required": False, "allow_blank": True},
            "uploaded_by": {"required": False, "allow_blank": True},
        }


class RecallActionSerializer(serializers.ModelSerializer):
    class Meta:
        model = RecallAction
        exclude = ["tenant"]
        read_only_fields = ["created_at", "updated_at"]
        extra_kwargs = {
            "recall_no": {"required": False},
            "approved_by": {"required": False, "allow_blank": True},
            "approved_at": {"required": False, "allow_null": True},
            "completed_at": {"required": False, "allow_null": True},
        }


class UdiTraceEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = UdiTraceEvent
        exclude = ["tenant"]
        read_only_fields = ["created_at", "updated_at"]
        extra_kwargs = {
            "event_time": {"required": False, "allow_null": True},
        }
