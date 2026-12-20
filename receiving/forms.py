from decimal import Decimal

from django import forms
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db.models import Q

from catalog.forms import ArabicModelFormMixin
from catalog.models import FishSpecies
from parties.models import Supplier
from receiving.models import (
    QualityInspection,
    QualityInspectionItem,
    ReceivingBatch,
    ReceivingBatchStatus,
)
from receiving.services import get_item_consumed_quantity

DATETIME_INPUT_FORMATS = ["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"]


class SupplierChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.name} ({obj.code} - {obj.get_source_type_display()})"


class ReceivingBatchChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.batch_code} - {obj.supplier.name}"


class AppUserChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.full_name} ({obj.username})" if obj.full_name else obj.username


class QualityInspectionChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f"QI-{obj.pk} | دفعة {obj.receiving_batch.batch_code} ({obj.receiving_batch.supplier.name})"


class ReceivingBatchForm(ArabicModelFormMixin, forms.ModelForm):
    supplier = SupplierChoiceField(
        label="المورّد",
        queryset=Supplier.objects.none(),
        widget=forms.Select(attrs={"class": "form-select"}),
        error_messages={"required": "المورّد مطلوب."},
    )
    received_at = forms.DateTimeField(
        label="تاريخ الاستلام",
        input_formats=DATETIME_INPUT_FORMATS,
        widget=forms.DateTimeInput(
            attrs={"type": "datetime-local", "class": "form-control"},
            format="%Y-%m-%dT%H:%M",
        ),
        error_messages={"required": "تاريخ الاستلام مطلوب.", "invalid": "صيغة تاريخ الاستلام غير صالحة."},
    )

    class Meta:
        model = ReceivingBatch
        fields = [
            "batch_code",
            "supplier",
            "vehicle_number",
            "box_count",
            "box_weight_kg",
            "received_at",
            "notes",
        ]
        labels = {
            "batch_code": "كود الكمية المستلمة",
            "vehicle_number": "رقم المركبة (اختياري)",
            "box_count": "عدد الصناديق (BOXs)",
            "box_weight_kg": "وزن الصندوق (كجم)",
        }
        widgets = {
            "batch_code": forms.TextInput(attrs={"class": "form-control", "dir": "ltr"}),
            "vehicle_number": forms.TextInput(attrs={"class": "form-control", "placeholder": "مثال: أ ب ج 1234 / 504"}),
            "box_count": forms.NumberInput(attrs={"class": "form-control", "min": "0", "step": "1"}),
            "box_weight_kg": forms.NumberInput(attrs={"class": "form-control", "min": "0.1", "step": "0.1"}),
            "notes": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
        }
        error_messages = {
            "batch_code": {
                "required": "كود الكمية المستلمة مطلوب.",
                "unique": "توجد كمية مستلمة مسجلة بهذا الكود بالفعل.",
            },
        }

    def __init__(self, *args, locked_supplier=None, **kwargs):
        super().__init__(*args, **kwargs)
        qs = Supplier.objects.filter(is_active=True)
        effective_locked_supplier = locked_supplier or (
            self.instance.supplier
            if self.instance.pk
            and self.instance.supplier_id
            and self.instance.quality_inspections.exists()
            else None
        )
        if effective_locked_supplier is not None:
            qs = Supplier.objects.filter(pk=effective_locked_supplier.pk)
            self.fields["supplier"].initial = effective_locked_supplier
            self.fields["supplier"].disabled = True
            self.fields["supplier"].help_text = (
                "مقفول لارتباط الدفعة بفحص جودة مسجل."
                if self.instance.pk
                else "مقفول تلقائياً على المورّد المحدد لمنع التغيير بالخطأ."
            )
        elif self.instance.pk and self.instance.supplier_id:
            qs = Supplier.objects.filter(Q(is_active=True) | Q(pk=self.instance.supplier_id))
        self.fields["supplier"].queryset = qs.order_by("name")

    def clean_batch_code(self):
        return (self.cleaned_data.get("batch_code") or "").strip()

    def clean(self):
        cleaned = super().clean()
        code = cleaned.get("batch_code")
        if code:
            qs = ReceivingBatch.objects.filter(batch_code=code)
            if self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                self.add_error("batch_code", "توجد دفعة استلام مسجلة بهذا الرقم بالفعل.")
        return cleaned


