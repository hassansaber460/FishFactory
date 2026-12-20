from django.contrib import admin, messages

from catalog.forms import (
    CurrencyForm,
    ExchangeRateForm,
    FishGradeForm,
    FishSizeForm,
    FishSpeciesForm,
    ProductForm,
    SizeForm,
    StorageLocationForm,
    UnitOfMeasureForm,
)
from catalog.models import (
    Currency,
    ExchangeRate,
    FishGrade,
    FishSize,
    FishSpecies,
    Product,
    ProductPurchasePriceHistory,
    ProductSellingPriceHistory,
    Size,
    StorageLocation,
    UnitOfMeasure,
)
from catalog.services import (
    CatalogProtectedError,
    create_currency,
    create_exchange_rate,
    create_fish_size,
    create_grade,
    create_product,
    create_size,
    create_species,
    create_storage_location,
    create_unit,
    delete_currency,
    delete_fish_size,
    delete_size,
    delete_storage_location,
    delete_unit,
    update_currency,
    update_fish_size,
    update_grade,
    update_product,
    update_size,
    update_species,
    update_storage_location,
    update_unit,
)


@admin.register(Currency)
class CurrencyAdmin(admin.ModelAdmin):
    form = CurrencyForm
    list_display = ("code", "name", "symbol", "decimal_places", "is_base_currency")
    list_filter = ("is_base_currency",)
    search_fields = ("code", "name")

    def save_model(self, request, obj, form, change):
        if change:
            saved = update_currency(obj, **form.cleaned_data)
        else:
            saved = create_currency(**form.cleaned_data)
        obj.pk = saved.pk
        obj.code = saved.code

    def _is_referenced(self, obj):
        return (
            obj.exchange_rates_from.exists()
            or obj.exchange_rates_to.exists()
            or obj.customers.exists()
            or obj.sales_invoices.exists()
        )

    def has_delete_permission(self, request, obj=None):
        if obj is not None and self._is_referenced(obj):
            return False
        return super().has_delete_permission(request, obj)

    def get_deleted_objects(self, objs, request):
        deletable_objects, model_count, perms_needed, protected = super().get_deleted_objects(
            objs, request
        )
        for curr in objs:
            if self._is_referenced(curr):
                protected.append(f"العملة '{curr.code}' مرتبطة بأسعار صرف أو عملاء أو فواتير بيع.")
        return deletable_objects, model_count, perms_needed, protected

    def delete_model(self, request, obj):
        try:
            delete_currency(obj)
        except CatalogProtectedError as exc:
            self.message_user(request, str(exc), level=messages.ERROR)

    def delete_queryset(self, request, queryset):
        for curr in queryset:
            self.delete_model(request, curr)


@admin.register(ExchangeRate)
class ExchangeRateAdmin(admin.ModelAdmin):
    form = ExchangeRateForm
    list_display = ("from_currency", "to_currency", "rate", "effective_at", "source")
    list_filter = ("from_currency", "to_currency")
    search_fields = ("from_currency__code", "to_currency__code", "source")

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        saved = create_exchange_rate(**form.cleaned_data)
        obj.pk = saved.pk


@admin.register(UnitOfMeasure)
class UnitOfMeasureAdmin(admin.ModelAdmin):
    form = UnitOfMeasureForm
    list_display = ("code", "name", "symbol", "unit_type", "factor_to_base", "is_base_unit")
    list_filter = ("unit_type", "is_base_unit")
    search_fields = ("code", "name", "symbol")

    def save_model(self, request, obj, form, change):
        if change:
            saved = update_unit(obj, **form.cleaned_data)
        else:
            saved = create_unit(**form.cleaned_data)
        obj.pk = saved.pk

    def has_delete_permission(self, request, obj=None):
        if obj is not None and obj.fish_sizes.exists():
            return False
        return super().has_delete_permission(request, obj)

    def get_deleted_objects(self, objs, request):
        deletable_objects, model_count, perms_needed, protected = super().get_deleted_objects(
            objs, request
        )
        for unit in objs:
            if unit.fish_sizes.exists():
                protected.append(f"وحدة القياس '{unit.code}' مرتبطة بمقاسات أنواع السمك.")
        return deletable_objects, model_count, perms_needed, protected

    def delete_model(self, request, obj):
        try:
            delete_unit(obj)
        except CatalogProtectedError as exc:
            self.message_user(request, str(exc), level=messages.ERROR)

    def delete_queryset(self, request, queryset):
        for unit in queryset:
            self.delete_model(request, unit)


@admin.register(FishSpecies)
class FishSpeciesAdmin(admin.ModelAdmin):
    form = FishSpeciesForm
    list_display = ("code", "name_ar", "name_en", "is_active")
    list_filter = ("is_active",)
    search_fields = ("code", "name_ar", "name_en", "scientific_name")

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        if change:
            saved = update_species(obj, **form.cleaned_data)
        else:
            saved = create_species(**form.cleaned_data)
        obj.pk = saved.pk


