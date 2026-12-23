from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied


class RoleRequiredMixin(LoginRequiredMixin):
    """Allow only users whose role is in ``roles`` (superusers count as admins)."""
    roles: tuple[str, ...] = ()

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        role = "admin" if request.user.is_superuser else request.user.role
        if role not in self.roles:
            raise PermissionDenied("Your role cannot open this page.")
        return super().dispatch(request, *args, **kwargs)


class AdminRequired(RoleRequiredMixin):
    roles = ("admin",)


class InstructorRequired(RoleRequiredMixin):
    roles = ("instructor",)


class StudentRequired(RoleRequiredMixin):
    roles = ("student",)
