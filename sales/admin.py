from django import forms
from django.contrib import admin, messages
from django.core.exceptions import ValidationError

from core.db import run_in_immediate_tx
from inventory.models import StockMovement
from sales.forms import DeliveryTermForm, ExpenseTypeForm, SalesInvoiceForm
from sales.models import (
    DeliveryTerm,
    ExpenseType,
    InvoiceStatus,
    SalesAdditionalExpense,
    SalesInvoice,
    SalesInvoiceItem,
)
from sales.services import (
    SalesProtectedError,
    SalesValidationError,
    add_invoice_expense,
    add_invoice_item,
    create_delivery_term,
    create_expense_type,
    create_sales_invoice,
    delete_delivery_term,
    delete_expense_type,
    delete_sales_invoice,
    remove_invoice_expense,
    remove_invoice_item,
    update_delivery_term,
    update_expense_type,
    update_invoice_expense,
    update_invoice_item,
    update_sales_invoice,
)
from sales.services.sales_service import (
    _parse_decimal,
    _validate_and_normalize_exchange_rate,
    _validate_invoice_dates,
    _validate_item_values,
)


class SalesInvoiceAdminForm(SalesInvoiceForm):
    def clean(self):
        cleaned = super().clean()
        if self.errors:
            return cleaned

        if self.instance.pk:
            current = SalesInvoice.objects.select_related("currency").get(pk=self.instance.pk)
            if current.status != InvoiceStatus.DRAFT:
                raise ValidationError("لا يمكن تعديل فاتورة بيع معتمدة أو ملغاة.")
        else:
            customer = cleaned.get("customer")
            if customer is not None and not customer.is_active:
                self.add_error("customer", "العميل المحدد غير نشط.")

        invoice_date = cleaned.get("invoice_date")
        due_date = cleaned.get("due_date")
        currency = cleaned.get("currency")
        exchange_rate = cleaned.get("exchange_rate")
        try:
            if invoice_date is not None:
                _validate_invoice_dates(invoice_date=invoice_date, due_date=due_date)
            if currency is not None and invoice_date is not None:
                if self.instance.pk:
                    currency_changed = self.instance.currency_id != currency.pk
                    date_changed = self.instance.invoice_date != invoice_date
                    rate_unchanged = exchange_rate is not None and exchange_rate == self.instance.exchange_rate
                    eff = None if ((currency_changed or date_changed) and rate_unchanged) else exchange_rate
                else:
                    eff = exchange_rate
                _validate_and_normalize_exchange_rate(currency, eff, invoice_date=invoice_date)
        except SalesValidationError as exc:
            self.add_error(exc.field, exc.message)
        return cleaned


class SalesInvoiceItemAdminForm(forms.ModelForm):
    class Meta:
        model = SalesInvoiceItem
        fields = [
            "sales_invoice",
            "product",
            "stock_lot",
            "storage_location",
            "quantity",
            "unit_price",
            "discount_amount",
        ]

    def clean(self):
        cleaned = super().clean()
        if self.errors:
            return cleaned
        invoice = cleaned.get("sales_invoice")
        product = cleaned.get("product")
        stock_lot = cleaned.get("stock_lot")
        storage_location = cleaned.get("storage_location")
        quantity = cleaned.get("quantity")
        unit_price = cleaned.get("unit_price")
        discount_amount = cleaned.get("discount_amount")

        if self.instance.pk:
            orig = SalesInvoiceItem.objects.select_related("sales_invoice").get(pk=self.instance.pk)
            if orig.sales_invoice.status != InvoiceStatus.DRAFT:
                raise ValidationError("لا يمكن تعديل بنود فاتورة بيع معتمدة أو ملغاة.")
            if invoice and invoice.pk != orig.sales_invoice_id:
                self.add_error("sales_invoice", "لا يمكن نقل البند إلى فاتورة أخرى.")
        if invoice is not None and invoice.status != InvoiceStatus.DRAFT:
            self.add_error("sales_invoice", "لا يمكن إضافة أو تعديل بنود إلا لفاتورة في حالة مسودة (DRAFT).")
            return cleaned

        if product is not None:
            if not product.is_active and (not self.instance.pk or product.pk != self.instance.product_id):
                self.add_error("product", "المنتج المحدد غير نشط.")
            if invoice is not None:
                dup_qs = SalesInvoiceItem.objects.filter(sales_invoice=invoice, product=product)
                if self.instance.pk:
                    dup_qs = dup_qs.exclude(pk=self.instance.pk)
                if dup_qs.exists():
                    self.add_error("product", "هذا المنتج مضاف بالفعل في الفاتورة.")

        if invoice is not None and product is not None and quantity is not None and unit_price is not None and discount_amount is not None:
            try:
                _validate_item_values(
                    invoice=invoice,
                    product=product,
                    quantity=quantity,
                    unit_price=unit_price,
                    discount_amount=discount_amount,
                    stock_lot=stock_lot,
                    storage_location=storage_location,
                    exclude_item_pk=self.instance.pk if self.instance.pk else None,
                )
            except SalesValidationError as exc:
                self.add_error(exc.field, exc.message)
        return cleaned


