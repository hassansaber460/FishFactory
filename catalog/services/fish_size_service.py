from decimal import Decimal, InvalidOperation

from django.db import IntegrityError
from django.db.models import ProtectedError

from catalog.models import FishSize, FishSpecies, Size, UnitOfMeasure
from catalog.services.exceptions import CatalogProtectedError, CatalogValidationError
from core.db import immediate_tx


def _parse_decimal(value, field_name: str, label: str) -> Decimal:
    try:
        return value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise CatalogValidationError(f"صيغة {label} غير صالحة.", field=field_name) from exc


def _validate_fish_size_rules(
    *,
    fish_species: FishSpecies,
    size: Size,
    unit_of_measure: UnitOfMeasure,
    min_weight,
    max_weight,
    instance_pk=None,
) -> tuple[Decimal, Decimal]:
    if fish_species is None:
        raise CatalogValidationError("نوع السمك مطلوب.", field="fish_species")
    if not fish_species.is_active:
        if instance_pk is None or not FishSize.objects.filter(pk=instance_pk, fish_species_id=fish_species.pk).exists():
            raise CatalogValidationError("نوع السمك المحدد غير نشط.", field="fish_species")
    if size is None:
        raise CatalogValidationError("المقاس مطلوب.", field="size")
    if unit_of_measure is None:
        raise CatalogValidationError("وحدة القياس مطلوبة.", field="unit_of_measure")
    # min/max weight are weights: the unit must be a WEIGHT unit (no extra query).
    if unit_of_measure.unit_type != UnitOfMeasure.UnitType.WEIGHT:
        raise CatalogValidationError(
            FishSize.UNIT_MUST_BE_WEIGHT_MESSAGE, field="unit_of_measure"
        )

    min_dec = _parse_decimal(min_weight, "min_weight", "الحد الأدنى للوزن")
    max_dec = _parse_decimal(max_weight, "max_weight", "الحد الأقصى للوزن")

    if min_dec < Decimal("0"):
        raise CatalogValidationError("الحد الأدنى للوزن لا يمكن أن يكون سالباً.", field="min_weight")
    if max_dec <= Decimal("0"):
        raise CatalogValidationError("الحد الأقصى للوزن يجب أن يكون أكبر من صفر.", field="max_weight")
    if min_dec >= max_dec:
        raise CatalogValidationError(
            "يجب أن يكون الحد الأدنى للوزن أقل من الحد الأقصى للوزن.",
            field="min_weight",
        )

    dup_qs = FishSize.objects.filter(fish_species=fish_species, size=size)
    if instance_pk is not None:
        dup_qs = dup_qs.exclude(pk=instance_pk)
    if dup_qs.exists():
        raise CatalogValidationError("هذا المقاس مرتبط بالفعل بنفس نوع السمك.")

    return min_dec, max_dec


@immediate_tx
def create_fish_size(
    *,
    fish_species: FishSpecies,
    size: Size,
    unit_of_measure: UnitOfMeasure,
    min_weight,
    max_weight,
) -> FishSize:
    min_dec, max_dec = _validate_fish_size_rules(
        fish_species=fish_species,
        size=size,
        unit_of_measure=unit_of_measure,
        min_weight=min_weight,
        max_weight=max_weight,
    )

    fish_size = FishSize(
        fish_species=fish_species,
        size=size,
        unit_of_measure=unit_of_measure,
        min_weight=min_dec,
        max_weight=max_dec,
    )
    try:
        fish_size.save()  # save() runs full_clean()
    except IntegrityError as exc:
        raise CatalogValidationError("تعذر حفظ مقاس نوع السمك بسبب تعارض مع قيود قاعدة البيانات.") from exc
    return fish_size


@immediate_tx
def update_fish_size(
    fish_size: FishSize,
    *,
    fish_species: FishSpecies,
    size: Size,
    unit_of_measure: UnitOfMeasure,
    min_weight,
    max_weight,
) -> FishSize:
    min_dec, max_dec = _validate_fish_size_rules(
        fish_species=fish_species,
        size=size,
        unit_of_measure=unit_of_measure,
        min_weight=min_weight,
        max_weight=max_weight,
        instance_pk=fish_size.pk,
    )

    fish_size.fish_species = fish_species
    fish_size.size = size
    fish_size.unit_of_measure = unit_of_measure
    fish_size.min_weight = min_dec
    fish_size.max_weight = max_dec

    try:
        fish_size.save()  # save() runs full_clean()
    except IntegrityError as exc:
        raise CatalogValidationError("تعذر تحديث مقاس نوع السمك بسبب تعارض مع قيود قاعدة البيانات.") from exc
    return fish_size


@immediate_tx
def delete_fish_size(fish_size: FishSize) -> None:
    if fish_size.products.exists():
        raise CatalogProtectedError(
            "لا يمكن حذف مقاس نوع السمك لارتباطه بمنتجات مسجلة."
        )
    try:
        fish_size.delete()
    except (ProtectedError, IntegrityError) as exc:
        raise CatalogProtectedError(
            "لا يمكن حذف مقاس نوع السمك لارتباطه بسجلات أخرى في النظام."
        ) from exc
