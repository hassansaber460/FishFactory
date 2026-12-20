from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.db import IntegrityError
from django.db.models import ProtectedError, Sum
from django.utils import timezone

from catalog.models import Currency, ExchangeRate, Product, StorageLocation
from core.db import run_in_immediate_tx
from inventory.models import MovementType, StockBalance, StockLot, StockLotStatus, StockMovement
from sales.models import (
    DeliveryTerm,
    ExpenseType,
    InvoiceStatus,
    PaymentType,
    SaleType,
    SalesAdditionalExpense,
    SalesInvoice,
    SalesInvoiceItem,
)
from sales.services.exceptions import SalesProtectedError, SalesValidationError


def _parse_decimal(
    value,
    field: str,
    label: str,
    *,
    max_decimals: int = 3,
    allow_zero: bool = False,
) -> Decimal:
    try:
        dec = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise SalesValidationError(f"صيغة {label} غير صالحة.", field=field) from exc
    if not dec.is_finite():
        raise SalesValidationError(f"قيمة {label} غير صالحة.", field=field)
    if allow_zero:
        if dec < Decimal("0"):
            raise SalesValidationError(f"{label} لا يمكن أن تكون سالبة.", field=field)
    else:
        if dec <= Decimal("0"):
            raise SalesValidationError(f"{label} يجب أن تكون أكبر من صفر.", field=field)
    if dec.as_tuple().exponent < -max_decimals:
        raise SalesValidationError(
            f"{label} لا يمكن أن تتجاوز {max_decimals} منازل عشرية.",
            field=field,
        )
    quantum = Decimal("1") if max_decimals == 0 else Decimal(f"1e-{max_decimals}")
    return dec.quantize(quantum)


def _currency_places(currency: Currency) -> int:
    return min(max(int(currency.decimal_places), 0), Currency.MAX_DECIMAL_PLACES)


def _round_currency_amount(amount: Decimal, currency: Currency) -> Decimal:
    places = _currency_places(currency)
    currency_quantum = Decimal("1") if places == 0 else Decimal(f"1e-{places}")
    return amount.quantize(currency_quantum, rounding=ROUND_HALF_UP)


def resolve_exchange_rate(currency: Currency, *, at_dt=None) -> Decimal | None:
    """
    Resolve conversion rate from `currency` into base currency (units of base per 1 `currency`).
    Returns 1 for base currency, looks up direct or inverse ExchangeRate history otherwise.
    """
    if currency is None:
        return None
    if currency.is_base_currency:
        return Decimal("1.0000000000")

    base = Currency.objects.filter(is_base_currency=True).first()
    if base is None:
        return None

    ref_dt = at_dt or timezone.now()

    direct = (
        ExchangeRate.objects.filter(
            from_currency=currency,
            to_currency=base,
            effective_at__lte=ref_dt,
        )
        .order_by("-effective_at", "-id")
        .first()
    )
    if direct is None:
        direct = (
            ExchangeRate.objects.filter(from_currency=currency, to_currency=base)
            .order_by("-effective_at", "-id")
            .first()
        )
    if direct is not None:
        return direct.rate.quantize(Decimal("0.0000000001"))

    inverse = (
        ExchangeRate.objects.filter(
            from_currency=base,
            to_currency=currency,
            effective_at__lte=ref_dt,
        )
        .order_by("-effective_at", "-id")
        .first()
    )
    if inverse is None:
        inverse = (
            ExchangeRate.objects.filter(from_currency=base, to_currency=currency)
            .order_by("-effective_at", "-id")
            .first()
        )
    if inverse is not None and inverse.rate > Decimal("0"):
        return (Decimal("1") / inverse.rate).quantize(Decimal("0.0000000001"), rounding=ROUND_HALF_UP)

    return None


def resolve_exchange_rate_info(currency: Currency, *, at_dt=None) -> dict:
    """
    Resolve conversion rate against the base currency along with its last-updated
    timestamp and whether that update matches today's local date.
    """
    base = Currency.objects.filter(is_base_currency=True).first()
    base_code = base.code if base is not None else ""
    base_name = base.name if base is not None else ""
    today_local = timezone.localdate()

    if currency is None:
        return {
            "rate": None,
            "updated_date": "",
            "updated_datetime": "",
            "is_today": False,
            "is_base": False,
            "base_currency_code": base_code,
            "base_currency_name": base_name,
        }
    if currency.is_base_currency:
        return {
            "rate": Decimal("1.0000000000"),
            "updated_date": today_local.strftime("%Y-%m-%d"),
            "updated_datetime": timezone.localtime().strftime("%Y-%m-%d %H:%M"),
            "is_today": True,
            "is_base": True,
            "base_currency_code": base_code,
            "base_currency_name": base_name,
        }

    if base is None:
        return {
            "rate": None,
            "updated_date": "",
            "updated_datetime": "",
            "is_today": False,
            "is_base": False,
            "base_currency_code": "",
            "base_currency_name": "",
        }

    ref_dt = at_dt or timezone.now()
    direct = (
        ExchangeRate.objects.filter(
            from_currency=currency,
            to_currency=base,
            effective_at__lte=ref_dt,
        )
        .order_by("-effective_at", "-id")
        .first()
    )
    if direct is None:
        direct = (
            ExchangeRate.objects.filter(from_currency=currency, to_currency=base)
            .order_by("-effective_at", "-id")
            .first()
        )
    if direct is not None:
        eff_local = timezone.localtime(direct.effective_at)
        return {
            "rate": direct.rate.quantize(Decimal("0.0000000001")),
            "updated_date": eff_local.strftime("%Y-%m-%d"),
            "updated_datetime": eff_local.strftime("%Y-%m-%d %H:%M"),
            "is_today": eff_local.date() == today_local,
            "is_base": False,
            "base_currency_code": base_code,
            "base_currency_name": base_name,
        }

    inverse = (
        ExchangeRate.objects.filter(
            from_currency=base,
            to_currency=currency,
            effective_at__lte=ref_dt,
        )
        .order_by("-effective_at", "-id")
        .first()
    )
    if inverse is None:
        inverse = (
            ExchangeRate.objects.filter(from_currency=base, to_currency=currency)
            .order_by("-effective_at", "-id")
            .first()
        )
    if inverse is not None and inverse.rate > Decimal("0"):
        eff_local = timezone.localtime(inverse.effective_at)
        return {
            "rate": (Decimal("1") / inverse.rate).quantize(
                Decimal("0.0000000001"), rounding=ROUND_HALF_UP
            ),
            "updated_date": eff_local.strftime("%Y-%m-%d"),
            "updated_datetime": eff_local.strftime("%Y-%m-%d %H:%M"),
            "is_today": eff_local.date() == today_local,
            "is_base": False,
            "base_currency_code": base_code,
            "base_currency_name": base_name,
        }

    return {
        "rate": None,
        "updated_date": "",
        "updated_datetime": "",
        "is_today": False,
        "is_base": False,
        "base_currency_code": base_code,
        "base_currency_name": base_name,
    }


