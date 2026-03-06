from rest_framework.permissions import BasePermission, SAFE_METHODS


def _role_from_request(request):
    """Extract role and agent_id strictly from authenticated UserProfile.

    Never trust client-supplied headers for authorization decisions.
    """
    if request.user and request.user.is_authenticated:
        profile = getattr(request.user, "userprofile", None)
        if profile:
            role = profile.role
            agent_id = profile.agent_id
            # Agent-side engineer/cs users are represented as agent-scoped accounts.
            if agent_id and role in {"agent", "engineer", "cs"}:
                return "agent", agent_id
            return role, agent_id
    return None, None


class RoleRequiredPermission(BasePermission):
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated)


class IsAgentScoped(BasePermission):
    def has_permission(self, request, view):
        role, _ = _role_from_request(request)
        return role != "agent" or request.method in SAFE_METHODS