class SalesAdditionalExpenseAdminForm(forms.ModelForm):
    class Meta:
        model = SalesAdditionalExpense
        fields = ["sales_invoice", "expense_type", "quantity", "unit_price", "notes"]

    def clean(self):
        cleaned = super().clean()
        if self.errors:
            return cleaned
        invoice = cleaned.get("sales_invoice")
        expense_type = cleaned.get("expense_type")
        quantity = cleaned.get("quantity")
        unit_price = cleaned.get("unit_price")

        if self.instance.pk:
            orig = SalesAdditionalExpense.objects.select_related("sales_invoice").get(pk=self.instance.pk)
            if orig.sales_invoice.status != InvoiceStatus.DRAFT:
                raise ValidationError("لا يمكن تعديل مصروفات فاتورة بيع معتمدة أو ملغاة.")
            if invoice and invoice.pk != orig.sales_invoice_id:
                self.add_error("sales_invoice", "لا يمكن نقل المصروف إلى فاتورة أخرى.")
        if invoice is not None and invoice.status != InvoiceStatus.DRAFT:
            self.add_error("sales_invoice", "لا يمكن إضافة أو تعديل مصروفات إلا لفاتورة في حالة مسودة (DRAFT).")
            return cleaned

        if expense_type is not None and not expense_type.is_active:
            if not self.instance.pk or expense_type.pk != self.instance.expense_type_id:
                self.add_error("expense_type", "نوع المصروف المحدد غير نشط.")

        try:
            if quantity is not None:
                _parse_decimal(quantity, "quantity", "الكمية", max_decimals=3, allow_zero=False)
            if unit_price is not None:
                _parse_decimal(unit_price, "unit_price", "سعر الوحدة", max_decimals=4, allow_zero=True)
        except SalesValidationError as exc:
            self.add_error(exc.field, exc.message)
        return cleaned


@admin.register(ExpenseType)
class ExpenseTypeAdmin(admin.ModelAdmin):
    form = ExpenseTypeForm
    list_display = ("code", "name_ar", "is_active")
    list_filter = ("is_active",)
    search_fields = ("code", "name_ar")

    def save_model(self, request, obj, form, change):
        if change:
            saved = update_expense_type(obj, **form.cleaned_data)
        else:
            saved = create_expense_type(**form.cleaned_data)
        obj.pk = saved.pk

    def has_delete_permission(self, request, obj=None):
        if obj is not None and obj.additional_expenses.exists():
            return False
        return super().has_delete_permission(request, obj)

    def get_deleted_objects(self, objs, request):
        deletable_objects, model_count, perms_needed, protected = super().get_deleted_objects(
            objs, request
        )
        for exp in objs:
            if exp.additional_expenses.exists():
                protected.append(f"نوع المصروف '{exp.name_ar}' مرتبط بمصروفات فواتير مسجلة.")
        return deletable_objects, model_count, perms_needed, protected

    def delete_model(self, request, obj):
        try:
            delete_expense_type(obj)
        except SalesProtectedError as exc:
            self.message_user(request, str(exc), level=messages.ERROR)

    def delete_queryset(self, request, queryset):
        for exp in queryset:
            self.delete_model(request, exp)


