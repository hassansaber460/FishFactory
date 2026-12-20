from datetime import timedelta
from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError
from django.db.models import DecimalField, F, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce, Round
from django.forms import BaseFormSet, formset_factory
from django.utils import timezone

from catalog.models import Product, StorageLocation
from inventory.models import (
    MovementType,
    ProductionBatch,
    ProductionBatchInput,
    ProductionBatchStatus,
    StockBalance,
    StockLot,
    StockLotStatus,
    StockMovement,
)
from inventory.services.posting_service import BALANCE_LOCATION_TYPES
from inventory.services.production_service import (
    DEFAULT_FREEZING_HOURS,
    calculate_box_packaging,
    can_user_edit_freezing_schedule,
)
from receiving.models import QualityInspectionItem, ReceivingBatchStatus
from sales.models import InvoiceStatus, SalesInvoiceItem

DATETIME_INPUT_FORMATS = ["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"]


class StorageLocationChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.code} - {obj.name} ({obj.get_location_type_display()})"


class QualityInspectionItemChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        avail = getattr(obj, "available_qty", None)
        if avail is not None:
            avail_fmt = Decimal(str(avail)).quantize(Decimal("0.001"))
            avail_part = f" | متاح: {avail_fmt} كجم"
        else:
            avail_part = ""
        return (
            f"دفعة {obj.quality_inspection.receiving_batch.batch_code} | "
            f"فحص QI-{obj.quality_inspection_id} | {obj.fish_species.name_ar} "
            f"| مقبول: {obj.accepted_quantity} كجم{avail_part}"
        )


class SalesInvoiceItemChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        remaining = getattr(obj, "remaining_to_dispatch", None)
        rem_part = f" | متبقي: {remaining} كجم" if remaining is not None else ""
        return (
            f"{obj.sales_invoice.invoice_number} ({obj.sales_invoice.customer.name}) "
            f"| {obj.product.code} - {obj.product.fish_size.fish_species.name_ar} "
            f"| الكمية: {obj.quantity} كجم{rem_part}"
        )


class ProductChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return (
            f"{obj.code} - {obj.fish_size.fish_species.name_ar} "
            f"({obj.fish_size.size.name_ar} / {obj.fish_grade.name_ar}) "
            f"[{obj.net_weight_per_box} كجم/صندوق]"
        )


class StockLotChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return (
            f"{obj.lot_code} - {obj.product.code} "
            f"({obj.product.fish_size.fish_species.name_ar} | {obj.get_status_display()})"
        )


