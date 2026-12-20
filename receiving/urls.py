from django.urls import path

from receiving import views

app_name = "receiving"

urlpatterns = [
    path("", views.ReceivingDashboardView.as_view(), name="dashboard"),
    # ReceivingBatch
    path("batches/", views.ReceivingBatchListView.as_view(), name="batch_list"),
    path("batches/create/", views.receiving_batch_create_view, name="batch_create"),
    path("batches/<int:pk>/", views.ReceivingBatchDetailView.as_view(), name="batch_detail"),
    path("batches/<int:pk>/edit/", views.receiving_batch_update_view, name="batch_update"),
    path("batches/<int:pk>/delete/", views.receiving_batch_delete_view, name="batch_delete"),
    path("batches/<int:pk>/complete/", views.receiving_batch_complete_view, name="batch_complete"),
    path(
        "batches/<int:batch_pk>/inspections/create/",
        views.quality_inspection_create_view,
        name="batch_inspection_create",
    ),
    # QualityInspection
    path("inspections/", views.QualityInspectionListView.as_view(), name="inspection_list"),
    path("inspections/create/", views.quality_inspection_create_view, name="inspection_create"),
    path("inspections/<int:pk>/", views.QualityInspectionDetailView.as_view(), name="inspection_detail"),
    path("inspections/<int:pk>/edit/", views.quality_inspection_update_view, name="inspection_update"),
    path("inspections/<int:pk>/delete/", views.quality_inspection_delete_view, name="inspection_delete"),
    path(
        "inspections/<int:inspection_pk>/items/add/",
        views.inspection_item_create_view,
        name="inspection_item_create",
    ),
    # QualityInspectionItem
    path("items/", views.QualityInspectionItemListView.as_view(), name="item_list"),
    path("items/create/", views.inspection_item_create_view, name="item_create"),
    path("items/<int:pk>/", views.QualityInspectionItemDetailView.as_view(), name="item_detail"),
    path("items/<int:pk>/edit/", views.inspection_item_update_view, name="item_update"),
    path("items/<int:pk>/delete/", views.inspection_item_delete_view, name="item_delete"),
    path("invoices/<int:pk>/print/", views.ReceivingInvoicePrintView.as_view(), name="invoice_print"),
]
