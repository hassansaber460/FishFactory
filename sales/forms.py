from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Q

from catalog.forms import ArabicModelFormMixin
from catalog.models import Currency, Product, StorageLocation
from inventory.models import StockBalance, StockLot, StockLotStatus
from inventory.services.posting_service import BALANCE_LOCATION_TYPES
from parties.models import Customer
from sales.models import (
    DeliveryTerm,
    ExpenseType,
    PaymentType,
    SalesAdditionalExpense,
    SalesInvoice,
    SalesInvoiceItem,
)

DATETIME_INPUT_FORMATS = ["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"]


class CustomerChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.name} ({obj.code} - {obj.get_customer_type_display()})"


class ProductChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return (
            f"{obj.code} - {obj.fish_size.fish_species.name_ar} "
            f"({obj.fish_size.size.name_ar} / {obj.fish_grade.name_ar}) "
            f"[{obj.net_weight_per_box} كجم/صندوق]"
        )


class StockLotChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        expiry = obj.expiry_date.strftime("%Y-%m-%d") if obj.expiry_date else "بدون صلاحية"
        prod_name = (
            f"{obj.product.fish_size.fish_species.name_ar} "
            f"({obj.product.fish_size.size.name_ar} / {obj.product.fish_grade.name_ar})"
        )
        return f"{obj.lot_code} | {prod_name} [{obj.product.code}] | إنتاج: {obj.produced_at:%Y-%m-%d} | صلاحية: {expiry}"


class StorageLocationChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.code} - {obj.name} ({obj.get_location_type_display()})"


