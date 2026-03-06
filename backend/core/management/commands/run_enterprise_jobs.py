import datetime as dt

from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.conf import settings

from core.models import (
    CapaCase,
    CustomerSatisfaction,
    NotificationLog,
    ReturnApprovalConfig,
    ReturnRequest,
    SmsCode,
    SmsSendTask,
    WorkOrder,
)
from core.views import write_audit_log
from core.notifications import send_notification, format_template


def _match_return_approval_config(item):
    qs = ReturnApprovalConfig.objects.filter(active=True)
    if item.tenant_id:
        qs = qs.filter(Q(tenant__isnull=True) | Q(tenant_id=item.tenant_id))
    if item.channel:
        qs = qs.filter(Q(channel="") | Q(channel=item.channel))
    if item.reason:
        qs = qs.filter(Q(reason="") | Q(reason=item.reason))
    qs = qs.filter(min_amount__lte=item.refund_amount, max_amount__gte=item.refund_amount)
    return qs.order_by("id").first()


class Command(BaseCommand):
    help = "Run enterprise scheduled jobs (return timeout + follow-up reminders)."

    def add_arguments(self, parser):
        parser.add_argument("--actor", default="system", help="actor name for audit log")
        parser.add_argument("--tenant-id", type=int, default=0, help="only run for a tenant id")

    def handle(self, *args, **options):
        actor = options["actor"]
        tenant_id = options["tenant_id"] or None
        now = timezone.now()

        # ReturnRequest auto timeout
        timeout_qs = ReturnRequest.objects.filter(status="pending")
        if tenant_id:
            timeout_qs = timeout_qs.filter(tenant_id=tenant_id)
        timeout_count = 0
        for item in timeout_qs:
            cfg = _match_return_approval_config(item)
            if not cfg or not cfg.timeout_hours:
                continue
            deadline = item.created_at + dt.timedelta(hours=cfg.timeout_hours)
            if now > deadline:
                with transaction.atomic():
                    item.status = "rejected"
                    item.approved_by = actor
                    item.approved_at = now
                    if item.note:
                        item.note = f"{item.note} | auto timeout"
                    else:
                        item.note = "auto timeout"
                    item.save(update_fields=["status", "approved_by", "approved_at", "note"])
                    write_audit_log(
                        actor=actor,
                        action="auto_timeout",
                        target_type="ReturnRequest",
                        target_id=item.id,
                        detail=f"order_no={item.order_no}",
                        before={"status": "pending"},
                        after={"status": "rejected"},
                    )
                timeout_count += 1



        notify_channels = [c.strip() for c in settings.SLA_NOTIFY_CHANNELS if c.strip()]
        capa_notify_channels = [c.strip() for c in settings.CAPA_NOTIFY_CHANNELS if c.strip()] or ["system"]
        # WorkOrder SLA overdue reminders
        overdue_qs = WorkOrder.objects.exclude(status="closed")
        if tenant_id:
            overdue_qs = overdue_qs.filter(tenant_id=tenant_id)
        overdue_count = 0
        for item in overdue_qs:
            hours = settings.SLA_HOURS.get(item.priority or "medium", 48)
            if item.created_at and item.created_at < now - dt.timedelta(hours=hours):
                exists = NotificationLog.objects.filter(
                    related_type="WorkOrder",
                    related_id=str(item.id),
                    message__icontains="SLA超时",
                ).exists()
                if exists:
                    continue
                region = ""
                if item.agent and item.agent.region:
                    region = item.agent.region
                elif item.customer and item.customer.region:
                    region = item.customer.region
                context = {
                    "work_order_no": item.work_order_no,
                    "region": region,
                    "handler": item.handler or "",
                    "priority": item.priority or "",
                }
                message = format_template(settings.SLA_NOTIFY_TEMPLATE, context)
                for channel in notify_channels:
                    ok, info = send_notification(channel, item.handler or "", message)
                    NotificationLog.objects.create(
                        tenant=item.tenant,
                        channel=channel or "system",
                        target=item.handler or "",
                        message=message,
                        status="sent" if ok else "failed",
                        related_type="WorkOrder",
                        related_id=str(item.id),
                    )
                overdue_count += 1

        # CAPA due/overdue reminders
        capa_reminder_count = 0
        remind_days = max(0, int(settings.CAPA_REMIND_DAYS))
        due_limit = now.date() + dt.timedelta(days=remind_days)
        capa_qs = CapaCase.objects.filter(
            status__in=["open", "verified"],
            due_date__isnull=False,
            due_date__lte=due_limit,
        )
        if tenant_id:
            capa_qs = capa_qs.filter(tenant_id=tenant_id)
        for item in capa_qs:
            exists = NotificationLog.objects.filter(
                related_type="CapaCase",
                related_id=str(item.id),
                message__icontains="CAPA到期提醒",
            ).exists()
            if exists:
                continue
            context = {
                "capa_no": item.capa_no,
                "owner": item.owner or "",
                "due_date": item.due_date.isoformat() if item.due_date else "",
                "status": item.status,
            }
            message = format_template(settings.CAPA_REMIND_TEMPLATE, context)
            for channel in capa_notify_channels:
                ok, info = send_notification(channel, item.owner or "", message)
                NotificationLog.objects.create(
                    tenant=item.tenant,
                    channel=channel or "system",
                    target=item.owner or "",
                    message=message,
                    status="sent" if ok else "failed",
                    related_type="CapaCase",
                    related_id=str(item.id),
                )
            capa_reminder_count += 1


        # SMS send retry
        sms_retry_count = 0
        retry_qs = SmsSendTask.objects.filter(status="failed", retries__lt=settings.SMS_RETRY_MAX, next_retry_at__lte=now)
        for task in retry_qs:
            ok, info = send_notification("sms", task.phone, task.message)
            if ok:
                task.status = "sent"
                task.save(update_fields=["status"])
            else:
                task.retries += 1
                task.last_error = info or "failed"
                task.next_retry_at = now + dt.timedelta(seconds=settings.SMS_RETRY_INTERVAL_SECONDS)
                task.save(update_fields=["retries", "last_error", "next_retry_at"])
            sms_retry_count += 1

        # SmsCode cleanup
        sms_cleanup_count = 0
        stale_qs = SmsCode.objects.filter(expires_at__lt=now)
        sms_cleanup_count += stale_qs.count()
        stale_qs.delete()

        # Follow-up reminders
        remind_qs = CustomerSatisfaction.objects.filter(remind_at__lte=now, reminded=False)
        if tenant_id:
            remind_qs = remind_qs.filter(tenant_id=tenant_id)
        reminder_count = 0
        for item in remind_qs:
            NotificationLog.objects.create(
                tenant=item.tenant,
                channel="system",
                target=item.follow_up_owner or "",
                message=f"回访提醒：工单{item.work_order_id}",
                status="sent",
                related_type="CustomerSatisfaction",
                related_id=str(item.id),
            )
            reminder_count += 1
        remind_qs.update(reminded=True)

        self.stdout.write(
            self.style.SUCCESS(
                "done: "
                f"return_timeout={timeout_count}, "
                f"overdue={overdue_count}, "
                f"capa_reminders={capa_reminder_count}, "
                f"sms_retry={sms_retry_count}, "
                f"sms_cleanup={sms_cleanup_count}, "
                f"followup_reminders={reminder_count}"
            )
        )
