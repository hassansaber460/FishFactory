from django import forms

from catalog.forms import ArabicModelFormMixin
from catalog.models import Currency
from parties.models import Customer, CustomerSegment, Supplier


class CustomerForm(ArabicModelFormMixin, forms.ModelForm):
    default_currency = forms.ModelChoiceField(
        label="العملة الافتراضية",
        queryset=Currency.objects.order_by("-is_base_currency", "code"),
        widget=forms.Select(attrs={"class": "form-select"}),
        error_messages={"required": "العملة الافتراضية مطلوبة."},
    )

    class Meta:
        model = Customer
        fields = [
            "code",
            "name",
            "customer_segment",
            "customer_type",
            "country",
            "default_currency",
            "phone",
            "address",
            "is_active",
        ]
        widgets = {
            "code": forms.TextInput(attrs={"class": "form-control", "dir": "ltr"}),
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "customer_segment": forms.Select(attrs={"class": "form-select"}),
            "customer_type": forms.Select(attrs={"class": "form-select"}),
            "country": forms.TextInput(attrs={"class": "form-control"}),
            "phone": forms.TextInput(attrs={"class": "form-control", "dir": "ltr"}),
            "address": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }
        error_messages = {
            "code": {
                "required": "كود العميل مطلوب.",
                "unique": "يوجد عميل مسجل بنفس الكود بالفعل.",
            },
            "name": {"required": "اسم العميل مطلوب."},
            "customer_type": {"required": "نوع العميل مطلوب."},
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["customer_segment"].required = False
        if not self.instance.pk and "customer_segment" not in self.data:
            self.fields["customer_segment"].initial = CustomerSegment.GENERAL
        if not self.instance.pk and "is_active" not in self.data:
            self.fields["is_active"].initial = True

    def clean_customer_segment(self):
        return self.cleaned_data.get("customer_segment") or CustomerSegment.GENERAL

    def clean_code(self):
        return (self.cleaned_data.get("code") or "").strip()

    def clean_name(self):
        return (self.cleaned_data.get("name") or "").strip()

    def clean(self):
        cleaned = super().clean()
        code = cleaned.get("code")
        if code:
            qs = Customer.objects.filter(code__iexact=code)
            if self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                self.add_error("code", "يوجد عميل مسجل بنفس الكود بالفعل.")
        return cleaned


class SupplierForm(ArabicModelFormMixin, forms.ModelForm):
    class Meta:
        model = Supplier
        fields = [
            "code",
            "name",
            "source_type",
            "phone",
            "is_active",
        ]
        widgets = {
            "code": forms.TextInput(attrs={"class": "form-control", "dir": "ltr"}),
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "source_type": forms.Select(attrs={"class": "form-select"}),
            "phone": forms.TextInput(attrs={"class": "form-control", "dir": "ltr"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }
        error_messages = {
            "code": {
                "required": "كود المورّد مطلوب.",
                "unique": "يوجد مورّد مسجل بنفس الكود بالفعل.",
            },
            "name": {"required": "اسم المورّد مطلوب."},
            "source_type": {"required": "نوع المصدر مطلوب."},
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["customer_segment"].required = False
        if not self.instance.pk and "customer_segment" not in self.data:
            self.fields["customer_segment"].initial = CustomerSegment.GENERAL
        if not self.instance.pk and "is_active" not in self.data:
            self.fields["is_active"].initial = True

    def clean_customer_segment(self):
        return self.cleaned_data.get("customer_segment") or CustomerSegment.GENERAL

    def clean_code(self):
        return (self.cleaned_data.get("code") or "").strip()

    def clean_name(self):
        return (self.cleaned_data.get("name") or "").strip()

    def clean_phone(self):
        return (self.cleaned_data.get("phone") or "").strip() or None

    def clean(self):
        cleaned = super().clean()
        code = cleaned.get("code")
        if code:
            qs = Supplier.objects.filter(code__iexact=code)
            if self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                self.add_error("code", "يوجد مورّد مسجل بنفس الكود بالفعل.")
        return cleaned
