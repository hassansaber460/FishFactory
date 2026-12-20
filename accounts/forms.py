from django import forms
from django.contrib.auth.forms import UserChangeForm, UserCreationForm
from django.core.exceptions import ValidationError

from accounts.models import AppUser
from catalog.forms import ArabicModelFormMixin


class AppUserCreateForm(ArabicModelFormMixin, forms.ModelForm):
    password = forms.CharField(
        label="كلمة المرور",
        strip=False,
        widget=forms.PasswordInput(attrs={"class": "form-control", "autocomplete": "new-password"}),
        error_messages={"required": "كلمة المرور مطلوبة."},
    )
    password_confirm = forms.CharField(
        label="تأكيد كلمة المرور",
        strip=False,
        widget=forms.PasswordInput(attrs={"class": "form-control", "autocomplete": "new-password"}),
        error_messages={"required": "تأكيد كلمة المرور مطلوب."},
    )

    class Meta:
        model = AppUser
        fields = ["username", "full_name", "is_active", "is_staff"]
        widgets = {
            "username": forms.TextInput(attrs={"class": "form-control", "dir": "ltr"}),
            "full_name": forms.TextInput(attrs={"class": "form-control"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "is_staff": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }
        error_messages = {
            "username": {
                "required": "اسم المستخدم مطلوب.",
                "unique": "يوجد مستخدم مسجل بنفس اسم المستخدم بالفعل.",
            },
            "full_name": {"required": "الاسم الكامل مطلوب."},
        }

    def clean_username(self):
        return (self.cleaned_data.get("username") or "").strip()

    def clean_full_name(self):
        return (self.cleaned_data.get("full_name") or "").strip()

    def clean(self):
        cleaned = super().clean()
        username = cleaned.get("username")
        if username and AppUser.objects.filter(username__iexact=username).exists():
            self.add_error("username", "يوجد مستخدم مسجل بنفس اسم المستخدم بالفعل.")
        p1 = cleaned.get("password")
        p2 = cleaned.get("password_confirm")
        if p1 and p2 and p1 != p2:
            self.add_error("password_confirm", "كلمتا المرور غير متطابقتين.")
        return cleaned


class AppUserUpdateForm(ArabicModelFormMixin, forms.ModelForm):
    new_password = forms.CharField(
        label="كلمة المرور الجديدة (اختياري)",
        required=False,
        strip=False,
        widget=forms.PasswordInput(attrs={"class": "form-control", "autocomplete": "new-password"}),
        help_text="اترك الحقل فارغاً للإبقاء على كلمة المرور الحالية.",
    )
    new_password_confirm = forms.CharField(
        label="تأكيد كلمة المرور الجديدة",
        required=False,
        strip=False,
        widget=forms.PasswordInput(attrs={"class": "form-control", "autocomplete": "new-password"}),
    )

    class Meta:
        model = AppUser
        fields = ["username", "full_name", "is_active", "is_staff"]
        widgets = {
            "username": forms.TextInput(attrs={"class": "form-control", "dir": "ltr"}),
            "full_name": forms.TextInput(attrs={"class": "form-control"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "is_staff": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }
        error_messages = {
            "username": {
                "required": "اسم المستخدم مطلوب.",
                "unique": "يوجد مستخدم مسجل بنفس اسم المستخدم بالفعل.",
            },
            "full_name": {"required": "الاسم الكامل مطلوب."},
        }

    def clean_username(self):
        return (self.cleaned_data.get("username") or "").strip()

    def clean_full_name(self):
        return (self.cleaned_data.get("full_name") or "").strip()

    def clean(self):
        cleaned = super().clean()
        username = cleaned.get("username")
        if username:
            qs = AppUser.objects.filter(username__iexact=username)
            if self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                self.add_error("username", "يوجد مستخدم مسجل بنفس اسم المستخدم بالفعل.")
        p1 = cleaned.get("new_password")
        p2 = cleaned.get("new_password_confirm")
        if p1 and p1 != p2:
            self.add_error("new_password_confirm", "كلمتا المرور غير متطابقتين.")
        elif p2 and not p1:
            self.add_error("new_password", "أدخل كلمة المرور الجديدة أولاً.")
        return cleaned


class AppUserAdminCreationForm(UserCreationForm):
    class Meta(UserCreationForm.Meta):
        model = AppUser
        fields = ("username", "full_name")

    def clean_username(self):
        username = (self.cleaned_data.get("username") or "").strip()
        if AppUser.objects.filter(username__iexact=username).exists():
            raise ValidationError("يوجد مستخدم مسجل بنفس اسم المستخدم بالفعل.")
        return username


class AppUserAdminChangeForm(UserChangeForm):
    class Meta:
        model = AppUser
        fields = ("username", "full_name", "is_active", "is_staff", "is_superuser", "groups", "user_permissions")

    def __init__(self, *args, current_user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.current_user = current_user

    def clean_username(self):
        username = (self.cleaned_data.get("username") or "").strip()
        qs = AppUser.objects.filter(username__iexact=username)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise ValidationError("يوجد مستخدم مسجل بنفس اسم المستخدم بالفعل.")
        return username

    def clean_is_active(self):
        is_active = self.cleaned_data.get("is_active")
        if self.instance.pk and not is_active:
            if self.current_user is not None and self.current_user.pk == self.instance.pk:
                raise ValidationError("لا يمكنك تعطيل حسابك الحالي أثناء تسجيل الدخول.")
            if not AppUser.objects.filter(is_active=True).exclude(pk=self.instance.pk).exists():
                raise ValidationError("يجب أن يظل مستخدم نشط واحد على الأقل في النظام.")
        return is_active
