"""Custom throttling classes for rate limiting."""

import time

from rest_framework.throttling import SimpleRateThrottle


class LoginRateThrottle(SimpleRateThrottle):
    """Limits login attempts per IP to prevent brute-force attacks."""
    scope = "login"

    def get_cache_key(self, request, view):
        ident = self.get_ident(request)
        return self.cache_format % {"scope": self.scope, "ident": ident}


class PublicEndpointThrottle(SimpleRateThrottle):
    """Limits public (unauthenticated) endpoint calls per IP."""
    scope = "public"

    def get_cache_key(self, request, view):
        ident = self.get_ident(request)
        return self.cache_format % {"scope": self.scope, "ident": ident}
