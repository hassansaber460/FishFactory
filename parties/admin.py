from django.contrib import admin, messages

from parties.forms import CustomerForm, SupplierForm
from parties.models import Customer, Supplier
from parties.services import (
    PartiesProtectedError,
    create_customer,
    create_supplier,
    delete_customer,
    delete_supplier,
    update_customer,
    update_supplier,
)


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    form = CustomerForm
    list_display = ("code", "name", "customer_type", "default_currency", "is_active")
    list_filter = ("customer_type", "is_active", "default_currency")
    search_fields = ("code", "name", "country", "phone")

    def save_model(self, request, obj, form, change):
        if change:
            saved = update_customer(obj, **form.cleaned_data)
        else:
            saved = create_customer(**form.cleaned_data)
        obj.pk = saved.pk
        obj.code = saved.code
        obj.name = saved.name

    def has_delete_permission(self, request, obj=None):
        if obj is not None and obj.sales_invoices.exists():
            return False
        return super().has_delete_permission(request, obj)

    def get_deleted_objects(self, objs, request):
        deletable_objects, model_count, perms_needed, protected = super().get_deleted_objects(
            objs, request
        )
        for customer in objs:
            if customer.sales_invoices.exists():
                protected.append(f"العميل '{customer.name}' مرتبط بفواتير بيع مسجلة.")
        return deletable_objects, model_count, perms_needed, protected

    def delete_model(self, request, obj):
        try:
            delete_customer(obj)
        except PartiesProtectedError as exc:
            self.message_user(request, str(exc), level=messages.ERROR)

    def delete_queryset(self, request, queryset):
        for customer in queryset:
            self.delete_model(request, customer)


@admin.register(Supplier)
class SupplierAdmin(admin.ModelAdmin):
    form = SupplierForm
    list_display = ("code", "name", "source_type", "phone", "is_active")
    list_filter = ("source_type", "is_active")
    search_fields = ("code", "name", "phone")

    def save_model(self, request, obj, form, change):
        if change:
            saved = update_supplier(obj, **form.cleaned_data)
        else:
            saved = create_supplier(**form.cleaned_data)
        obj.pk = saved.pk
        obj.code = saved.code
        obj.name = saved.name

    def has_delete_permission(self, request, obj=None):
        if obj is not None and obj.receiving_batches.exists():
            return False
        return super().has_delete_permission(request, obj)

    def get_deleted_objects(self, objs, request):
        deletable_objects, model_count, perms_needed, protected = super().get_deleted_objects(
            objs, request
        )
        for supplier in objs:
            if supplier.receiving_batches.exists():
                protected.append(f"المورّد '{supplier.name}' مرتبط بدفعات استلام مسجلة.")
        return deletable_objects, model_count, perms_needed, protected

    def delete_model(self, request, obj):
        try:
            delete_supplier(obj)
        except PartiesProtectedError as exc:
            self.message_user(request, str(exc), level=messages.ERROR)

    def delete_queryset(self, request, queryset):
        for supplier in queryset:
            self.delete_model(request, supplier)