@admin.register(DeliveryTerm)
class DeliveryTermAdmin(admin.ModelAdmin):
    form = DeliveryTermForm
    list_display = ("code", "name_ar", "sort_order", "is_active")
    list_filter = ("is_active",)
    search_fields = ("code", "name_ar")

    def save_model(self, request, obj, form, change):
        if change:
            saved = update_delivery_term(obj, **form.cleaned_data)
        else:
            saved = create_delivery_term(**form.cleaned_data)
        obj.pk = saved.pk

    def delete_model(self, request, obj):
        try:
            delete_delivery_term(obj)
        except SalesProtectedError as exc:
            self.message_user(request, str(exc), level=messages.ERROR)


@admin.register(SalesInvoice)
class SalesInvoiceAdmin(admin.ModelAdmin):
    form = SalesInvoiceAdminForm
    list_display = (
        "invoice_number",
        "customer",
        "sale_type",
        "payment_type",
        "currency",
        "total_amount",
        "paid_amount",
        "status",
        "invoice_date",
    )
    list_filter = ("status", "payment_type", "sale_type", "currency")
    search_fields = ("invoice_number", "customer__name", "customer__code", "container_number")
    readonly_fields = (
        "status",
        "subtotal_amount",
        "additional_expense_total",
        "total_amount",
        "approved_by",
        "approved_at",
        "created_by",
        "created_at",
        "updated_at",
    )

    def has_change_permission(self, request, obj=None):
        if obj is not None and obj.status != InvoiceStatus.DRAFT:
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        if obj is not None and obj.status != InvoiceStatus.DRAFT:
            return False
        return super().has_delete_permission(request, obj)

    def get_deleted_objects(self, objs, request):
        deletable_objects, model_count, perms_needed, protected = super().get_deleted_objects(
            objs, request
        )
        for inv in objs:
            if inv.status != InvoiceStatus.DRAFT or StockMovement.objects.filter(
                sales_invoice_item__sales_invoice_id=inv.pk
            ).exists():
                protected.append(
                    f"الفاتورة '{inv.invoice_number}' معتمدة أو ملغاة أو مرتبطة بحركات مخزون."
                )
        return deletable_objects, model_count, perms_needed, protected

    def save_model(self, request, obj, form, change):
        if change:
            saved = update_sales_invoice(obj, **form.cleaned_data)
        else:
            saved = create_sales_invoice(**form.cleaned_data, created_by=request.user)
        obj.pk = saved.pk
        obj.status = saved.status
        obj.exchange_rate = saved.exchange_rate
        obj.subtotal_amount = saved.subtotal_amount
        obj.additional_expense_total = saved.additional_expense_total
        obj.total_amount = saved.total_amount
        obj.payment_type = saved.payment_type
        obj.paid_amount = saved.paid_amount

    def delete_model(self, request, obj):
        try:
            delete_sales_invoice(obj)
        except SalesProtectedError as exc:
            self.message_user(request, str(exc), level=messages.ERROR)

    def delete_queryset(self, request, queryset):
        def _tx():
            for inv in queryset:
                if inv.status != InvoiceStatus.DRAFT or StockMovement.objects.filter(
                    sales_invoice_item__sales_invoice_id=inv.pk
                ).exists():
                    raise SalesProtectedError(
                        f"لا يمكن حذف الفاتورة {inv.invoice_number} لأنها معتمدة أو ملغاة أو مرتبطة بحركات مخزون."
                    )
                delete_sales_invoice(inv)

        try:
            run_in_immediate_tx(_tx)
        except SalesProtectedError as exc:
            self.message_user(request, str(exc), level=messages.ERROR)