class ProductionBatchForm(forms.ModelForm):
    freezing_location = StorageLocationChoiceField(
        label="موقع التجميد (فريزر)",
        queryset=StorageLocation.objects.none(),
        widget=forms.Select(attrs={"class": "form-select"}),
        error_messages={"required": "موقع التجميد مطلوب."},
    )
    started_at = forms.DateTimeField(
        label="وقت بدء التجميد الفعلي",
        input_formats=DATETIME_INPUT_FORMATS,
        widget=forms.DateTimeInput(
            attrs={"type": "datetime-local", "class": "form-control"},
            format="%Y-%m-%dT%H:%M",
        ),
        error_messages={"required": "وقت البدء مطلوب.", "invalid": "صيغة وقت البدء غير صالحة."},
    )
    expected_freezing_ended_at = forms.DateTimeField(
        label="انتهاء التجميد المتوقع (الافتراضي +8 ساعات)",
        required=False,
        input_formats=DATETIME_INPUT_FORMATS,
        widget=forms.DateTimeInput(
            attrs={"type": "datetime-local", "class": "form-control"},
            format="%Y-%m-%dT%H:%M",
        ),
        help_text="يُحسب تلقائياً بعد 8 ساعات من البدء؛ ويمكن للمخولين تعديله مع حفظ التاريخين بشكل مستقل.",
        error_messages={"invalid": "صيغة وقت انتهاء التجميد المتوقع غير صالحة."},
    )

    class Meta:
        model = ProductionBatch
        fields = [
            "batch_code",
            "freezing_location",
            "started_at",
            "expected_freezing_ended_at",
            "waste_quantity",
            "notes",
        ]
        widgets = {
            "batch_code": forms.TextInput(attrs={"class": "form-control", "dir": "ltr"}),
            "waste_quantity": forms.NumberInput(
                attrs={"class": "form-control", "step": "0.001", "min": "0"}
            ),
            "notes": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
        }
        error_messages = {
            "batch_code": {
                "required": "رقم دفعة الإنتاج مطلوب.",
                "unique": "توجد دفعة إنتاج مسجلة بهذا الرقم بالفعل.",
            },
            "waste_quantity": {"required": "كمية الهالك مطلوبة."},
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["freezing_location"].queryset = StorageLocation.objects.filter(
            location_type=StorageLocation.LocationType.FREEZER,
            is_active=True,
        ).order_by("code")
        if user is not None and not can_user_edit_freezing_schedule(user):
            self.fields["expected_freezing_ended_at"].disabled = True
            self.fields["expected_freezing_ended_at"].help_text = (
                "مقفول: التوقيت المتوقع الافتراضي (+8 ساعات) قابل للتعديل للمخولين فقط."
            )

    def clean(self):
        cleaned = super().clean()
        started_at = cleaned.get("started_at")
        exp_end = cleaned.get("expected_freezing_ended_at")
        if started_at is not None and exp_end is not None and exp_end <= started_at:
            self.add_error(
                "expected_freezing_ended_at",
                "وقت انتهاء التجميد المتوقع يجب أن يكون بعد وقت البدء.",
            )
        return cleaned

    def clean_batch_code(self):
        return (self.cleaned_data.get("batch_code") or "").strip()

    def clean_waste_quantity(self):
        val = self.cleaned_data.get("waste_quantity")
        if val is not None and val < Decimal("0"):
            raise ValidationError("كمية الهالك لا يمكن أن تكون سالبة.")
        return val

    def clean_freezing_location(self):
        loc = self.cleaned_data.get("freezing_location")
        if loc and loc.location_type != StorageLocation.LocationType.FREEZER:
            raise ValidationError("موقع التجميد يجب أن يكون من نوع «فريزر».")
        return loc


class ProductionBatchInputForm(forms.ModelForm):
    quality_inspection_item = QualityInspectionItemChoiceField(
        label="بند فحص الجودة",
        queryset=QualityInspectionItem.objects.none(),
        widget=forms.Select(attrs={"class": "form-select"}),
        error_messages={"required": "بند فحص الجودة مطلوب."},
    )

    class Meta:
        model = ProductionBatchInput
        fields = ["quality_inspection_item", "quantity_used"]
        widgets = {
            "quantity_used": forms.NumberInput(
                attrs={"class": "form-control", "step": "0.001", "min": "0.001"}
            ),
        }
        error_messages = {
            "quantity_used": {"required": "الكمية المستخدمة مطلوبة."},
        }

    def __init__(self, *args, production_batch=None, **kwargs):
        self.production_batch = production_batch or (
            kwargs["instance"].production_batch
            if kwargs.get("instance") and getattr(kwargs["instance"], "pk", None)
            else None
        )
        super().__init__(*args, **kwargs)
        consumed_qs = ProductionBatchInput.objects.filter(
            quality_inspection_item_id=OuterRef("pk")
        ).exclude(production_batch__status=ProductionBatchStatus.CANCELLED)
        if self.instance and self.instance.pk:
            consumed_qs = consumed_qs.exclude(pk=self.instance.pk)
        consumed_subquery = (
            consumed_qs.values("quality_inspection_item_id")
            .annotate(total=Sum("quantity_used"))
            .values("total")[:1]
        )
        zero_dec = Value(
            Decimal("0.000"), output_field=DecimalField(max_digits=14, decimal_places=3)
        )
        base_qs = (
            QualityInspectionItem.objects.select_related(
                "quality_inspection",
                "quality_inspection__receiving_batch",
                "quality_inspection__receiving_batch__supplier",
                "fish_species",
            )
            .annotate(consumed_qty=Coalesce(Subquery(consumed_subquery), zero_dec))
            .annotate(available_qty=Round(F("accepted_quantity") - F("consumed_qty"), 3))
        )
        filter_q = Q(
            quality_inspection__receiving_batch__status=ReceivingBatchStatus.COMPLETED,
            accepted_quantity__gt=Decimal("0.000"),
            available_qty__gt=Decimal("0.000"),
        )
        if self.instance and self.instance.pk and self.instance.quality_inspection_item_id:
            filter_q = filter_q | Q(pk=self.instance.quality_inspection_item_id)
        qs = base_qs.filter(filter_q)
        if self.production_batch is not None and self.production_batch.pk:
            existing_qs = ProductionBatchInput.objects.filter(
                production_batch_id=self.production_batch.pk
            )
            if self.instance and self.instance.pk:
                existing_qs = existing_qs.exclude(pk=self.instance.pk)
            existing_qii_ids = list(
                existing_qs.values_list("quality_inspection_item_id", flat=True)
            )
            if existing_qii_ids:
                qs = qs.exclude(pk__in=existing_qii_ids)
        self.fields["quality_inspection_item"].queryset = qs.order_by(
            "-quality_inspection_id", "fish_species__name_ar"
        )
        if self.instance and self.instance.pk and self.instance.quality_inspection_item_id:
            self.fields["quality_inspection_item"].disabled = True
            self.fields["quality_inspection_item"].help_text = (
                "مقفول على بند فحص الجودة المخصص؛ لتغيير البند احذف هذا السطر وأضف مدخلاً جديداً."
            )

    def clean_quantity_used(self):
        val = self.cleaned_data.get("quantity_used")
        if val is not None and val <= Decimal("0"):
            raise ValidationError("الكمية المستخدمة يجب أن تكون أكبر من صفر.")
        return val

    def clean(self):
        cleaned = super().clean()
        qii = cleaned.get("quality_inspection_item")
        qty = cleaned.get("quantity_used")
        if qii is not None and qii.quality_inspection.receiving_batch.status != ReceivingBatchStatus.COMPLETED:
            self.add_error(
                "quality_inspection_item",
                "لا يمكن استخدام بند فحص جودة في الإنتاج قبل إتمام دفعة الاستلام المرتبطة به.",
            )
            return cleaned
        if qii is not None and qty is not None and qty > Decimal("0"):
            other_consumed_qs = ProductionBatchInput.objects.filter(
                quality_inspection_item_id=qii.pk
            ).exclude(production_batch__status=ProductionBatchStatus.CANCELLED)
            if self.instance and self.instance.pk:
                other_consumed_qs = other_consumed_qs.exclude(pk=self.instance.pk)
            other_consumed = (
                other_consumed_qs.aggregate(total=Sum("quantity_used"))["total"]
                or Decimal("0.000")
            )
            available = qii.accepted_quantity - other_consumed
            if qty > available:
                self.add_error(
                    "quantity_used",
                    f"الكمية المطلوبة ({qty} كجم) تتجاوز الرصيد المتاح حالياً من بند الفحص "
                    f"({available} كجم؛ المقبول {qii.accepted_quantity} كجم والمستخدم في دفعات أخرى {other_consumed} كجم).",
                )
        return cleaned


class ProductionBatchCancelForm(forms.Form):
    notes = forms.CharField(
        label="سبب الإلغاء (اختياري)",
        required=False,
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 3}),
    )


