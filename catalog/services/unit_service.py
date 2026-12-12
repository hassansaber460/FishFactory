from decimal import Decimal, InvalidOperation

from django.db import IntegrityError
from django.db.models import ProtectedError

from catalog.models import UnitOfMeasure
from catalog.services.exceptions import CatalogProtectedError, CatalogValidationError
from core.db import immediate_tx

# Single source of truth: the model's choices (WEIGHT, COUNT, PACKAGING).
ALLOWED_UNIT_TYPES = tuple(UnitOfMeasure.UnitType.values)


def _parse_positive_factor(value) -> Decimal:
    try:
        factor = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise CatalogValidationError("صيغة معامل التحويل غير صالحة.", field="factor_to_base") from exc
    if factor <= Decimal("0"):
        raise CatalogValidationError(
            "يجب أن يكون معامل التحويل للوحدة الأساسية أكبر من صفر.",
            field="factor_to_base",
        )
    return factor


def _validate_unit_rules(*, code: str, name: str, symbol: str, unit_type: str, factor_to_base, instance_pk=None) -> Decimal:
    if not code:
        raise CatalogValidationError("رمز الوحدة مطلوب.", field="code")
    if not name:
        raise CatalogValidationError("اسم الوحدة مطلوب.", field="name")
    if not symbol:
        raise CatalogValidationError("الرمز المختصر مطلوب.", field="symbol")
    if unit_type not in ALLOWED_UNIT_TYPES:
        raise CatalogValidationError(
            f"نوع الوحدة المعتمد يجب أن يكون {' أو '.join(ALLOWED_UNIT_TYPES)} فقط.",
            field="unit_type",
        )

    code_qs = UnitOfMeasure.objects.filter(code=code)
    if instance_pk is not None:
        code_qs = code_qs.exclude(pk=instance_pk)
    if code_qs.exists():
        raise CatalogValidationError("توجد وحدة قياس مسجلة بنفس الرمز بالفعل.", field="code")

    return _parse_positive_factor(factor_to_base)


@immediate_tx
def create_unit(
    *,
    code: str,
    name: str,
    symbol: str,
    unit_type: str,
    factor_to_base,
    is_base_unit: bool,
) -> UnitOfMeasure:
    normalized_code = (code or "").strip()
    normalized_name = (name or "").strip()
    normalized_symbol = (symbol or "").strip()
    normalized_type = (unit_type or "").strip().upper()
    factor = _validate_unit_rules(
        code=normalized_code,
        name=normalized_name,
        symbol=normalized_symbol,
        unit_type=normalized_type,
        factor_to_base=factor_to_base,
    )

    unit = UnitOfMeasure(
        code=normalized_code,
        name=normalized_name,
        symbol=normalized_symbol,
        unit_type=normalized_type,
        factor_to_base=factor,
        is_base_unit=bool(is_base_unit),
    )
    try:
        unit.save()  # save() runs full_clean()
    except IntegrityError as exc:
        raise CatalogValidationError("تعذر حفظ وحدة القياس بسبب تعارض مع قيود قاعدة البيانات.") from exc
    return unit


@immediate_tx
def update_unit(
    unit: UnitOfMeasure,
    *,
    code: str,
    name: str,
    symbol: str,
    unit_type: str,
    factor_to_base,
    is_base_unit: bool,
) -> UnitOfMeasure:
    normalized_code = (code or "").strip()
    normalized_name = (name or "").strip()
    normalized_symbol = (symbol or "").strip()
    normalized_type = (unit_type or "").strip().upper()
    factor = _validate_unit_rules(
        code=normalized_code,
        name=normalized_name,
        symbol=normalized_symbol,
        unit_type=normalized_type,
        factor_to_base=factor_to_base,
        instance_pk=unit.pk,
    )

    unit.code = normalized_code
    unit.name = normalized_name
    unit.symbol = normalized_symbol
    unit.unit_type = normalized_type
    unit.factor_to_base = factor
    unit.is_base_unit = bool(is_base_unit)

    try:
        unit.save()  # save() runs full_clean()
    except IntegrityError as exc:
        raise CatalogValidationError("تعذر تحديث وحدة القياس بسبب تعارض مع قيود قاعدة البيانات.") from exc
    return unit


@immediate_tx
def delete_unit(unit: UnitOfMeasure) -> None:
    if unit.fish_sizes.exists():
        raise CatalogProtectedError(
            "لا يمكن حذف وحدة القياس لارتباطها بمقاسات أنواع السمك."
        )
    try:
        unit.delete()
    except (ProtectedError, IntegrityError) as exc:
        raise CatalogProtectedError(
            "لا يمكن حذف وحدة القياس لارتباطها بسجلات أخرى في النظام."
        ) from exc
