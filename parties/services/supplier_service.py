from django.db import IntegrityError
from django.db.models import ProtectedError

from core.db import run_in_immediate_tx
from parties.models import Supplier, SupplierSourceType
from parties.services.exceptions import PartiesProtectedError, PartiesValidationError


def _validate_supplier_rules(
    *,
    code: str,
    name: str,
    source_type: str,
    instance_pk=None,
) -> tuple[str, str]:
    normalized_code = (code or "").strip()
    normalized_name = (name or "").strip()

    if not normalized_code:
        raise PartiesValidationError("كود المورّد مطلوب.", field="code")
    if not normalized_name:
        raise PartiesValidationError("اسم المورّد مطلوب.", field="name")
    if source_type not in SupplierSourceType.values:
        raise PartiesValidationError("نوع المصدر غير صالح.", field="source_type")

    qs = Supplier.objects.filter(code__iexact=normalized_code)
    if instance_pk is not None:
        qs = qs.exclude(pk=instance_pk)
    if qs.exists():
        raise PartiesValidationError("يوجد مورّد مسجل بنفس الكود بالفعل.", field="code")

    return normalized_code, normalized_name


def create_supplier(
    *,
    code: str,
    name: str,
    source_type: str,
    phone: str | None = None,
    is_active: bool = True,
) -> Supplier:
    def _tx():
        normalized_code, normalized_name = _validate_supplier_rules(
            code=code,
            name=name,
            source_type=source_type,
        )
        supplier = Supplier(
            code=normalized_code,
            name=normalized_name,
            source_type=source_type,
            phone=(phone or "").strip() or None,
            is_active=bool(is_active),
        )
        try:
            supplier.full_clean()
            supplier.save()
        except IntegrityError as exc:
            raise PartiesValidationError("تعذر حفظ بيانات المورّد بسبب تعارض مع قيود قاعدة البيانات.") from exc
        return supplier

    return run_in_immediate_tx(_tx)


def update_supplier(
    supplier: Supplier,
    *,
    code: str,
    name: str,
    source_type: str,
    phone: str | None = None,
    is_active: bool = True,
) -> Supplier:
    def _tx():
        current = Supplier.objects.get(pk=supplier.pk)
        normalized_code, normalized_name = _validate_supplier_rules(
            code=code,
            name=name,
            source_type=source_type,
            instance_pk=current.pk,
        )
        current.code = normalized_code
        current.name = normalized_name
        current.source_type = source_type
        current.phone = (phone or "").strip() or None
        current.is_active = bool(is_active)
        try:
            current.full_clean()
            current.save()
        except IntegrityError as exc:
            raise PartiesValidationError("تعذر تحديث بيانات المورّد بسبب تعارض مع قيود قاعدة البيانات.") from exc
        return current

    return run_in_immediate_tx(_tx)


def set_supplier_active(supplier: Supplier, is_active: bool) -> Supplier:
    def _tx():
        current = Supplier.objects.get(pk=supplier.pk)
        current.is_active = bool(is_active)
        current.full_clean()
        current.save()
        return current

    return run_in_immediate_tx(_tx)


def delete_supplier(supplier: Supplier) -> None:
    def _tx():
        current = Supplier.objects.get(pk=supplier.pk)
        if current.receiving_batches.exists():
            raise PartiesProtectedError("لا يمكن حذف المورّد لارتباطه بدفعات استلام مسجلة.")
        try:
            current.delete()
        except (ProtectedError, IntegrityError) as exc:
            raise PartiesProtectedError("لا يمكن حذف المورّد لارتباطه بسجلات أخرى في النظام.") from exc

    return run_in_immediate_tx(_tx)
