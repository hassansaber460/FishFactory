from django.db import IntegrityError
from django.db.models import ProtectedError

from core.db import run_in_immediate_tx
from parties.models import Customer, CustomerSegment, CustomerType
from parties.services.exceptions import PartiesProtectedError, PartiesValidationError


def _validate_customer_rules(
    *,
    code: str,
    name: str,
    customer_type: str,
    default_currency,
    instance_pk=None,
) -> tuple[str, str]:
    normalized_code = (code or "").strip()
    normalized_name = (name or "").strip()

    if not normalized_code:
        raise PartiesValidationError("كود العميل مطلوب.", field="code")
    if not normalized_name:
        raise PartiesValidationError("اسم العميل مطلوب.", field="name")
    if customer_type not in CustomerType.values:
        raise PartiesValidationError("نوع العميل غير صالح.", field="customer_type")
    if default_currency is None:
        raise PartiesValidationError("العملة الافتراضية للعميل مطلوبة.", field="default_currency")

    qs = Customer.objects.filter(code__iexact=normalized_code)
    if instance_pk is not None:
        qs = qs.exclude(pk=instance_pk)
    if qs.exists():
        raise PartiesValidationError("يوجد عميل مسجل بنفس الكود بالفعل.", field="code")

    return normalized_code, normalized_name


def create_customer(
    *,
    code: str,
    name: str,
    customer_type: str,
    default_currency,
    customer_segment: str = CustomerSegment.GENERAL,
    country: str | None = None,
    phone: str | None = None,
    address: str | None = None,
    is_active: bool = True,
) -> Customer:
    def _tx():
        normalized_code, normalized_name = _validate_customer_rules(
            code=code,
            name=name,
            customer_type=customer_type,
            default_currency=default_currency,
        )
        seg = customer_segment if customer_segment in CustomerSegment.values else CustomerSegment.GENERAL
        eff_country = (country or "").strip() or ("عمان" if customer_type == CustomerType.LOCAL else None)
        customer = Customer(
            code=normalized_code,
            name=normalized_name,
            customer_type=customer_type,
            customer_segment=seg,
            default_currency=default_currency,
            country=eff_country,
            phone=(phone or "").strip() or None,
            address=(address or "").strip() or None,
            is_active=bool(is_active),
        )
        try:
            customer.full_clean()
            customer.save()
        except IntegrityError as exc:
            raise PartiesValidationError("تعذر حفظ بيانات العميل بسبب تعارض مع قيود قاعدة البيانات.") from exc
        return customer

    return run_in_immediate_tx(_tx)


def update_customer(
    customer: Customer,
    *,
    code: str,
    name: str,
    customer_type: str,
    default_currency,
    customer_segment: str | None = None,
    country: str | None = None,
    phone: str | None = None,
    address: str | None = None,
    is_active: bool = True,
) -> Customer:
    def _tx():
        current = Customer.objects.get(pk=customer.pk)
        normalized_code, normalized_name = _validate_customer_rules(
            code=code,
            name=name,
            customer_type=customer_type,
            default_currency=default_currency,
            instance_pk=current.pk,
        )
        current.code = normalized_code
        current.name = normalized_name
        current.customer_type = customer_type
        if customer_segment in CustomerSegment.values:
            current.customer_segment = customer_segment
        current.default_currency = default_currency
        current.country = (country or "").strip() or None
        current.phone = (phone or "").strip() or None
        current.address = (address or "").strip() or None
        current.is_active = bool(is_active)
        try:
            current.full_clean()
            current.save()
        except IntegrityError as exc:
            raise PartiesValidationError("تعذر تحديث بيانات العميل بسبب تعارض مع قيود قاعدة البيانات.") from exc
        return current

    return run_in_immediate_tx(_tx)


def set_customer_active(customer: Customer, is_active: bool) -> Customer:
    def _tx():
        current = Customer.objects.get(pk=customer.pk)
        current.is_active = bool(is_active)
        current.full_clean()
        current.save()
        return current

    return run_in_immediate_tx(_tx)


def delete_customer(customer: Customer) -> None:
    def _tx():
        current = Customer.objects.get(pk=customer.pk)
        if current.sales_invoices.exists():
            raise PartiesProtectedError("لا يمكن حذف العميل لارتباطه بفواتير بيع مسجلة.")
        try:
            current.delete()
        except (ProtectedError, IntegrityError) as exc:
            raise PartiesProtectedError("لا يمكن حذف العميل لارتباطه بسجلات أخرى في النظام.") from exc

    return run_in_immediate_tx(_tx)
