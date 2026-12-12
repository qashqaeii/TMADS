"""Minimal HTTP diagnostics without request contents or query strings."""
import logging
import random
import re
import time

from django.conf import settings

logger = logging.getLogger("gramads.diagnostics")
performance = logging.getLogger("gramads.performance")
ROUTE = re.compile(r"^[a-zA-Z0-9_:-]{1,100}$")


class RequestDiagnosticsMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        start = time.monotonic()
        response = self.get_response(request)
        elapsed = round((time.monotonic() - start) * 1000)
        if response.status_code >= 500 or elapsed >= 2000:
            logger.log(logging.ERROR if response.status_code >= 500 else logging.WARNING,
                       "request diagnostic", extra={
                           "event": "http_error" if response.status_code >= 500 else "slow_request",
                           "method": request.method,
                           "route": getattr(getattr(request, "resolver_match", None), "view_name", None),
                           "status_code": response.status_code, "duration_ms": elapsed,
                       })
        # Uniform 1-in-10 sampling of successful named GET routes. No path,
        # query, identifiers, user data, headers or database instrumentation.
        route = getattr(getattr(request, "resolver_match", None), "view_name", None)
        if (getattr(settings, "GRAMADS_HTTP_SAMPLING_ENABLED", True)
                and request.method == "GET" and 200 <= response.status_code < 300
                and isinstance(route, str) and ROUTE.fullmatch(route)
                and random.randrange(10) == 0):
            performance.info("sample", extra={"event": "http_sample", "route": route,
                "method": "GET", "status_code": response.status_code, "duration_ms": elapsed})
        return response
