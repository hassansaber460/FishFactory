from django.db import IntegrityError
from django.db.models import ProtectedError

from catalog.models import Size
from catalog.services.exceptions import CatalogProtectedError, CatalogValidationError
from core.db import immediate_tx


def _validate_size_rules(*, code: str, name_ar: str, sort_order: int, instance_pk=None):
    if not code:
        raise CatalogValidationError("رمز المقاس مطلوب.", field="code")
    if not name_ar:
        raise CatalogValidationError("الاسم بالعربية مطلوب.", field="name_ar")
    if sort_order is None:
        raise CatalogValidationError("ترتيب العرض مطلوب.", field="sort_order")

    qs = Size.objects.filter(code=code)
    if instance_pk is not None:
        qs = qs.exclude(pk=instance_pk)
    if qs.exists():
        raise CatalogValidationError("يوجد مقاس مسجل بنفس الرمز بالفعل.", field="code")


@immediate_tx
def create_size(*, code: str, name_ar: str, sort_order: int) -> Size:
    normalized_code = (code or "").strip()
    normalized_name_ar = (name_ar or "").strip()
    _validate_size_rules(code=normalized_code, name_ar=normalized_name_ar, sort_order=sort_order)

    size = Size(
        code=normalized_code,
        name_ar=normalized_name_ar,
        sort_order=sort_order,
    )
    try:
        size.full_clean()
        size.save()
    except IntegrityError as exc:
        raise CatalogValidationError("تعذر حفظ المقاس بسبب تعارض مع قيود قاعدة البيانات.") from exc
    return size


@immediate_tx
def update_size(size: Size, *, code: str, name_ar: str, sort_order: int) -> Size:
    normalized_code = (code or "").strip()
    normalized_name_ar = (name_ar or "").strip()
    _validate_size_rules(
        code=normalized_code,
        name_ar=normalized_name_ar,
        sort_order=sort_order,
        instance_pk=size.pk,
    )

    size.code = normalized_code
    size.name_ar = normalized_name_ar
    size.sort_order = sort_order

    try:
        size.full_clean()
        size.save()
    except IntegrityError as exc:
        raise CatalogValidationError("تعذر تحديث المقاس بسبب تعارض مع قيود قاعدة البيانات.") from exc
    return size


@immediate_tx
def delete_size(size: Size) -> None:
    if size.fish_sizes.exists():
        raise CatalogProtectedError(
            "لا يمكن حذف هذا المقاس لارتباطه بمقاسات أنواع السمك."
        )
    try:
        size.delete()
    except (ProtectedError, IntegrityError) as exc:
        raise CatalogProtectedError(
            "لا يمكن حذف هذا المقاس لارتباطه بسجلات أخرى في النظام."
        ) from exc
