from datetime import timedelta

from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.utils import timezone

from .models import AuditLog

MAX_FAILURES = 5
LOCK_MINUTES = 15


def recent_failures(username: str) -> int:
    since = timezone.now() - timedelta(minutes=LOCK_MINUTES)
    return AuditLog.objects.filter(action="login_failed", object_type="login", object_id=username.lower()[:60],
                                   created_at__gte=since).count()


class LoginForm(AuthenticationForm):
    """Sign-in form that refuses an account after 5 failed attempts in 15 minutes."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for f in self.fields.values():
            f.widget.attrs["class"] = "form-control"

    def clean(self):
        username = self.data.get("username", "")
        if username and recent_failures(username) >= MAX_FAILURES:
            raise forms.ValidationError(
                f"Too many failed attempts for this account. Try again in {LOCK_MINUTES} minutes.", code="locked")
        return super().clean()