class ProductionBatchCompleteHeaderForm(forms.Form):
    ended_at = forms.DateTimeField(
        label="وقت الانتهاء",
        input_formats=DATETIME_INPUT_FORMATS,
        widget=forms.DateTimeInput(
            attrs={"type": "datetime-local", "class": "form-control"},
            format="%Y-%m-%dT%H:%M",
        ),
        error_messages={"required": "وقت الانتهاء مطلوب.", "invalid": "صيغة وقت الانتهاء غير صالحة."},
    )
    waste_quantity = forms.DecimalField(
        label="كمية الهالك (كجم)",
        max_digits=14,
        decimal_places=3,
        min_value=Decimal("0"),
        widget=forms.NumberInput(attrs={"class": "form-control", "step": "0.001", "min": "0"}),
        error_messages={
            "required": "كمية الهالك مطلوبة.",
            "min_value": "كمية الهالك لا يمكن أن تكون سالبة.",
        },
    )

    def __init__(self, *args, production_batch=None, **kwargs):
        self.production_batch = production_batch
        super().__init__(*args, **kwargs)

    def clean_ended_at(self):
        val = self.cleaned_data.get("ended_at")
        if (
            val is not None
            and self.production_batch is not None
            and val <= self.production_batch.started_at
        ):
            started_local = timezone.localtime(self.production_batch.started_at)
            raise ValidationError(
                f"يجب أن يكون وقت الانتهاء لاحقاً لوقت بدء الدفعة ({started_local:%Y-%m-%d %H:%M})."
            )
        return val

    def clean_waste_quantity(self):
        val = self.cleaned_data.get("waste_quantity")
        if val is not None and val.as_tuple().exponent < -3:
            raise ValidationError("كمية الهالك لا يمكن أن تتجاوز 3 منازل عشرية.")
        return val


