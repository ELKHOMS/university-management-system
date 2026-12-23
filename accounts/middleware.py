from django.conf import settings

from . import audit


class AuditRequestMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        ip = request.META.get("REMOTE_ADDR")
        if getattr(settings, "TRUST_X_FORWARDED_FOR", False):  # only behind a proxy you control
            ip = request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[0].strip() or ip
        audit.set_request(getattr(request, "user", None), ip)
        try:
            return self.get_response(request)
        finally:
            audit.set_request(None, None)