@admin.register(Size)
class SizeAdmin(admin.ModelAdmin):
    form = SizeForm
    list_display = ("code", "name_ar", "sort_order")
    search_fields = ("code", "name_ar")

    def save_model(self, request, obj, form, change):
        if change:
            saved = update_size(obj, **form.cleaned_data)
        else:
            saved = create_size(**form.cleaned_data)
        obj.pk = saved.pk

    def has_delete_permission(self, request, obj=None):
        if obj is not None and obj.fish_sizes.exists():
            return False
        return super().has_delete_permission(request, obj)

    def get_deleted_objects(self, objs, request):
        deletable_objects, model_count, perms_needed, protected = super().get_deleted_objects(
            objs, request
        )
        for size in objs:
            if size.fish_sizes.exists():
                protected.append(f"المقاس '{size.name_ar}' مرتبط بمقاسات أنواع السمك.")
        return deletable_objects, model_count, perms_needed, protected

    def delete_model(self, request, obj):
        try:
            delete_size(obj)
        except CatalogProtectedError as exc:
            self.message_user(request, str(exc), level=messages.ERROR)

    def delete_queryset(self, request, queryset):
        for size in queryset:
            self.delete_model(request, size)


@admin.register(FishSize)
class FishSizeAdmin(admin.ModelAdmin):
    form = FishSizeForm
    list_display = ("fish_species", "size", "unit_of_measure", "min_weight", "max_weight")
    list_filter = ("fish_species", "size", "unit_of_measure")
    search_fields = ("fish_species__name_ar", "size__name_ar")

    def save_model(self, request, obj, form, change):
        if change:
            saved = update_fish_size(obj, **form.cleaned_data)
        else:
            saved = create_fish_size(**form.cleaned_data)
        obj.pk = saved.pk

    def has_delete_permission(self, request, obj=None):
        if obj is not None and obj.products.exists():
            return False
        return super().has_delete_permission(request, obj)

    def get_deleted_objects(self, objs, request):
        deletable_objects, model_count, perms_needed, protected = super().get_deleted_objects(
            objs, request
        )
        for fs in objs:
            if fs.products.exists():
                protected.append(f"مقاس نوع السمك '{fs}' مرتبط بمنتجات مسجلة.")
        return deletable_objects, model_count, perms_needed, protected

    def delete_model(self, request, obj):
        try:
            delete_fish_size(obj)
        except CatalogProtectedError as exc:
            self.message_user(request, str(exc), level=messages.ERROR)

    def delete_queryset(self, request, queryset):
        for fs in queryset:
            self.delete_model(request, fs)


@admin.register(FishGrade)
class FishGradeAdmin(admin.ModelAdmin):
    form = FishGradeForm
    list_display = ("code", "name_ar", "sort_order", "is_active")
    list_filter = ("is_active",)
    search_fields = ("code", "name_ar")

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        if change:
            saved = update_grade(obj, **form.cleaned_data)
        else:
            saved = create_grade(**form.cleaned_data)
        obj.pk = saved.pk


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    form = ProductForm
    list_display = ("code", "fish_size", "fish_grade", "net_weight_per_box", "selling_price", "purchase_price", "is_active")
    list_filter = ("is_active", "fish_grade")
    search_fields = ("code", "fish_size__fish_species__name_ar", "fish_grade__name_ar")

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        if change:
            saved = update_product(obj, **form.cleaned_data, recorded_by=request.user)
        else:
            saved = create_product(**form.cleaned_data, recorded_by=request.user)
        obj.pk = saved.pk


@admin.register(ProductSellingPriceHistory)
class ProductSellingPriceHistoryAdmin(admin.ModelAdmin):
    list_display = ("product", "price", "recorded_at", "recorded_by", "notes")
    list_filter = ("recorded_at", "product")
    search_fields = ("product__code", "product__fish_size__fish_species__name_ar", "notes")


@admin.register(ProductPurchasePriceHistory)
class ProductPurchasePriceHistoryAdmin(admin.ModelAdmin):
    list_display = ("product", "price", "recorded_at", "recorded_by", "notes")
    list_filter = ("recorded_at", "product")
    search_fields = ("product__code", "product__fish_size__fish_species__name_ar", "notes")


@admin.register(StorageLocation)
class StorageLocationAdmin(admin.ModelAdmin):
    form = StorageLocationForm
    list_display = ("code", "name", "location_type", "parent", "capacity_kg", "is_active")
    list_filter = ("location_type", "is_active")
    search_fields = ("code", "name")

    def save_model(self, request, obj, form, change):
        if change:
            saved = update_storage_location(obj, **form.cleaned_data)
        else:
            saved = create_storage_location(**form.cleaned_data)
        obj.pk = saved.pk

    def _is_referenced(self, obj):
        return (
            obj.children.exists()
            or obj.production_batches.exists()
            or obj.balances.exists()
            or obj.movements_in.exists()
            or obj.movements_out.exists()
        )

    def has_delete_permission(self, request, obj=None):
        if obj is not None and self._is_referenced(obj):
            return False
        return super().has_delete_permission(request, obj)

    def get_deleted_objects(self, objs, request):
        deletable_objects, model_count, perms_needed, protected = super().get_deleted_objects(
            objs, request
        )
        for loc in objs:
            if self._is_referenced(loc):
                protected.append(
                    f"موقع التخزين '{loc.code}' مرتبط بمواقع تابعة أو دفعات إنتاج أو أرصدة أو حركات مخزون."
                )
        return deletable_objects, model_count, perms_needed, protected

    def delete_model(self, request, obj):
        try:
            delete_storage_location(obj)
        except CatalogProtectedError as exc:
            self.message_user(request, str(exc), level=messages.ERROR)

    def delete_queryset(self, request, queryset):
        for loc in queryset:
            self.delete_model(request, loc)
