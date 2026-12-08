from functools import wraps

from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django import forms


class AppAuthenticationForm(AuthenticationForm):
    """Arabic authentication form for the two approved manager accounts."""

    username = forms.CharField(
        label="اسم المستخدم",
        max_length=150,
        widget=forms.TextInput(
            attrs={"autofocus": True, "class": "form-control", "placeholder": "أدخل اسم المستخدم"}
        ),
    )
    password = forms.CharField(
        label="كلمة المرور",
        strip=False,
        widget=forms.PasswordInput(
            attrs={"autocomplete": "current-password", "class": "form-control", "placeholder": "أدخل كلمة المرور"}
        ),
    )

    error_messages = {
        "invalid_login": "اسم المستخدم أو كلمة المرور غير صحيحة.",
        "inactive": "هذا الحساب غير نشط.",
    }


class ManagerRequiredMixin(LoginRequiredMixin):
    """Require an authenticated, active manager account (AppUser)."""

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if not getattr(request.user, "is_active", False):
            raise PermissionDenied("الحساب غير نشط.")
        return super().dispatch(request, *args, **kwargs)


def manager_required(view_func):
    """Decorator requiring an authenticated, active manager account."""

    @login_required
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not getattr(request.user, "is_active", False):
            raise PermissionDenied("الحساب غير نشط.")
        return view_func(request, *args, **kwargs)

    return _wrapped