class ProductionLotSpecForm(forms.Form):
    lot_code = forms.CharField(
        label="كود البالتة",
        max_length=60,
        widget=forms.TextInput(attrs={"class": "form-control", "dir": "ltr"}),
        error_messages={"required": "كود البالتة مطلوب."},
    )
    product = ProductChoiceField(
        label="المنتج",
        queryset=Product.objects.none(),
        widget=forms.Select(attrs={"class": "form-select"}),
        error_messages={"required": "المنتج مطلوب."},
    )
    storage_location = StorageLocationChoiceField(
        label="مكان التخزين (فريزر / غرفة تبريد / صف / رف)",
        queryset=StorageLocation.objects.none(),
        required=False,
        widget=forms.Select(attrs={"class": "form-select"}),
        help_text="اختياري — اتركه على الفريزر الافتراضي للدفعة أو اختر غرفة تبريد / صف / رف للتخزين فيه مباشرة.",
    )
    box_count = forms.IntegerField(
        label="عدد الصناديق القياسية",
        required=False,
        min_value=1,
        widget=forms.NumberInput(attrs={"class": "form-control", "min": "1", "step": "1", "placeholder": "مثال: 10"}),
        help_text="أدخل عدد الصناديق أو أدخل «الوزن الإجمالي الفعلي» بالأسفل لتفصيل الصندوق المنفصل تلقائياً.",
        error_messages={
            "min_value": "عدد الصناديق يجب أن يكون 1 على الأقل.",
        },
    )
    total_quantity = forms.DecimalField(
        label="الوزن الإجمالي الفعلي (كجم — يدعم الصناديق أدنى/أقصى والباقي)",
        required=False,
        max_digits=14,
        decimal_places=3,
        min_value=Decimal("0.001"),
        widget=forms.NumberInput(
            attrs={"class": "form-control", "step": "0.001", "min": "0.001", "placeholder": "مثال: 207 لتكوين 10×20 + صندوق منفصل 7 كجم"}
        ),
        help_text="عند إدخاله يُسجّل وزن كل صندوق فعلياً وتُوضع الكمية المتبقية في صندوق منفصل مع ملاحظة آلية.",
        error_messages={
            "min_value": "الوزن الإجمالي الفعلي يجب أن يكون أكبر من صفر.",
            "invalid": "صيغة الوزن الإجمالي الفعلي غير صالحة.",
        },
    )
    freezing_started_at = forms.DateTimeField(
        label="بداية التجميد الفعلي",
        required=True,
        input_formats=DATETIME_INPUT_FORMATS,
        widget=forms.DateTimeInput(
            attrs={"type": "datetime-local", "class": "form-control"},
            format="%Y-%m-%dT%H:%M",
        ),
        error_messages={
            "required": "وقت بدء التجميد مطلوب.",
            "invalid": "صيغة وقت بدء التجميد غير صالحة.",
        },
    )
    expected_freezing_ended_at = forms.DateTimeField(
        label="انتهاء التجميد المتوقع (+8س)",
        required=False,
        input_formats=DATETIME_INPUT_FORMATS,
        widget=forms.DateTimeInput(
            attrs={"type": "datetime-local", "class": "form-control"},
            format="%Y-%m-%dT%H:%M",
        ),
        help_text="الافتراضي +8 ساعات من بدء التجميد ويُحفظ مستقلاً عن وقت الانتهاء الفعلي.",
        error_messages={"invalid": "صيغة وقت انتهاء التجميد المتوقع غير صالحة."},
    )
    freezing_ended_at = forms.DateTimeField(
        label="انتهاء التجميد الفعلي",
        required=True,
        input_formats=DATETIME_INPUT_FORMATS,
        widget=forms.DateTimeInput(
            attrs={"type": "datetime-local", "class": "form-control"},
            format="%Y-%m-%dT%H:%M",
        ),
        error_messages={
            "required": "وقت انتهاء التجميد الفعلي مطلوب.",
            "invalid": "صيغة وقت انتهاء التجميد غير صالحة.",
        },
    )
    produced_at = forms.DateTimeField(
        label="تاريخ الإنتاج",
        required=False,
        input_formats=DATETIME_INPUT_FORMATS,
        widget=forms.DateTimeInput(
            attrs={"type": "datetime-local", "class": "form-control"},
            format="%Y-%m-%dT%H:%M",
        ),
        error_messages={"invalid": "صيغة تاريخ الإنتاج غير صالحة."},
    )
    expiry_date = forms.DateField(
        label="تاريخ الصلاحية",
        required=False,
        widget=forms.DateInput(attrs={"type": "date", "class": "form-control"}),
        error_messages={"invalid": "صيغة تاريخ الصلاحية غير صالحة."},
    )
    status = forms.ChoiceField(
        label="الحالة",
        choices=StockLotStatus.choices,
        initial=StockLotStatus.AVAILABLE,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    notes = forms.CharField(
        label="ملاحظات التعبئة (اختياري)",
        required=False,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "تُضاف ملاحظة الصندوق المنفصل تلقائياً عند وجود باقٍ"}),
    )

    def __init__(self, *args, species_ids=None, production_batch=None, user=None, **kwargs):
        self.production_batch = production_batch
        self.user = user
        super().__init__(*args, **kwargs)
        qs = Product.objects.filter(is_active=True).select_related(
            "fish_size__fish_species", "fish_size__size", "fish_grade"
        ).order_by("code")
        if species_ids is not None:
            qs = qs.filter(fish_size__fish_species_id__in=species_ids)
        self.fields["product"].queryset = qs
        self.fields["storage_location"].queryset = StorageLocation.objects.filter(
            location_type__in=BALANCE_LOCATION_TYPES,
            is_active=True,
        ).order_by("code")

        if production_batch is not None and not self.is_bound:
            if production_batch.freezing_location_id:
                self.fields["storage_location"].initial = production_batch.freezing_location_id
            start_local = timezone.localtime(production_batch.started_at)
            exp_dt = production_batch.expected_freezing_ended_at or (
                production_batch.started_at + timedelta(hours=DEFAULT_FREEZING_HOURS)
            )
            exp_local = timezone.localtime(exp_dt)
            self.fields["freezing_started_at"].initial = start_local.strftime("%Y-%m-%dT%H:%M")
            self.fields["expected_freezing_ended_at"].initial = exp_local.strftime("%Y-%m-%dT%H:%M")

        if user is not None and not can_user_edit_freezing_schedule(user):
            self.fields["expected_freezing_ended_at"].disabled = True
            self.fields["expected_freezing_ended_at"].help_text = "مقفول لغير المخولين."

    def clean_lot_code(self):
        code = (self.cleaned_data.get("lot_code") or "").strip()
        if code and StockLot.objects.filter(lot_code=code).exists():
            raise ValidationError(f"كود البالتة '{code}' مستخدم بالفعل في بالتة آخر.")
        return code

    def clean_produced_at(self):
        val = self.cleaned_data.get("produced_at")
        if (
            val is not None
            and self.production_batch is not None
            and val < self.production_batch.started_at
        ):
            started_local = timezone.localtime(self.production_batch.started_at)
            raise ValidationError(
                f"تاريخ الإنتاج لا يمكن أن يسبق وقت بدء الدفعة ({started_local:%Y-%m-%d %H:%M})."
            )
        return val

    def clean(self):
        cleaned = super().clean()
        product = cleaned.get("product")
        box_count = cleaned.get("box_count")
        total_quantity = cleaned.get("total_quantity")
        if total_quantity is None and box_count is None:
            self.add_error(
                "box_count",
                "أدخل عدد الصناديق أو الوزن الإجمالي الفعلي (كجم).",
            )
        elif product is not None and total_quantity is not None:
            try:
                calculate_box_packaging(product, total_quantity=total_quantity)
            except Exception as exc:
                self.add_error("total_quantity", getattr(exc, "message", str(exc)))

        freezing_started_at = cleaned.get("freezing_started_at")
        freezing_ended_at = cleaned.get("freezing_ended_at")
        if (
            freezing_started_at is not None
            and freezing_ended_at is not None
            and freezing_ended_at < freezing_started_at
        ):
            self.add_error(
                "freezing_ended_at",
                "وقت انتهاء التجميد لا يمكن أن يسبق وقت بدء التجميد.",
            )
        expected_end = cleaned.get("expected_freezing_ended_at")
        if (
            freezing_started_at is not None
            and expected_end is not None
            and expected_end <= freezing_started_at
        ):
            self.add_error(
                "expected_freezing_ended_at",
                "وقت انتهاء التجميد المتوقع يجب أن يكون بعد وقت بدء التجميد.",
            )
        produced_at = cleaned.get("produced_at")
        expiry_date = cleaned.get("expiry_date")
        if produced_at is not None and expiry_date is not None:
            produced_date = (
                timezone.localdate(produced_at)
                if timezone.is_aware(produced_at)
                else produced_at.date()
            )
            if expiry_date <= produced_date:
                self.add_error(
                    "expiry_date",
                    "تاريخ الصلاحية يجب أن يكون بعد تاريخ الإنتاج.",
                )
        return cleaned