def _validate_and_normalize_exchange_rate(currency: Currency, exchange_rate, *, invoice_date) -> Decimal:
    if currency.is_base_currency:
        if exchange_rate in (None, ""):
            return Decimal("1.0000000000")
        parsed = _parse_decimal(
            exchange_rate, "exchange_rate", "سعر الصرف", max_decimals=10, allow_zero=False
        )
        if parsed != Decimal("1"):
            raise SalesValidationError(
                "سعر الصرف للعملة الأساسية يجب أن يساوي 1.",
                field="exchange_rate",
            )
        return Decimal("1.0000000000")

    if exchange_rate in (None, ""):
        resolved = resolve_exchange_rate(currency, at_dt=invoice_date)
        if resolved is None:
            raise SalesValidationError(
                "لا يوجد سعر صرف مسجل لهذه العملة مقابل العملة الأساسية؛ أدخل سعر الصرف يدوياً أو سجّله في الكتالوج.",
                field="exchange_rate",
            )
        return resolved

    return _parse_decimal(
        exchange_rate, "exchange_rate", "سعر الصرف", max_decimals=10, allow_zero=False
    )


def get_invoice_item_dispatch_stats(item: SalesInvoiceItem) -> dict[str, Decimal]:
    if not item or not item.pk:
        return {
            "issued": Decimal("0.000"),
            "reversed": Decimal("0.000"),
            "net_dispatched": Decimal("0.000"),
            "remaining": Decimal("0.000"),
        }
    issued = (
        StockMovement.objects.filter(
            sales_invoice_item_id=item.pk,
            movement_type=MovementType.SALE_ISSUE,
        ).aggregate(total=Sum("quantity"))["total"]
        or Decimal("0.000")
    )
    reversed_qty = (
        StockMovement.objects.filter(
            sales_invoice_item_id=item.pk,
            movement_type=MovementType.REVERSAL,
            reversal_of__movement_type=MovementType.SALE_ISSUE,
        ).aggregate(total=Sum("quantity"))["total"]
        or Decimal("0.000")
    )
    net_dispatched = (issued - reversed_qty).quantize(Decimal("0.001"))
    remaining = (item.quantity - net_dispatched).quantize(Decimal("0.001"))
    return {
        "issued": issued,
        "reversed": reversed_qty,
        "net_dispatched": net_dispatched,
        "remaining": remaining,
    }


def get_invoice_net_dispatched(invoice: SalesInvoice) -> Decimal:
    if not invoice or not invoice.pk:
        return Decimal("0.000")
    issued = (
        StockMovement.objects.filter(
            sales_invoice_item__sales_invoice_id=invoice.pk,
            movement_type=MovementType.SALE_ISSUE,
        ).aggregate(total=Sum("quantity"))["total"]
        or Decimal("0.000")
    )
    reversed_qty = (
        StockMovement.objects.filter(
            sales_invoice_item__sales_invoice_id=invoice.pk,
            movement_type=MovementType.REVERSAL,
            reversal_of__movement_type=MovementType.SALE_ISSUE,
        ).aggregate(total=Sum("quantity"))["total"]
        or Decimal("0.000")
    )
    return (issued - reversed_qty).quantize(Decimal("0.001"))


def _recalculate_invoice_totals_in_tx(invoice: SalesInvoice) -> SalesInvoice:
    subtotal_raw = (
        SalesInvoiceItem.objects.filter(sales_invoice_id=invoice.pk)
        .aggregate(total=Sum("line_total"))["total"]
        or Decimal("0")
    )
    expense_raw = (
        SalesAdditionalExpense.objects.filter(sales_invoice_id=invoice.pk)
        .aggregate(total=Sum("line_total"))["total"]
        or Decimal("0")
    )
    subtotal = _round_currency_amount(subtotal_raw, invoice.currency)
    expense_total = _round_currency_amount(expense_raw, invoice.currency)
    total = _round_currency_amount(subtotal + expense_total, invoice.currency)

    invoice.subtotal_amount = subtotal
    invoice.additional_expense_total = expense_total
    invoice.total_amount = total
    if invoice.payment_type == PaymentType.PAID:
        invoice.paid_amount = total
    elif invoice.paid_amount is None or invoice.paid_amount < Decimal("0"):
        invoice.paid_amount = _round_currency_amount(Decimal("0"), invoice.currency)
    elif invoice.paid_amount > total:
        invoice.paid_amount = total
    else:
        invoice.paid_amount = _round_currency_amount(invoice.paid_amount, invoice.currency)
    invoice.full_clean()
    invoice.save()
    return invoice


def _normalize_payment_values(
    payment_type: str,
    paid_amount,
    *,
    total_amount: Decimal,
    currency: Currency,
) -> tuple[str, Decimal]:
    ptype = (payment_type or PaymentType.CREDIT).strip()
    if ptype not in PaymentType.values:
        raise SalesValidationError("نوع السداد غير صالح.", field="payment_type")
    if ptype == PaymentType.PAID:
        return ptype, _round_currency_amount(total_amount, currency)

    if paid_amount in (None, ""):
        paid_dec = _round_currency_amount(Decimal("0"), currency)
    else:
        paid_raw = _parse_decimal(
            paid_amount,
            "paid_amount",
            "المبلغ المسدد",
            max_decimals=Currency.MAX_DECIMAL_PLACES,
            allow_zero=True,
        )
        paid_dec = _round_currency_amount(paid_raw, currency)
    if paid_dec > total_amount:
        raise SalesValidationError(
            f"المبلغ المسدد ({paid_dec}) لا يمكن أن يتجاوز إجمالي الفاتورة ({total_amount}).",
            field="paid_amount",
        )
    return ptype, paid_dec


# ---------------------------------------------------------------------------
# ExpenseType
# ---------------------------------------------------------------------------
def create_expense_type(
    *, code: str, name_ar: str, default_unit_price=Decimal("0"), is_active: bool = True
) -> ExpenseType:
    def _tx():
        normalized_code = (code or "").strip()
        normalized_name = (name_ar or "").strip()
        if not normalized_code:
            raise SalesValidationError("رمز نوع المصروف مطلوب.", field="code")
        if not normalized_name:
            raise SalesValidationError("الاسم بالعربية مطلوب.", field="name_ar")
        if ExpenseType.objects.filter(code=normalized_code).exists():
            raise SalesValidationError("يوجد نوع مصروف مسجل بنفس الرمز بالفعل.", field="code")
        price_val = Decimal(str(default_unit_price if default_unit_price not in (None, "") else "0"))
        if price_val < Decimal("0"):
            raise SalesValidationError("السعر الافتراضي لا يمكن أن يكون سالباً.", field="default_unit_price")

        exp = ExpenseType(
            code=normalized_code,
            name_ar=normalized_name,
            default_unit_price=price_val,
            is_active=bool(is_active),
        )
        try:
            exp.full_clean()
            exp.save()
        except IntegrityError as exc:
            raise SalesValidationError("تعذر حفظ نوع المصروف بسبب تعارض مع قيود قاعدة البيانات.") from exc
        return exp

    return run_in_immediate_tx(_tx)


