from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin

from accounts.forms import AppUserAdminChangeForm, AppUserAdminCreationForm
from accounts.models import AppUser
from core.db import run_in_immediate_tx


@admin.register(AppUser)
class AppUserAdmin(UserAdmin):
    form = AppUserAdminChangeForm
    add_form = AppUserAdminCreationForm
    model = AppUser

    list_display = ("username", "full_name", "is_active", "is_staff", "is_superuser", "last_login")
    list_filter = ("is_active", "is_staff", "is_superuser")
    search_fields = ("username", "full_name")
    ordering = ("username",)
    filter_horizontal = ("groups", "user_permissions")
    readonly_fields = ("last_login",)

    fieldsets = (
        ("بيانات الدخول", {"fields": ("username", "password")}),
        ("البيانات الشخصية", {"fields": ("full_name",)}),
        ("الصلاحيات والحالة", {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        ("التواريخ", {"fields": ("last_login",)}),
    )
    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": ("username", "full_name", "password1", "password2", "is_active", "is_staff"),
            },
        ),
    )

    def get_form(self, request, obj=None, change=False, **kwargs):
        form_class = super().get_form(request, obj=obj, change=change, **kwargs)
        if change and issubclass(form_class, AppUserAdminChangeForm):
            class BoundAdminChangeForm(form_class):
                def __init__(self, *args, **kw):
                    super().__init__(*args, current_user=request.user, **kw)
            return BoundAdminChangeForm
        return form_class

    def has_delete_permission(self, request, obj=None):
        if obj is not None and (
            obj.pk == request.user.pk
            or not AppUser.objects.filter(is_active=True).exclude(pk=obj.pk).exists()
        ):
            return False
        return super().has_delete_permission(request, obj)

    def get_deleted_objects(self, objs, request):
        deletable_objects, model_count, perms_needed, protected = super().get_deleted_objects(
            objs, request
        )
        selected_pks = [obj.pk for obj in objs]
        if request.user.pk in selected_pks:
            protected.append("لا يمكنك حذف حسابك الحالي أثناء تسجيل الدخول.")
        if not AppUser.objects.filter(is_active=True).exclude(pk__in=selected_pks).exists():
            protected.append("يجب أن يظل مستخدم نشط واحد على الأقل في النظام.")
        return deletable_objects, model_count, perms_needed, protected

    def delete_queryset(self, request, queryset):
        def _tx():
            pks = list(queryset.values_list("pk", flat=True))
            if request.user.pk in pks:
                self.message_user(
                    request,
                    "لا يمكنك حذف حسابك الحالي أثناء تسجيل الدخول.",
                    level=messages.ERROR,
                )
                return
            if not AppUser.objects.filter(is_active=True).exclude(pk__in=pks).exists():
                self.message_user(
                    request,
                    "يجب أن يظل مستخدم نشط واحد على الأقل في النظام.",
                    level=messages.ERROR,
                )
                return
            super(AppUserAdmin, self).delete_queryset(request, queryset)

        run_in_immediate_tx(_tx)
