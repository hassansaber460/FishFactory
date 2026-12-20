from django.contrib import admin

from inventory.models import (
    ProductionBatch,
    ProductionBatchInput,
    StockBalance,
    StockLot,
    StockLotBox,
    StockMovement,
)


@admin.register(ProductionBatch)
class ProductionBatchAdmin(admin.ModelAdmin):
    list_display = (
        "batch_code",
        "freezing_location",
        "status",
        "started_at",
        "expected_freezing_ended_at",
        "ended_at",
        "waste_quantity",
    )
    list_filter = ("status", "freezing_location")
    search_fields = ("batch_code",)
    readonly_fields = ("created_at", "updated_at", "created_by")


@admin.register(ProductionBatchInput)
class ProductionBatchInputAdmin(admin.ModelAdmin):
    list_display = ("production_batch", "quality_inspection_item", "quantity_used")
    search_fields = ("production_batch__batch_code",)


class StockLotBoxInline(admin.TabularInline):
    model = StockLotBox
    extra = 0
    readonly_fields = ("box_number", "weight_kg", "is_separate", "notes")

    def has_add_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(StockLot)
class StockLotAdmin(admin.ModelAdmin):
    list_display = (
        "lot_code",
        "product",
        "production_batch",
        "box_count",
        "quantity_produced",
        "freezing_started_at",
        "expected_freezing_ended_at",
        "freezing_ended_at",
        "expiry_date",
        "status",
    )
    list_filter = ("status", "product")
    search_fields = ("lot_code", "product__code", "production_batch__batch_code")
    inlines = [StockLotBoxInline]


@admin.register(StockLotBox)
class StockLotBoxAdmin(admin.ModelAdmin):
    list_display = ("stock_lot", "box_number", "weight_kg", "is_separate", "notes")
    list_filter = ("is_separate",)
    search_fields = ("stock_lot__lot_code", "notes")


@admin.register(StockBalance)
class StockBalanceAdmin(admin.ModelAdmin):
    list_display = ("stock_lot", "storage_location", "quantity_on_hand", "updated_at")
    list_filter = ("storage_location",)
    search_fields = ("stock_lot__lot_code", "storage_location__code")


@admin.register(StockMovement)
class StockMovementAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "movement_type",
        "stock_lot",
        "from_location",
        "to_location",
        "quantity",
        "occurred_at",
        "performed_by",
    )
    list_filter = ("movement_type",)
    search_fields = ("stock_lot__lot_code",)

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