def update_expense_type(
    expense_type: ExpenseType, *, code: str, name_ar: str, default_unit_price=None, is_active: bool = True
) -> ExpenseType:
    def _tx():
        current = ExpenseType.objects.get(pk=expense_type.pk)
        normalized_code = (code or "").strip()
        normalized_name = (name_ar or "").strip()
        if not normalized_code:
            raise SalesValidationError("رمز نوع المصروف مطلوب.", field="code")
        if not normalized_name:
            raise SalesValidationError("الاسم بالعربية مطلوب.", field="name_ar")
        if ExpenseType.objects.filter(code=normalized_code).exclude(pk=current.pk).exists():
            raise SalesValidationError("يوجد نوع مصروف مسجل بنفس الرمز بالفعل.", field="code")

        current.code = normalized_code
        current.name_ar = normalized_name
        if default_unit_price is not None:
            price_val = Decimal(str(default_unit_price if default_unit_price != "" else "0"))
            if price_val < Decimal("0"):
                raise SalesValidationError("السعر الافتراضي لا يمكن أن يكون سالباً.", field="default_unit_price")
            current.default_unit_price = price_val
        current.is_active = bool(is_active)
        try:
            current.full_clean()
            current.save()
        except IntegrityError as exc:
            raise SalesValidationError("تعذر تحديث نوع المصروف بسبب تعارض مع قيود قاعدة البيانات.") from exc
        return current

    return run_in_immediate_tx(_tx)


def set_expense_type_active(expense_type: ExpenseType, is_active: bool) -> ExpenseType:
    def _tx():
        current = ExpenseType.objects.get(pk=expense_type.pk)
        current.is_active = bool(is_active)
        current.full_clean()
        current.save()
        return current

    return run_in_immediate_tx(_tx)


def delete_expense_type(expense_type: ExpenseType) -> None:
    def _tx():
        current = ExpenseType.objects.get(pk=expense_type.pk)
        if current.additional_expenses.exists():
            raise SalesProtectedError("لا يمكن حذف نوع المصروف لارتباطه بمصروفات فواتير مسجلة.")
        try:
            current.delete()
        except (ProtectedError, IntegrityError) as exc:
            raise SalesProtectedError("لا يمكن حذف نوع المصروف لارتباطه بسجلات أخرى في النظام.") from exc

    return run_in_immediate_tx(_tx)


# ---------------------------------------------------------------------------
# DeliveryTerm (Optional multi-select invoice terms)
# ---------------------------------------------------------------------------
def create_delivery_term(
    *, code: str, name_ar: str, sort_order: int = 0, is_active: bool = True
) -> DeliveryTerm:
    def _tx():
        c = (code or "").strip()
        n = (name_ar or "").strip()
        if not c:
            raise SalesValidationError("رمز شرط التسليم مطلوب.", field="code")
        if not n:
            raise SalesValidationError("نص شرط التسليم مطلوب.", field="name_ar")
        if DeliveryTerm.objects.filter(code=c).exists():
            raise SalesValidationError("يوجد شرط تسليم مسجل بنفس الرمز بالفعل.", field="code")
        term = DeliveryTerm(code=c, name_ar=n, sort_order=sort_order or 0, is_active=bool(is_active))
        term.full_clean()
        term.save()
        return term

    return run_in_immediate_tx(_tx)


def update_delivery_term(
    term: DeliveryTerm, *, code: str, name_ar: str, sort_order: int = 0, is_active: bool = True
) -> DeliveryTerm:
    def _tx():
        current = DeliveryTerm.objects.get(pk=term.pk)
        c = (code or "").strip()
        n = (name_ar or "").strip()
        if not c:
            raise SalesValidationError("رمز شرط التسليم مطلوب.", field="code")
        if not n:
            raise SalesValidationError("نص شرط التسليم مطلوب.", field="name_ar")
        if DeliveryTerm.objects.filter(code=c).exclude(pk=current.pk).exists():
            raise SalesValidationError("يوجد شرط تسليم مسجل بنفس الرمز بالفعل.", field="code")
        current.code = c
        current.name_ar = n
        current.sort_order = sort_order or 0
        current.is_active = bool(is_active)
        current.full_clean()
        current.save()
        return current

    return run_in_immediate_tx(_tx)


def set_delivery_term_active(term: DeliveryTerm, is_active: bool) -> DeliveryTerm:
    def _tx():
        current = DeliveryTerm.objects.get(pk=term.pk)
        current.is_active = bool(is_active)
        current.full_clean()
        current.save()
        return current

    return run_in_immediate_tx(_tx)


def delete_delivery_term(term: DeliveryTerm) -> None:
    def _tx():
        current = DeliveryTerm.objects.get(pk=term.pk)
        if current.sales_invoices.exists():
            raise SalesProtectedError("لا يمكن حذف شرط التسليم لارتباطه بفواتير بيع مسجلة.")
        current.delete()

    return run_in_immediate_tx(_tx)