class QualityInspectionForm(ArabicModelFormMixin, forms.ModelForm):
    receiving_batch = ReceivingBatchChoiceField(
        label="دفعة الاستلام",
        queryset=ReceivingBatch.objects.select_related("supplier").order_by("-received_at", "-id"),
        widget=forms.Select(attrs={"class": "form-select"}),
        error_messages={"required": "دفعة الاستلام مطلوبة."},
    )
    inspection_date = forms.DateTimeField(
        label="تاريخ الفحص",
        input_formats=DATETIME_INPUT_FORMATS,
        widget=forms.DateTimeInput(
            attrs={"type": "datetime-local", "class": "form-control"},
            format="%Y-%m-%dT%H:%M",
        ),
        error_messages={"required": "تاريخ الفحص مطلوب.", "invalid": "صيغة تاريخ الفحص غير صالحة."},
    )
    inspected_by = AppUserChoiceField(
        label="تم الفحص بواسطة",
        queryset=get_user_model().objects.none(),
        widget=forms.Select(attrs={"class": "form-select"}),
        error_messages={"required": "المستخدم الفاحص مطلوب."},
    )

    class Meta:
        model = QualityInspection
        fields = [
            "receiving_batch",
            "inspection_date",
            "inspected_by",
            "arrival_temperature",
            "notes",
        ]
        widgets = {
            "arrival_temperature": forms.NumberInput(
                attrs={
                    "class": "form-control",
                    "step": "0.01",
                    "readonly": "readonly",
                    "style": "background:#f1f5f9;font-weight:700;",
                }
            ),
            "notes": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
        }
        error_messages = {
            "arrival_temperature": {"invalid": "صيغة درجة حرارة الوصول غير صالحة."},
        }

    def __init__(self, *args, locked_batch=None, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk and not self.initial.get("arrival_temperature"):
            self.fields["arrival_temperature"].initial = "-35"
        self.fields["arrival_temperature"].widget.attrs["readonly"] = "readonly"
        self.fields["arrival_temperature"].label = "درجة حرارة الوصول (م° ثابتة -35) 🔒"
        batch_qs = ReceivingBatch.objects.select_related("supplier").filter(
            status=ReceivingBatchStatus.IN_PROGRESS
        )
        effective_locked_batch = locked_batch or (
            self.instance.receiving_batch
            if self.instance.pk and self.instance.receiving_batch_id
            else None
        )
        if effective_locked_batch is not None:
            batch_qs = ReceivingBatch.objects.select_related("supplier").filter(
                pk=effective_locked_batch.pk
            )
            self.fields["receiving_batch"].initial = effective_locked_batch
            self.fields["receiving_batch"].disabled = True
            if not self.fields["receiving_batch"].help_text:
                self.fields["receiving_batch"].help_text = (
                    "مقفول تلقائياً على دفعة الاستلام الحالية لمنع التغيير بالخطأ."
                )
        self.fields["receiving_batch"].queryset = batch_qs.order_by("-received_at", "-id")

        User = get_user_model()
        qs = User.objects.filter(is_active=True)
        if self.instance.pk and self.instance.inspected_by_id:
            qs = User.objects.filter(Q(is_active=True) | Q(pk=self.instance.inspected_by_id))
        self.fields["inspected_by"].queryset = qs.order_by("username")

    def clean_receiving_batch(self):
        batch = self.cleaned_data.get("receiving_batch")
        if batch and batch.status != ReceivingBatchStatus.IN_PROGRESS:
            raise ValidationError("لا يمكن تسجيل أو تعديل فحص جودة لدفعة استلام مكتملة.")
        return batch


class QualityInspectionItemForm(ArabicModelFormMixin, forms.ModelForm):
    quality_inspection = QualityInspectionChoiceField(
        label="فحص الجودة",
        queryset=QualityInspection.objects.select_related(
            "receiving_batch", "receiving_batch__supplier"
        ).order_by("-inspection_date", "-id"),
        widget=forms.Select(attrs={"class": "form-select"}),
        error_messages={"required": "فحص الجودة مطلوب."},
    )

    class Meta:
        model = QualityInspectionItem
        fields = [
            "quality_inspection",
            "fish_species",
            "received_quantity",
            "accepted_quantity",
            "rejected_quantity",
            "waste_quantity",
            "rejection_reason",
            "notes",
        ]
        widgets = {
            "fish_species": forms.Select(attrs={"class": "form-select"}),
            "received_quantity": forms.NumberInput(
                attrs={"class": "form-control", "step": "0.001", "min": "0.001"}
            ),
            "accepted_quantity": forms.NumberInput(
                attrs={"class": "form-control", "step": "0.001", "min": "0"}
            ),
            "rejected_quantity": forms.NumberInput(
                attrs={"class": "form-control", "step": "0.001", "min": "0"}
            ),
            "waste_quantity": forms.NumberInput(
                attrs={"class": "form-control", "step": "0.001", "min": "0"}
            ),
            "rejection_reason": forms.TextInput(attrs={"class": "form-control"}),
            "notes": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
        }
        error_messages = {
            "fish_species": {"required": "نوع السمك مطلوب."},
            "received_quantity": {"required": "الكمية المستلمة مطلوبة.", "invalid": "صيغة غير صالحة."},
            "accepted_quantity": {"required": "الكمية المقبولة مطلوبة.", "invalid": "صيغة غير صالحة."},
            "rejected_quantity": {"required": "الكمية المرفوضة مطلوبة.", "invalid": "صيغة غير صالحة."},
            "waste_quantity": {"required": "كمية الهالك مطلوبة.", "invalid": "صيغة غير صالحة."},
        }

    def __init__(self, *args, locked_inspection=None, **kwargs):
        super().__init__(*args, **kwargs)
        insp_qs = QualityInspection.objects.select_related(
            "receiving_batch", "receiving_batch__supplier"
        ).filter(receiving_batch__status=ReceivingBatchStatus.IN_PROGRESS)
        effective_locked_inspection = locked_inspection or (
            self.instance.quality_inspection
            if self.instance.pk and self.instance.quality_inspection_id
            else None
        )
        if effective_locked_inspection is not None:
            insp_qs = QualityInspection.objects.select_related(
                "receiving_batch", "receiving_batch__supplier"
            ).filter(pk=effective_locked_inspection.pk)
            self.fields["quality_inspection"].initial = effective_locked_inspection
            self.fields["quality_inspection"].disabled = True
            if not self.fields["quality_inspection"].help_text:
                self.fields["quality_inspection"].help_text = (
                    "مقفول تلقائياً على فحص الجودة الحالي لمنع التغيير بالخطأ."
                )
        self.fields["quality_inspection"].queryset = insp_qs.order_by("-inspection_date", "-id")

        species_qs = FishSpecies.objects.filter(is_active=True)
        if self.instance.pk and self.instance.fish_species_id:
            species_qs = FishSpecies.objects.filter(
                Q(is_active=True) | Q(pk=self.instance.fish_species_id)
            )
        self.fields["fish_species"].queryset = species_qs.order_by("name_ar")

        if not self.instance.pk:
            for zero_field in ("accepted_quantity", "rejected_quantity", "waste_quantity"):
                if zero_field not in self.data:
                    self.fields[zero_field].initial = Decimal("0")

        self.consumed_quantity = get_item_consumed_quantity(self.instance)
        if self.consumed_quantity > Decimal("0.000"):
            self.fields["quality_inspection"].disabled = True
            self.fields["fish_species"].disabled = True
            self.fields["accepted_quantity"].help_text = (
                f"الحد الأدنى المسموح به: {self.consumed_quantity} كجم (الكمية المستهلكة بالفعل في الإنتاج)."
            )

    def clean_quality_inspection(self):
        inspection = self.cleaned_data.get("quality_inspection")
        if inspection and inspection.receiving_batch.status != ReceivingBatchStatus.IN_PROGRESS:
            raise ValidationError("لا يمكن إضافة أو نقل بند فحص إلى دفعة استلام مكتملة.")
        return inspection

    def clean_received_quantity(self):
        val = self.cleaned_data.get("received_quantity")
        if val is not None and val <= Decimal("0"):
            raise ValidationError("الكمية المستلمة يجب أن تكون أكبر من صفر.")
        return val

    def clean_accepted_quantity(self):
        val = self.cleaned_data.get("accepted_quantity")
        if val is not None and val < Decimal("0"):
            raise ValidationError("الكمية المقبولة لا يمكن أن تكون سالبة.")
        if val is not None and self.consumed_quantity > Decimal("0.000") and val < self.consumed_quantity:
            raise ValidationError(
                f"الكمية المقبولة ({val} كجم) لا يمكن أن تقل عن المستهلك في الإنتاج ({self.consumed_quantity} كجم)."
            )
        return val

    def clean_rejected_quantity(self):
        val = self.cleaned_data.get("rejected_quantity")
        if val is not None and val < Decimal("0"):
            raise ValidationError("الكمية المرفوضة لا يمكن أن تكون سالبة.")
        return val

    def clean_waste_quantity(self):
        val = self.cleaned_data.get("waste_quantity")
        if val is not None and val < Decimal("0"):
            raise ValidationError("كمية الهالك لا يمكن أن تكون سالبة.")
        return val

    def clean(self):
        cleaned = super().clean()
        inspection = cleaned.get("quality_inspection")
        species = cleaned.get("fish_species")
        if inspection and species:
            qs = QualityInspectionItem.objects.filter(
                quality_inspection=inspection, fish_species=species
            )
            if self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise ValidationError("يوجد بند فحص مسجل بالفعل لنفس نوع السمك في هذا الفحص.")

        rec = cleaned.get("received_quantity")
        acc = cleaned.get("accepted_quantity")
        rej = cleaned.get("rejected_quantity")
        wst = cleaned.get("waste_quantity")
        if None not in (rec, acc, rej, wst):
            total = (acc + rej + wst).quantize(Decimal("0.001"))
            if rec.quantize(Decimal("0.001")) != total:
                raise ValidationError(
                    f"اختلال توازن الكميات: المستلمة ({rec} كجم) يجب أن تساوي "
                    f"المقبولة + المرفوضة + الهالك ({total} كجم)."
                )
        return cleaned