class BaseProductionLotSpecFormSet(BaseFormSet):
    deletion_label = "حذف السطر"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.error_messages["too_few_forms"] = (
            "يجب إضافة بالتة مخزون واحد على الأقل عند إتمام دفعة الإنتاج."
        )

    def _construct_form(self, i, **kwargs):
        form = super()._construct_form(i, **kwargs)
        # When only a single lot row is submitted and not marked for deletion,
        # disallow an empty extra form so required-field errors show on that row.
        if self.is_bound and self.total_form_count() == 1 and i == 0:
            delete_field_name = f"{form.prefix}-DELETE"
            if not self.data.get(delete_field_name):
                form.empty_permitted = False
        return form

    def add_fields(self, form, index):
        super().add_fields(form, index)
        if "DELETE" in form.fields:
            form.fields["DELETE"].label = self.deletion_label

    def clean(self):
        super().clean()
        if any(self.errors):
            return
        seen_codes: set[str] = set()
        active_count = 0
        for form in self.forms:
            if not form.cleaned_data or (self.can_delete and self._should_delete_form(form)):
                continue
            active_count += 1
            code = form.cleaned_data.get("lot_code")
            if code:
                if code in seen_codes:
                    form.add_error("lot_code", f"كود البالتة '{code}' مكرر داخل نفس العملية.")
                seen_codes.add(code)
        if active_count < 1 and not self._non_form_errors:
            raise ValidationError(
                "يجب إضافة بالتة مخزون واحد على الأقل عند إتمام دفعة الإنتاج.",
                code="too_few_forms",
            )


