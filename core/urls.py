from django.urls import path

from core.views import FactoryDashboardView, SettingsCenterView

app_name = "core"

urlpatterns = [
    path("", FactoryDashboardView.as_view(), name="dashboard"),
    path("settings/", SettingsCenterView.as_view(), name="settings"),
]
