from django.urls import path

from parties import views

app_name = "parties"

urlpatterns = [
    path("customers/", views.CustomerListView.as_view(), name="customer_list"),
    path("customers/create/", views.customer_create_view, name="customer_create"),
    path("customers/<int:pk>/", views.CustomerDetailView.as_view(), name="customer_detail"),
    path("customers/<int:pk>/edit/", views.customer_update_view, name="customer_update"),
    path("customers/<int:pk>/toggle-active/", views.customer_toggle_active_view, name="customer_toggle_active"),
    path("customers/<int:pk>/delete/", views.customer_delete_view, name="customer_delete"),
    path("suppliers/", views.SupplierListView.as_view(), name="supplier_list"),
    path("suppliers/create/", views.supplier_create_view, name="supplier_create"),
    path("suppliers/<int:pk>/", views.SupplierDetailView.as_view(), name="supplier_detail"),
    path("suppliers/<int:pk>/edit/", views.supplier_update_view, name="supplier_update"),
    path("suppliers/<int:pk>/toggle-active/", views.supplier_toggle_active_view, name="supplier_toggle_active"),
    path("suppliers/<int:pk>/delete/", views.supplier_delete_view, name="supplier_delete"),
]
