from django.db import IntegrityError

from catalog.models import FishSpecies
from catalog.services.exceptions import CatalogValidationError
from core.db import immediate_tx


def _validate_species_rules(*, code: str, name_ar: str, instance_pk=None):
    if not code:
        raise CatalogValidationError("رمز نوع السمك مطلوب.", field="code")
    if not name_ar:
        raise CatalogValidationError("الاسم بالعربية مطلوب.", field="name_ar")

    qs = FishSpecies.objects.filter(code=code)
    if instance_pk is not None:
        qs = qs.exclude(pk=instance_pk)
    if qs.exists():
        raise CatalogValidationError("يوجد نوع سمك مسجل بنفس الرمز بالفعل.", field="code")


@immediate_tx
def create_species(
    *,
    code: str,
    name_ar: str,
    name_en: str | None = None,
    scientific_name: str | None = None,
    is_active: bool = True,
) -> FishSpecies:
    normalized_code = (code or "").strip()
    normalized_name_ar = (name_ar or "").strip()
    _validate_species_rules(code=normalized_code, name_ar=normalized_name_ar)

    species = FishSpecies(
        code=normalized_code,
        name_ar=normalized_name_ar,
        name_en=(name_en or "").strip() or None,
        scientific_name=(scientific_name or "").strip() or None,
        is_active=bool(is_active),
    )
    try:
        species.full_clean()
        species.save()
    except IntegrityError as exc:
        raise CatalogValidationError("تعذر حفظ نوع السمك بسبب تعارض مع قيود قاعدة البيانات.") from exc
    return species


@immediate_tx
def update_species(
    species: FishSpecies,
    *,
    code: str,
    name_ar: str,
    name_en: str | None = None,
    scientific_name: str | None = None,
    is_active: bool = True,
) -> FishSpecies:
    normalized_code = (code or "").strip()
    normalized_name_ar = (name_ar or "").strip()
    _validate_species_rules(code=normalized_code, name_ar=normalized_name_ar, instance_pk=species.pk)

    species.code = normalized_code
    species.name_ar = normalized_name_ar
    species.name_en = (name_en or "").strip() or None
    species.scientific_name = (scientific_name or "").strip() or None
    species.is_active = bool(is_active)

    try:
        species.full_clean()
        species.save()
    except IntegrityError as exc:
        raise CatalogValidationError("تعذر تحديث نوع السمك بسبب تعارض مع قيود قاعدة البيانات.") from exc
    return species


@immediate_tx
def set_species_active(species: FishSpecies, is_active: bool) -> FishSpecies:
    species.is_active = bool(is_active)
    species.save(update_fields=["is_active"])
    return species
