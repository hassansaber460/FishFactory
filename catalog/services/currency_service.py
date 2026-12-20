from django.db import IntegrityError
from django.db.models import ProtectedError

from catalog.models import Currency
from catalog.services.exceptions import CatalogProtectedError, CatalogValidationError
from core.db import immediate_tx


def _validate_currency_rules(
    *,
    code: str,
    name: str,
    symbol: str,
    decimal_places: int,
    is_base_currency: bool,
    instance_pk=None,
):
    if not code:
        raise CatalogValidationError("رمز العملة مطلوب.", field="code")
    if not name:
        raise CatalogValidationError("اسم العملة مطلوب.", field="name")
    if not symbol:
        raise CatalogValidationError("رمز العرض المختصر مطلوب.", field="symbol")
    if decimal_places is None or decimal_places < 0 or decimal_places > Currency.MAX_DECIMAL_PLACES:
        raise CatalogValidationError(
            f"عدد المنازل العشرية يجب أن يكون بين 0 و {Currency.MAX_DECIMAL_PLACES}.",
            field="decimal_places",
        )

    code_qs = Currency.objects.filter(code=code)
    if instance_pk is not None:
        code_qs = code_qs.exclude(pk=instance_pk)
    if code_qs.exists():
        raise CatalogValidationError("يوجد عملة مسجلة بنفس الرمز بالفعل.", field="code")

    if is_base_currency:
        base_qs = Currency.objects.filter(is_base_currency=True)
        if instance_pk is not None:
            base_qs = base_qs.exclude(pk=instance_pk)
        if base_qs.exists():
            raise CatalogValidationError(
                "توجد عملة أساسية مسجلة بالفعل؛ لا يمكن تعيين أكثر من عملة أساسية واحدة.",
                field="is_base_currency",
            )


@immediate_tx
def create_currency(*, code: str, name: str, symbol: str, decimal_places: int, is_base_currency: bool) -> Currency:
    normalized_code = (code or "").strip().upper()
    normalized_name = (name or "").strip()
    normalized_symbol = (symbol or "").strip()

    _validate_currency_rules(
        code=normalized_code,
        name=normalized_name,
        symbol=normalized_symbol,
        decimal_places=decimal_places,
        is_base_currency=bool(is_base_currency),
    )

    currency = Currency(
        code=normalized_code,
        name=normalized_name,
        symbol=normalized_symbol,
        decimal_places=decimal_places,
        is_base_currency=bool(is_base_currency),
    )
    try:
        currency.save()  # save() runs full_clean()
    except IntegrityError as exc:
        raise CatalogValidationError("تعذر حفظ العملة بسبب تعارض مع قيود قاعدة البيانات.") from exc
    return currency


@immediate_tx
def update_currency(
    currency: Currency,
    *,
    code: str,
    name: str,
    symbol: str,
    decimal_places: int,
    is_base_currency: bool,
) -> Currency:
    normalized_code = (code or "").strip().upper()
    normalized_name = (name or "").strip()
    normalized_symbol = (symbol or "").strip()

    _validate_currency_rules(
        code=normalized_code,
        name=normalized_name,
        symbol=normalized_symbol,
        decimal_places=decimal_places,
        is_base_currency=bool(is_base_currency),
        instance_pk=currency.pk,
    )

    currency.code = normalized_code
    currency.name = normalized_name
    currency.symbol = normalized_symbol
    currency.decimal_places = decimal_places
    currency.is_base_currency = bool(is_base_currency)

    try:
        currency.save()  # save() runs full_clean()
    except IntegrityError as exc:
        raise CatalogValidationError("تعذر تحديث العملة بسبب تعارض مع قيود قاعدة البيانات.") from exc
    return currency


@immediate_tx
def delete_currency(currency: Currency) -> None:
    if (
        currency.exchange_rates_from.exists()
        or currency.exchange_rates_to.exists()
        or currency.customers.exists()
        or currency.sales_invoices.exists()
    ):
        raise CatalogProtectedError(
            "لا يمكن حذف هذه العملة لارتباطها بأسعار صرف أو عملاء أو فواتير بيع."
        )
    try:
        currency.delete()
    except (ProtectedError, IntegrityError) as exc:
        raise CatalogProtectedError(
            "لا يمكن حذف هذه العملة لارتباطها بسجلات أخرى في النظام."
        ) from exc