ProductionLotSpecFormSet = formset_factory(
    ProductionLotSpecForm,
    formset=BaseProductionLotSpecFormSet,
    extra=0,
    min_num=1,
    validate_min=True,
    can_delete=True,
)


class StockTransferForm(forms.Form):
    stock_lot = StockLotChoiceField(
        label="بالتة المخزون",
        queryset=StockLot.objects.select_related(
            "product__fish_size__fish_species"
        ).order_by("-produced_at"),
        widget=forms.Select(attrs={"class": "form-select"}),
        error_messages={"required": "بالتة المخزون مطلوب."},
    )
    from_location = StorageLocationChoiceField(
        label="من موقع",
        queryset=StorageLocation.objects.filter(
            location_type__in=BALANCE_LOCATION_TYPES
        ).order_by("code"),
        widget=forms.Select(attrs={"class": "form-select"}),
        error_messages={"required": "موقع المصدر مطلوب."},
    )
    to_location = StorageLocationChoiceField(
        label="إلى موقع",
        queryset=StorageLocation.objects.filter(
            location_type__in=BALANCE_LOCATION_TYPES,
            is_active=True,
        ).order_by("code"),
        widget=forms.Select(attrs={"class": "form-select"}),
        error_messages={"required": "موقع الوجهة مطلوب."},
    )
    quantity = forms.DecimalField(
        label="الكمية (كجم)",
        max_digits=14,
        decimal_places=3,
        min_value=Decimal("0.001"),
        widget=forms.NumberInput(attrs={"class": "form-control", "step": "0.001", "min": "0.001"}),
        error_messages={
            "required": "الكمية مطلوبة.",
            "min_value": "يجب أن تكون الكمية أكبر من صفر.",
        },
    )
    occurred_at = forms.DateTimeField(
        label="وقت الحدوث (اختياري)",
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

    def __init__(self, *args, locked_lot=None, locked_from_location=None, **kwargs):
        super().__init__(*args, **kwargs)
        if locked_lot is not None:
            self.fields["stock_lot"].queryset = StockLot.objects.filter(
                pk=locked_lot.pk
            ).select_related("product__fish_size__fish_species")
            self.fields["stock_lot"].initial = locked_lot
            self.fields["stock_lot"].disabled = True
            self.fields["stock_lot"].help_text = (
                "مقفول تلقائياً على البالتة المحدد لمنع التغيير بالخطأ."
            )
        if locked_from_location is not None:
            self.fields["from_location"].queryset = StorageLocation.objects.filter(
                pk=locked_from_location.pk
            )
            self.fields["from_location"].initial = locked_from_location
            self.fields["from_location"].disabled = True
            self.fields["from_location"].help_text = (
                "مقفول تلقائياً على موقع المصدر المحدد لمنع التغيير بالخطأ."
            )

    def clean(self):
        cleaned = super().clean()
        from_loc = cleaned.get("from_location")
        to_loc = cleaned.get("to_location")
        if from_loc and to_loc and from_loc.pk == to_loc.pk:
            self.add_error("to_location", "يجب أن يختلف موقع الوجهة عن موقع المصدر.")
        return cleaned


class StockAdjustmentForm(forms.Form):
    DIRECTION_CHOICES = [
        ("IN", "تسوية بالزيادة (+)"),
        ("OUT", "تسوية بالنقصان (-)"),
    ]

    direction = forms.ChoiceField(
        label="اتجاه التسوية",
        choices=DIRECTION_CHOICES,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    stock_lot = StockLotChoiceField(
        label="بالتة المخزون",
        queryset=StockLot.objects.select_related(
            "product__fish_size__fish_species"
        ).order_by("-produced_at"),
        widget=forms.Select(attrs={"class": "form-select"}),
        error_messages={"required": "بالتة المخزون مطلوب."},
    )
    location = StorageLocationChoiceField(
        label="موقع التخزين",
        queryset=StorageLocation.objects.filter(
            location_type__in=BALANCE_LOCATION_TYPES
        ).order_by("code"),
        widget=forms.Select(attrs={"class": "form-select"}),
        error_messages={"required": "موقع التخزين مطلوب."},
    )
    quantity = forms.DecimalField(
        label="الكمية (كجم)",
        max_digits=14,
        decimal_places=3,
        min_value=Decimal("0.001"),
        widget=forms.NumberInput(attrs={"class": "form-control", "step": "0.001", "min": "0.001"}),
        error_messages={
            "required": "الكمية مطلوبة.",
            "min_value": "يجب أن تكون الكمية أكبر من صفر.",
        },
    )
    occurred_at = forms.DateTimeField(
        label="وقت الحدوث (اختياري)",
        required=False,
        input_formats=DATETIME_INPUT_FORMATS,
        widget=forms.DateTimeInput(
            attrs={"type": "datetime-local", "class": "form-control"},
            format="%Y-%m-%dT%H:%M",
        ),
    )
    notes = forms.CharField(
        label="سبب التسوية / ملاحظات",
        required=False,
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 2}),
    )


