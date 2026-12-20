from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError

from accounts.models import AppUser
from accounts.services.exceptions import AccountsValidationError
from core.db import run_in_immediate_tx


def _validate_user_fields(*, username: str, full_name: str, instance_pk=None) -> tuple[str, str]:
    normalized_username = (username or "").strip()
    normalized_name = (full_name or "").strip()
    if not normalized_username:
        raise AccountsValidationError("اسم المستخدم مطلوب.", field="username")
    if not normalized_name:
        raise AccountsValidationError("الاسم الكامل مطلوب.", field="full_name")

    qs = AppUser.objects.filter(username__iexact=normalized_username)
    if instance_pk is not None:
        qs = qs.exclude(pk=instance_pk)
    if qs.exists():
        raise AccountsValidationError("يوجد مستخدم مسجل بنفس اسم المستخدم بالفعل.", field="username")
    return normalized_username, normalized_name


def _validate_deactivation_allowed(current: AppUser, is_active: bool, *, actor=None):
    if is_active:
        return
    if actor is not None and actor.pk == current.pk:
        raise AccountsValidationError(
            "لا يمكنك تعطيل حسابك الحالي أثناء تسجيل الدخول.",
            field="is_active",
        )
    if not AppUser.objects.filter(is_active=True).exclude(pk=current.pk).exists():
        raise AccountsValidationError(
            "يجب أن يظل مستخدم نشط واحد على الأقل في النظام.",
            field="is_active",
        )


def create_user(
    *,
    username: str,
    full_name: str,
    password: str,
    is_active: bool = True,
    is_staff: bool = False,
) -> AppUser:
    def _tx():
        normalized_username, normalized_name = _validate_user_fields(
            username=username,
            full_name=full_name,
        )
        if not password:
            raise AccountsValidationError("كلمة المرور مطلوبة.", field="password")

        user = AppUser(
            username=normalized_username,
            full_name=normalized_name,
            is_active=bool(is_active),
            is_staff=bool(is_staff),
        )
        try:
            validate_password(password, user=user)
        except DjangoValidationError as exc:
            raise AccountsValidationError(" ".join(exc.messages), field="password") from exc

        user.set_password(password)
        try:
            user.full_clean()
            user.save()
        except IntegrityError as exc:
            raise AccountsValidationError("تعذر إنشاء الحساب بسبب تعارض مع قيود قاعدة البيانات.") from exc
        return user

    return run_in_immediate_tx(_tx)


def update_user(
    user: AppUser,
    *,
    username: str,
    full_name: str,
    is_active: bool = True,
    is_staff: bool = False,
    password: str | None = None,
    actor=None,
) -> AppUser:
    def _tx():
        current = AppUser.objects.get(pk=user.pk)
        normalized_username, normalized_name = _validate_user_fields(
            username=username,
            full_name=full_name,
            instance_pk=current.pk,
        )
        _validate_deactivation_allowed(current, bool(is_active), actor=actor)

        current.username = normalized_username
        current.full_name = normalized_name
        current.is_active = bool(is_active)
        current.is_staff = bool(is_staff)

        if password:
            try:
                validate_password(password, user=current)
            except DjangoValidationError as exc:
                raise AccountsValidationError(" ".join(exc.messages), field="new_password") from exc
            current.set_password(password)

        try:
            current.full_clean()
            current.save()
        except IntegrityError as exc:
            raise AccountsValidationError("تعذر تحديث بيانات المستخدم بسبب تعارض مع قيود قاعدة البيانات.") from exc
        return current

    return run_in_immediate_tx(_tx)


def set_user_active(user: AppUser, is_active: bool, *, actor=None) -> AppUser:
    def _tx():
        current = AppUser.objects.get(pk=user.pk)
        _validate_deactivation_allowed(current, bool(is_active), actor=actor)
        current.is_active = bool(is_active)
        current.full_clean()
        current.save()
        return current

    return run_in_immediate_tx(_tx)