# ---------------------------------------------------------------------------
# Real-time Stock Availability & Reservation Engine
# ---------------------------------------------------------------------------
def get_product_realtime_availability(product: Product, *, exclude_item_pk=None) -> dict:
    """
    Compute real-time sellable availability for `product`, accounting for:
      - Physical StockBalance rows where lot.status == AVAILABLE and quantity_on_hand > 0
      - Active reservations from APPROVED SalesInvoiceItems not yet dispatched
    Returns totals + detailed refrigerator/lot rows.
    """
    from inventory.services.posting_service import (
        get_location_path_label,
        get_location_root_refrigerator,
    )

    if product is None or not getattr(product, "pk", None):
        return {
            "total_physical": Decimal("0.000"),
            "total_reserved": Decimal("0.000"),
            "net_available": Decimal("0.000"),
            "rows": [],
            "fridge_summary": [],
        }

    balances = list(
        StockBalance.objects.filter(
            stock_lot__product_id=product.pk,
            stock_lot__status=StockLotStatus.AVAILABLE,
            quantity_on_hand__gt=Decimal("0.000"),
        )
        .select_related(
            "stock_lot__production_batch",
            "storage_location__parent",
        )
        .order_by("stock_lot__expiry_date", "stock_lot__lot_code", "storage_location__code")
    )

    # Active reservations on APPROVED invoices (remaining un-dispatched qty)
    reserved_qs = SalesInvoiceItem.objects.filter(
        product_id=product.pk,
        sales_invoice__status=InvoiceStatus.APPROVED,
    ).select_related("sales_invoice")
    if exclude_item_pk is not None:
        reserved_qs = reserved_qs.exclude(pk=exclude_item_pk)

    lot_loc_reserved: dict[tuple[int, int | None], Decimal] = {}
    unallocated_reserved = Decimal("0.000")
    total_reserved = Decimal("0.000")

    for res_item in reserved_qs:
        rem = get_invoice_item_dispatch_stats(res_item)["remaining"]
        if rem <= Decimal("0.000"):
            continue
        total_reserved = (total_reserved + rem).quantize(Decimal("0.001"))
        if res_item.stock_lot_id:
            key = (res_item.stock_lot_id, res_item.storage_location_id)
            lot_loc_reserved[key] = (lot_loc_reserved.get(key, Decimal("0.000")) + rem).quantize(
                Decimal("0.001")
            )
        else:
            unallocated_reserved = (unallocated_reserved + rem).quantize(Decimal("0.001"))

    total_physical = Decimal("0.000")
    rows = []
    fridge_totals: dict[int, dict] = {}

    for bal in balances:
        qty = bal.quantity_on_hand.quantize(Decimal("0.001"))
        total_physical = (total_physical + qty).quantize(Decimal("0.001"))
        root_fridge = get_location_root_refrigerator(bal.storage_location)
        fridge_id = root_fridge.pk if root_fridge else bal.storage_location_id
        fridge_code = root_fridge.code if root_fridge else bal.storage_location.code
        fridge_name = root_fridge.name if root_fridge else bal.storage_location.name

        direct_res = (
            lot_loc_reserved.get((bal.stock_lot_id, bal.storage_location_id), Decimal("0.000"))
            + lot_loc_reserved.get((bal.stock_lot_id, None), Decimal("0.000"))
        )
        if root_fridge and root_fridge.pk != bal.storage_location_id:
            direct_res += lot_loc_reserved.get((bal.stock_lot_id, root_fridge.pk), Decimal("0.000"))

        row_net = max(qty - direct_res, Decimal("0.000")).quantize(Decimal("0.001"))
        rows.append(
            {
                "stock_lot_id": bal.stock_lot_id,
                "lot_code": bal.stock_lot.lot_code,
                "batch_code": bal.stock_lot.production_batch.batch_code,
                "produced_at": bal.stock_lot.produced_at.strftime("%Y-%m-%d %H:%M") if bal.stock_lot.produced_at else "—",
                "expiry_date": bal.stock_lot.expiry_date.strftime("%Y-%m-%d") if bal.stock_lot.expiry_date else "—",
                "storage_location_id": bal.storage_location_id,
                "location_code": bal.storage_location.code,
                "location_name": bal.storage_location.name,
                "location_path": get_location_path_label(bal.storage_location),
                "fridge_id": fridge_id,
                "fridge_code": fridge_code,
                "fridge_name": fridge_name,
                "physical_qty": qty,
                "reserved_qty": direct_res.quantize(Decimal("0.001")),
                "net_qty": row_net,
                "notes": bal.stock_lot.notes or "",
            }
        )

        if fridge_id not in fridge_totals:
            fridge_totals[fridge_id] = {
                "fridge_id": fridge_id,
                "fridge_code": fridge_code,
                "fridge_name": fridge_name,
                "physical_qty": Decimal("0.000"),
                "reserved_qty": Decimal("0.000"),
                "net_qty": Decimal("0.000"),
            }
        fridge_totals[fridge_id]["physical_qty"] = (fridge_totals[fridge_id]["physical_qty"] + qty).quantize(Decimal("0.001"))
        fridge_totals[fridge_id]["reserved_qty"] = (fridge_totals[fridge_id]["reserved_qty"] + direct_res).quantize(Decimal("0.001"))
        fridge_totals[fridge_id]["net_qty"] = (fridge_totals[fridge_id]["net_qty"] + row_net).quantize(Decimal("0.001"))

    net_available = max(total_physical - total_reserved, Decimal("0.000")).quantize(Decimal("0.001"))
    return {
        "total_physical": total_physical,
        "total_reserved": total_reserved,
        "unallocated_reserved": unallocated_reserved,
        "net_available": net_available,
        "rows": rows,
        "fridge_summary": list(fridge_totals.values()),
    }


# ---------------------------------------------------------------------------
# SalesInvoice
# ---------------------------------------------------------------------------
def _validate_invoice_dates(*, invoice_date, due_date):
    if invoice_date is None:
        raise SalesValidationError("تاريخ الفاتورة مطلوب.", field="invoice_date")
    if due_date is not None:
        inv_date_only = timezone.localdate(invoice_date) if timezone.is_aware(invoice_date) else invoice_date.date()
        if due_date < inv_date_only:
            raise SalesValidationError(
                "تاريخ الاستحقاق لا يمكن أن يكون قبل تاريخ الفاتورة.",
                field="due_date",
            )


def create_sales_invoice(
    *,
    invoice_number: str,
    customer,
    currency: Currency,
    sale_type: str,
    invoice_date,
    due_date=None,
    exchange_rate=None,
    payment_type: str = PaymentType.CREDIT,
    paid_amount=Decimal("0"),
    destination_country: str | None = None,
    container_number: str | None = None,
    incoterm: str | None = None,
    delivery_terms=None,
    notes: str | None = None,
    created_by=None,
) -> SalesInvoice:
    def _tx():
        number = (invoice_number or "").strip()
        if not number:
            raise SalesValidationError("رقم الفاتورة مطلوب.", field="invoice_number")
        if SalesInvoice.objects.filter(invoice_number=number).exists():
            raise SalesValidationError("توجد فاتورة بيع مسجلة بنفس الرقم بالفعل.", field="invoice_number")
        if customer is None:
            raise SalesValidationError("العميل مطلوب.", field="customer")
        if not customer.is_active:
            raise SalesValidationError("العميل المحدد غير نشط.", field="customer")
        if currency is None:
            raise SalesValidationError("العملة مطلوبة.", field="currency")
        if sale_type not in SaleType.values:
            raise SalesValidationError("نوع البيع غير صالح.", field="sale_type")
        _validate_invoice_dates(invoice_date=invoice_date, due_date=due_date)
        rate = _validate_and_normalize_exchange_rate(currency, exchange_rate, invoice_date=invoice_date)

        zero_amount = _round_currency_amount(Decimal("0"), currency)
        ptype, norm_paid = _normalize_payment_values(
            payment_type,
            paid_amount,
            total_amount=zero_amount,
            currency=currency,
        )
        invoice = SalesInvoice(
            invoice_number=number,
            customer=customer,
            currency=currency,
            sale_type=sale_type,
            invoice_date=invoice_date,
            due_date=due_date,
            exchange_rate=rate,
            status=InvoiceStatus.DRAFT,
            payment_type=ptype,
            paid_amount=norm_paid,
            destination_country=(destination_country or "").strip() or None,
            container_number=(container_number or "").strip() or None,
            incoterm=(incoterm or "").strip().upper() or None,
            subtotal_amount=zero_amount,
            additional_expense_total=zero_amount,
            total_amount=zero_amount,
            approved_by=None,
            approved_at=None,
            notes=(notes or "").strip() or None,
            created_by=created_by,
        )
        try:
            invoice.full_clean()
            invoice.save()
            if delivery_terms is not None:
                invoice.delivery_terms.set(delivery_terms)
        except IntegrityError as exc:
            raise SalesValidationError("تعذر حفظ فاتورة البيع بسبب تعارض مع قيود قاعدة البيانات.") from exc
        return invoice

    return run_in_immediate_tx(_tx)


