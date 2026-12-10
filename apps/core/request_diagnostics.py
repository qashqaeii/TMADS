"""Minimal HTTP diagnostics without request contents or query strings."""
import logging
import time

logger = logging.getLogger("gramads.diagnostics")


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
        return response
