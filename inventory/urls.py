from django.urls import path

from inventory import views

app_name = "inventory"

urlpatterns = [
    path("", views.InventoryDashboardView.as_view(), name="dashboard"),
    path("cold-storage-3d/", views.ColdStorage3DView.as_view(), name="cold_storage_3d"),
    path("cold-storage-3d/state/", views.cold_storage_3d_state_api, name="cold_storage_3d_state"),
    path("cold-storage-3d/quick-receive/", views.cold_storage_3d_receive_api, name="cold_storage_3d_receive"),
    path("cold-storage-3d/quick-transfer/", views.cold_storage_3d_transfer_api, name="cold_storage_3d_transfer"),
    # ProductionBatches & Inputs
    path("batches/", views.ProductionBatchListView.as_view(), name="batch_list"),
    path("batches/create/", views.batch_create_view, name="batch_create"),
    path("batches/<int:pk>/", views.ProductionBatchDetailView.as_view(), name="batch_detail"),
    path("batches/<int:pk>/edit/", views.batch_update_view, name="batch_update"),
    path("batches/<int:pk>/complete/", views.batch_complete_view, name="batch_complete"),
    path("batches/<int:pk>/cancel/", views.batch_cancel_view, name="batch_cancel"),
    path("batches/<int:batch_pk>/inputs/add/", views.batch_input_create_view, name="batch_input_create"),
    path("batches/<int:batch_pk>/inputs/<int:pk>/edit/", views.batch_input_update_view, name="batch_input_update"),
    path("batches/<int:batch_pk>/inputs/<int:pk>/delete/", views.batch_input_delete_view, name="batch_input_delete"),
    # StockLots (Read-only + controlled status transitions)
    path("lots/", views.StockLotListView.as_view(), name="lot_list"),
    path("lots/<int:pk>/", views.StockLotDetailView.as_view(), name="lot_detail"),
    path("lots/<int:pk>/change-status/", views.lot_change_status_view, name="lot_change_status"),
    # StockBalances (Read-only)
    path("balances/", views.StockBalanceListView.as_view(), name="balance_list"),
    path("balances/<int:pk>/", views.StockBalanceDetailView.as_view(), name="balance_detail"),
    # StockMovements (Immutable ledger + TRANSFER, ADJUSTMENT, REVERSAL)
    path("movements/", views.StockMovementListView.as_view(), name="movement_list"),
    path("movements/transfer/", views.stock_transfer_view, name="transfer_create"),
    path("movements/adjust/", views.stock_adjustment_view, name="adjustment_create"),
    path("movements/sale-issue/", views.stock_sale_issue_view, name="sale_issue_create"),
    path("movements/<int:pk>/", views.StockMovementDetailView.as_view(), name="movement_detail"),
    path("movements/<int:pk>/reverse/", views.stock_reversal_view, name="movement_reverse"),
]