class DeliveryTermForm(ArabicModelFormMixin, forms.ModelForm):
    class Meta:
        model = DeliveryTerm
        fields = ["code", "name_ar", "sort_order", "is_active"]
        widgets = {
            "code": forms.TextInput(attrs={"class": "form-control", "dir": "ltr"}),
            "name_ar": forms.TextInput(attrs={"class": "form-control"}),
            "sort_order": forms.NumberInput(attrs={"class": "form-control", "step": 1}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }
        error_messages = {
            "code": {"required": "رمز شرط التسليم مطلوب.", "unique": "يوجد شرط تسليم بنفس الرمز بالفعل."},
            "name_ar": {"required": "نص شرط التسليم مطلوب."},
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk and "is_active" not in self.data:
            self.fields["is_active"].initial = True


class ExpenseTypeForm(ArabicModelFormMixin, forms.ModelForm):
    class Meta:
        model = ExpenseType
        fields = ["code", "name_ar", "default_unit_price", "is_active"]
        widgets = {
            "code": forms.TextInput(attrs={"class": "form-control", "dir": "ltr"}),
            "name_ar": forms.TextInput(attrs={"class": "form-control"}),
            "default_unit_price": forms.NumberInput(
                attrs={"class": "form-control", "step": "0.0001", "min": "0", "dir": "ltr"}
            ),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }
        error_messages = {
            "code": {
                "required": "رمز نوع المصروف مطلوب.",
                "unique": "يوجد نوع مصروف مسجل بنفس الرمز بالفعل.",
            },
            "name_ar": {"required": "الاسم بالعربية مطلوب."},
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk and "is_active" not in self.data:
            self.fields["is_active"].initial = True

    def clean_code(self):
        return (self.cleaned_data.get("code") or "").strip()

    def clean_name_ar(self):
        return (self.cleaned_data.get("name_ar") or "").strip()

    def clean(self):
        cleaned = super().clean()
        code = cleaned.get("code")
        if code:
            qs = ExpenseType.objects.filter(code=code)
            if self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                self.add_error("code", "يوجد نوع مصروف مسجل بنفس الرمز بالفعل.")
        return cleaned


class SalesInvoiceForm(ArabicModelFormMixin, forms.ModelForm):
    customer = CustomerChoiceField(
        label="العميل",
        queryset=Customer.objects.none(),
        widget=forms.Select(attrs={"class": "form-select"}),
        error_messages={"required": "العميل مطلوب."},
    )
    currency = forms.ModelChoiceField(
        label="العملة",
        queryset=Currency.objects.order_by("-is_base_currency", "code"),
        widget=forms.Select(attrs={"class": "form-select"}),
        error_messages={"required": "العملة مطلوبة."},
    )
    invoice_date = forms.DateTimeField(
        label="تاريخ الفاتورة",
        input_formats=DATETIME_INPUT_FORMATS,
        widget=forms.DateTimeInput(
            attrs={"type": "datetime-local", "class": "form-control"},
            format="%Y-%m-%dT%H:%M",
        ),
        error_messages={"required": "تاريخ الفاتورة مطلوب.", "invalid": "صيغة تاريخ الفاتورة غير صالحة."},
    )
    due_date = forms.DateField(
        label="تاريخ الاستحقاق (اختياري)",
        required=False,
        widget=forms.DateInput(attrs={"type": "date", "class": "form-control"}),
        error_messages={"invalid": "صيغة تاريخ الاستحقاق غير صالحة."},
    )
    exchange_rate = forms.DecimalField(
        label="سعر الصرف (قيمة 1 وحدة من عملة الفاتورة بالعملة الأساسية)",
        required=False,
        max_digits=20,
        decimal_places=10,
        min_value=Decimal("0.0000000001"),
        widget=forms.NumberInput(
            attrs={
                "class": "form-control",
                "step": "0.0000000001",
                "min": "0.0000000001",
                "dir": "ltr",
                "placeholder": "تلقائي حسب العملة وتاريخ الفاتورة",
            }
        ),
        help_text=(
            "الاتجاه المعتمد: كم وحدة من العملة الأساسية تساوي وحدة واحدة من عملة الفاتورة "
            "(مثال: 1 USD = 0.385 OMR، وللعملة الأساسية = 1). "
            "اتركه فارغاً للجلب التلقائي من أسعار الصرف التاريخية حسب العملة وتاريخ الفاتورة."
        ),
        error_messages={
            "invalid": "صيغة سعر الصرف غير صالحة.",
            "min_value": "سعر الصرف يجب أن يكون أكبر من صفر.",
        },
    )

    delivery_terms = forms.ModelMultipleChoiceField(
        label="شروط التسليم (اختياري — اختيار متعدد)",
        queryset=DeliveryTerm.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple(attrs={"class": "terms-checkbox-list"}),
        help_text="يمكن اختيار عدة شروط تسليم؛ وإذا لم يتم اختيار أي شرط فسيظهر في الفاتورة والمطبوعة: «لا توجد شروط تسليم».",
    )
    payment_type = forms.ChoiceField(
        label="نوع السداد",
        choices=PaymentType.choices,
        initial=PaymentType.CREDIT,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    paid_amount = forms.DecimalField(
        label="المبلغ المسدد (للفاتورة الآجل)",
        required=False,
        initial=Decimal("0"),
        min_value=Decimal("0"),
        max_digits=18,
        decimal_places=4,
        widget=forms.NumberInput(
            attrs={"class": "form-control", "step": "0.001", "min": "0", "dir": "ltr"}
        ),
        help_text="للفاتورة الآجل: اكتب المبلغ المسدد حتى الآن (أو 0)؛ وإذا اخترت «مدفوعة بالكامل» يُحتسب المسدد مساوياً للإجمالي تلقائياً.",
        error_messages={"invalid": "صيغة المبلغ المسدد غير صالحة.", "min_value": "المبلغ المسدد لا يمكن أن يكون سالباً."},
    )

    class Meta:
        model = SalesInvoice
        fields = [
            "invoice_number",
            "customer",
            "sale_type",
            "currency",
            "exchange_rate",
            "payment_type",
            "paid_amount",
            "invoice_date",
            "due_date",
            "destination_country",
            "container_number",
            "incoterm",
            "delivery_terms",
            "notes",
        ]
        widgets = {
            "invoice_number": forms.TextInput(attrs={"class": "form-control", "dir": "ltr"}),
            "sale_type": forms.Select(attrs={"class": "form-select"}),
            "destination_country": forms.TextInput(attrs={"class": "form-control"}),
            "container_number": forms.TextInput(attrs={"class": "form-control", "dir": "ltr"}),
            "incoterm": forms.TextInput(attrs={"class": "form-control", "dir": "ltr", "placeholder": "مثال: FOB / CIF"}),
            "notes": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
        }
        error_messages = {
            "invoice_number": {
                "required": "رقم الفاتورة مطلوب.",
                "unique": "توجد فاتورة بيع مسجلة بنفس الرقم بالفعل.",
            },
            "sale_type": {"required": "نوع البيع مطلوب."},
        }

    def __init__(self, *args, locked_customer=None, **kwargs):
        super().__init__(*args, **kwargs)
        cust_qs = Customer.objects.filter(is_active=True, customer_segment="GENERAL")
        effective_locked_customer = locked_customer or (
            self.instance.customer
            if self.instance.pk
            and self.instance.customer_id
            and (self.instance.items.exists() or self.instance.additional_expenses.exists())
            else None
        )
        if effective_locked_customer is not None:
            cust_qs = Customer.objects.filter(pk=effective_locked_customer.pk)
            self.fields["customer"].initial = effective_locked_customer
            self.fields["customer"].disabled = True
            self.fields["customer"].help_text = (
                "مقفول لوجود بنود أو مصروفات مسجلة على الفاتورة."
                if self.instance.pk
                else "مقفول تلقائياً على العميل المحدد لمنع التغيير بالخطأ."
            )
        elif self.instance.pk and self.instance.customer_id:
            cust_qs = Customer.objects.filter(Q(is_active=True) | Q(pk=self.instance.customer_id))
        self.fields["customer"].queryset = cust_qs.select_related("default_currency").order_by("name")
        terms_qs = DeliveryTerm.objects.filter(is_active=True)
        if self.instance.pk:
            terms_qs = DeliveryTerm.objects.filter(
                Q(is_active=True) | Q(sales_invoices__pk=self.instance.pk)
            ).distinct()
        self.fields["delivery_terms"].queryset = terms_qs.order_by("sort_order", "name_ar")

    def clean_invoice_number(self):
        return (self.cleaned_data.get("invoice_number") or "").strip()

    def clean(self):
        cleaned = super().clean()
        number = cleaned.get("invoice_number")
        if number:
            qs = SalesInvoice.objects.filter(invoice_number=number)
            if self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                self.add_error("invoice_number", "توجد فاتورة بيع مسجلة بنفس الرقم بالفعل.")
        return cleaned


class SalesInvoiceItemForm(ArabicModelFormMixin, forms.ModelForm):
    product = ProductChoiceField(
        label="المنتج",
        queryset=Product.objects.none(),
        widget=forms.Select(attrs={"class": "form-select"}),
        error_messages={"required": "المنتج مطلوب."},
    )
    stock_lot = StockLotChoiceField(
        label="بالتة المخزون (اختياري)",
        queryset=StockLot.objects.none(),
        required=False,
        widget=forms.Select(attrs={"class": "form-select"}),
        help_text="حدد بالتةً معيناً من جدول التوفر بالأسفل أو اتركه عاماً للصرف لاحقاً.",
    )
    storage_location = StorageLocationChoiceField(
        label="الثلاجة / موقع التخزين (اختياري)",
        queryset=StorageLocation.objects.none(),
        required=False,
        widget=forms.Select(attrs={"class": "form-select"}),
        help_text="حدد الثلاجة أو الموضع الذي سيُسحب منه البند.",
    )

    class Meta:
        model = SalesInvoiceItem
        fields = [
            "product",
            "stock_lot",
            "storage_location",
            "quantity",
            "unit_price",
            "discount_amount",
        ]
        widgets = {
            "quantity": forms.NumberInput(
                attrs={"class": "form-control", "step": "0.001", "min": "0.001", "dir": "ltr"}
            ),
            "unit_price": forms.NumberInput(
                attrs={"class": "form-control", "step": "0.0001", "min": "0", "dir": "ltr"}
            ),
            "discount_amount": forms.NumberInput(
                attrs={"class": "form-control", "step": "0.001", "min": "0", "dir": "ltr"}
            ),
        }
        help_texts = {
            "quantity": "يجب أن تكون الكمية بالكيلوجرام ومن مضاعفات صافي وزن الصندوق للمنتج.",
        }
        error_messages = {
            "quantity": {"required": "الكمية مطلوبة.", "invalid": "صيغة الكمية غير صالحة."},
            "unit_price": {"required": "سعر الوحدة مطلوب.", "invalid": "صيغة سعر الوحدة غير صالحة."},
            "discount_amount": {"required": "قيمة الخصم مطلوبة.", "invalid": "صيغة قيمة الخصم غير صالحة."},
        }

    def __init__(self, *args, invoice=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.invoice = invoice
        prod_qs = Product.objects.filter(is_active=True)
        if self.instance.pk and self.instance.product_id:
            prod_qs = Product.objects.filter(Q(is_active=True) | Q(pk=self.instance.product_id))
        self.fields["product"].queryset = prod_qs.select_related(
            "fish_size__fish_species", "fish_size__size", "fish_grade"
        ).order_by("code")
        self.fields["stock_lot"].queryset = (
            StockLot.objects.filter(
                Q(status=StockLotStatus.AVAILABLE)
                | (Q(pk=self.instance.stock_lot_id) if self.instance.pk and self.instance.stock_lot_id else Q(pk__isnull=True))
            )
            .select_related(
                "product__fish_size__fish_species",
                "product__fish_size__size",
                "product__fish_grade",
            )
            .order_by("expiry_date", "lot_code")
        )
        self.fields["storage_location"].queryset = StorageLocation.objects.filter(
            location_type__in=BALANCE_LOCATION_TYPES,
            is_active=True,
        ).order_by("code")
        if self.instance.pk and self.instance.product_id:
            self.fields["product"].disabled = True
            self.fields["product"].help_text = (
                "مقفول على المنتج الحالي؛ لتغييره احذف البند وأضف بنداً جديداً."
            )
        if invoice is not None and invoice.currency_id:
            places = min(max(int(invoice.currency.decimal_places), 0), Currency.MAX_DECIMAL_PLACES)
            step = "1" if places == 0 else str(Decimal(f"1e-{places}"))
            self.fields["discount_amount"].widget.attrs["step"] = step
            if not self.instance.pk and "discount_amount" not in self.data:
                self.fields["discount_amount"].initial = Decimal("0")
        elif not self.instance.pk and "discount_amount" not in self.data:
            self.fields["discount_amount"].initial = Decimal("0")

    def clean_quantity(self):
        val = self.cleaned_data.get("quantity")
        if val is not None and val <= Decimal("0"):
            raise ValidationError("الكمية يجب أن تكون أكبر من صفر.")
        return val


class SalesAdditionalExpenseForm(ArabicModelFormMixin, forms.ModelForm):
    expense_type = forms.ModelChoiceField(
        label="نوع المصروف",
        queryset=ExpenseType.objects.none(),
        widget=forms.Select(attrs={"class": "form-select"}),
        error_messages={"required": "نوع المصروف مطلوب."},
    )

    class Meta:
        model = SalesAdditionalExpense
        fields = ["expense_type", "quantity", "unit_price", "notes"]
        widgets = {
            "quantity": forms.NumberInput(
                attrs={"class": "form-control", "step": "0.001", "min": "0.001", "dir": "ltr"}
            ),
            "unit_price": forms.NumberInput(
                attrs={"class": "form-control", "step": "0.0001", "min": "0", "dir": "ltr"}
            ),
            "notes": forms.Textarea(attrs={"class": "form-control", "rows": 2}),
        }
        error_messages = {
            "quantity": {"required": "الكمية مطلوبة.", "invalid": "صيغة الكمية غير صالحة."},
            "unit_price": {"required": "سعر الوحدة مطلوب.", "invalid": "صيغة سعر الوحدة غير صالحة."},
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        exp_qs = ExpenseType.objects.filter(is_active=True)
        if self.instance.pk and self.instance.expense_type_id:
            exp_qs = ExpenseType.objects.filter(Q(is_active=True) | Q(pk=self.instance.expense_type_id))
        self.fields["expense_type"].queryset = exp_qs.order_by("name_ar")
        if not self.instance.pk and "quantity" not in self.data:
            self.fields["quantity"].initial = Decimal("1")


class SalesInvoiceCancelForm(forms.Form):
    notes = forms.CharField(
        label="سبب الإلغاء (اختياري)",
        required=False,
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 3}),
    )


class SalesItemDispatchForm(forms.Form):
    stock_lot = StockLotChoiceField(
        label="بالتة المخزون المتاح",
        queryset=StockLot.objects.none(),
        widget=forms.Select(attrs={"class": "form-select"}),
        error_messages={"required": "بالتة المخزون مطلوب."},
    )
    from_location = StorageLocationChoiceField(
        label="من موقع التخزين",
        queryset=StorageLocation.objects.none(),
        widget=forms.Select(attrs={"class": "form-select"}),
        error_messages={"required": "موقع الصرف مطلوب."},
    )
    quantity = forms.DecimalField(
        label="الكمية المنصرفة (كجم)",
        max_digits=14,
        decimal_places=3,
        min_value=Decimal("0.001"),
        widget=forms.NumberInput(
            attrs={"class": "form-control", "step": "0.001", "min": "0.001", "dir": "ltr"}
        ),
        error_messages={
            "required": "الكمية المطلوبة للصرف إلزامية.",
            "min_value": "يجب أن تكون الكمية أكبر من صفر.",
        },
    )
    occurred_at = forms.DateTimeField(
        label="وقت الصرف (اختياري)",
        required=False,
        input_formats=DATETIME_INPUT_FORMATS,
        widget=forms.DateTimeInput(
            attrs={"type": "datetime-local", "class": "form-control"},
            format="%Y-%m-%dT%H:%M",
        ),
    )
    notes = forms.CharField(
        label="ملاحظات",
        required=False,
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 2}),
    )

    def __init__(self, *args, invoice_item: SalesInvoiceItem | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.invoice_item = invoice_item
        if invoice_item is not None:
            available_lot_ids = (
                StockBalance.objects.filter(
                    quantity_on_hand__gt=Decimal("0.000"),
                    stock_lot__product_id=invoice_item.product_id,
                    stock_lot__status=StockLotStatus.AVAILABLE,
                )
                .values_list("stock_lot_id", flat=True)
                .distinct()
            )
            available_loc_ids = (
                StockBalance.objects.filter(
                    quantity_on_hand__gt=Decimal("0.000"),
                    stock_lot__product_id=invoice_item.product_id,
                    stock_lot__status=StockLotStatus.AVAILABLE,
                    storage_location__location_type__in=BALANCE_LOCATION_TYPES,
                )
                .values_list("storage_location_id", flat=True)
                .distinct()
            )
            self.fields["stock_lot"].queryset = (
                StockLot.objects.filter(pk__in=available_lot_ids)
                .select_related(
                "product__fish_size__fish_species",
                "product__fish_size__size",
                "product__fish_grade",
            )
                .order_by("expiry_date", "produced_at", "lot_code")
            )
            self.fields["from_location"].queryset = StorageLocation.objects.filter(
                pk__in=available_loc_ids
            ).order_by("code")
            self.fields["quantity"].help_text = (
                f"يجب أن تكون الكمية من مضاعفات صافي وزن الصندوق ({invoice_item.product.net_weight_per_box} كجم)."
            )


class SalesInvoicePaymentForm(ArabicModelFormMixin, forms.Form):
    payment_type = forms.ChoiceField(
        label="نوع السداد",
        choices=PaymentType.choices,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    paid_amount = forms.DecimalField(
        label="المبلغ المسدد",
        required=False,
        min_value=Decimal("0"),
        max_digits=18,
        decimal_places=4,
        widget=forms.NumberInput(
            attrs={"class": "form-control", "step": "0.001", "min": "0", "dir": "ltr"}
        ),
        error_messages={"invalid": "صيغة المبلغ المسدد غير صالحة.", "min_value": "المبلغ المسدد لا يمكن أن يكون سالباً."},
    )
