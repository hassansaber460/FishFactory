from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.db.models import ProtectedError

from catalog.models import StorageLocation
from catalog.services.exceptions import CatalogProtectedError, CatalogValidationError
from core.db import immediate_tx


def _raise_from_validation_error(exc: ValidationError):
    if hasattr(exc, "message_dict") and exc.message_dict:
        for field, msgs in exc.message_dict.items():
            msg = msgs[0] if isinstance(msgs, (list, tuple)) and msgs else str(msgs)
            raise CatalogValidationError(msg, field=None if field == "__all__" else field) from exc
    msg = exc.messages[0] if getattr(exc, "messages", None) else str(exc)
    raise CatalogValidationError(msg) from exc


@immediate_tx
def create_storage_location(
    *,
    parent: StorageLocation | None,
    code: str,
    name: str,
    location_type: str,
    capacity_kg=None,
    temperature_min=None,
    temperature_max=None,
    is_active: bool = True,
) -> StorageLocation:
    normalized_code = (code or "").strip()
    normalized_name = (name or "").strip()
    if not normalized_code:
        raise CatalogValidationError("كود الموقع مطلوب.", field="code")
    if not normalized_name:
        raise CatalogValidationError("اسم الموقع مطلوب.", field="name")
    if StorageLocation.objects.filter(code=normalized_code).exists():
        raise CatalogValidationError("يوجد موقع تخزين مسجل بنفس الكود بالفعل.", field="code")

    location = StorageLocation(
        parent=parent,
        code=normalized_code,
        name=normalized_name,
        location_type=location_type,
        capacity_kg=capacity_kg,
        temperature_min=temperature_min,
        temperature_max=temperature_max,
        is_active=bool(is_active),
    )
    try:
        location.save()
    except ValidationError as exc:
        _raise_from_validation_error(exc)
    except IntegrityError as exc:
        raise CatalogValidationError("تعذر حفظ موقع التخزين بسبب تعارض مع قيود قاعدة البيانات.") from exc
    return location


@immediate_tx
def update_storage_location(
    location: StorageLocation,
    *,
    parent: StorageLocation | None,
    code: str,
    name: str,
    location_type: str,
    capacity_kg=None,
    temperature_min=None,
    temperature_max=None,
    is_active: bool = True,
) -> StorageLocation:
    normalized_code = (code or "").strip()
    normalized_name = (name or "").strip()
    if not normalized_code:
        raise CatalogValidationError("كود الموقع مطلوب.", field="code")
    if not normalized_name:
        raise CatalogValidationError("اسم الموقع مطلوب.", field="name")
    if StorageLocation.objects.filter(code=normalized_code).exclude(pk=location.pk).exists():
        raise CatalogValidationError("يوجد موقع تخزين مسجل بنفس الكود بالفعل.", field="code")

    if not is_active and location.balances.filter(quantity_on_hand__gt=0).exists():
        raise CatalogValidationError(
            "لا يمكن تعطيل موقع تخزين يحتوي على رصيد مخزون غير صفري.",
            field="is_active",
        )

    previous_type = (
        StorageLocation.objects.filter(pk=location.pk)
        .values_list("location_type", flat=True)
        .get()
    )
    if location_type != previous_type:
        if location.production_batches.exists() and location_type != StorageLocation.LocationType.FREEZER:
            raise CatalogValidationError(
                "لا يمكن تغيير نوع موقع التخزين لارتباطه بدفعات إنتاج تتطلب موقع فريزر (FREEZER).",
                field="location_type",
            )
        balance_types = {
            StorageLocation.LocationType.FREEZER,
            StorageLocation.LocationType.COLD_ROOM,
            StorageLocation.LocationType.POSITION,
        }
        if location.balances.filter(quantity_on_hand__gt=0).exists() and location_type not in balance_types:
            raise CatalogValidationError(
                "لا يمكن تغيير نوع الموقع إلى نوع لا يدعم أرصدة المخزون لوجود رصيد مخزون غير صفري.",
                field="location_type",
            )

    location.parent = parent
    location.code = normalized_code
    location.name = normalized_name
    location.location_type = location_type
    location.capacity_kg = capacity_kg
    location.temperature_min = temperature_min
    location.temperature_max = temperature_max
    location.is_active = bool(is_active)

    try:
        location.save()
    except ValidationError as exc:
        _raise_from_validation_error(exc)
    except IntegrityError as exc:
        raise CatalogValidationError("تعذر تحديث موقع التخزين بسبب تعارض مع قيود قاعدة البيانات.") from exc
    return location


@immediate_tx
def set_storage_location_active(location: StorageLocation, is_active: bool) -> StorageLocation:
    if not is_active and location.balances.filter(quantity_on_hand__gt=0).exists():
        raise CatalogValidationError(
            "لا يمكن تعطيل موقع تخزين يحتوي على رصيد مخزون غير صفري.",
            field="is_active",
        )
    location.is_active = bool(is_active)
    location.save()
    return location


@immediate_tx
def delete_storage_location(location: StorageLocation) -> None:
    if (
        location.children.exists()
        or location.production_batches.exists()
        or location.balances.exists()
        or location.movements_in.exists()
        or location.movements_out.exists()
    ):
        raise CatalogProtectedError(
            "لا يمكن حذف موقع التخزين لارتباطه بمواقع تابعة أو دفعات إنتاج أو أرصدة أو حركات مخزون."
        )
    try:
        location.delete()
    except (ProtectedError, IntegrityError) as exc:
        raise CatalogProtectedError(
            "لا يمكن حذف موقع التخزين لارتباطه بسجلات أخرى في النظام."
        ) from exc