def update_sales_invoice(
    invoice: SalesInvoice,
    *,
    invoice_number: str,
    customer,
    currency: Currency,
    sale_type: str,
    invoice_date,
    due_date=None,
    exchange_rate=None,
    payment_type: str = PaymentType.CREDIT,
    paid_amount=Decimal("0"),
    destination_country: str | None = None,
    container_number: str | None = None,
    incoterm: str | None = None,
    delivery_terms=None,
    notes: str | None = None,
) -> SalesInvoice:
    def _tx():
        current = SalesInvoice.objects.select_related("currency", "customer").get(pk=invoice.pk)
        if current.status != InvoiceStatus.DRAFT:
            raise SalesValidationError("لا يمكن تعديل فاتورة بيع معتمدة أو ملغاة؛ التعديل مسموح للمسودات فقط.")
        number = (invoice_number or "").strip()
        if not number:
            raise SalesValidationError("رقم الفاتورة مطلوب.", field="invoice_number")
        if SalesInvoice.objects.filter(invoice_number=number).exclude(pk=current.pk).exists():
            raise SalesValidationError("توجد فاتورة بيع مسجلة بنفس الرقم بالفعل.", field="invoice_number")
        if customer is None:
            raise SalesValidationError("العميل مطلوب.", field="customer")
        if not customer.is_active and customer.pk != current.customer_id:
            raise SalesValidationError("العميل المحدد غير نشط.", field="customer")
        if currency is None:
            raise SalesValidationError("العملة مطلوبة.", field="currency")
        if sale_type not in SaleType.values:
            raise SalesValidationError("نوع البيع غير صالح.", field="sale_type")
        _validate_invoice_dates(invoice_date=invoice_date, due_date=due_date)

        currency_changed = current.currency_id != currency.pk
        date_changed = current.invoice_date != invoice_date
        submitted_rate = (
            None
            if exchange_rate in (None, "")
            else _parse_decimal(
                exchange_rate, "exchange_rate", "سعر الصرف", max_decimals=10, allow_zero=False
            )
        )
        rate_unchanged_from_saved = (
            submitted_rate is not None and submitted_rate == current.exchange_rate
        )
        # Never silently reuse a stale rate when currency or invoice_date changed.
        effective_rate_input = (
            None if ((currency_changed or date_changed) and rate_unchanged_from_saved) else submitted_rate
        )
        rate = _validate_and_normalize_exchange_rate(
            currency, effective_rate_input, invoice_date=invoice_date
        )

        current.invoice_number = number
        current.customer = customer
        current.currency = currency
        current.sale_type = sale_type
        current.invoice_date = invoice_date
        current.due_date = due_date
        current.exchange_rate = rate
        ptype, norm_paid = _normalize_payment_values(
            payment_type,
            paid_amount,
            total_amount=current.total_amount,
            currency=currency,
        )
        current.payment_type = ptype
        current.paid_amount = norm_paid
        current.destination_country = (destination_country or "").strip() or None
        current.container_number = (container_number or "").strip() or None
        current.incoterm = (incoterm or "").strip().upper() or None
        current.notes = (notes or "").strip() or None

        try:
            if currency_changed:
                for item in current.items.select_related("product").all():
                    rounded_discount = _round_currency_amount(item.discount_amount, currency)
                    gross = item.quantity * item.unit_price
                    if rounded_discount > gross:
                        raise SalesValidationError(
                            f"تغيير العملة تسبب في تجاوز خصم البند ({item.product.code}) لقيمته الإجمالية بعد التقريب؛ عدّل الخصم أولاً."
                        )
                    item.discount_amount = rounded_discount
                    item.line_total = _round_currency_amount(gross - rounded_discount, currency)
                    item.full_clean()
                    item.save()
                for exp in current.additional_expenses.all():
                    exp.line_total = _round_currency_amount(exp.quantity * exp.unit_price, currency)
                    exp.full_clean()
                    exp.save()
            _recalculate_invoice_totals_in_tx(current)
            if delivery_terms is not None:
                current.delivery_terms.set(delivery_terms)
        except IntegrityError as exc:
            raise SalesValidationError("تعذر تحديث فاتورة البيع بسبب تعارض مع قيود قاعدة البيانات.") from exc
        return current

    return run_in_immediate_tx(_tx)


def delete_sales_invoice(invoice: SalesInvoice) -> None:
    def _tx():
        current = SalesInvoice.objects.get(pk=invoice.pk)
        if current.status != InvoiceStatus.DRAFT:
            raise SalesProtectedError("لا يمكن حذف فاتورة بيع معتمدة أو ملغاة حفاظاً على السجل التاريخي.")
        if StockMovement.objects.filter(sales_invoice_item__sales_invoice_id=current.pk).exists():
            raise SalesProtectedError("لا يمكن حذف فاتورة البيع لارتباط بنودها بحركات مخزون.")
        try:
            current.items.all().delete()
            current.additional_expenses.all().delete()
            current.delete()
        except (ProtectedError, IntegrityError) as exc:
            raise SalesProtectedError("لا يمكن حذف فاتورة البيع لارتباطها بسجلات أخرى في النظام.") from exc

    return run_in_immediate_tx(_tx)


def approve_sales_invoice(invoice: SalesInvoice, *, approved_by) -> SalesInvoice:
    """
    Transition a DRAFT invoice to APPROVED.
    Never deducts stock; stock is issued later only via StockMovement(SALE_ISSUE).
    """
    def _tx():
        current = SalesInvoice.objects.select_related("customer", "currency").get(pk=invoice.pk)
        if current.status != InvoiceStatus.DRAFT:
            raise SalesValidationError("لا يمكن اعتماد إلا فاتورة بيع في حالة مسودة (DRAFT).")
        if approved_by is None:
            raise SalesValidationError("المستخدم المعتمد للفاتورة مطلوب.")
        if not current.customer.is_active:
            raise SalesValidationError("لا يمكن اعتماد فاتورة لعميل غير نشط.")
        if not current.items.exists():
            raise SalesValidationError("لا يمكن اعتماد فاتورة بيع بدون بنود منتجات.")
        if current.exchange_rate <= Decimal("0"):
            raise SalesValidationError("سعر الصرف يجب أن يكون أكبر من صفر قبل اعتماد الفاتورة.")

        _recalculate_invoice_totals_in_tx(current)
        for item in current.items.select_related("product", "stock_lot", "storage_location").all():
            _validate_item_availability(
                product=item.product,
                qty=item.quantity,
                stock_lot=item.stock_lot,
                storage_location=item.storage_location,
                exclude_item_pk=item.pk,
            )
        current.status = InvoiceStatus.APPROVED
        current.approved_by = approved_by
        current.approved_at = timezone.now()
        current.full_clean()
        current.save()
        return current

    return run_in_immediate_tx(_tx)


