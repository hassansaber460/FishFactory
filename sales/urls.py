from django.urls import path

from sales import views

app_name = "sales"

urlpatterns = [
    path("", views.SalesDashboardView.as_view(), name="dashboard"),
    # ExpenseType
    path("expense-types/", views.ExpenseTypeListView.as_view(), name="expense_type_list"),
    path("expense-types/create/", views.expense_type_create_view, name="expense_type_create"),
    path("expense-types/<int:pk>/", views.ExpenseTypeDetailView.as_view(), name="expense_type_detail"),
    path("expense-types/<int:pk>/edit/", views.expense_type_update_view, name="expense_type_update"),
    path(
        "expense-types/<int:pk>/toggle-active/",
        views.expense_type_toggle_active_view,
        name="expense_type_toggle_active",
    ),
    path("expense-types/<int:pk>/delete/", views.expense_type_delete_view, name="expense_type_delete"),
    # DeliveryTerm
    path("delivery-terms/", views.DeliveryTermListView.as_view(), name="delivery_term_list"),
    path("delivery-terms/create/", views.delivery_term_create_view, name="delivery_term_create"),
    path("delivery-terms/<int:pk>/edit/", views.delivery_term_update_view, name="delivery_term_update"),
    path(
        "delivery-terms/<int:pk>/toggle-active/",
        views.delivery_term_toggle_active_view,
        name="delivery_term_toggle_active",
    ),
    path("delivery-terms/<int:pk>/delete/", views.delivery_term_delete_view, name="delivery_term_delete"),
    # SalesInvoice
    path("invoices/", views.SalesInvoiceListView.as_view(), name="invoice_list"),
    path("invoices/create/", views.invoice_create_view, name="invoice_create"),
    path("invoices/<int:pk>/", views.SalesInvoiceDetailView.as_view(), name="invoice_detail"),
    path("invoices/<int:pk>/print/", views.invoice_print_view, name="invoice_print"),
    path("invoices/<int:pk>/edit/", views.invoice_update_view, name="invoice_update"),
    path("invoices/<int:pk>/delete/", views.invoice_delete_view, name="invoice_delete"),
    path("invoices/<int:pk>/approve/", views.invoice_approve_view, name="invoice_approve"),
    path("invoices/<int:pk>/cancel/", views.invoice_cancel_view, name="invoice_cancel"),
    path("invoices/<int:pk>/payment/", views.invoice_payment_update_view, name="invoice_payment_update"),
    # SalesInvoiceItem
    path("invoices/<int:invoice_pk>/items/add/", views.invoice_item_create_view, name="invoice_item_create"),
    path("invoices/<int:invoice_pk>/items/<int:pk>/edit/", views.invoice_item_update_view, name="invoice_item_update"),
    path("invoices/<int:invoice_pk>/items/<int:pk>/delete/", views.invoice_item_delete_view, name="invoice_item_delete"),
    path(
        "invoices/<int:invoice_pk>/items/<int:item_pk>/dispatch/",
        views.invoice_item_dispatch_view,
        name="invoice_item_dispatch",
    ),
    # SalesAdditionalExpense
    path(
        "invoices/<int:invoice_pk>/expenses/add/",
        views.invoice_expense_create_view,
        name="invoice_expense_create",
    ),
    path(
        "invoices/<int:invoice_pk>/expenses/<int:pk>/edit/",
        views.invoice_expense_update_view,
        name="invoice_expense_update",
    ),
    path(
        "invoices/<int:invoice_pk>/expenses/<int:pk>/delete/",
        views.invoice_expense_delete_view,
        name="invoice_expense_delete",
    ),
]
