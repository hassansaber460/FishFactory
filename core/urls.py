from django.urls import path

from core.costs_views import (
    FactoryCostsDashboardView,
    factory_cost_category_create_view,
    factory_cost_create_view,
    factory_cost_delete_view,
    factory_cost_settle_view,
)
from core.views import (
    FactoryDashboardView,
    ProductsConsumptionReportView,
    ReportNotificationDetailView,
    SettingsCenterView,
    SuperuserMonitorView,
    data_exchange_view,
    export_pdf_view,
    export_report_notification_view,
    export_xlsx_view,
    service_worker_view,
)

app_name = "core"

urlpatterns = [
    path("dashboard/", FactoryDashboardView.as_view(), name="dashboard"),
    path("settings/", SettingsCenterView.as_view(), name="settings"),
    path("reports/products/", ProductsConsumptionReportView.as_view(), name="products_report"),
    path(
        "reports/notifications/<int:pk>/",
        ReportNotificationDetailView.as_view(),
        name="report_notification_detail",
    ),
    path(
        "reports/notifications/<int:pk>/export/<str:fmt>/",
        export_report_notification_view,
        name="export_report_notification",
    ),
    path("export/xlsx/<str:dataset>/", export_xlsx_view, name="export_xlsx"),
    path("export/pdf/<str:dataset>/", export_pdf_view, name="export_pdf"),
    path("data-exchange/", data_exchange_view, name="data_exchange"),
    path("costs/", FactoryCostsDashboardView.as_view(), name="factory_costs"),
    path("costs/create/", factory_cost_create_view, name="factory_cost_create"),
    path("costs/<int:pk>/settle/", factory_cost_settle_view, name="factory_cost_settle"),
    path("costs/<int:pk>/delete/", factory_cost_delete_view, name="factory_cost_delete"),
    path("costs/categories/create/", factory_cost_category_create_view, name="factory_cost_category_create"),
    path("monitoring/", SuperuserMonitorView.as_view(), name="superuser_monitor"),
    path("sw.js", service_worker_view, name="service_worker"),
]
