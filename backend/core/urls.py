from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import (
    AgentViewSet,
    CustomerViewSet,
    DeviceViewSet,
    CustomerSatisfactionViewSet,
    DispatchRuleViewSet,
    DeviceLifecycleRecordViewSet,
    NotificationLogViewSet,
    KnowledgeArticleViewSet,
    ControlledDocumentViewSet,
    AgentInventoryViewSet,
    InventoryTransactionViewSet,
    SeasonalSwapRequestViewSet,
    PartRequestViewSet,
    PartReturnViewSet,
    RepairReportViewSet,
    RepairPartViewSet,
    WarrantyDecisionViewSet,
    WorkOrderViewSet,
    AuditLogViewSet,
    ComplaintViewSet,
    AuthorizationViewSet,
    TrainingRecordViewSet,
    RMARecordViewSet,
    ReturnRequestViewSet,
    ReturnApprovalConfigViewSet,
    AdverseEventReportViewSet,
    ElectronicSignatureViewSet,
    CapaCaseViewSet,
    CapaEvidenceViewSet,
    RecallActionViewSet,
    UdiTraceEventViewSet,
    dashboard_stats,
    compliance_dashboard,
    management_metrics,
    agent_metrics,
    setup_demo,
    export_work_orders,
    import_agents,
    import_customers,
    import_devices,
    import_work_orders,
    export_import_errors,
    login,
    me,
    admin_users,
    admin_user_update,
    change_password,
    admin_reset_password,
    public_report,
    public_status,
    public_send_code,
    public_warranty_check,
    run_followup_reminders,
    send_notification,
)

router = DefaultRouter()
router.register("agents", AgentViewSet)
router.register("customers", CustomerViewSet)
router.register("devices", DeviceViewSet)
router.register("dispatch-rules", DispatchRuleViewSet)
router.register("customer-satisfactions", CustomerSatisfactionViewSet)
router.register("device-lifecycle-records", DeviceLifecycleRecordViewSet)
router.register("notification-logs", NotificationLogViewSet)
router.register("knowledge-articles", KnowledgeArticleViewSet)
router.register("controlled-documents", ControlledDocumentViewSet)
router.register("agent-inventories", AgentInventoryViewSet)
router.register("inventory-transactions", InventoryTransactionViewSet)
router.register("seasonal-swaps", SeasonalSwapRequestViewSet)
router.register("work-orders", WorkOrderViewSet)
router.register("warranty-decisions", WarrantyDecisionViewSet)
router.register("repair-reports", RepairReportViewSet)
router.register("repair-parts", RepairPartViewSet)
router.register("part-requests", PartRequestViewSet)
router.register("part-returns", PartReturnViewSet)
router.register("audit-logs", AuditLogViewSet)
router.register("complaints", ComplaintViewSet)
router.register("authorizations", AuthorizationViewSet)
router.register("training-records", TrainingRecordViewSet)
router.register("rma-records", RMARecordViewSet)
router.register("return-requests", ReturnRequestViewSet)
router.register("return-approval-configs", ReturnApprovalConfigViewSet)
router.register("adverse-event-reports", AdverseEventReportViewSet)
router.register("electronic-signatures", ElectronicSignatureViewSet)
router.register("capa-cases", CapaCaseViewSet)
router.register("capa-evidences", CapaEvidenceViewSet)
router.register("recall-actions", RecallActionViewSet)
router.register("udi-trace-events", UdiTraceEventViewSet)

urlpatterns = [
    path("", include(router.urls)),
    path("dashboard/", dashboard_stats),
    path("compliance/dashboard/", compliance_dashboard),
    path("metrics/management/", management_metrics),
    path("metrics/agent/", agent_metrics),
    path("setup/demo/", setup_demo),
    path("work-orders-export/", export_work_orders),
    path("auth/login/", login),
    path("auth/me/", me),
    path("auth/users/", admin_users),
    path("auth/users/<int:user_id>/", admin_user_update),
    path("auth/users/<int:user_id>/reset-password/", admin_reset_password),
    path("auth/change-password/", change_password),
    path("public/report/", public_report),
    path("public/status/", public_status),
    path("public/send_code/", public_send_code),
    path("public/warranty_check/", public_warranty_check),
    path("import/agents/", import_agents),
    path("import/customers/", import_customers),
    path("import/devices/", import_devices),
    path("import/work-orders/", import_work_orders),
    path("import/errors-export/", export_import_errors),
    path("follow-ups/run/", run_followup_reminders),
    path("notifications/send/", send_notification),
]
