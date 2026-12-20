from decimal import Decimal
from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Q
from catalog.models import (
    Currency,
    ExchangeRate,
    FishGrade,
    FishSize,
    FishSpecies,
    Product,
    Size,
    StorageLocation,
    UnitOfMeasure,
)
from catalog.services.product_service import product_has_stock_lots

# Derived from the model (WEIGHT, COUNT, PACKAGING) so the form can never drift
# from it. Labels keep the existing "Arabic (CODE)" style.
UNIT_TYPE_CHOICES = [
    (value, f"{label} ({value})") for value, label in UnitOfMeasure.UnitType.choices
]


class ArabicModelFormMixin:
    """Avoid appending English DB constraint errors after Arabic errors are already recorded."""

    def _post_clean(self):
        if self._errors:
            return
        super()._post_clean()


class FishSizeChoiceField(forms.ModelChoiceField):
    """Readable Arabic label for FishSize options (species + size + weight range)."""

    def label_from_instance(self, obj):
        return (
            f"{obj.fish_species.name_ar} - {obj.size.name_ar} "
            f"({obj.min_weight}–{obj.max_weight} {obj.unit_of_measure.symbol})"
        )


class CurrencyForm(ArabicModelFormMixin, forms.ModelForm):
    class Meta:
        model = Currency
        fields = ["code", "name", "symbol", "decimal_places", "is_base_currency"]
        widgets = {
            "code": forms.TextInput(attrs={"class": "form-control", "maxlength": 3, "dir": "ltr"}),
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "symbol": forms.TextInput(attrs={"class": "form-control"}),
            "decimal_places": forms.NumberInput(
                attrs={"class": "form-control", "min": 0, "max": Currency.MAX_DECIMAL_PLACES, "step": 1}
            ),
            "is_base_currency": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }
        help_texts = {
            "code": "رمز ISO مكوّن من 3 أحرف مثل OMR أو USD.",
            "decimal_places": f"عدد المنازل العشرية المسموح بها (من 0 إلى {Currency.MAX_DECIMAL_PLACES}).",
            "is_base_currency": "تُعتمد عملة أساسية واحدة فقط في النظام.",
        }
        error_messages = {
            "code": {
                "unique": "توجد عملة مسجلة بهذا الرمز بالفعل.",
                "required": "رمز العملة مطلوب.",
            },
            "name": {"required": "اسم العملة مطلوب."},
            "symbol": {"required": "الرمز المختصر مطلوب."},
            # The model's Min/MaxValueValidator codes: keep the message Arabic.
            "decimal_places": {
                "required": "عدد المنازل العشرية مطلوب.",
                "invalid": "عدد المنازل العشرية يجب أن يكون رقماً صحيحاً.",
                "min_value": f"عدد المنازل العشرية يجب أن يكون بين 0 و {Currency.MAX_DECIMAL_PLACES}.",
                "max_value": f"عدد المنازل العشرية يجب أن يكون بين 0 و {Currency.MAX_DECIMAL_PLACES}.",
            },
        }

    def clean_code(self):
        return (self.cleaned_data.get("code") or "").strip().upper()

    def clean_decimal_places(self):
        value = self.cleaned_data.get("decimal_places")
        if value is not None and (value < 0 or value > Currency.MAX_DECIMAL_PLACES):
            raise ValidationError(
                f"عدد المنازل العشرية يجب أن يكون بين 0 و {Currency.MAX_DECIMAL_PLACES}."
            )
        return value

    def clean(self):
        cleaned = super().clean()
        code = cleaned.get("code")
        if code:
            qs = Currency.objects.filter(code=code)
            if self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                self.add_error("code", "توجد عملة مسجلة بهذا الرمز بالفعل.")

        if cleaned.get("is_base_currency"):
            base_qs = Currency.objects.filter(is_base_currency=True)
            if self.instance.pk:
                base_qs = base_qs.exclude(pk=self.instance.pk)
            if base_qs.exists():
                self.add_error(
                    "is_base_currency",
                    "توجد عملة أساسية مسجلة بالفعل؛ لا يمكن تعيين أكثر من عملة أساسية واحدة.",
                )
        return cleaned


