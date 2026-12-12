from decimal import Decimal, InvalidOperation

from django.db import IntegrityError

from catalog.models import Currency, ExchangeRate
from catalog.services.exceptions import CatalogValidationError
from core.db import immediate_tx


@immediate_tx
def create_exchange_rate(
    *,
    from_currency: Currency,
    to_currency: Currency,
    rate,
    effective_at,
    source: str | None = None,
) -> ExchangeRate:
    """Create a new immutable historical exchange rate entry without overwriting prior rates."""
    if from_currency is None:
        raise CatalogValidationError("العملة المحول منها مطلوبة.", field="from_currency")
    if to_currency is None:
        raise CatalogValidationError("العملة المحول إليها مطلوبة.", field="to_currency")
    if from_currency.pk == to_currency.pk:
        raise CatalogValidationError(
            "يجب أن تكون العملة المحول منها مختلفة عن العملة المحول إليها.",
            field="to_currency",
        )

    try:
        decimal_rate = rate if isinstance(rate, Decimal) else Decimal(str(rate))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise CatalogValidationError("صيغة سعر الصرف غير صالحة.", field="rate") from exc

    if decimal_rate <= Decimal("0"):
        raise CatalogValidationError("يجب أن يكون سعر الصرف أكبر من صفر.", field="rate")

    if effective_at is None:
        raise CatalogValidationError("تاريخ ووقت السريان مطلوب.", field="effective_at")

    if ExchangeRate.objects.filter(
        from_currency=from_currency,
        to_currency=to_currency,
        effective_at=effective_at,
    ).exists():
        raise CatalogValidationError(
            "يوجد سعر صرف مسجل بالفعل لنفس زوج العملات في نفس تاريخ ووقت السريان."
        )

    normalized_source = (source or "").strip() or None
    exchange_rate = ExchangeRate(
        from_currency=from_currency,
        to_currency=to_currency,
        rate=decimal_rate,
        effective_at=effective_at,
        source=normalized_source,
    )
    try:
        exchange_rate.save()  # save() runs full_clean()
    except IntegrityError as exc:
        raise CatalogValidationError(
            "تعذر حفظ سعر الصرف بسبب تعارض مع قيود قاعدة البيانات."
        ) from exc
    return exchange_rate