class StockReversalForm(forms.Form):
    notes = forms.CharField(
        label="سبب العكس / ملاحظات",
        required=False,
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 3}),
    )


class StockSaleIssueForm(forms.Form):
    sales_invoice_item = SalesInvoiceItemChoiceField(
        label="بند فاتورة البيع المعتمدة",
        queryset=SalesInvoiceItem.objects.none(),
        widget=forms.Select(attrs={"class": "form-select"}),
        error_messages={"required": "بند فاتورة البيع مطلوب."},
    )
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
        widget=forms.NumberInput(attrs={"class": "form-control", "step": "0.001", "min": "0.001"}),
        error_messages={
            "required": "الكمية مطلوبة.",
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

    def __init__(self, *args, locked_lot=None, locked_from_location=None, **kwargs):
        super().__init__(*args, **kwargs)
        if locked_lot is not None:
            self.fields["stock_lot"].queryset = StockLot.objects.filter(
                pk=locked_lot.pk
            ).select_related("product__fish_size__fish_species")
            self.fields["stock_lot"].initial = locked_lot
            self.fields["stock_lot"].disabled = True
            self.fields["stock_lot"].help_text = (
                "مقفول تلقائياً على البالتة المحدد لمنع التغيير بالخطأ."
            )
        if locked_from_location is not None:
            self.fields["from_location"].queryset = StorageLocation.objects.filter(
                pk=locked_from_location.pk
            )
            self.fields["from_location"].initial = locked_from_location
            self.fields["from_location"].disabled = True
            self.fields["from_location"].help_text = (
                "مقفول تلقائياً على موقع المصدر المحدد لمنع التغيير بالخطأ."
            )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        zero_dec = Value(
            Decimal("0.000"), output_field=DecimalField(max_digits=14, decimal_places=3)
        )
        issued_subquery = (
            StockMovement.objects.filter(
                sales_invoice_item_id=OuterRef("pk"),
                movement_type=MovementType.SALE_ISSUE,
            )
            .values("sales_invoice_item_id")
            .annotate(total=Sum("quantity"))
            .values("total")[:1]
        )
        reversed_subquery = (
            StockMovement.objects.filter(
                sales_invoice_item_id=OuterRef("pk"),
                movement_type=MovementType.REVERSAL,
                reversal_of__movement_type=MovementType.SALE_ISSUE,
            )
            .values("sales_invoice_item_id")
            .annotate(total=Sum("quantity"))
            .values("total")[:1]
        )
        self.fields["sales_invoice_item"].queryset = (
            SalesInvoiceItem.objects.filter(sales_invoice__status=InvoiceStatus.APPROVED)
            .annotate(
                issued_qty=Coalesce(Subquery(issued_subquery), zero_dec),
                reversed_qty=Coalesce(Subquery(reversed_subquery), zero_dec),
            )
            .annotate(
                remaining_to_dispatch=F("quantity") - (F("issued_qty") - F("reversed_qty"))
            )
            .filter(remaining_to_dispatch__gt=Decimal("0.000"))
            .select_related(
                "sales_invoice__customer",
                "product__fish_size__fish_species",
            )
            .order_by("-sales_invoice__invoice_date", "id")
        )

        available_balances = StockBalance.objects.filter(
            quantity_on_hand__gt=Decimal("0.000"),
            stock_lot__status=StockLotStatus.AVAILABLE,
            storage_location__location_type__in=BALANCE_LOCATION_TYPES,
        )
        self.fields["stock_lot"].queryset = (
            StockLot.objects.filter(
                pk__in=available_balances.values_list("stock_lot_id", flat=True).distinct()
            )
            .select_related("product__fish_size__fish_species")
            .order_by("-produced_at")
        )
        self.fields["from_location"].queryset = StorageLocation.objects.filter(
            pk__in=available_balances.values_list("storage_location_id", flat=True).distinct()
        ).order_by("code")

    def clean(self):
        cleaned = super().clean()
        inv_item = cleaned.get("sales_invoice_item")
        lot = cleaned.get("stock_lot")
        if inv_item and lot and lot.product_id != inv_item.product_id:
            self.add_error(
                "stock_lot",
                "منتج البالتة المحدد لا يطابق منتج بند فاتورة البيع.",
            )
        return cleaned


class StockLotStatusForm(forms.Form):
    status = forms.ChoiceField(
        label="الحالة الجديدة للبالتة",
        choices=StockLotStatus.choices,
        widget=forms.Select(attrs={"class": "form-select"}),
        error_messages={"required": "يرجى اختيار الحالة الجديدة."},
    )
    reason = forms.CharField(
        label="سبب تغيير الحالة",
        max_length=500,
        widget=forms.Textarea(
            attrs={
                "class": "form-control",
                "rows": 2,
                "placeholder": "أدخل سبب التغيير (مثال: فحص جودة / حجر صحي / حظر / إفراج للبيع)",
            }
        ),
        error_messages={"required": "سبب تغيير حالة البالتة مطلوب."},
    )

    def __init__(self, *args, lot: StockLot | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        if lot is not None:
            self.fields["status"].choices = [
                (val, label) for val, label in StockLotStatus.choices if val != lot.status
            ]

    def clean_reason(self):
        reason = (self.cleaned_data.get("reason") or "").strip()
        if not reason:
            raise ValidationError("سبب تغيير حالة البالتة مطلوب.")
        return reason