class ExchangeRateForm(ArabicModelFormMixin, forms.ModelForm):
    effective_at = forms.DateTimeField(
        label="تاريخ السريان",
        input_formats=["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"],
        widget=forms.DateTimeInput(
            attrs={"type": "datetime-local", "class": "form-control"},
            format="%Y-%m-%dT%H:%M",
        ),
        error_messages={
            "required": "تاريخ ووقت السريان مطلوب.",
            "invalid": "صيغة تاريخ ووقت السريان غير صالحة.",
        },
    )

    class Meta:
        model = ExchangeRate
        fields = ["from_currency", "to_currency", "rate", "effective_at", "source"]
        widgets = {
            "from_currency": forms.Select(attrs={"class": "form-select"}),
            "to_currency": forms.Select(attrs={"class": "form-select"}),
            "rate": forms.NumberInput(attrs={"class": "form-control", "step": "0.0000000001", "min": "0.0000000001"}),
            "source": forms.TextInput(attrs={"class": "form-control", "placeholder": "مثال: البنك المركزي العماني"}),
        }
        error_messages = {
            "from_currency": {"required": "العملة المحول منها مطلوبة."},
            "to_currency": {"required": "العملة المحول إليها مطلوبة."},
            "rate": {"required": "سعر الصرف مطلوب.", "invalid": "قيمة سعر الصرف غير صالحة."},
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        ordered_currencies = Currency.objects.order_by("code")
        self.fields["from_currency"].queryset = ordered_currencies
        self.fields["to_currency"].queryset = ordered_currencies

    def clean_rate(self):
        rate = self.cleaned_data.get("rate")
        if rate is not None and rate <= Decimal("0"):
            raise ValidationError("يجب أن يكون سعر الصرف أكبر من صفر.")
        return rate

    def clean(self):
        cleaned = super().clean()
        from_curr = cleaned.get("from_currency")
        to_curr = cleaned.get("to_currency")
        effective_at = cleaned.get("effective_at")

        if from_curr and to_curr and from_curr.pk == to_curr.pk:
            self.add_error("to_currency", "يجب أن تكون العملة المحول إليها مختلفة عن العملة المحول منها.")

        if from_curr and to_curr and effective_at:
            if ExchangeRate.objects.filter(
                from_currency=from_curr,
                to_currency=to_curr,
                effective_at=effective_at,
            ).exists():
                raise ValidationError(
                    "يوجد سعر صرف مسجل بالفعل لنفس زوج العملات في نفس تاريخ ووقت السريان."
                )
        return cleaned


class UnitOfMeasureForm(ArabicModelFormMixin, forms.ModelForm):
    unit_type = forms.ChoiceField(
        label="نوع الوحدة",
        choices=UNIT_TYPE_CHOICES,
        widget=forms.Select(attrs={"class": "form-select"}),
        # Declared here, not in Meta.help_texts: Meta options are ignored for
        # explicitly declared fields (the old Meta entry was never displayed).
        help_text="القيم المعتمدة: "
        + " أو ".join(f"{value} ({label})" for value, label in UnitOfMeasure.UnitType.choices)
        + ".",
        error_messages={"required": "نوع الوحدة مطلوب.", "invalid_choice": "نوع الوحدة غير معتمد."},
    )

    class Meta:
        model = UnitOfMeasure
        fields = ["code", "name", "symbol", "unit_type", "factor_to_base", "is_base_unit"]
        widgets = {
            "code": forms.TextInput(attrs={"class": "form-control", "dir": "ltr"}),
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "symbol": forms.TextInput(attrs={"class": "form-control"}),
            "factor_to_base": forms.NumberInput(
                attrs={"class": "form-control", "step": "0.000000001", "min": "0.000000001"}
            ),
            "is_base_unit": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }
        help_texts = {
            "factor_to_base": "معامل التحويل إلى الوحدة الأساسية (يجب أن يكون موجباً).",
        }
        error_messages = {
            "code": {"unique": "توجد وحدة قياس بهذا الرمز بالفعل.", "required": "رمز الوحدة مطلوب."},
            "name": {"required": "اسم الوحدة مطلوب."},
            "symbol": {"required": "الرمز المختصر مطلوب."},
            "factor_to_base": {"required": "معامل التحويل مطلوب."},
        }

    def clean_code(self):
        return (self.cleaned_data.get("code") or "").strip()

    def clean_factor_to_base(self):
        factor = self.cleaned_data.get("factor_to_base")
        if factor is not None and factor <= Decimal("0"):
            raise ValidationError("يجب أن يكون معامل التحويل أكبر من صفر.")
        return factor


class FishSpeciesForm(ArabicModelFormMixin, forms.ModelForm):
    class Meta:
        model = FishSpecies
        fields = ["code", "name_ar", "name_en", "scientific_name", "is_active"]
        widgets = {
            "code": forms.TextInput(attrs={"class": "form-control", "dir": "ltr"}),
            "name_ar": forms.TextInput(attrs={"class": "form-control"}),
            "name_en": forms.TextInput(attrs={"class": "form-control", "dir": "ltr"}),
            "scientific_name": forms.TextInput(attrs={"class": "form-control", "dir": "ltr"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }
        error_messages = {
            "code": {"unique": "يوجد نوع سمك بهذا الرمز بالفعل.", "required": "الرمز مطلوب."},
            "name_ar": {"required": "الاسم بالعربية مطلوب."},
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk and "is_active" not in self.data:
            self.fields["is_active"].initial = True

    def clean_code(self):
        return (self.cleaned_data.get("code") or "").strip()


class SizeForm(ArabicModelFormMixin, forms.ModelForm):
    class Meta:
        model = Size
        fields = ["code", "name_ar", "sort_order"]
        widgets = {
            "code": forms.TextInput(attrs={"class": "form-control", "dir": "ltr"}),
            "name_ar": forms.TextInput(attrs={"class": "form-control"}),
            "sort_order": forms.NumberInput(attrs={"class": "form-control", "step": 1}),
        }
        error_messages = {
            "code": {"unique": "يوجد مقاس بهذا الرمز بالفعل.", "required": "الرمز مطلوب."},
            "name_ar": {"required": "الاسم بالعربية مطلوب."},
            "sort_order": {"required": "ترتيب العرض مطلوب."},
        }

    def clean_code(self):
        return (self.cleaned_data.get("code") or "").strip()


class FishSizeForm(ArabicModelFormMixin, forms.ModelForm):
    class Meta:
        model = FishSize
        fields = ["fish_species", "size", "unit_of_measure", "min_weight", "max_weight"]
        widgets = {
            "fish_species": forms.Select(attrs={"class": "form-select"}),
            "size": forms.Select(attrs={"class": "form-select"}),
            "unit_of_measure": forms.Select(attrs={"class": "form-select"}),
            "min_weight": forms.NumberInput(attrs={"class": "form-control", "step": "0.001", "min": "0"}),
            "max_weight": forms.NumberInput(attrs={"class": "form-control", "step": "0.001", "min": "0.001"}),
        }
        error_messages = {
            "fish_species": {"required": "نوع السمك مطلوب."},
            "size": {"required": "المقاس مطلوب."},
            "unit_of_measure": {
                "required": "وحدة القياس مطلوبة.",
                # Units of any other type are not in the queryset below.
                "invalid_choice": FishSize.UNIT_MUST_BE_WEIGHT_MESSAGE,
            },
            "min_weight": {"required": "الحد الأدنى للوزن مطلوب."},
            "max_weight": {"required": "الحد الأقصى للوزن مطلوب."},
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        species_qs = FishSpecies.objects.filter(is_active=True)
        if self.instance.pk and self.instance.fish_species_id:
            species_qs = FishSpecies.objects.filter(
                Q(is_active=True) | Q(pk=self.instance.fish_species_id)
            )
        self.fields["fish_species"].queryset = species_qs.order_by("name_ar")
        self.fields["size"].queryset = Size.objects.order_by("sort_order", "name_ar")
        # Weights can only be expressed in WEIGHT units. Restricting the queryset
        # also makes the field reject a tampered POST naming another unit type.
        self.fields["unit_of_measure"].queryset = UnitOfMeasure.objects.filter(
            unit_type=UnitOfMeasure.UnitType.WEIGHT
        ).order_by("name")

    def clean_min_weight(self):
        val = self.cleaned_data.get("min_weight")
        if val is not None and val < Decimal("0"):
            raise ValidationError("الحد الأدنى للوزن لا يمكن أن يكون سالباً.")
        return val

    def clean_max_weight(self):
        val = self.cleaned_data.get("max_weight")
        if val is not None and val <= Decimal("0"):
            raise ValidationError("الحد الأقصى للوزن يجب أن يكون أكبر من صفر.")
        return val

    def clean(self):
        cleaned = super().clean()
        min_w = cleaned.get("min_weight")
        max_w = cleaned.get("max_weight")
        if min_w is not None and max_w is not None and min_w >= max_w:
            self.add_error("min_weight", "يجب أن يكون الحد الأدنى للوزن أقل من الحد الأقصى للوزن.")

        species = cleaned.get("fish_species")
        size = cleaned.get("size")
        if species and size:
            qs = FishSize.objects.filter(fish_species=species, size=size)
            if self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise ValidationError("هذا المقاس مرتبط بالفعل بنفس نوع السمك.")
        return cleaned


class FishGradeForm(ArabicModelFormMixin, forms.ModelForm):
    class Meta:
        model = FishGrade
        fields = ["code", "name_ar", "description", "sort_order", "is_active"]
        widgets = {
            "code": forms.TextInput(attrs={"class": "form-control", "dir": "ltr"}),
            "name_ar": forms.TextInput(attrs={"class": "form-control"}),
            "description": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
            "sort_order": forms.NumberInput(attrs={"class": "form-control", "step": 1}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }
        error_messages = {
            "code": {"unique": "توجد درجة جودة بهذا الرمز بالفعل.", "required": "الرمز مطلوب."},
            "name_ar": {"required": "الاسم بالعربية مطلوب."},
            "sort_order": {"required": "ترتيب العرض مطلوب."},
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk and "is_active" not in self.data:
            self.fields["is_active"].initial = True

    def clean_code(self):
        return (self.cleaned_data.get("code") or "").strip()


class ProductForm(ArabicModelFormMixin, forms.ModelForm):
    fish_size = FishSizeChoiceField(
        label="مقاس السمك",
        queryset=FishSize.objects.select_related("fish_species", "size", "unit_of_measure").order_by(
            "fish_species__name_ar", "size__sort_order"
        ),
        widget=forms.Select(attrs={"class": "form-select"}),
        error_messages={"required": "مقاس السمك مطلوب."},
    )

    class Meta:
        model = Product
        fields = [
            "code",
            "fish_size",
            "fish_grade",
            "net_weight_per_box",
            "selling_price",
            "purchase_price",
            "min_box_weight",
            "max_box_weight",
            "description",
            "is_active",
        ]
        widgets = {
            "code": forms.TextInput(attrs={"class": "form-control", "dir": "ltr"}),
            "fish_grade": forms.Select(attrs={"class": "form-select"}),
            "net_weight_per_box": forms.NumberInput(
                attrs={"class": "form-control", "step": "0.001", "min": "0.001"}
            ),
            "selling_price": forms.NumberInput(
                attrs={"class": "form-control", "step": "0.001", "min": "0", "dir": "ltr"}
            ),
            "purchase_price": forms.NumberInput(
                attrs={"class": "form-control", "step": "0.001", "min": "0", "dir": "ltr"}
            ),
            "min_box_weight": forms.NumberInput(
                attrs={"class": "form-control", "step": "0.001", "min": "0.001", "placeholder": "اختياري"}
            ),
            "max_box_weight": forms.NumberInput(
                attrs={"class": "form-control", "step": "0.001", "min": "0.001", "placeholder": "اختياري"}
            ),
            "description": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }
        help_texts = {
            "net_weight_per_box": "صافي وزن الصندوق القياسي بالكيلوجرام (الوزن القياسي في المصنع 10 كجم).",
            "selling_price": "سعر البيع الافتراضي الذي يدخل تلقائياً في فواتير البيع (يُسجل في جدول سجل أسعار البيع).",
            "purchase_price": "سعر الشراء المرجعي للمنتج (يُسجل في جدول سجل أسعار الشراء مع اليوم والتاريخ).",
            "min_box_weight": "الحد الأدنى لوزن الصندوق بالكيلوجرام (اختياري؛ الكميات الأقل توضع في صندوق منفصل).",
            "max_box_weight": "الحد الأقصى المسموح لوزن الصندوق بالكيلوجرام (اختياري).",
        }
        error_messages = {
            "code": {"unique": "يوجد منتج مسجل بهذا الكود بالفعل.", "required": "كود المنتج مطلوب."},
            "fish_grade": {"required": "درجة الجودة مطلوبة."},
            "net_weight_per_box": {"required": "صافي وزن الصندوق مطلوب."},
            "min_box_weight": {"invalid": "صيغة الحد الأدنى لوزن الصندوق غير صالحة."},
            "max_box_weight": {"invalid": "صيغة الحد الأقصى لوزن الصندوق غير صالحة."},
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        size_qs = FishSize.objects.filter(fish_species__is_active=True)
        if self.instance.pk and self.instance.fish_size_id:
            size_qs = FishSize.objects.filter(
                Q(fish_species__is_active=True) | Q(pk=self.instance.fish_size_id)
            )
        self.fields["fish_size"].queryset = size_qs.select_related(
            "fish_species", "size", "unit_of_measure"
        ).order_by("fish_species__name_ar", "size__sort_order")

        grade_qs = FishGrade.objects.filter(is_active=True)
        if self.instance.pk and self.instance.fish_grade_id:
            grade_qs = FishGrade.objects.filter(
                Q(is_active=True) | Q(pk=self.instance.fish_grade_id)
            )
        self.fields["fish_grade"].queryset = grade_qs.order_by("sort_order", "name_ar")
        if not self.instance.pk and "is_active" not in self.data:
            self.fields["is_active"].initial = True
            self.fields["net_weight_per_box"].initial = Decimal("10")
            self.fields["selling_price"].initial = Decimal("0")
            self.fields["purchase_price"].initial = Decimal("0")
        elif self.instance.pk:
            for fname in ("net_weight_per_box", "selling_price", "purchase_price"):
                val = getattr(self.instance, fname, None)
                if val is not None:
                    self.initial[fname] = val.normalize() if val != 0 else Decimal("0")
        self.fields["selling_price"].required = False
        self.fields["purchase_price"].required = False

        self.has_stock_lots = product_has_stock_lots(self.instance)
        if self.has_stock_lots:
            self.fields["net_weight_per_box"].disabled = True
            self.fields["net_weight_per_box"].help_text = (
                "مقفل: لا يمكن تغيير صافي وزن الصندوق بعد ارتباط المنتج بلوطات مخزون."
            )

    def clean_code(self):
        return (self.cleaned_data.get("code") or "").strip()

    def clean_selling_price(self):
        val = self.cleaned_data.get("selling_price")
        if val is None:
            return self.instance.selling_price if self.instance.pk else Decimal("0.0000")
        if val < Decimal("0"):
            raise ValidationError("سعر البيع لا يمكن أن يكون سالباً.")
        return val

    def clean_purchase_price(self):
        val = self.cleaned_data.get("purchase_price")
        if val is None:
            return self.instance.purchase_price if self.instance.pk else Decimal("0.0000")
        if val < Decimal("0"):
            raise ValidationError("سعر الشراء لا يمكن أن يكون سالباً.")
        return val

    def clean_net_weight_per_box(self):
        val = self.cleaned_data.get("net_weight_per_box")
        if val is not None and val <= Decimal("0"):
            raise ValidationError("يجب أن يكون صافي وزن الصندوق أكبر من صفر.")
        return val

    def clean(self):
        cleaned = super().clean()
        fish_size = cleaned.get("fish_size")
        fish_grade = cleaned.get("fish_grade")

        if fish_size and fish_grade:
            qs = Product.objects.filter(fish_size=fish_size, fish_grade=fish_grade)
            if self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise ValidationError("يوجد منتج مسجل بالفعل لنفس مقاس السمك ودرجة الجودة.")

        if self.has_stock_lots and self.instance.pk:
            weight = cleaned.get("net_weight_per_box")
            if weight is not None and weight != self.instance.net_weight_per_box:
                self.add_error(
                    "net_weight_per_box",
                    "لا يمكن تغيير صافي وزن الصندوق بعد ارتباط المنتج بلوطات مخزون.",
                )
        return cleaned


class ProductPriceEntryForm(forms.Form):
    PRICE_TYPE_CHOICES = [
        ("SELLING", "سعر البيع"),
        ("PURCHASE", "سعر الشراء"),
    ]
    product = forms.ModelChoiceField(
        label="المنتج",
        queryset=Product.objects.select_related("fish_size__fish_species", "fish_size__size", "fish_grade").order_by("code"),
        widget=forms.Select(attrs={"class": "form-select"}),
        error_messages={"required": "المنتج مطلوب."},
    )
    price_type = forms.ChoiceField(
        label="نوع السعر",
        choices=PRICE_TYPE_CHOICES,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    price = forms.DecimalField(
        label="السعر الجديد",
        min_value=Decimal("0"),
        max_digits=18,
        decimal_places=4,
        widget=forms.NumberInput(attrs={"class": "form-control", "step": "0.001", "min": "0", "dir": "ltr"}),
        error_messages={"required": "السعر مطلوب.", "invalid": "صيغة السعر غير صالحة.", "min_value": "السعر لا يمكن أن يكون سالباً."},
    )
    notes = forms.CharField(
        label="ملاحظات",
        required=False,
        max_length=255,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "مثال: تحديث سعر السوق اليوم"}),
    )


class StorageLocationForm(ArabicModelFormMixin, forms.ModelForm):
    class Meta:
        model = StorageLocation
        fields = [
            "parent",
            "code",
            "name",
            "location_type",
            "capacity_kg",
            "temperature_min",
            "temperature_max",
            "is_active",
        ]
        widgets = {
            "parent": forms.Select(attrs={"class": "form-select"}),
            "code": forms.TextInput(attrs={"class": "form-control", "dir": "ltr"}),
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "location_type": forms.Select(attrs={"class": "form-select"}),
            "capacity_kg": forms.NumberInput(
                attrs={"class": "form-control", "step": "0.001", "min": "0"}
            ),
            "temperature_min": forms.NumberInput(
                attrs={"class": "form-control", "step": "0.01"}
            ),
            "temperature_max": forms.NumberInput(
                attrs={"class": "form-control", "step": "0.01"}
            ),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }
        help_texts = {
            "parent": "«الفريزر» و«المخزن» مواقع مستقلة؛ ويمكن ربط غرف التبريد والصفوف والرفوف تحت الفريزر أو غرفة التبريد.",
            "capacity_kg": "اترك الحقل فارغاً إذا كانت السعة غير محدودة.",
        }
        error_messages = {
            "code": {"unique": "يوجد موقع تخزين مسجل بهذا الكود بالفعل.", "required": "كود الموقع مطلوب."},
            "name": {"required": "اسم الموقع مطلوب."},
            "location_type": {"required": "نوع الموقع مطلوب."},
            "capacity_kg": {
                "invalid": "صيغة السعة غير صالحة.",
                "min_value": "السعة لا يمكن أن تكون سالبة.",
            },
            "temperature_min": {"invalid": "صيغة درجة الحرارة الدنيا غير صالحة."},
            "temperature_max": {"invalid": "صيغة درجة الحرارة القصوى غير صالحة."},
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        parent_qs = StorageLocation.objects.order_by("code")
        if self.instance.pk:
            parent_qs = parent_qs.exclude(pk=self.instance.pk)
        self.fields["parent"].queryset = parent_qs
        self.fields["parent"].required = False
        if not self.instance.pk and "is_active" not in self.data:
            self.fields["is_active"].initial = True

    def clean_code(self):
        return (self.cleaned_data.get("code") or "").strip()

    def clean_name(self):
        return (self.cleaned_data.get("name") or "").strip()

    def clean(self):
        cleaned = super().clean()
        code = cleaned.get("code")
        if code:
            qs = StorageLocation.objects.filter(code=code)
            if self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                self.add_error("code", "يوجد موقع تخزين مسجل بهذا الكود بالفعل.")
        return cleaned
