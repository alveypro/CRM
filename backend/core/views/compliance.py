"""
Compliance-related ViewSets: ControlledDocument, AdverseEventReport,
ElectronicSignature, CapaCase, CapaEvidence, RecallAction, UdiTraceEvent.
"""
import csv
import datetime as dt
import hashlib
import random

from django.conf import settings
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from core.audit import write_audit_log
from core.models import (
    AdverseEventReport,
    CapaCase,
    CapaEvidence,
    ControlledDocument,
    Device,
    ElectronicSignature,
    NotificationLog,
    RecallAction,
    UdiTraceEvent,
)
from core.permissions import _role_from_request
from core.serializers import (
    AdverseEventReportSerializer,
    CapaCaseSerializer,
    CapaEvidenceSerializer,
    ControlledDocumentSerializer,
    ElectronicSignatureSerializer,
    RecallActionSerializer,
    UdiTraceEventSerializer,
)

from .base import TenantScopedViewSet, _ensure_admin, _ensure_agent_scope, _ensure_internal


class ControlledDocumentViewSet(TenantScopedViewSet):
    queryset = ControlledDocument.objects.all().order_by("-id")
    serializer_class = ControlledDocumentSerializer

    @staticmethod
    def _generate_doc_no():
        now = timezone.now()
        return f"DOC-{now.strftime('%Y%m%d-%H%M%S')}-{random.randint(100, 999)}"

    def perform_create(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_admin(role)
        item = self._save_with_tenant(
            serializer,
            doc_no=self._generate_doc_no(),
            status=serializer.validated_data.get("status") or "draft",
        )
        write_audit_log(
            actor=self.request.headers.get("X-Actor", ""),
            action="create",
            target_type="ControlledDocument",
            target_id=item.id,
            detail=f"{item.doc_no} {item.title}",
        )

    def perform_update(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_admin(role)
        instance = self.get_object()
        before = {k: getattr(instance, k) for k in serializer.validated_data.keys()}
        item = serializer.save()
        after = {k: getattr(item, k) for k in serializer.validated_data.keys()}
        write_audit_log(
            actor=self.request.headers.get("X-Actor", ""),
            action="update",
            target_type="ControlledDocument",
            target_id=item.id,
            detail=f"{item.doc_no} {item.title}",
            before=before,
            after=after,
        )

    @action(detail=True, methods=["post"])
    def submit_review(self, request, pk=None):
        role, _ = _role_from_request(request)
        _ensure_admin(role)
        item = self.get_object()
        if item.status not in {"draft", "review"}:
            return Response({"error": "invalid status"}, status=400)
        item.status = "review"
        item.save(update_fields=["status"])
        return Response({"id": item.id, "status": item.status})

    @action(detail=True, methods=["post"])
    def approve_effective(self, request, pk=None):
        role, _ = _role_from_request(request)
        _ensure_admin(role)
        item = self.get_object()
        if item.status != "review":
            return Response({"error": "only review doc can be approved"}, status=400)
        item.status = "effective"
        item.approved_by = request.user.username if request.user.is_authenticated else request.headers.get("X-Actor", "")
        item.approved_at = timezone.now()
        if not item.effective_date:
            item.effective_date = timezone.now().date()
        item.save(update_fields=["status", "approved_by", "approved_at", "effective_date"])
        return Response({"id": item.id, "status": item.status, "effective_date": item.effective_date})

    @action(detail=True, methods=["post"])
    def obsolete(self, request, pk=None):
        role, _ = _role_from_request(request)
        _ensure_admin(role)
        item = self.get_object()
        if item.status == "obsolete":
            return Response({"id": item.id, "status": item.status})
        item.status = "obsolete"
        item.save(update_fields=["status"])
        return Response({"id": item.id, "status": item.status})

    @action(detail=True, methods=["post"])
    def clone_version(self, request, pk=None):
        role, _ = _role_from_request(request)
        _ensure_admin(role)
        item = self.get_object()
        new_version = (request.data.get("version") or "").strip()
        if not new_version:
            return Response({"error": "version required"}, status=400)
        new_doc = ControlledDocument.objects.create(
            tenant=item.tenant,
            doc_no=self._generate_doc_no(),
            title=item.title,
            category=item.category,
            version=new_version,
            status="draft",
            owner=item.owner,
            change_summary=request.data.get("change_summary", ""),
            superseded_by=None,
        )
        item.superseded_by = new_doc
        item.save(update_fields=["superseded_by"])
        return Response({"id": new_doc.id, "doc_no": new_doc.doc_no, "version": new_doc.version, "status": new_doc.status})


class AdverseEventReportViewSet(TenantScopedViewSet):
    queryset = AdverseEventReport.objects.all().order_by("-id")
    serializer_class = AdverseEventReportSerializer

    @staticmethod
    def _generate_event_no():
        now = timezone.now()
        return f"AER-{now.strftime('%Y%m%d-%H%M%S')}-{random.randint(100, 999)}"

    @staticmethod
    def _deadline_days(level):
        return {"critical": 3, "serious": 7, "general": 15}.get(level or "general", 15)

    @staticmethod
    def _template_definition(profile):
        profile = profile or "nmpa"
        if profile == "fda":
            required = [
                "event_no",
                "event_date",
                "description",
                "immediate_action",
                "patient_impact",
                "injury_flag",
                "reporter_facility",
                "patient_outcome",
                "device_operator",
                "authority_report_no",
            ]
        else:
            required = [
                "event_no",
                "event_date",
                "description",
                "immediate_action",
                "patient_impact",
                "injury_flag",
                "reporter_facility",
                "authority_report_no",
            ]
        return {"profile": profile, "required_fields": required}

    def perform_create(self, serializer):
        role, agent_id = _role_from_request(self.request)
        _ensure_internal(role)
        work_order = serializer.validated_data.get("work_order")
        if work_order:
            _ensure_agent_scope(role, agent_id, work_order)
        event_date = serializer.validated_data.get("event_date") or timezone.now().date()
        deadline = event_date + dt.timedelta(days=self._deadline_days(serializer.validated_data.get("level")))
        item = self._save_with_tenant(
            serializer,
            event_no=self._generate_event_no(),
            status="draft",
            event_date=event_date,
            template_profile=serializer.validated_data.get("template_profile") or serializer.validated_data.get("authority") or "nmpa",
            report_deadline=deadline,
        )
        write_audit_log(
            actor=self.request.headers.get("X-Actor", ""),
            action="create",
            target_type="AdverseEventReport",
            target_id=item.id,
            detail=f"event_no={item.event_no}",
        )

    def perform_update(self, serializer):
        role, agent_id = _role_from_request(self.request)
        _ensure_internal(role)
        instance = self.get_object()
        _ensure_agent_scope(role, agent_id, instance.work_order)
        before = {k: getattr(instance, k) for k in serializer.validated_data.keys()}
        item = serializer.save()
        after = {k: getattr(item, k) for k in serializer.validated_data.keys()}
        write_audit_log(
            actor=self.request.headers.get("X-Actor", ""),
            action="update",
            target_type="AdverseEventReport",
            target_id=item.id,
            detail=f"event_no={item.event_no}",
            before=before,
            after=after,
        )

    @action(detail=True, methods=["post"])
    def submit(self, request, pk=None):
        role, agent_id = _role_from_request(request)
        _ensure_internal(role)
        item = self.get_object()
        _ensure_agent_scope(role, agent_id, item.work_order)
        if item.status not in {"draft", "reviewing"}:
            return Response({"error": "invalid status"}, status=400)
        item.status = "submitted"
        item.submitted_by = request.user.username if request.user.is_authenticated else request.headers.get("X-Actor", "")
        item.submitted_at = timezone.now()
        if not item.event_date:
            item.event_date = timezone.now().date()
        if not item.report_deadline:
            item.report_deadline = item.event_date + dt.timedelta(days=self._deadline_days(item.level))
        item.save(update_fields=["status", "submitted_by", "submitted_at", "event_date", "report_deadline"])
        write_audit_log(
            actor=item.submitted_by,
            action="submit",
            target_type="AdverseEventReport",
            target_id=item.id,
            detail=f"event_no={item.event_no}",
        )
        return Response({"id": item.id, "event_no": item.event_no, "status": item.status})

    @action(detail=True, methods=["get"])
    def regulatory_check(self, request, pk=None):
        role, _ = _role_from_request(request)
        _ensure_internal(role)
        item = self.get_object()
        deadline = item.report_deadline
        now = timezone.now().date()
        overdue = bool(deadline and now > deadline and not item.reported_at)
        remaining_days = (deadline - now).days if deadline else None
        template = self._template_definition(item.template_profile or item.authority)
        missing = []
        for field in template["required_fields"]:
            v = getattr(item, field, None)
            if v in [None, ""]:
                missing.append(field)
        return Response(
            {
                "id": item.id,
                "event_no": item.event_no,
                "authority": item.authority,
                "template_profile": template["profile"],
                "deadline": deadline,
                "reported_at": item.reported_at,
                "overdue": overdue,
                "remaining_days": remaining_days,
                "required_fields": template["required_fields"],
                "missing_fields": missing,
                "template_ready": len(missing) == 0,
            }
        )

    @action(detail=True, methods=["post"])
    def mark_reported(self, request, pk=None):
        role, _ = _role_from_request(request)
        _ensure_admin(role)
        item = self.get_object()
        report_no = (request.data.get("authority_report_no") or "").strip()
        authority = (request.data.get("authority") or item.authority or "nmpa").strip()
        if not report_no:
            return Response({"error": "authority_report_no required"}, status=400)
        item.reported_to_authority = True
        item.authority_report_no = report_no
        item.authority = authority
        item.template_profile = authority
        item.reported_at = timezone.now()
        item.status = "reported"
        item.save(
            update_fields=[
                "reported_to_authority",
                "authority_report_no",
                "authority",
                "template_profile",
                "reported_at",
                "status",
            ]
        )
        write_audit_log(
            actor=request.headers.get("X-Actor", ""),
            action="mark_reported",
            target_type="AdverseEventReport",
            target_id=item.id,
            detail=f"{item.authority}:{item.authority_report_no}",
        )
        return Response({"id": item.id, "status": item.status, "authority_report_no": item.authority_report_no})

    @action(detail=True, methods=["get"])
    def regulatory_export(self, request, pk=None):
        role, _ = _role_from_request(request)
        _ensure_internal(role)
        item = self.get_object()
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = f"attachment; filename=adverse_event_{item.id}.csv"
        writer = csv.writer(response)
        writer.writerow(["field", "value"])
        writer.writerow(["event_no", item.event_no])
        writer.writerow(["authority", item.authority])
        writer.writerow(["template_profile", item.template_profile or item.authority])
        writer.writerow(["level", item.level])
        writer.writerow(["event_date", item.event_date])
        writer.writerow(["report_deadline", item.report_deadline])
        writer.writerow(["reported_at", item.reported_at])
        writer.writerow(["authority_report_no", item.authority_report_no])
        writer.writerow(["reporter_facility", item.reporter_facility])
        writer.writerow(["patient_outcome", item.patient_outcome])
        writer.writerow(["device_operator", item.device_operator])
        writer.writerow(["patient_impact", "yes" if item.patient_impact else "no"])
        writer.writerow(["injury_flag", "yes" if item.injury_flag else "no"])
        writer.writerow(["description", item.description or ""])
        writer.writerow(["immediate_action", item.immediate_action or ""])
        return response

    @action(detail=True, methods=["get"])
    def regulatory_template(self, request, pk=None):
        role, _ = _role_from_request(request)
        _ensure_internal(role)
        item = self.get_object()
        template = self._template_definition(item.template_profile or item.authority)
        payload = {}
        missing = []
        for field in template["required_fields"]:
            val = getattr(item, field, None)
            payload[field] = val
            if val in [None, ""]:
                missing.append(field)
        return Response(
            {
                "id": item.id,
                "event_no": item.event_no,
                "profile": template["profile"],
                "required_fields": template["required_fields"],
                "payload": payload,
                "missing_fields": missing,
            }
        )


class ElectronicSignatureViewSet(TenantScopedViewSet):
    queryset = ElectronicSignature.objects.all().order_by("-id")
    serializer_class = ElectronicSignatureSerializer

    def perform_create(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_internal(role)

        password = self.request.data.get("password") or ""
        if self.request.user.is_authenticated and password:
            if not self.request.user.check_password(password):
                raise PermissionDenied("电子签核密码验证失败")
        elif self.request.user.is_authenticated and not password:
            raise PermissionDenied("电子签核需要输入密码确认身份")

        payload = serializer.validated_data
        signer_name = payload.get("signer_name") or (
            self.request.user.username if self.request.user.is_authenticated else ""
        )
        signer_role, _ = _role_from_request(self.request)
        sign_reason = payload.get("sign_reason") or payload.get("note") or ""
        ip_address = self.request.META.get("REMOTE_ADDR", "") or self.request.headers.get("X-Forwarded-For", "")
        user_agent = (self.request.META.get("HTTP_USER_AGENT", "") or "")[:300]
        prev = ElectronicSignature.objects.filter(
            target_type=payload.get("target_type"),
            target_id=str(payload.get("target_id")),
        ).order_by("-id").first()
        prev_hash = prev.record_hash if prev and prev.record_hash else ""
        signed_at = timezone.now()
        raw = (
            f"{payload.get('target_type')}|{payload.get('target_id')}|{payload.get('sign_type')}|"
            f"{signer_name}|{sign_reason}|{ip_address}|{signed_at.isoformat()}"
        )
        sign_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        chain_raw = f"{prev_hash}|{sign_hash}"
        record_hash = hashlib.sha256(chain_raw.encode("utf-8")).hexdigest()
        item = self._save_with_tenant(
            serializer,
            signer_name=signer_name,
            signer_role=signer_role or "",
            sign_reason=sign_reason,
            ip_address=ip_address,
            user_agent=user_agent,
            prev_hash=prev_hash,
            sign_hash=sign_hash,
            record_hash=record_hash,
            signed_at=signed_at,
        )
        write_audit_log(
            actor=signer_name,
            action="esign",
            target_type="ElectronicSignature",
            target_id=item.id,
            detail=f"{item.target_type}:{item.target_id}:{item.sign_type}",
        )

    @action(detail=False, methods=["get"])
    def verify_integrity(self, request):
        role, _ = _role_from_request(request)
        _ensure_internal(role)
        target_type = (request.query_params.get("target_type") or "").strip()
        target_id = (request.query_params.get("target_id") or "").strip()
        qs = self.get_queryset()
        if target_type:
            qs = qs.filter(target_type=target_type)
        if target_id:
            qs = qs.filter(target_id=target_id)
        rows = list(qs.order_by("id")[:1000])
        prev_hash = ""
        broken = []
        for row in rows:
            expected = hashlib.sha256(f"{prev_hash}|{row.sign_hash}".encode("utf-8")).hexdigest()
            if row.prev_hash != prev_hash or row.record_hash != expected:
                broken.append(row.id)
            prev_hash = row.record_hash
        return Response({"checked": len(rows), "broken_ids": broken, "ok": len(broken) == 0})


class CapaCaseViewSet(TenantScopedViewSet):
    queryset = CapaCase.objects.all().order_by("-id")
    serializer_class = CapaCaseSerializer

    @staticmethod
    def _generate_capa_no():
        now = timezone.now()
        return f"CAPA-{now.strftime('%Y%m%d-%H%M%S')}-{random.randint(100, 999)}"

    def perform_create(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_internal(role)
        item = self._save_with_tenant(serializer, capa_no=self._generate_capa_no(), status="open")
        write_audit_log(
            actor=self.request.headers.get("X-Actor", ""),
            action="create",
            target_type="CapaCase",
            target_id=item.id,
            detail=f"capa_no={item.capa_no}",
        )

    def perform_update(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_internal(role)
        instance = self.get_object()
        before = {k: getattr(instance, k) for k in serializer.validated_data.keys()}
        if serializer.validated_data.get("status") == "verified" and role not in {"xinnai", "admin"}:
            raise PermissionDenied("only xinnai/admin can verify CAPA")
        if serializer.validated_data.get("status") == "verified":
            serializer.validated_data["verified_by"] = (
                self.request.user.username if self.request.user.is_authenticated else self.request.headers.get("X-Actor", "")
            )
            serializer.validated_data["verified_at"] = timezone.now()
        item = serializer.save()
        after = {k: getattr(item, k) for k in serializer.validated_data.keys()}
        write_audit_log(
            actor=self.request.headers.get("X-Actor", ""),
            action="update",
            target_type="CapaCase",
            target_id=item.id,
            detail=f"capa_no={item.capa_no}",
            before=before,
            after=after,
        )

    @action(detail=True, methods=["post"])
    def close_case(self, request, pk=None):
        role, _ = _role_from_request(request)
        _ensure_admin(role)
        item = self.get_object()
        if item.status != "verified":
            return Response({"error": "CAPA must be verified before close"}, status=400)
        evidence_exists = CapaEvidence.objects.filter(capa_case=item).exists()
        if not evidence_exists:
            return Response({"error": "CAPA evidence required"}, status=400)
        signature_exists = ElectronicSignature.objects.filter(
            target_type="CapaCase", target_id=str(item.id), sign_type__in=["approve", "close"]
        ).exists()
        if not signature_exists:
            return Response({"error": "electronic signature required"}, status=400)
        item.status = "closed"
        item.save(update_fields=["status"])
        write_audit_log(
            actor=request.headers.get("X-Actor", ""),
            action="close_case",
            target_type="CapaCase",
            target_id=item.id,
            detail=f"capa_no={item.capa_no}",
        )
        return Response({"id": item.id, "status": item.status})

    @action(detail=False, methods=["post"])
    def remind_due(self, request):
        role, _ = _role_from_request(request)
        _ensure_admin(role)
        tenant = getattr(request, "tenant", None)
        days = int(request.data.get("days", 3) or 3)
        now = timezone.now().date()
        due_date = now + dt.timedelta(days=max(0, days))
        qs = self.get_queryset().filter(status__in=["open", "verified"], due_date__isnull=False, due_date__lte=due_date)
        if tenant:
            qs = qs.filter(tenant=tenant)
        reminded = 0
        for item in qs:
            msg = f"CAPA到期提醒：{item.capa_no}，责任人{item.owner or '-'}，截止{item.due_date}"
            NotificationLog.objects.create(
                tenant=item.tenant,
                channel="system",
                target=item.owner or "",
                message=msg,
                status="sent",
                related_type="System",
                related_id=str(item.id),
            )
            reminded += 1
        return Response({"reminded": reminded, "days": days})


class CapaEvidenceViewSet(TenantScopedViewSet):
    queryset = CapaEvidence.objects.all().order_by("-id")
    serializer_class = CapaEvidenceSerializer
    parser_classes = [MultiPartParser]

    def perform_create(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_internal(role)
        actor = self.request.user.username if self.request.user.is_authenticated else self.request.headers.get("X-Actor", "")
        file_obj = serializer.validated_data.get("file")
        item = self._save_with_tenant(
            serializer,
            filename=getattr(file_obj, "name", ""),
            uploaded_by=actor,
        )
        write_audit_log(
            actor=actor,
            action="upload_evidence",
            target_type="CapaEvidence",
            target_id=item.id,
            detail=f"capa_case={item.capa_case_id}",
        )


class RecallActionViewSet(TenantScopedViewSet):
    queryset = RecallAction.objects.all().order_by("-id")
    serializer_class = RecallActionSerializer

    @staticmethod
    def _generate_recall_no():
        now = timezone.now()
        return f"RECALL-{now.strftime('%Y%m%d-%H%M%S')}-{random.randint(100, 999)}"

    def perform_create(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_admin(role)
        item = self._save_with_tenant(serializer, recall_no=self._generate_recall_no(), status="draft")
        write_audit_log(
            actor=self.request.headers.get("X-Actor", ""),
            action="create",
            target_type="RecallAction",
            target_id=item.id,
            detail=f"recall_no={item.recall_no}",
        )

    def perform_update(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_admin(role)
        instance = self.get_object()
        before = {k: getattr(instance, k) for k in serializer.validated_data.keys()}
        target = serializer.validated_data.get("status")
        if target == "approved":
            serializer.validated_data["approved_by"] = (
                self.request.user.username if self.request.user.is_authenticated else self.request.headers.get("X-Actor", "")
            )
            serializer.validated_data["approved_at"] = timezone.now()
        if target == "completed":
            serializer.validated_data["completed_at"] = timezone.now()
        item = serializer.save()
        after = {k: getattr(item, k) for k in serializer.validated_data.keys()}
        write_audit_log(
            actor=self.request.headers.get("X-Actor", ""),
            action="update",
            target_type="RecallAction",
            target_id=item.id,
            detail=f"recall_no={item.recall_no}",
            before=before,
            after=after,
        )

    @action(detail=True, methods=["post"])
    def generate_scope(self, request, pk=None):
        role, _ = _role_from_request(request)
        _ensure_admin(role)
        item = self.get_object()
        tenant = getattr(request, "tenant", None)
        qs = Device.objects.all()
        if tenant:
            qs = qs.filter(tenant=tenant)
        if item.affected_model:
            qs = qs.filter(model=item.affected_model)
        if item.affected_batch:
            qs = qs.filter(sn__icontains=item.affected_batch)
        matched = list(qs[:500])
        created = 0
        now = timezone.now()
        for dev in matched:
            exists = UdiTraceEvent.objects.filter(
                device=dev, recall_action=item, event_type="recall"
            ).exists()
            if exists:
                continue
            UdiTraceEvent.objects.create(
                tenant=tenant,
                device=dev,
                recall_action=item,
                event_type="recall",
                event_time=now,
                location=request.data.get("location", ""),
                operator=request.headers.get("X-Actor", ""),
                note=f"scope generated by {item.recall_no}",
            )
            created += 1
        if item.status == "approved":
            item.status = "executing"
            item.save(update_fields=["status"])
        write_audit_log(
            actor=request.headers.get("X-Actor", ""),
            action="generate_scope",
            target_type="RecallAction",
            target_id=item.id,
            detail=f"matched={len(matched)} created={created}",
        )
        return Response({"matched": len(matched), "created_events": created, "status": item.status})

    @action(detail=True, methods=["get"])
    def scope_export(self, request, pk=None):
        role, _ = _role_from_request(request)
        _ensure_internal(role)
        item = self.get_object()
        tenant = getattr(request, "tenant", None)
        qs = UdiTraceEvent.objects.filter(recall_action=item, event_type="recall").select_related("device")
        if tenant:
            qs = qs.filter(tenant=tenant)
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = f"attachment; filename=recall_scope_{item.id}.csv"
        writer = csv.writer(response)
        writer.writerow(["device_id", "device_sn", "model", "event_time", "location", "operator", "note"])
        for row in qs.order_by("-event_time", "-id"):
            writer.writerow([
                row.device_id,
                row.device.sn if row.device else "",
                row.device.model if row.device else "",
                row.event_time,
                row.location,
                row.operator,
                row.note,
            ])
        return response


class UdiTraceEventViewSet(TenantScopedViewSet):
    queryset = UdiTraceEvent.objects.all().order_by("-id")
    serializer_class = UdiTraceEventSerializer

    def perform_create(self, serializer):
        role, _ = _role_from_request(self.request)
        _ensure_internal(role)
        item = self._save_with_tenant(serializer, event_time=serializer.validated_data.get("event_time") or timezone.now())
        write_audit_log(
            actor=self.request.headers.get("X-Actor", ""),
            action="create",
            target_type="UdiTraceEvent",
            target_id=item.id,
            detail=f"device={item.device_id} event={item.event_type}",
        )
