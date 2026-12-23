from django.contrib.auth.signals import user_logged_in, user_login_failed
from django.dispatch import receiver

from . import audit
from .models import AuditLog


@receiver(user_logged_in)
def on_login(sender, request, user, **kwargs):
    audit.log("login", user, f"{user.username} signed in", user=user)


@receiver(user_login_failed)
def on_login_failed(sender, credentials, request=None, **kwargs):
    username = str(credentials.get("username", ""))[:60]
    entry = audit.log("login_failed", None, f"Failed sign-in for '{username}'")
    AuditLog.objects.filter(pk=entry.pk).update(object_type="login", object_id=username.lower())
