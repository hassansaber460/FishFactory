"""Shared customer account statement & currency-separated accounting helper."""

from __future__ import annotations

from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from catalog.models import Currency
from parties.models import Customer
from sales.models import InvoiceStatus, PaymentType, SalesInvoice


def build_customer_accounts_snapshot(*, customer_id: int | None = None) -> dict:
    """Compute customer statements and invoice ledgers with base vs foreign currencies separated."""
    base_cur_obj = Currency.objects.filter(is_base_currency=True).first()
    base_currency_code = base_cur_obj.code if base_cur_obj else ""
    base_currency_name = base_cur_obj.name if base_cur_obj else ""

    invoices_qs = (
        SalesInvoice.objects.exclude(status=InvoiceStatus.CANCELLED)
        .select_related("customer", "currency")
        .prefetch_related("items", "payment_logs", "payment_logs__created_by")
        .order_by("-invoice_date", "-id")
    )
    if customer_id is not None:
        invoices_qs = invoices_qs.filter(customer_id=customer_id)

    customer_acc_map: dict[int, dict] = {}
    approved_cur_map: dict[str, dict] = {}
    invoices_paid_count = 0
    invoices_credit_count = 0
    invoices_with_balance_count = 0
    total_approved_base_purchased = Decimal("0.0000")
    total_approved_base_paid = Decimal("0.0000")
    total_approved_base_remaining = Decimal("0.0000")

    base_only_purchased = Decimal("0.0000")
    base_only_paid = Decimal("0.0000")
    base_only_remaining = Decimal("0.0000")
    base_only_count = 0

    accounting_invoices: list[dict] = []
    base_accounting_invoices: list[dict] = []
    foreign_accounting_invoices: list[dict] = []

    def _init_customer_bucket(cust: Customer) -> dict:
        return {
            "customer_id": cust.pk,
            "customer_name": cust.name,
            "customer_code": cust.code,
            "customer_type_label": cust.get_customer_type_display(),
            "customer_segment": cust.customer_segment,
            "customer_segment_label": cust.get_customer_segment_display(),
            "default_currency_code": cust.default_currency.code if cust.default_currency_id else "",
            "default_currency_is_base": bool(cust.default_currency.is_base_currency) if cust.default_currency_id else True,
            "phone": cust.phone or "",
            "country": cust.country or "",
            "address": cust.address or "",
            "is_active": bool(cust.is_active),
            "approved_count": 0,
            "draft_count": 0,
            "paid_invoices_count": 0,
            "credit_invoices_count": 0,
            "base_invoices_count": 0,
            "foreign_invoices_count": 0,
            "base_purchased": Decimal("0.0000"),
            "base_paid": Decimal("0.0000"),
            "base_remaining": Decimal("0.0000"),
            "by_currency": {},
            "invoices": [],
            "base_invoices": [],
            "foreign_invoices": [],
        }

    for inv in invoices_qs:
        cid = inv.customer_id
        if cid not in customer_acc_map:
            customer_acc_map[cid] = _init_customer_bucket(inv.customer)
        ca = customer_acc_map[cid]
        rem_amt = inv.remaining_amount
        rate = inv.exchange_rate or Decimal("1")
        is_base_cur = bool(inv.currency.is_base_currency)
        inv_items_list = list(inv.items.all())
        ordered_kg = sum((it.quantity for it in inv_items_list), Decimal("0.000")).quantize(Decimal("0.001"))

        payment_logs_list = [
            {
                "id": pl.pk,
                "amount": str(pl.amount.quantize(Decimal("0.001"))),
                "total_paid_after": str(pl.total_paid_after.quantize(Decimal("0.001"))),
                "remaining_after": str(pl.remaining_after.quantize(Decimal("0.001"))),
                "payment_type_label": pl.get_payment_type_display(),
                "paid_at": timezone.localtime(pl.paid_at).strftime("%Y-%m-%d %H:%M"),
                "notes": pl.notes or "",
                "recorded_by": (pl.created_by.full_name or pl.created_by.username) if pl.created_by_id else "",
            }
            for pl in inv.payment_logs.all()
        ]
        inv_entry = {
            "id": inv.pk,
            "invoice_number": inv.invoice_number,
            "customer_id": cid,
            "customer_name": inv.customer.name,
            "customer_code": inv.customer.code,
            "status": inv.status,
            "status_label": inv.get_status_display(),
            "sale_type_label": inv.get_sale_type_display(),
            "payment_type": inv.payment_type,
            "payment_type_label": inv.get_payment_type_display(),
            "currency_code": inv.currency.code,
            "currency_name": inv.currency.name,
            "is_base_currency": is_base_cur,
            "exchange_rate": str(rate.normalize()),
            "subtotal_amount": str(inv.subtotal_amount.quantize(Decimal("0.001"))),
            "additional_expense_total": str(inv.additional_expense_total.quantize(Decimal("0.001"))),
            "total_amount": str(inv.total_amount.quantize(Decimal("0.001"))),
            "paid_amount": str(inv.paid_amount.quantize(Decimal("0.001"))),
            "remaining_amount": str(rem_amt.quantize(Decimal("0.001"))),
            "remaining_num": float(rem_amt),
            "base_total_amount": str((inv.total_amount * rate).quantize(Decimal("0.001"))),
            "base_paid_amount": str((inv.paid_amount * rate).quantize(Decimal("0.001"))),
            "base_remaining_amount": str((rem_amt * rate).quantize(Decimal("0.001"))),
            "ordered_kg": str(ordered_kg),
            "items_count": len(inv_items_list),
            "invoice_date": timezone.localtime(inv.invoice_date).strftime("%Y-%m-%d %H:%M"),
            "due_date": inv.due_date.strftime("%Y-%m-%d") if inv.due_date else "",
            "detail_url": reverse("sales:invoice_detail", kwargs={"pk": inv.pk}),
            "print_url": reverse("sales:invoice_print", kwargs={"pk": inv.pk}),
            "payment_url": reverse("sales:invoice_payment_update", kwargs={"pk": inv.pk}),
            "customer_account_url": reverse("parties:customer_account", kwargs={"pk": cid}),
            "payment_logs": payment_logs_list,
        }
        ca["invoices"].append(inv_entry)
        accounting_invoices.append(inv_entry)
        if is_base_cur:
            ca["base_invoices"].append(inv_entry)
            ca["base_invoices_count"] += 1
            base_accounting_invoices.append(inv_entry)
        else:
            ca["foreign_invoices"].append(inv_entry)
            ca["foreign_invoices_count"] += 1
            foreign_accounting_invoices.append(inv_entry)

        if inv.status == InvoiceStatus.DRAFT:
            ca["draft_count"] += 1
            continue

        ca["approved_count"] += 1
        if inv.payment_type == PaymentType.PAID:
            ca["paid_invoices_count"] += 1
            invoices_paid_count += 1
        else:
            ca["credit_invoices_count"] += 1
            invoices_credit_count += 1
        if rem_amt > Decimal("0.0000"):
            invoices_with_balance_count += 1

        base_inv_tot = inv.total_amount * rate
        base_inv_paid = inv.paid_amount * rate
        base_inv_rem = rem_amt * rate

        ca["base_purchased"] += base_inv_tot
        ca["base_paid"] += base_inv_paid
        ca["base_remaining"] += base_inv_rem
        total_approved_base_purchased += base_inv_tot
        total_approved_base_paid += base_inv_paid
        total_approved_base_remaining += base_inv_rem

        if is_base_cur:
            base_only_count += 1
            base_only_purchased += inv.total_amount
            base_only_paid += inv.paid_amount
            base_only_remaining += rem_amt

        ccode = inv.currency.code
        if ccode not in ca["by_currency"]:
            ca["by_currency"][ccode] = {
                "currency_code": ccode,
                "currency_name": inv.currency.name,
                "is_base_currency": is_base_cur,
                "count": 0,
                "paid_count": 0,
                "credit_count": 0,
                "total_purchased": Decimal("0.0000"),
                "total_paid": Decimal("0.0000"),
                "total_remaining": Decimal("0.0000"),
                "base_equiv_purchased": Decimal("0.0000"),
                "base_equiv_paid": Decimal("0.0000"),
                "base_equiv_remaining": Decimal("0.0000"),
            }
        cb = ca["by_currency"][ccode]
        cb["count"] += 1
        if inv.payment_type == PaymentType.PAID:
            cb["paid_count"] += 1
        else:
            cb["credit_count"] += 1
        cb["total_purchased"] += inv.total_amount
        cb["total_paid"] += inv.paid_amount
        cb["total_remaining"] += rem_amt
        cb["base_equiv_purchased"] += base_inv_tot
        cb["base_equiv_paid"] += base_inv_paid
        cb["base_equiv_remaining"] += base_inv_rem

        if ccode not in approved_cur_map:
            approved_cur_map[ccode] = {
                "currency_code": ccode,
                "currency_name": inv.currency.name,
                "is_base_currency": is_base_cur,
                "count": 0,
                "paid_count": 0,
                "credit_count": 0,
                "total_amount": Decimal("0.0000"),
                "total_paid": Decimal("0.0000"),
                "total_remaining": Decimal("0.0000"),
                "base_equiv_total": Decimal("0.0000"),
                "base_equiv_paid": Decimal("0.0000"),
                "base_equiv_remaining": Decimal("0.0000"),
            }
        ac = approved_cur_map[ccode]
        ac["count"] += 1
        if inv.payment_type == PaymentType.PAID:
            ac["paid_count"] += 1
        else:
            ac["credit_count"] += 1
        ac["total_amount"] += inv.total_amount
        ac["total_paid"] += inv.paid_amount
        ac["total_remaining"] += rem_amt
        ac["base_equiv_total"] += base_inv_tot
        ac["base_equiv_paid"] += base_inv_paid
        ac["base_equiv_remaining"] += base_inv_rem

    if customer_id is not None:
        customers_fill = Customer.objects.filter(pk=customer_id).select_related("default_currency")
    else:
        customers_fill = Customer.objects.filter(is_active=True, customer_segment="GENERAL").select_related("default_currency").order_by("name")

    for cust_obj in customers_fill:
        if cust_obj.pk not in customer_acc_map:
            customer_acc_map[cust_obj.pk] = _init_customer_bucket(cust_obj)

    def _serialize_cur_row(row: dict, amount_key: str) -> dict:
        return {
            "currency_code": row["currency_code"],
            "currency_name": row["currency_name"],
            "is_base_currency": row["is_base_currency"],
            "count": row["count"],
            "paid_count": row["paid_count"],
            "credit_count": row["credit_count"],
            amount_key: str(row[amount_key].quantize(Decimal("0.001"))),
            "total_paid": str(row["total_paid"].quantize(Decimal("0.001"))),
            "total_remaining": str(row["total_remaining"].quantize(Decimal("0.001"))),
            "total_remaining_num": float(row["total_remaining"]),
            "base_equiv_total": str(row.get("base_equiv_total", row.get("base_equiv_purchased", Decimal("0"))).quantize(Decimal("0.001"))),
            "base_equiv_paid": str(row["base_equiv_paid"].quantize(Decimal("0.001"))),
            "base_equiv_remaining": str(row["base_equiv_remaining"].quantize(Decimal("0.001"))),
        }

    approved_by_currency = [
        _serialize_cur_row(row, "total_amount")
        for row in sorted(approved_cur_map.values(), key=lambda x: (not x["is_base_currency"], x["currency_code"]))
    ]
    approved_foreign_by_currency = [c for c in approved_by_currency if not c["is_base_currency"]]

    customer_accounts: list[dict] = []
    for ca in customer_acc_map.values():
        sorted_cur_rows = sorted(ca["by_currency"].values(), key=lambda x: (not x["is_base_currency"], x["currency_code"]))
        totals_by_cur = [_serialize_cur_row(row, "total_purchased") for row in sorted_cur_rows]
        foreign_totals_by_cur = [c for c in totals_by_cur if not c["is_base_currency"]]
        base_cur_row = next((c for c in totals_by_cur if c["is_base_currency"]), None)
        if base_cur_row is None:
            base_cur_row = {
                "currency_code": base_currency_code,
                "currency_name": base_currency_name,
                "is_base_currency": True,
                "count": 0,
                "paid_count": 0,
                "credit_count": 0,
                "total_purchased": "0.000",
                "total_paid": "0.000",
                "total_remaining": "0.000",
                "total_remaining_num": 0.0,
                "base_equiv_total": "0.000",
                "base_equiv_paid": "0.000",
                "base_equiv_remaining": "0.000",
            }
        bp = ca["base_purchased"]
        bpaid = ca["base_paid"]
        coll_pct = int(round((bpaid / bp) * 100)) if bp > Decimal("0") else 100
        customer_accounts.append(
            {
                "customer_id": ca["customer_id"],
                "customer_name": ca["customer_name"],
                "customer_code": ca["customer_code"],
                "customer_type_label": ca["customer_type_label"],
                "customer_segment": ca["customer_segment"],
                "customer_segment_label": ca["customer_segment_label"],
                "default_currency_code": ca["default_currency_code"],
                "default_currency_is_base": ca["default_currency_is_base"],
                "phone": ca["phone"],
                "country": ca["country"],
                "address": ca["address"],
                "is_active": ca["is_active"],
                "approved_count": ca["approved_count"],
                "draft_count": ca["draft_count"],
                "paid_invoices_count": ca["paid_invoices_count"],
                "credit_invoices_count": ca["credit_invoices_count"],
                "base_invoices_count": ca["base_invoices_count"],
                "foreign_invoices_count": ca["foreign_invoices_count"],
                "has_foreign_invoices": ca["foreign_invoices_count"] > 0,
                "collection_pct": max(0, min(100, coll_pct)),
                "base_purchased": str(bp.quantize(Decimal("0.001"))),
                "base_paid": str(bpaid.quantize(Decimal("0.001"))),
                "base_remaining": str(ca["base_remaining"].quantize(Decimal("0.001"))),
                "base_remaining_num": float(ca["base_remaining"]),
                "base_currency_totals": base_cur_row,
                "foreign_totals_by_currency": foreign_totals_by_cur,
                "detail_url": reverse("parties:customer_detail", kwargs={"pk": ca["customer_id"]}),
                "account_url": reverse("parties:customer_account", kwargs={"pk": ca["customer_id"]}),
                "create_invoice_url": f"{reverse('sales:invoice_create')}?customer={ca['customer_id']}",
                "totals_by_currency": totals_by_cur,
                "base_invoices": ca["base_invoices"],
                "foreign_invoices": ca["foreign_invoices"],
                "invoices": ca["invoices"],
            }
        )
    customer_accounts.sort(key=lambda x: (-x["base_remaining_num"], -x["approved_count"], x["customer_name"]))

    return {
        "base_currency_code": base_currency_code,
        "base_currency_name": base_currency_name,
        "approved_base_only_totals": {
            "currency_code": base_currency_code,
            "count": base_only_count,
            "total_amount": str(base_only_purchased.quantize(Decimal("0.001"))),
            "total_paid": str(base_only_paid.quantize(Decimal("0.001"))),
            "total_remaining": str(base_only_remaining.quantize(Decimal("0.001"))),
        },
        "approved_by_currency": approved_by_currency,
        "approved_foreign_by_currency": approved_foreign_by_currency,
        "invoices_paid_count": invoices_paid_count,
        "invoices_credit_count": invoices_credit_count,
        "invoices_with_balance_count": invoices_with_balance_count,
        "total_approved_base_purchased": str(total_approved_base_purchased.quantize(Decimal("0.001"))),
        "total_approved_base_paid": str(total_approved_base_paid.quantize(Decimal("0.001"))),
        "total_approved_base_remaining": str(total_approved_base_remaining.quantize(Decimal("0.001"))),
        "customer_accounts": customer_accounts,
        "accounting_invoices": accounting_invoices,
        "base_accounting_invoices": base_accounting_invoices,
        "foreign_accounting_invoices": foreign_accounting_invoices,
    }
