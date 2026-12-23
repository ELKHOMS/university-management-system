"""Browser demo only: one-click sign-in as one of the synthetic demo accounts.

The static demo has no server, so visitors cannot be handed a session. This adds
/demo-login/<role>/ (admin, instructor or student) to the running app; it signs the
browser session in as that seed_demo account and opens the dashboard. Only the
browser demo's boot code imports this module; the real deployment never does.
"""
from django.contrib.auth import get_user_model, login
from django.http import Http404
from django.shortcuts import redirect
from django.urls import path

from config import urls

ACCOUNTS = {"admin": "admin", "instructor": "dr.hassan", "student": "s2023001"}


def demo_login(request, role):
    username = ACCOUNTS.get(role)
    user = get_user_model().objects.filter(username=username).first() if username else None
    if user is None:
        raise Http404("Unknown demo account")
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    return redirect("dashboard")


urls.urlpatterns.insert(0, path("demo-login/<str:role>/", demo_login, name="demo_login"))