def cancel_sales_invoice(invoice: SalesInvoice, *, notes: str | None = None) -> SalesInvoice:
    """
    Cancel a DRAFT or APPROVED invoice.
    An APPROVED invoice can be cancelled ONLY when its net dispatched quantity is zero.
    """
    def _tx():
        current = SalesInvoice.objects.get(pk=invoice.pk)
        if current.status == InvoiceStatus.CANCELLED:
            raise SalesValidationError("فاتورة البيع ملغاة بالفعل.")
        net_dispatched = get_invoice_net_dispatched(current)
        if net_dispatched != Decimal("0.000"):
            raise SalesValidationError(
                f"لا يمكن إلغاء الفاتورة لوجود كمية منصرفة صافية قدرها {net_dispatched} كجم؛ يجب عكس حركات الصرف أولاً."
            )
        current.status = InvoiceStatus.CANCELLED
        extra_note = (notes or "").strip()
        if extra_note:
            current.notes = (
                f"{current.notes}\nسبب الإلغاء: {extra_note}".strip()
                if current.notes
                else f"سبب الإلغاء: {extra_note}"
            )
        current.full_clean()
        current.save()
        return current

    return run_in_immediate_tx(_tx)


def update_invoice_payment(
    invoice: SalesInvoice,
    *,
    payment_type: str,
    paid_amount=None,
    add_installment=None,
    paid_at=None,
    notes: str = "",
    recorded_by=None,
) -> SalesInvoice:
    """Update payment type (PAID vs CREDIT) and paid_amount for a non-cancelled SalesInvoice, logging dated payment entries."""
    def _tx():
        from sales.models import SalesInvoicePayment

        current = SalesInvoice.objects.select_related("currency").get(pk=invoice.pk)
        if current.status == InvoiceStatus.CANCELLED:
            raise SalesValidationError("لا يمكن تعديل سداد فاتورة بيع ملغاة.")
        _recalculate_invoice_totals_in_tx(current)
        old_paid = current.paid_amount or Decimal("0.0000")
        eff_paid_input = paid_amount
        if add_installment not in (None, ""):
            try:
                inst_val = Decimal(str(add_installment))
            except Exception as exc:
                raise SalesValidationError("صيغة مبلغ الدفعة غير صالحة.", field="paid_amount") from exc
            if inst_val <= 0:
                raise SalesValidationError("مبلغ الدفعة المضافة يجب أن يكون أكبر من صفر.", field="paid_amount")
            eff_paid_input = old_paid + inst_val

        ptype, norm_paid = _normalize_payment_values(
            payment_type,
            eff_paid_input,
            total_amount=current.total_amount,
            currency=current.currency,
        )
        current.payment_type = ptype
        current.paid_amount = norm_paid
        try:
            current.full_clean()
            current.save()
        except IntegrityError as exc:
            raise SalesValidationError("تعذر حفظ بيانات السداد بسبب تعارض مع قيود قاعدة البيانات.") from exc

        delta = (norm_paid - old_paid).quantize(Decimal("0.0001"))
        if delta != Decimal("0.0000"):
            rem_after = max(current.total_amount - norm_paid, Decimal("0.0000")).quantize(Decimal("0.0001"))
            SalesInvoicePayment.objects.create(
                sales_invoice=current,
                amount=delta,
                total_paid_after=norm_paid,
                remaining_after=rem_after,
                payment_type=ptype,
                paid_at=paid_at or timezone.now(),
                notes=(notes or "").strip()[:255],
                created_by=recorded_by,
            )
        return current

    return run_in_immediate_tx(_tx)


def distribute_customer_payment(
    customer,
    *,
    currency_code: str,
    amount,
    paid_at=None,
    notes: str = "",
    recorded_by=None,
) -> list[dict]:
    """Distribute a lump-sum payment across a customer's open APPROVED invoices in FIFO order."""
    from sales.models import SalesInvoicePayment

    try:
        total_to_apply = Decimal(str(amount)).quantize(Decimal("0.0001"))
    except Exception as exc:
        raise SalesValidationError("صيغة المبلغ المدفوع غير صالحة.") from exc
    if total_to_apply <= 0:
        raise SalesValidationError("يجب أن يكون المبلغ المدفوع أكبر من صفر.")

    eff_paid_at = paid_at or timezone.now()
    eff_notes = (notes or "").strip()

    def _tx():
        open_invoices = list(
            SalesInvoice.objects.select_related("currency")
            .filter(
                customer=customer,
                status=InvoiceStatus.APPROVED,
                currency__code=currency_code,
            )
            .order_by("invoice_date", "id")
        )
        candidates = []
        total_rem = Decimal("0.0000")
        for inv in open_invoices:
            _recalculate_invoice_totals_in_tx(inv)
            rem = (inv.total_amount - inv.paid_amount).quantize(Decimal("0.0001"))
            if rem > Decimal("0.0000"):
                candidates.append((inv, rem))
                total_rem += rem

        if not candidates:
            raise SalesValidationError(f"لا توجد فواتير آجلة مفتوحة بعملة {currency_code} لهذا العميل.")
        if total_to_apply > total_rem:
            raise SalesValidationError(
                f"المبلغ المدخل ({total_to_apply.quantize(Decimal('0.001'))}) أكبر من إجمالي المتبقي على العميل بعملة {currency_code} ({total_rem.quantize(Decimal('0.001'))})."
            )

        left = total_to_apply
        allocations = []
        for inv, rem in candidates:
            if left <= Decimal("0.0000"):
                break
            apply_amt = min(left, rem).quantize(Decimal("0.0001"))
            new_paid = (inv.paid_amount + apply_amt).quantize(Decimal("0.0001"))
            new_rem = max(inv.total_amount - new_paid, Decimal("0.0000")).quantize(Decimal("0.0001"))
            new_ptype = PaymentType.PAID if new_rem <= Decimal("0.0000") else PaymentType.CREDIT

            inv.paid_amount = new_paid
            inv.payment_type = new_ptype
            inv.full_clean()
            inv.save()

            SalesInvoicePayment.objects.create(
                sales_invoice=inv,
                amount=apply_amt,
                total_paid_after=new_paid,
                remaining_after=new_rem,
                payment_type=new_ptype,
                paid_at=eff_paid_at,
                notes=(eff_notes or "توزيع تلقائي على الفواتير")[:255],
                created_by=recorded_by,
            )
            allocations.append(
                {
                    "invoice_number": inv.invoice_number,
                    "applied": apply_amt.quantize(Decimal("0.001")),
                    "remaining_after": new_rem.quantize(Decimal("0.001")),
                }
            )
            left = (left - apply_amt).quantize(Decimal("0.0001"))
        return allocations

    return run_in_immediate_tx(_tx)


