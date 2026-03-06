"""
Views package - re-exports all views and view functions for URL routing.
"""

from .base import TenantScopedViewSet  # noqa: F401

from .master_data import (
    AgentViewSet,
    CustomerViewSet,
    DeviceViewSet,
    DispatchRuleViewSet,
)

from .work_orders import WorkOrderViewSet

from .service import (
    WarrantyDecisionViewSet,
    RepairReportViewSet,
    RepairPartViewSet,
    PartRequestViewSet,
    PartReturnViewSet,
    RMARecordViewSet,
)

from core.audit import write_audit_log  # noqa: F401

from .complaints import AuthorizationViewSet, ComplaintViewSet, TrainingRecordViewSet

from .compliance import (
    AdverseEventReportViewSet,
    CapaCaseViewSet,
    CapaEvidenceViewSet,
    ControlledDocumentViewSet,
    ElectronicSignatureViewSet,
    RecallActionViewSet,
    UdiTraceEventViewSet,
)

from .dashboard import (
    agent_metrics,
    compliance_dashboard,
    dashboard_stats,
    management_metrics,
)

from .public import (
    admin_reset_password,
    admin_user_update,
    admin_users,
    change_password,
    login,
    me,
    public_report,
    public_status,
    public_send_code,
    public_warranty_check,
)
from .returns import (
    ReturnRequestViewSet,
    ReturnApprovalConfigViewSet,
    SeasonalSwapRequestViewSet,
)

from .operations import (
    CustomerSatisfactionViewSet,
    DeviceLifecycleRecordViewSet,
    NotificationLogViewSet,
    KnowledgeArticleViewSet,
    AgentInventoryViewSet,
    InventoryTransactionViewSet,
    AuditLogViewSet,
    run_followup_reminders,
    send_notification,
)

from .imports import (
    export_import_errors,
    export_work_orders,
    import_agents,
    import_customers,
    import_devices,
    import_work_orders,
    setup_demo,
)

__all__ = [
    # Base
    "TenantScopedViewSet",
    # Master data
    "AgentViewSet",
    "CustomerViewSet",
    "DeviceViewSet",
    "DispatchRuleViewSet",
    # Work orders
    "WorkOrderViewSet",
    # Service
    "WarrantyDecisionViewSet",
    "RepairReportViewSet",
    "RepairPartViewSet",
    "PartRequestViewSet",
    "PartReturnViewSet",
    "RMARecordViewSet",
    # Complaints
    "ComplaintViewSet",
    "AuthorizationViewSet",
    "TrainingRecordViewSet",
    # Compliance
    "AdverseEventReportViewSet",
    "ElectronicSignatureViewSet",
    "CapaCaseViewSet",
    "CapaEvidenceViewSet",
    "RecallActionViewSet",
    "UdiTraceEventViewSet",
    "ControlledDocumentViewSet",
    # Returns
    "ReturnRequestViewSet",
    "ReturnApprovalConfigViewSet",
    "SeasonalSwapRequestViewSet",
    # Operations
    "CustomerSatisfactionViewSet",
    "DeviceLifecycleRecordViewSet",
    "NotificationLogViewSet",
    "KnowledgeArticleViewSet",
    "AgentInventoryViewSet",
    "InventoryTransactionViewSet",
    "AuditLogViewSet",
    "run_followup_reminders",
    "send_notification",
    # Dashboard
    "dashboard_stats",
    "compliance_dashboard",
    "management_metrics",
    "agent_metrics",
    # Public
    "login",
    "me",
    "admin_users",
    "admin_user_update",
    "change_password",
    "admin_reset_password",
    "public_report",
    "public_status",
    "public_send_code",
    "public_warranty_check",
    # Imports
    "import_agents",
    "import_customers",
    "import_devices",
    "import_work_orders",
    "export_import_errors",
    "export_work_orders",
    "setup_demo",
]
