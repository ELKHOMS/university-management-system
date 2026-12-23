"""Audit trail. The middleware remembers who is making the current request, so
model signals and services can record the user and IP without passing them around."""
from __future__ import annotations

from contextvars import ContextVar

from .models import AuditLog

_current: ContextVar[tuple] = ContextVar("audit_request", default=(None, None))


def set_request(user, ip) -> None:
    _current.set((user, ip))


def log(action: str, obj=None, detail: str = "", user=None) -> AuditLog:
    req_user, ip = _current.get()
    user = user or req_user
    if user is not None and not getattr(user, "is_authenticated", False):
        user = None
    return AuditLog.objects.create(
        user=user, action=action, ip_address=ip,
        object_type=obj.__class__.__name__ if obj is not None else "",
        object_id=str(getattr(obj, "pk", "") or "") if obj is not None else "",
        detail=(detail or (str(obj) if obj is not None else ""))[:400])