# ---------------------------------------------------------------------------
# SalesInvoiceItem
# ---------------------------------------------------------------------------
def _validate_item_availability(
    *,
    product: Product,
    qty: Decimal,
    stock_lot: StockLot | None = None,
    storage_location: StorageLocation | None = None,
    exclude_item_pk=None,
):
    from inventory.services.posting_service import BALANCE_LOCATION_TYPES

    if stock_lot is not None:
        if stock_lot.product_id != product.pk:
            raise SalesValidationError(
                "البالتة المحدد لا ينتمي إلى نفس المنتج المختار في البند.",
                field="stock_lot",
            )
        if stock_lot.status != StockLotStatus.AVAILABLE:
            raise SalesValidationError(
                "لا يمكن البيع من بالتة مخزون غير متاح (محجوز أو محظور).",
                field="stock_lot",
            )

    if storage_location is not None and storage_location.location_type not in BALANCE_LOCATION_TYPES:
        raise SalesValidationError(
            "الثلاجة / موقع التخزين المحدد غير صالح لحمل أرصدة مخزون.",
            field="storage_location",
        )

    avail = get_product_realtime_availability(product, exclude_item_pk=exclude_item_pk)
    if qty > avail["net_available"]:
        raise SalesValidationError(
            f"الكمية المطلوبة ({qty} كجم) تتجاوز الصافي المتاح حالياً للبيع للمنتج '{product.code}' "
            f"({avail['net_available']} كجم؛ الفعلي {avail['total_physical']} كجم والمحجوز {avail['total_reserved']} كجم).",
            field="quantity",
        )

    if stock_lot is not None:
        matching_rows = [
            r
            for r in avail["rows"]
            if r["stock_lot_id"] == stock_lot.pk
            and (
                storage_location is None
                or r["storage_location_id"] == storage_location.pk
                or r["fridge_id"] == storage_location.pk
            )
        ]
        lot_net = sum((r["net_qty"] for r in matching_rows), Decimal("0.000")).quantize(
            Decimal("0.001")
        )
        if qty > lot_net:
            raise SalesValidationError(
                f"الكمية المطلوبة ({qty} كجم) تتجاوز الصافي المتاح في البالتة/الثلاجة المحددة ({lot_net} كجم).",
                field="quantity",
            )
    elif storage_location is not None:
        loc_rows = [
            r
            for r in avail["rows"]
            if r["storage_location_id"] == storage_location.pk
            or r["fridge_id"] == storage_location.pk
        ]
        loc_net = sum((r["net_qty"] for r in loc_rows), Decimal("0.000")).quantize(
            Decimal("0.001")
        )
        if qty > loc_net:
            raise SalesValidationError(
                f"الكمية المطلوبة ({qty} كجم) تتجاوز الصافي المتاح في الثلاجة/الموقع المحدد ({loc_net} كجم).",
                field="quantity",
            )


def _validate_item_values(
    *,
    invoice: SalesInvoice,
    product: Product,
    quantity,
    unit_price,
    discount_amount,
    stock_lot: StockLot | None = None,
    storage_location: StorageLocation | None = None,
    exclude_item_pk=None,
) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    qty = _parse_decimal(quantity, "quantity", "الكمية (كجم)", max_decimals=3, allow_zero=False)
    rem_mod = qty % product.net_weight_per_box
    if rem_mod != Decimal("0"):
        has_flex_range = (
            product.min_box_weight is not None or product.max_box_weight is not None
        )
        has_sep_lot_box = False
        if stock_lot is not None:
            has_sep_lot_box = (
                stock_lot.boxes.filter(is_separate=True, weight_kg=rem_mod).exists()
                or stock_lot.boxes.filter(is_separate=True, weight_kg=qty).exists()
            )
        if not (has_flex_range or has_sep_lot_box):
            raise SalesValidationError(
                f"الكمية ({qty} كجم) يجب أن تكون من مضاعفات صافي وزن الصندوق للمنتج ({product.net_weight_per_box} كجم).",
                field="quantity",
            )
    _validate_item_availability(
        product=product,
        qty=qty,
        stock_lot=stock_lot,
        storage_location=storage_location,
        exclude_item_pk=exclude_item_pk,
    )
    price = _parse_decimal(unit_price, "unit_price", "سعر الوحدة", max_decimals=4, allow_zero=True)
    discount_places = _currency_places(invoice.currency)
    discount = _parse_decimal(
        discount_amount,
        "discount_amount",
        "قيمة الخصم",
        max_decimals=discount_places,
        allow_zero=True,
    )

    gross = qty * price
    if discount > gross:
        raise SalesValidationError(
            f"قيمة الخصم ({discount}) لا يمكن أن تتجاوز إجمالي البند قبل الخصم ({_round_currency_amount(gross, invoice.currency)}).",
            field="discount_amount",
        )
    line_total = _round_currency_amount(gross - discount, invoice.currency)
    return qty, price, discount, line_total


def add_invoice_item(
    invoice: SalesInvoice,
    *,
    product: Product,
    quantity,
    unit_price,
    discount_amount=Decimal("0.000"),
    stock_lot: StockLot | None = None,
    storage_location: StorageLocation | None = None,
    created_by=None,
) -> SalesInvoiceItem:
    def _tx():
        current_invoice = SalesInvoice.objects.select_related("currency").get(pk=invoice.pk)
        if current_invoice.status != InvoiceStatus.DRAFT:
            raise SalesValidationError("لا يمكن إضافة بنود إلا لفاتورة بيع في حالة مسودة.")
        if product is None:
            raise SalesValidationError("المنتج مطلوب.", field="product")
        if not product.is_active:
            raise SalesValidationError("المنتج المحدد غير نشط.", field="product")
        if SalesInvoiceItem.objects.filter(sales_invoice=current_invoice, product=product).exists():
            raise SalesValidationError("هذا المنتج مضاف بالفعل في الفاتورة؛ عدّل البند الموجود.", field="product")

        qty, price, discount, line_total = _validate_item_values(
            invoice=current_invoice,
            product=product,
            quantity=quantity,
            unit_price=unit_price,
            discount_amount=discount_amount,
            stock_lot=stock_lot,
            storage_location=storage_location,
        )
        item = SalesInvoiceItem(
            sales_invoice=current_invoice,
            product=product,
            stock_lot=stock_lot,
            storage_location=storage_location,
            quantity=qty,
            unit_price=price,
            discount_amount=discount,
            line_total=line_total,
            created_by=created_by,
        )
        try:
            item.full_clean()
            item.save()
            _recalculate_invoice_totals_in_tx(current_invoice)
        except IntegrityError as exc:
            raise SalesValidationError("تعذر حفظ بند الفاتورة بسبب تعارض مع قيود قاعدة البيانات.") from exc
        return item

    return run_in_immediate_tx(_tx)


