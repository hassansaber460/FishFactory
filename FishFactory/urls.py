from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path
from django.views.generic import RedirectView

from core.auth import AppAuthenticationForm
from core.views import healthz_view

urlpatterns = [
    path("healthz/", healthz_view, name="healthz"),
    path("", RedirectView.as_view(pattern_name="core:dashboard", permanent=False), name="home"),
    path("", include("core.urls")),
    path("admin/", admin.site.urls),
    path(
        "accounts/login/",
        auth_views.LoginView.as_view(
            template_name="registration/login.html",
            authentication_form=AppAuthenticationForm,
            redirect_authenticated_user=True,
        ),
        name="login",
    ),
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("accounts/", include("accounts.urls")),
    path("catalog/", include("catalog.urls")),
    path("parties/", include("parties.urls")),
    path("receiving/", include("receiving.urls")),
    path("inventory/", include("inventory.urls")),
    path("sales/", include("sales.urls")),
    path("hr/", include("hr.urls")),
    path("assistant/", include("assistant.urls")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
