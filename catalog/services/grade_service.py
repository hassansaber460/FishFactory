from django.db import IntegrityError

from catalog.models import FishGrade
from catalog.services.exceptions import CatalogValidationError
from core.db import immediate_tx


def _validate_grade_rules(*, code: str, name_ar: str, sort_order: int, instance_pk=None):
    if not code:
        raise CatalogValidationError("رمز درجة الجودة مطلوب.", field="code")
    if not name_ar:
        raise CatalogValidationError("الاسم بالعربية مطلوب.", field="name_ar")
    if sort_order is None:
        raise CatalogValidationError("ترتيب العرض مطلوب.", field="sort_order")

    qs = FishGrade.objects.filter(code=code)
    if instance_pk is not None:
        qs = qs.exclude(pk=instance_pk)
    if qs.exists():
        raise CatalogValidationError("توجد درجة جودة مسجلة بنفس الرمز بالفعل.", field="code")


@immediate_tx
def create_grade(
    *,
    code: str,
    name_ar: str,
    description: str | None = None,
    sort_order: int = 1,
    is_active: bool = True,
) -> FishGrade:
    normalized_code = (code or "").strip()
    normalized_name_ar = (name_ar or "").strip()
    _validate_grade_rules(code=normalized_code, name_ar=normalized_name_ar, sort_order=sort_order)

    grade = FishGrade(
        code=normalized_code,
        name_ar=normalized_name_ar,
        description=(description or "").strip() or None,
        sort_order=sort_order,
        is_active=bool(is_active),
    )
    try:
        grade.full_clean()
        grade.save()
    except IntegrityError as exc:
        raise CatalogValidationError("تعذر حفظ درجة الجودة بسبب تعارض مع قيود قاعدة البيانات.") from exc
    return grade


@immediate_tx
def update_grade(
    grade: FishGrade,
    *,
    code: str,
    name_ar: str,
    description: str | None = None,
    sort_order: int = 1,
    is_active: bool = True,
) -> FishGrade:
    normalized_code = (code or "").strip()
    normalized_name_ar = (name_ar or "").strip()
    _validate_grade_rules(
        code=normalized_code,
        name_ar=normalized_name_ar,
        sort_order=sort_order,
        instance_pk=grade.pk,
    )

    grade.code = normalized_code
    grade.name_ar = normalized_name_ar
    grade.description = (description or "").strip() or None
    grade.sort_order = sort_order
    grade.is_active = bool(is_active)

    try:
        grade.full_clean()
        grade.save()
    except IntegrityError as exc:
        raise CatalogValidationError("تعذر تحديث درجة الجودة بسبب تعارض مع قيود قاعدة البيانات.") from exc
    return grade


@immediate_tx
def set_grade_active(grade: FishGrade, is_active: bool) -> FishGrade:
    grade.is_active = bool(is_active)
    grade.save(update_fields=["is_active"])
    return grade