@admin.register(SalesInvoiceItem)
class SalesInvoiceItemAdmin(admin.ModelAdmin):
    form = SalesInvoiceItemAdminForm
    list_display = (
        "sales_invoice",
        "product",
        "stock_lot",
        "storage_location",
        "quantity",
        "unit_price",
        "discount_amount",
        "line_total",
    )
    list_filter = ("sales_invoice__status",)
    search_fields = ("sales_invoice__invoice_number", "product__code")
    readonly_fields = ("line_total", "created_by", "created_at", "updated_at")

    def has_change_permission(self, request, obj=None):
        if obj is not None and obj.sales_invoice.status != InvoiceStatus.DRAFT:
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        if obj is not None and obj.sales_invoice.status != InvoiceStatus.DRAFT:
            return False
        return super().has_delete_permission(request, obj)

    def get_deleted_objects(self, objs, request):
        deletable_objects, model_count, perms_needed, protected = super().get_deleted_objects(
            objs, request
        )
        for item in objs:
            if item.sales_invoice.status != InvoiceStatus.DRAFT:
                protected.append(
                    f"بند الفاتورة '{item.sales_invoice.invoice_number}' لا يمكن حذفه لأن الفاتورة ليست مسودة."
                )
        return deletable_objects, model_count, perms_needed, protected

    def save_model(self, request, obj, form, change):
        data = form.cleaned_data
        if change:
            saved = update_invoice_item(
                obj,
                product=data["product"],
                quantity=data["quantity"],
                unit_price=data["unit_price"],
                discount_amount=data["discount_amount"],
                stock_lot=data.get("stock_lot"),
                storage_location=data.get("storage_location"),
            )
        else:
            saved = add_invoice_item(
                data["sales_invoice"],
                product=data["product"],
                quantity=data["quantity"],
                unit_price=data["unit_price"],
                discount_amount=data["discount_amount"],
                stock_lot=data.get("stock_lot"),
                storage_location=data.get("storage_location"),
                created_by=request.user,
            )
        obj.pk = saved.pk
        obj.line_total = saved.line_total

    def delete_model(self, request, obj):
        try:
            remove_invoice_item(obj)
        except SalesProtectedError as exc:
            self.message_user(request, str(exc), level=messages.ERROR)

    def delete_queryset(self, request, queryset):
        def _tx():
            for item in queryset.select_related("sales_invoice"):
                remove_invoice_item(item)

        try:
            run_in_immediate_tx(_tx)
        except SalesProtectedError as exc:
            self.message_user(request, str(exc), level=messages.ERROR)


@admin.register(SalesAdditionalExpense)
class SalesAdditionalExpenseAdmin(admin.ModelAdmin):
    form = SalesAdditionalExpenseAdminForm
    list_display = ("sales_invoice", "expense_type", "quantity", "unit_price", "line_total")
    list_filter = ("sales_invoice__status", "expense_type")
    search_fields = ("sales_invoice__invoice_number", "expense_type__name_ar", "expense_type__code")
    readonly_fields = ("line_total", "created_by", "created_at", "updated_at")

    def has_change_permission(self, request, obj=None):
        if obj is not None and obj.sales_invoice.status != InvoiceStatus.DRAFT:
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        if obj is not None and obj.sales_invoice.status != InvoiceStatus.DRAFT:
            return False
        return super().has_delete_permission(request, obj)

    def get_deleted_objects(self, objs, request):
        deletable_objects, model_count, perms_needed, protected = super().get_deleted_objects(
            objs, request
        )
        for exp in objs:
            if exp.sales_invoice.status != InvoiceStatus.DRAFT:
                protected.append(
                    f"مصروف الفاتورة '{exp.sales_invoice.invoice_number}' لا يمكن حذفه لأن الفاتورة ليست مسودة."
                )
        return deletable_objects, model_count, perms_needed, protected

    def save_model(self, request, obj, form, change):
        data = form.cleaned_data
        if change:
            saved = update_invoice_expense(
                obj,
                expense_type=data["expense_type"],
                quantity=data["quantity"],
                unit_price=data["unit_price"],
                notes=data.get("notes"),
            )
        else:
            saved = add_invoice_expense(
                data["sales_invoice"],
                expense_type=data["expense_type"],
                quantity=data["quantity"],
                unit_price=data["unit_price"],
                notes=data.get("notes"),
                created_by=request.user,
            )
        obj.pk = saved.pk
        obj.line_total = saved.line_total

    def delete_model(self, request, obj):
        try:
            remove_invoice_expense(obj)
        except SalesProtectedError as exc:
            self.message_user(request, str(exc), level=messages.ERROR)

    def delete_queryset(self, request, queryset):
        def _tx():
            for exp in queryset.select_related("sales_invoice"):
                remove_invoice_expense(exp)

        try:
            run_in_immediate_tx(_tx)
        except SalesProtectedError as exc:
            self.message_user(request, str(exc), level=messages.ERROR)
