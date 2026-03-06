from django.http import JsonResponse

from .models import Tenant


class TenantMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        slug = (
            request.headers.get("X-Tenant-Slug")
            or request.META.get("HTTP_X_TENANT_SLUG")
            or "default"
        ).strip()
        if not slug:
            slug = "default"
        try:
            tenant = Tenant.objects.get(slug=slug, active=True)
        except Tenant.DoesNotExist:
            if slug == "default":
                tenant, _ = Tenant.objects.get_or_create(
                    slug="default",
                    defaults={
                        "name": "Default Tenant",
                        "country": "China",
                        "active": True,
                    },
                )
            else:
                return JsonResponse(
                    {"error": f"tenant '{slug}' not found or inactive"},
                    status=400,
                )
        request.tenant = tenant
        return self.get_response(request)