def update_invoice_item(
    item: SalesInvoiceItem,
    *,
    product: Product,
    quantity,
    unit_price,
    discount_amount=Decimal("0.000"),
    stock_lot: StockLot | None = None,
    storage_location: StorageLocation | None = None,
) -> SalesInvoiceItem:
    def _tx():
        current_item = SalesInvoiceItem.objects.select_related("sales_invoice__currency").get(pk=item.pk)
        current_invoice = current_item.sales_invoice
        if current_invoice.status != InvoiceStatus.DRAFT:
            raise SalesValidationError("لا يمكن تعديل بنود فاتورة بيع معتمدة أو ملغاة.")
        if product is None:
            raise SalesValidationError("المنتج مطلوب.", field="product")
        if not product.is_active and product.pk != current_item.product_id:
            raise SalesValidationError("المنتج المحدد غير نشط.", field="product")
        if (
            SalesInvoiceItem.objects.filter(sales_invoice=current_invoice, product=product)
            .exclude(pk=current_item.pk)
            .exists()
        ):
            raise SalesValidationError("هذا المنتج مضاف بالفعل في الفاتورة.", field="product")

        qty, price, discount, line_total = _validate_item_values(
            invoice=current_invoice,
            product=product,
            quantity=quantity,
            unit_price=unit_price,
            discount_amount=discount_amount,
            stock_lot=stock_lot,
            storage_location=storage_location,
            exclude_item_pk=current_item.pk,
        )
        current_item.product = product
        current_item.stock_lot = stock_lot
        current_item.storage_location = storage_location
        current_item.quantity = qty
        current_item.unit_price = price
        current_item.discount_amount = discount
        current_item.line_total = line_total
        try:
            current_item.full_clean()
            current_item.save()
            _recalculate_invoice_totals_in_tx(current_invoice)
        except IntegrityError as exc:
            raise SalesValidationError("تعذر تحديث بند الفاتورة بسبب تعارض مع قيود قاعدة البيانات.") from exc
        return current_item

    return run_in_immediate_tx(_tx)


def remove_invoice_item(item: SalesInvoiceItem) -> None:
    def _tx():
        current_item = SalesInvoiceItem.objects.select_related("sales_invoice__currency").get(pk=item.pk)
        current_invoice = current_item.sales_invoice
        if current_invoice.status != InvoiceStatus.DRAFT:
            raise SalesProtectedError("لا يمكن حذف بنود فاتورة بيع معتمدة أو ملغاة.")
        if StockMovement.objects.filter(sales_invoice_item_id=current_item.pk).exists():
            raise SalesProtectedError("لا يمكن حذف البند لارتباطه بحركات مخزون.")
        try:
            current_item.delete()
            _recalculate_invoice_totals_in_tx(current_invoice)
        except (ProtectedError, IntegrityError) as exc:
            raise SalesProtectedError("لا يمكن حذف بند الفاتورة لارتباطه بسجلات أخرى.") from exc

    return run_in_immediate_tx(_tx)


# ---------------------------------------------------------------------------
# SalesAdditionalExpense
# ---------------------------------------------------------------------------
def add_invoice_expense(
    invoice: SalesInvoice,
    *,
    expense_type: ExpenseType,
    quantity,
    unit_price,
    notes: str | None = None,
    created_by=None,
) -> SalesAdditionalExpense:
    def _tx():
        current_invoice = SalesInvoice.objects.select_related("currency").get(pk=invoice.pk)
        if current_invoice.status != InvoiceStatus.DRAFT:
            raise SalesValidationError("لا يمكن إضافة مصروفات إلا لفاتورة بيع في حالة مسودة.")
        if expense_type is None:
            raise SalesValidationError("نوع المصروف مطلوب.", field="expense_type")
        if not expense_type.is_active:
            raise SalesValidationError("نوع المصروف المحدد غير نشط.", field="expense_type")

        qty = _parse_decimal(quantity, "quantity", "الكمية", max_decimals=3, allow_zero=False)
        price = _parse_decimal(unit_price, "unit_price", "سعر الوحدة", max_decimals=4, allow_zero=True)
        line_total = _round_currency_amount(qty * price, current_invoice.currency)

        expense = SalesAdditionalExpense(
            sales_invoice=current_invoice,
            expense_type=expense_type,
            quantity=qty,
            unit_price=price,
            line_total=line_total,
            notes=(notes or "").strip() or None,
            created_by=created_by,
        )
        try:
            expense.full_clean()
            expense.save()
            _recalculate_invoice_totals_in_tx(current_invoice)
        except IntegrityError as exc:
            raise SalesValidationError("تعذر حفظ المصروف الإضافي بسبب تعارض مع قيود قاعدة البيانات.") from exc
        return expense

    return run_in_immediate_tx(_tx)


def update_invoice_expense(
    expense: SalesAdditionalExpense,
    *,
    expense_type: ExpenseType,
    quantity,
    unit_price,
    notes: str | None = None,
) -> SalesAdditionalExpense:
    def _tx():
        current_exp = SalesAdditionalExpense.objects.select_related("sales_invoice__currency").get(pk=expense.pk)
        current_invoice = current_exp.sales_invoice
        if current_invoice.status != InvoiceStatus.DRAFT:
            raise SalesValidationError("لا يمكن تعديل مصروفات فاتورة بيع معتمدة أو ملغاة.")
        if expense_type is None:
            raise SalesValidationError("نوع المصروف مطلوب.", field="expense_type")
        if not expense_type.is_active and expense_type.pk != current_exp.expense_type_id:
            raise SalesValidationError("نوع المصروف المحدد غير نشط.", field="expense_type")

        qty = _parse_decimal(quantity, "quantity", "الكمية", max_decimals=3, allow_zero=False)
        price = _parse_decimal(unit_price, "unit_price", "سعر الوحدة", max_decimals=4, allow_zero=True)
        line_total = _round_currency_amount(qty * price, current_invoice.currency)

        current_exp.expense_type = expense_type
        current_exp.quantity = qty
        current_exp.unit_price = price
        current_exp.line_total = line_total
        current_exp.notes = (notes or "").strip() or None
        try:
            current_exp.full_clean()
            current_exp.save()
            _recalculate_invoice_totals_in_tx(current_invoice)
        except IntegrityError as exc:
            raise SalesValidationError("تعذر تحديث المصروف الإضافي بسبب تعارض مع قيود قاعدة البيانات.") from exc
        return current_exp

    return run_in_immediate_tx(_tx)


def remove_invoice_expense(expense: SalesAdditionalExpense) -> None:
    def _tx():
        current_exp = SalesAdditionalExpense.objects.select_related("sales_invoice__currency").get(pk=expense.pk)
        current_invoice = current_exp.sales_invoice
        if current_invoice.status != InvoiceStatus.DRAFT:
            raise SalesProtectedError("لا يمكن حذف مصروفات فاتورة بيع معتمدة أو ملغاة.")
        try:
            current_exp.delete()
            _recalculate_invoice_totals_in_tx(current_invoice)
        except (ProtectedError, IntegrityError) as exc:
            raise SalesProtectedError("لا يمكن حذف المصروف الإضافي لارتباطه بسجلات أخرى.") from exc

    return run_in_immediate_tx(_tx)
