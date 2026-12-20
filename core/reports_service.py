import calendar
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db.models import Q, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from catalog.models import Currency, FishSpecies, Product
from core.db import run_in_immediate_tx
from core.models import ReportCategory, ReportNotification, ReportScope, ScheduledReport
from inventory.models import (
    MovementType,
    ProductionBatch,
    ProductionBatchInput,
    ProductionBatchStatus,
    StockBalance,
    StockLot,
    StockLotStatus,
    StockMovement,
)
from inventory.services import get_freezer_3d_tree
from receiving.models import QualityInspectionItem, ReceivingBatch, ReceivingBatchStatus
from sales.models import InvoiceStatus, PaymentType, SalesInvoice, SalesInvoiceItem


class ReportValidationError(Exception):
    def __init__(self, message: str, *, field: str = "__all__"):
        super().__init__(message)
        self.message = message
        self.field = field


def _period_bounds(period_mode: str, ref_date: date | None = None):
    tz = timezone.get_current_timezone()
    today = ref_date or timezone.localdate()
    mode = (period_mode or "day").strip().lower()
    if mode not in ("day", "month", "year", "all"):
        mode = "day"

    if mode == "day":
        start_d = today
        end_d = today + timedelta(days=1)
        label = f"اليوم ({today:%Y-%m-%d})"
    elif mode == "month":
        start_d = today.replace(day=1)
        last_day = calendar.monthrange(today.year, today.month)[1]
        end_d = today.replace(day=last_day) + timedelta(days=1)
        label = f"الشهر ({today:%Y-%m})"
    elif mode == "year":
        start_d = date(today.year, 1, 1)
        end_d = date(today.year + 1, 1, 1)
        label = f"السنة ({today:%Y})"
    else:
        return "all", "الإجمالي الكلي", today.strftime("%Y-%m-%d"), None, None

    start_dt = timezone.make_aware(datetime.combine(start_d, time.min), tz)
    end_dt = timezone.make_aware(datetime.combine(end_d, time.min), tz)
    return mode, label, today.strftime("%Y-%m-%d"), start_dt, end_dt


def compute_period_analytics(
    period_mode: str = "day", ref_date: date | None = None, *, freezer_tree: dict | None = None
) -> dict:
    mode, period_label, ref_iso, start_dt, end_dt = _period_bounds(period_mode, ref_date)

    rcv_qs = ReceivingBatch.objects.all()
    qii_qs = QualityInspectionItem.objects.all()
    pb_qs = ProductionBatch.objects.all()
    pbi_qs = ProductionBatchInput.objects.exclude(production_batch__status=ProductionBatchStatus.CANCELLED)
    lot_qs = StockLot.objects.all()
    inv_qs = SalesInvoice.objects.all()
    inv_item_qs = SalesInvoiceItem.objects.exclude(sales_invoice__status=InvoiceStatus.CANCELLED)
    sale_mv_qs = StockMovement.objects.filter(movement_type=MovementType.SALE_ISSUE)
    rev_sale_mv_qs = StockMovement.objects.filter(
        movement_type=MovementType.REVERSAL,
        reversal_of__movement_type=MovementType.SALE_ISSUE,
    )

    if start_dt is not None and end_dt is not None:
        rcv_qs = rcv_qs.filter(received_at__gte=start_dt, received_at__lt=end_dt)
        qii_qs = qii_qs.filter(
            quality_inspection__receiving_batch__received_at__gte=start_dt,
            quality_inspection__receiving_batch__received_at__lt=end_dt,
        )
        pb_qs = pb_qs.filter(started_at__gte=start_dt, started_at__lt=end_dt)
        pbi_qs = pbi_qs.filter(
            production_batch__started_at__gte=start_dt,
            production_batch__started_at__lt=end_dt,
        )
        lot_qs = lot_qs.filter(produced_at__gte=start_dt, produced_at__lt=end_dt)
        inv_qs = inv_qs.filter(invoice_date__gte=start_dt, invoice_date__lt=end_dt)
        inv_item_qs = inv_item_qs.filter(
            sales_invoice__invoice_date__gte=start_dt,
            sales_invoice__invoice_date__lt=end_dt,
        )
        sale_mv_qs = sale_mv_qs.filter(occurred_at__gte=start_dt, occurred_at__lt=end_dt)
        rev_sale_mv_qs = rev_sale_mv_qs.filter(occurred_at__gte=start_dt, occurred_at__lt=end_dt)

    rcv_active = rcv_qs.filter(status=ReceivingBatchStatus.IN_PROGRESS).count()
    rcv_comp = rcv_qs.filter(status=ReceivingBatchStatus.COMPLETED).count()
    rcv_totals = qii_qs.aggregate(
        rec=Coalesce(Sum("received_quantity"), Decimal("0.000")),
        acc=Coalesce(Sum("accepted_quantity"), Decimal("0.000")),
        rej=Coalesce(Sum("rejected_quantity"), Decimal("0.000")),
        wst=Coalesce(Sum("waste_quantity"), Decimal("0.000")),
    )

    prod_active = pb_qs.filter(status=ProductionBatchStatus.IN_PROGRESS).count()
    prod_comp = pb_qs.filter(status=ProductionBatchStatus.COMPLETED).count()
    prod_canc = pb_qs.filter(status=ProductionBatchStatus.CANCELLED).count()
    prod_in_kg = pbi_qs.aggregate(total=Coalesce(Sum("quantity_used"), Decimal("0.000")))["total"]
    prod_waste_kg = pb_qs.filter(status=ProductionBatchStatus.COMPLETED).aggregate(
        total=Coalesce(Sum("waste_quantity"), Decimal("0.000"))
    )["total"]
    lot_totals = lot_qs.aggregate(
        qty=Coalesce(Sum("quantity_produced"), Decimal("0.000")),
        boxes=Coalesce(Sum("box_count"), 0),
    )

    inv_draft = inv_qs.filter(status=InvoiceStatus.DRAFT).count()
    inv_approved = inv_qs.filter(status=InvoiceStatus.APPROVED).count()
    inv_cancelled = inv_qs.filter(status=InvoiceStatus.CANCELLED).count()

    base_cur = Currency.objects.filter(is_base_currency=True).first()
    base_currency_code = base_cur.code if base_cur else ""

    paid_cnt = 0
    credit_cnt = 0
    with_bal_cnt = 0
    sales_base_total = Decimal("0.0000")
    sales_base_paid = Decimal("0.0000")
    sales_base_rem = Decimal("0.0000")
    local_sales_base = Decimal("0.0000")
    export_sales_base = Decimal("0.0000")
    expense_base_total = Decimal("0.0000")
    by_cur: dict[str, dict] = {}
    by_customer: dict[int, dict] = {}

    for inv in inv_qs.filter(status=InvoiceStatus.APPROVED).select_related("currency", "customer"):
        rem = inv.remaining_amount
        rate = inv.exchange_rate or Decimal("1")
        if inv.payment_type == PaymentType.PAID:
            paid_cnt += 1
        else:
            credit_cnt += 1
        if rem > Decimal("0"):
            with_bal_cnt += 1

        inv_base = inv.total_amount * rate
        sales_base_total += inv_base
        sales_base_paid += inv.paid_amount * rate
        sales_base_rem += rem * rate
        expense_base_total += (inv.additional_expense_total or Decimal("0")) * rate
        if inv.sale_type == "EXPORT":
            export_sales_base += inv_base
        else:
            local_sales_base += inv_base

        cid = inv.customer_id
        if cid not in by_customer:
            by_customer[cid] = {
                "name": inv.customer.name,
                "total_base": Decimal("0.0000"),
                "invoices_count": 0,
            }
        by_customer[cid]["total_base"] += inv_base
        by_customer[cid]["invoices_count"] += 1

        ccode = inv.currency.code
        if ccode not in by_cur:
            by_cur[ccode] = {
                "currency_code": ccode,
                "count": 0,
                "total_amount": Decimal("0.0000"),
                "total_paid": Decimal("0.0000"),
                "total_remaining": Decimal("0.0000"),
            }
        entry = by_cur[ccode]
        entry["count"] += 1
        entry["total_amount"] += inv.total_amount
        entry["total_paid"] += inv.paid_amount
        entry["total_remaining"] += rem

    sales_qty_kg = inv_item_qs.aggregate(total=Coalesce(Sum("quantity"), Decimal("0.000")))["total"]
    purchase_cost_base = Decimal("0.0000")
    for s_item in inv_item_qs.select_related("product"):
        p_cost = s_item.product.purchase_price or Decimal("0")
        purchase_cost_base += (s_item.quantity or Decimal("0")) * p_cost
    estimated_cost_base = purchase_cost_base + expense_base_total
    estimated_profit_base = sales_base_total - estimated_cost_base
    top_customers = [
        {
            "name": row["name"],
            "total_base": str(row["total_base"].quantize(Decimal("0.001"))),
            "invoices_count": row["invoices_count"],
        }
        for row in sorted(by_customer.values(), key=lambda x: x["total_base"], reverse=True)[:5]
    ]
    issued_kg = sale_mv_qs.aggregate(total=Coalesce(Sum("quantity"), Decimal("0.000")))["total"]
    rev_kg = rev_sale_mv_qs.aggregate(total=Coalesce(Sum("quantity"), Decimal("0.000")))["total"]
    net_dispatched_kg = max(issued_kg - rev_kg, Decimal("0.000")).quantize(Decimal("0.001"))

    if freezer_tree is None:
        freezer_tree = get_freezer_3d_tree()
    total_reserved_kg = Decimal("0.000")
    for f_node in freezer_tree.get("freezers", []):
        total_reserved_kg += Decimal(f_node.get("total_reserved_kg") or "0.000")
    total_used_kg = Decimal(freezer_tree.get("total_used_kg") or "0.000")
    total_free_kg = max(total_used_kg - total_reserved_kg, Decimal("0.000")).quantize(Decimal("0.001"))

    return {
        "period_mode": mode,
        "period_label": period_label,
        "ref_date": ref_iso,
        "receiving_active": rcv_active,
        "receiving_completed": rcv_comp,
        "receiving_total": rcv_active + rcv_comp,
        "received_kg": str(rcv_totals["rec"].quantize(Decimal("0.001"))),
        "accepted_kg": str(rcv_totals["acc"].quantize(Decimal("0.001"))),
        "rejected_kg": str(rcv_totals["rej"].quantize(Decimal("0.001"))),
        "receiving_waste_kg": str(rcv_totals["wst"].quantize(Decimal("0.001"))),
        "production_active": prod_active,
        "production_completed": prod_comp,
        "production_cancelled": prod_canc,
        "production_total": prod_active + prod_comp + prod_canc,
        "production_input_kg": str(prod_in_kg.quantize(Decimal("0.001"))),
        "production_output_kg": str(lot_totals["qty"].quantize(Decimal("0.001"))),
        "production_waste_kg": str(prod_waste_kg.quantize(Decimal("0.001"))),
        "boxes_produced": int(lot_totals["boxes"] or 0),
        "invoices_draft": inv_draft,
        "invoices_approved": inv_approved,
        "invoices_cancelled": inv_cancelled,
        "invoices_total": inv_draft + inv_approved + inv_cancelled,
        "invoices_paid_count": paid_cnt,
        "invoices_credit_count": credit_cnt,
        "invoices_with_balance_count": with_bal_cnt,
        "sales_qty_kg": str(sales_qty_kg.quantize(Decimal("0.001"))),
        "net_dispatched_kg": str(net_dispatched_kg),
        "base_currency_code": base_currency_code,
        "sales_base_total": str(sales_base_total.quantize(Decimal("0.001"))),
        "sales_base_paid": str(sales_base_paid.quantize(Decimal("0.001"))),
        "sales_base_remaining": str(sales_base_rem.quantize(Decimal("0.001"))),
        "local_sales_base": str(local_sales_base.quantize(Decimal("0.001"))),
        "export_sales_base": str(export_sales_base.quantize(Decimal("0.001"))),
        "estimated_cost_base": str(estimated_cost_base.quantize(Decimal("0.001"))),
        "estimated_profit_base": str(estimated_profit_base.quantize(Decimal("0.001"))),
        "top_customers": top_customers,
        "approved_by_currency": [
            {
                "currency_code": row["currency_code"],
                "count": row["count"],
                "total_amount": str(row["total_amount"].quantize(Decimal("0.001"))),
                "total_paid": str(row["total_paid"].quantize(Decimal("0.001"))),
                "total_remaining": str(row["total_remaining"].quantize(Decimal("0.001"))),
            }
            for row in sorted(by_cur.values(), key=lambda x: x["currency_code"])
        ],
        "freezer_used_kg": str(total_used_kg.quantize(Decimal("0.001"))),
        "freezer_reserved_kg": str(total_reserved_kg.quantize(Decimal("0.001"))),
        "freezer_free_kg": str(total_free_kg),
        "lots_available": StockLot.objects.filter(status=StockLotStatus.AVAILABLE).count(),
        "products_report": compute_products_analytics(mode, ref_date=ref_date),
    }


def compute_products_analytics(
    period_mode: str = "all",
    ref_date: date | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> dict:
    """Per-product and per-species receiving, production, stock, sales, and top consuming country analytics."""
    if date_from is not None or date_to is not None:
        from datetime import datetime, time, timedelta
        from django.utils import timezone as _tz

        tz = _tz.get_current_timezone()
        mode = "range"
        ref_iso = (date_to or date_from).isoformat()
        start_dt = _tz.make_aware(datetime.combine(date_from, time.min), tz) if date_from else None
        end_dt = _tz.make_aware(datetime.combine(date_to + timedelta(days=1), time.min), tz) if date_to else None
        period_label = f"من {date_from.isoformat() if date_from else 'البداية'} إلى {date_to.isoformat() if date_to else 'الآن'}"
    else:
        mode, period_label, ref_iso, start_dt, end_dt = _period_bounds(period_mode, ref_date)

    base_cur = Currency.objects.filter(is_base_currency=True).first()
    base_currency_code = base_cur.code if base_cur else ""

    qii_qs = QualityInspectionItem.objects.select_related("fish_species", "quality_inspection__receiving_batch")
    lot_qs = StockLot.objects.all()
    inv_item_qs = SalesInvoiceItem.objects.filter(
        sales_invoice__status=InvoiceStatus.APPROVED,
    ).select_related("product", "sales_invoice", "sales_invoice__customer", "sales_invoice__currency")
    draft_item_qs = SalesInvoiceItem.objects.filter(sales_invoice__status=InvoiceStatus.DRAFT)
    sale_mv_qs = StockMovement.objects.filter(movement_type=MovementType.SALE_ISSUE)
    rev_mv_qs = StockMovement.objects.filter(
        movement_type=MovementType.REVERSAL,
        reversal_of__movement_type=MovementType.SALE_ISSUE,
    )

    if start_dt is not None:
        qii_qs = qii_qs.filter(quality_inspection__receiving_batch__received_at__gte=start_dt)
        lot_qs = lot_qs.filter(produced_at__gte=start_dt)
        inv_item_qs = inv_item_qs.filter(sales_invoice__invoice_date__gte=start_dt)
        draft_item_qs = draft_item_qs.filter(sales_invoice__invoice_date__gte=start_dt)
        sale_mv_qs = sale_mv_qs.filter(occurred_at__gte=start_dt)
        rev_mv_qs = rev_mv_qs.filter(occurred_at__gte=start_dt)
    if end_dt is not None:
        qii_qs = qii_qs.filter(quality_inspection__receiving_batch__received_at__lt=end_dt)
        lot_qs = lot_qs.filter(produced_at__lt=end_dt)
        inv_item_qs = inv_item_qs.filter(sales_invoice__invoice_date__lt=end_dt)
        draft_item_qs = draft_item_qs.filter(sales_invoice__invoice_date__lt=end_dt)
        sale_mv_qs = sale_mv_qs.filter(occurred_at__lt=end_dt)
        rev_mv_qs = rev_mv_qs.filter(occurred_at__lt=end_dt)

    # 1. Receiving by FishSpecies (raw fish enters receiving & QC per species)
    species_map: dict[int, dict] = {}
    for sp in FishSpecies.objects.order_by("name_ar"):
        species_map[sp.pk] = {
            "species_id": sp.pk,
            "species_code": sp.code,
            "species_name": sp.name_ar,
            "received_kg": Decimal("0.000"),
            "accepted_kg": Decimal("0.000"),
            "rejected_kg": Decimal("0.000"),
            "waste_kg": Decimal("0.000"),
            "batch_ids": set(),
        }
    for qii in qii_qs:
        sid = qii.fish_species_id
        if sid not in species_map:
            species_map[sid] = {
                "species_id": sid,
                "species_code": qii.fish_species.code,
                "species_name": qii.fish_species.name_ar,
                "received_kg": Decimal("0.000"),
                "accepted_kg": Decimal("0.000"),
                "rejected_kg": Decimal("0.000"),
                "waste_kg": Decimal("0.000"),
                "batch_ids": set(),
            }
        row = species_map[sid]
        row["received_kg"] += qii.received_quantity or Decimal("0.000")
        row["accepted_kg"] += qii.accepted_quantity or Decimal("0.000")
        row["rejected_kg"] += qii.rejected_quantity or Decimal("0.000")
        row["waste_kg"] += qii.waste_quantity or Decimal("0.000")
        row["batch_ids"].add(qii.quality_inspection.receiving_batch_id)

    # 2. Production & Current On-Hand Balances by Product
    prod_produced_map: dict[int, dict] = {}
    for agg in lot_qs.values("product_id").annotate(
        qty=Coalesce(Sum("quantity_produced"), Decimal("0.000")),
        boxes=Coalesce(Sum("box_count"), 0),
    ):
        prod_produced_map[agg["product_id"]] = {
            "qty": agg["qty"] or Decimal("0.000"),
            "boxes": int(agg["boxes"] or 0),
        }

    on_hand_map: dict[int, Decimal] = {}
    for agg in (
        StockBalance.objects.filter(quantity_on_hand__gt=0)
        .values("stock_lot__product_id")
        .annotate(qty=Coalesce(Sum("quantity_on_hand"), Decimal("0.000")))
    ):
        on_hand_map[agg["stock_lot__product_id"]] = agg["qty"] or Decimal("0.000")

    dispatched_map: dict[int, Decimal] = {}
    for agg in sale_mv_qs.values("stock_lot__product_id").annotate(qty=Coalesce(Sum("quantity"), Decimal("0.000"))):
        pid = agg["stock_lot__product_id"]
        dispatched_map[pid] = dispatched_map.get(pid, Decimal("0.000")) + (agg["qty"] or Decimal("0.000"))
    for agg in rev_mv_qs.values("stock_lot__product_id").annotate(qty=Coalesce(Sum("quantity"), Decimal("0.000"))):
        pid = agg["stock_lot__product_id"]
        dispatched_map[pid] = dispatched_map.get(pid, Decimal("0.000")) - (agg["qty"] or Decimal("0.000"))

    draft_qty_map: dict[int, Decimal] = {}
    for agg in draft_item_qs.values("product_id").annotate(qty=Coalesce(Sum("quantity"), Decimal("0.000"))):
        draft_qty_map[agg["product_id"]] = agg["qty"] or Decimal("0.000")

    # 3. Approved Sales & Country Consumption by Product and Overall
    prod_sales_map: dict[int, dict] = {}
    country_map: dict[str, dict] = {}
    total_sold_all_kg = Decimal("0.000")

    for it in inv_item_qs:
        pid = it.product_id
        inv = it.sales_invoice
        qty = it.quantity or Decimal("0.000")
        rate = inv.exchange_rate or Decimal("1")
        base_amt = (it.line_total or Decimal("0.0000")) * rate
        country = (inv.destination_country or (inv.customer.country if inv.customer_id else "") or "محلي / غير محددة").strip()

        total_sold_all_kg += qty
        if pid not in prod_sales_map:
            prod_sales_map[pid] = {
                "sold_kg": Decimal("0.000"),
                "base_amount": Decimal("0.0000"),
                "invoice_ids": set(),
                "by_country": {},
            }
        ps = prod_sales_map[pid]
        ps["sold_kg"] += qty
        ps["base_amount"] += base_amt
        ps["invoice_ids"].add(inv.pk)
        if country not in ps["by_country"]:
            ps["by_country"][country] = {"qty": Decimal("0.000"), "base_amount": Decimal("0.0000")}
        ps["by_country"][country]["qty"] += qty
        ps["by_country"][country]["base_amount"] += base_amt

        if country not in country_map:
            country_map[country] = {
                "country": country,
                "total_qty_kg": Decimal("0.000"),
                "total_base_amount": Decimal("0.0000"),
                "invoice_ids": set(),
                "by_product": {},
            }
        cm = country_map[country]
        cm["total_qty_kg"] += qty
        cm["total_base_amount"] += base_amt
        cm["invoice_ids"].add(inv.pk)
        cm["by_product"][pid] = cm["by_product"].get(pid, Decimal("0.000")) + qty

    products_qs = Product.objects.select_related(
        "fish_size__fish_species", "fish_size__size", "fish_grade"
    ).order_by("fish_size__fish_species__name_ar", "fish_size__size__sort_order", "fish_grade__sort_order")

    product_label_by_id: dict[int, str] = {}
    product_rows: list[dict] = []
    for prod in products_qs:
        sp = prod.fish_size.fish_species
        label = f"{sp.name_ar} • {prod.fish_size.size.name_ar} • {prod.fish_grade.name_ar}"
        product_label_by_id[prod.pk] = label
        sp_info = species_map.get(sp.pk, {})
        prod_info = prod_produced_map.get(prod.pk, {"qty": Decimal("0.000"), "boxes": 0})
        on_hand = on_hand_map.get(prod.pk, Decimal("0.000"))
        dispatched = max(dispatched_map.get(prod.pk, Decimal("0.000")), Decimal("0.000"))
        draft_qty = draft_qty_map.get(prod.pk, Decimal("0.000"))
        ps = prod_sales_map.get(pid := prod.pk, None)
        sold_kg = ps["sold_kg"] if ps else Decimal("0.000")
        sold_amt = ps["base_amount"] if ps else Decimal("0.0000")
        inv_cnt = len(ps["invoice_ids"]) if ps else 0

        top_country = "—"
        top_country_kg = Decimal("0.000")
        top_country_pct = 0
        countries_breakdown = []
        if ps and ps["by_country"]:
            sorted_c = sorted(ps["by_country"].items(), key=lambda kv: (-kv[1]["qty"], kv[0]))
            top_country = sorted_c[0][0]
            top_country_kg = sorted_c[0][1]["qty"]
            top_country_pct = int(round((top_country_kg / sold_kg) * 100)) if sold_kg > 0 else 0
            countries_breakdown = [
                {
                    "country": c_name,
                    "qty_kg": str(c_vals["qty"].quantize(Decimal("0.001"))),
                    "base_amount": str(c_vals["base_amount"].quantize(Decimal("0.001"))),
                    "share_pct": int(round((c_vals["qty"] / sold_kg) * 100)) if sold_kg > 0 else 0,
                }
                for c_name, c_vals in sorted_c
            ]

        product_rows.append(
            {
                "product_id": prod.pk,
                "product_code": prod.code,
                "product_label": label,
                "species_id": sp.pk,
                "species_name": sp.name_ar,
                "size_name": prod.fish_size.size.name_ar,
                "grade_name": prod.fish_grade.name_ar,
                "is_active": bool(prod.is_active),
                "species_received_kg": str((sp_info.get("received_kg") or Decimal("0.000")).quantize(Decimal("0.001"))),
                "species_accepted_kg": str((sp_info.get("accepted_kg") or Decimal("0.000")).quantize(Decimal("0.001"))),
                "produced_kg": str((prod_info["qty"] or Decimal("0.000")).quantize(Decimal("0.001"))),
                "produced_boxes": prod_info["boxes"],
                "on_hand_kg": str(on_hand.quantize(Decimal("0.001"))),
                "sold_qty_kg": str(sold_kg.quantize(Decimal("0.001"))),
                "sold_qty_num": float(sold_kg),
                "sold_base_amount": str(sold_amt.quantize(Decimal("0.001"))),
                "sold_invoices_count": inv_cnt,
                "draft_qty_kg": str(draft_qty.quantize(Decimal("0.001"))),
                "dispatched_kg": str(dispatched.quantize(Decimal("0.001"))),
                "top_country": top_country,
                "top_country_kg": str(top_country_kg.quantize(Decimal("0.001"))),
                "top_country_pct": top_country_pct,
                "countries_breakdown": countries_breakdown,
            }
        )

    product_rows.sort(
        key=lambda x: (-x["sold_qty_num"], -float(x["produced_kg"]), -float(x["species_received_kg"]), x["product_label"])
    )

    country_rows: list[dict] = []
    for c_name, cm in sorted(country_map.items(), key=lambda kv: (-kv[1]["total_qty_kg"], kv[0])):
        top_pid, top_pqty = (
            max(cm["by_product"].items(), key=lambda kv: kv[1]) if cm["by_product"] else (None, Decimal("0.000"))
        )
        share_pct = int(round((cm["total_qty_kg"] / total_sold_all_kg) * 100)) if total_sold_all_kg > 0 else 0
        country_rows.append(
            {
                "country": c_name,
                "total_qty_kg": str(cm["total_qty_kg"].quantize(Decimal("0.001"))),
                "total_qty_num": float(cm["total_qty_kg"]),
                "total_base_amount": str(cm["total_base_amount"].quantize(Decimal("0.001"))),
                "invoices_count": len(cm["invoice_ids"]),
                "share_pct": share_pct,
                "top_product_label": product_label_by_id.get(top_pid, "—") if top_pid else "—",
                "top_product_kg": str(top_pqty.quantize(Decimal("0.001"))),
            }
        )

    species_receiving_rows = [
        {
            "species_id": s["species_id"],
            "species_code": s["species_code"],
            "species_name": s["species_name"],
            "received_kg": str(s["received_kg"].quantize(Decimal("0.001"))),
            "accepted_kg": str(s["accepted_kg"].quantize(Decimal("0.001"))),
            "rejected_kg": str(s["rejected_kg"].quantize(Decimal("0.001"))),
            "waste_kg": str(s["waste_kg"].quantize(Decimal("0.001"))),
            "batches_count": len(s["batch_ids"]),
        }
        for s in sorted(species_map.values(), key=lambda x: (-x["received_kg"], x["species_name"]))
        if s["received_kg"] > 0 or s["batch_ids"]
    ]

    top_product_row = next((p for p in product_rows if p["sold_qty_num"] > 0), None)
    top_country_row = country_rows[0] if country_rows else None

    return {
        "period_mode": mode,
        "period_label": period_label,
        "ref_date": ref_iso,
        "base_currency_code": base_currency_code,
        "total_products_count": len(product_rows),
        "total_sold_kg": str(total_sold_all_kg.quantize(Decimal("0.001"))),
        "top_product_label": top_product_row["product_label"] if top_product_row else "—",
        "top_product_sold_kg": top_product_row["sold_qty_kg"] if top_product_row else "0.000",
        "top_country_name": top_country_row["country"] if top_country_row else "—",
        "top_country_qty_kg": top_country_row["total_qty_kg"] if top_country_row else "0.000",
        "top_country_share_pct": top_country_row["share_pct"] if top_country_row else 0,
        "product_rows": product_rows,
        "country_rows": country_rows,
        "species_receiving_rows": species_receiving_rows,
    }


def _scope_to_period_mode(scope: str) -> str:
    return {
        ReportScope.DAILY: "day",
        ReportScope.MONTHLY: "month",
        ReportScope.YEARLY: "year",
        ReportScope.ONE_TIME: "all",
    }.get(scope, "day")


def build_report_snapshot(category: str, scope: str, *, ref_date: date | None = None) -> tuple[str, dict]:
    period_mode = _scope_to_period_mode(scope)
    stats = compute_period_analytics(period_mode, ref_date=ref_date)
    _, _, _, start_dt, end_dt = _period_bounds(period_mode, ref_date)

    detail_tables: dict[str, list] = {}
    if category in (ReportCategory.ALL, ReportCategory.RECEIVING):
        r_qs = ReceivingBatch.objects.select_related("supplier").prefetch_related("quality_inspections__items").order_by("-received_at", "-id")
        if start_dt is not None and end_dt is not None:
            r_qs = r_qs.filter(received_at__gte=start_dt, received_at__lt=end_dt)
        receiving_rows = []
        for rb in r_qs[:30]:
            rec_kg = Decimal("0.000")
            acc_kg = Decimal("0.000")
            wst_kg = Decimal("0.000")
            for qi in rb.quality_inspections.all():
                for qii in qi.items.all():
                    rec_kg += qii.received_quantity or Decimal("0.000")
                    acc_kg += qii.accepted_quantity or Decimal("0.000")
                    wst_kg += qii.waste_quantity or Decimal("0.000")
            receiving_rows.append(
                {
                    "batch_code": rb.batch_code,
                    "supplier_name": rb.supplier.name if rb.supplier_id else "—",
                    "status_label": rb.get_status_display(),
                    "received_at": timezone.localtime(rb.received_at).strftime("%Y-%m-%d %H:%M"),
                    "received_kg": str(rec_kg.quantize(Decimal("0.001"))),
                    "accepted_kg": str(acc_kg.quantize(Decimal("0.001"))),
                    "waste_kg": str(wst_kg.quantize(Decimal("0.001"))),
                }
            )
        detail_tables["receiving_rows"] = receiving_rows

    if category in (ReportCategory.ALL, ReportCategory.PRODUCTION):
        p_qs = ProductionBatch.objects.prefetch_related("inputs", "stock_lots").order_by("-started_at", "-id")
        if start_dt is not None and end_dt is not None:
            p_qs = p_qs.filter(started_at__gte=start_dt, started_at__lt=end_dt)
        production_rows = []
        for pb in p_qs[:30]:
            in_kg = sum((inp.quantity_used or Decimal("0.000") for inp in pb.inputs.all()), Decimal("0.000"))
            lots_list = list(pb.stock_lots.all())
            out_kg = sum((lt.quantity_produced or Decimal("0.000") for lt in lots_list), Decimal("0.000"))
            production_rows.append(
                {
                    "batch_code": pb.batch_code,
                    "status_label": pb.get_status_display(),
                    "started_at": timezone.localtime(pb.started_at).strftime("%Y-%m-%d %H:%M"),
                    "input_kg": str(in_kg.quantize(Decimal("0.001"))),
                    "output_kg": str(out_kg.quantize(Decimal("0.001"))),
                    "waste_kg": str((pb.waste_quantity or Decimal("0.000")).quantize(Decimal("0.001"))),
                    "lots_count": len(lots_list),
                }
            )
        detail_tables["production_rows"] = production_rows

    if category in (ReportCategory.ALL, ReportCategory.INVENTORY):
        tree = get_freezer_3d_tree()
        detail_tables["freezer_rows"] = [
            {
                "code": f.get("code", ""),
                "name": f.get("name", ""),
                "used_kg": f.get("used_kg", "0.000"),
                "reserved_kg": f.get("total_reserved_kg", "0.000"),
                "free_kg": f.get("free_kg", "0.000"),
                "capacity_kg": f.get("capacity_kg") or "مفتوحة",
                "percent": f.get("percent", 0),
            }
            for f in tree.get("freezers", [])
        ]

    if category in (ReportCategory.ALL, ReportCategory.SALES_ACCOUNTS):
        i_qs = SalesInvoice.objects.exclude(status=InvoiceStatus.CANCELLED).select_related("customer", "currency").order_by("-invoice_date", "-id")
        if start_dt is not None and end_dt is not None:
            i_qs = i_qs.filter(invoice_date__gte=start_dt, invoice_date__lt=end_dt)
        detail_tables["invoice_rows"] = [
            {
                "invoice_number": inv.invoice_number,
                "customer_name": inv.customer.name,
                "invoice_date": timezone.localtime(inv.invoice_date).strftime("%Y-%m-%d %H:%M"),
                "currency_code": inv.currency.code,
                "is_base_currency": bool(inv.currency.is_base_currency),
                "payment_type_label": inv.get_payment_type_display(),
                "total_amount": str(inv.total_amount.quantize(Decimal("0.001"))),
                "paid_amount": str(inv.paid_amount.quantize(Decimal("0.001"))),
                "remaining_amount": str(inv.remaining_amount.quantize(Decimal("0.001"))),
                "status_label": inv.get_status_display(),
            }
            for inv in i_qs[:40]
        ]

    if category in (ReportCategory.ALL, ReportCategory.RECEIVING, ReportCategory.SALES_ACCOUNTS):
        pr = stats.get("products_report") or {}
        detail_tables["product_rows"] = pr.get("product_rows") or []
        detail_tables["country_rows"] = pr.get("country_rows") or []

    stats["category"] = category
    stats["detail_tables"] = detail_tables

    cur_suffix = f" {stats['base_currency_code']}" if stats["base_currency_code"] else ""
    parts = [f"نطاق البيانات: {stats['period_label']}"]

    if category in (ReportCategory.ALL, ReportCategory.RECEIVING):
        parts.append(
            f"الاستلام والجودة: {stats['receiving_total']} دفعة ({stats['receiving_completed']} مكتملة، {stats['receiving_active']} قيد الفحص) "
            f"| مستلم {stats['received_kg']} كجم | مقبول {stats['accepted_kg']} كجم | هالك {stats['receiving_waste_kg']} كجم"
        )
    if category in (ReportCategory.ALL, ReportCategory.PRODUCTION):
        parts.append(
            f"الإنتاج والتعبئة: {stats['production_total']} دفعة | مدخل {stats['production_input_kg']} كجم | منتج {stats['production_output_kg']} كجم ({stats['boxes_produced']} صندوق) | هالك {stats['production_waste_kg']} كجم"
        )
    if category in (ReportCategory.ALL, ReportCategory.INVENTORY):
        parts.append(
            f"الثلاجات والمخزون: رصيد فعلي {stats['freezer_used_kg']} كجم | محجوز {stats['freezer_reserved_kg']} كجم | متاح حر {stats['freezer_free_kg']} كجم ({stats['lots_available']} بالتة متاح)"
        )
    if category in (ReportCategory.ALL, ReportCategory.SALES_ACCOUNTS):
        parts.append(
            f"المبيعات والحسابات: {stats['invoices_approved']} فاتورة معتمدة (مدفوعة {stats['invoices_paid_count']} / آجل {stats['invoices_credit_count']}) "
            f"| إجمالي {stats['sales_base_total']}{cur_suffix} | مسدد {stats['sales_base_paid']}{cur_suffix} | متبقي على العملاء {stats['sales_base_remaining']}{cur_suffix}"
        )

    return " — ".join(parts), stats


def _advance_next_run(dt: datetime, scope: str) -> datetime | None:
    tz = timezone.get_current_timezone()
    local_dt = timezone.localtime(dt, tz)
    if scope == ReportScope.DAILY:
        return local_dt + timedelta(days=1)
    if scope == ReportScope.MONTHLY:
        year = local_dt.year
        month = local_dt.month + 1
        if month > 12:
            month = 1
            year += 1
        day = min(local_dt.day, calendar.monthrange(year, month)[1])
        return timezone.make_aware(
            datetime.combine(date(year, month, day), local_dt.timetz().replace(tzinfo=None)),
            tz,
        )
    if scope == ReportScope.YEARLY:
        year = local_dt.year + 1
        day = min(local_dt.day, calendar.monthrange(year, local_dt.month)[1])
        return timezone.make_aware(
            datetime.combine(date(year, local_dt.month, day), local_dt.timetz().replace(tzinfo=None)),
            tz,
        )
    return None


def create_scheduled_report(
    *,
    title: str,
    report_scope: str,
    report_category: str,
    next_run_at,
    notes: str = "",
    target_user_ids: list[int] | None = None,
    created_by=None,
) -> ScheduledReport:
    def _tx():
        clean_title = (title or "").strip()
        if not clean_title:
            raise ReportValidationError("عنوان التقرير أو الإبلاغ مطلوب.", field="title")
        if report_scope not in ReportScope.values:
            raise ReportValidationError("الدورية المحددة غير صالحة.", field="report_scope")
        if report_category not in ReportCategory.values:
            raise ReportValidationError("تصنيف التقرير غير صالح.", field="report_category")
        if next_run_at is None:
            raise ReportValidationError("موعد الإشعار المستقبلي مطلوب.", field="next_run_at")

        run_dt = next_run_at
        if timezone.is_naive(run_dt):
            run_dt = timezone.make_aware(run_dt, timezone.get_current_timezone())

        users_to_target = []
        if target_user_ids:
            UserModel = get_user_model()
            clean_ids = []
            for raw_uid in target_user_ids:
                try:
                    uid_int = int(raw_uid)
                except (TypeError, ValueError) as exc:
                    raise ReportValidationError("معرف المستخدم المختار غير صالح.", field="target_users") from exc
                if uid_int not in clean_ids:
                    clean_ids.append(uid_int)
            users_to_target = list(UserModel.objects.filter(pk__in=clean_ids, is_active=True))
            if len(users_to_target) != len(clean_ids):
                raise ReportValidationError("أحد المستخدمين المحددين غير موجود أو غير نشط.", field="target_users")

        report = ScheduledReport(
            title=clean_title,
            report_scope=report_scope,
            report_category=report_category,
            next_run_at=run_dt,
            is_active=True,
            notes=(notes or "").strip(),
            created_by=created_by,
        )
        try:
            report.full_clean()
            report.save()
        except ValidationError as exc:
            raise ReportValidationError("بيانات جدولة التقرير غير صالحة.") from exc
        if users_to_target:
            report.target_users.set(users_to_target)
        return report

    return run_in_immediate_tx(_tx)


def _issue_notification_in_tx(report: ScheduledReport, *, when_dt: datetime, advance_schedule: bool) -> ReportNotification:
    local_d = timezone.localtime(when_dt).date()
    summary_text, payload = build_report_snapshot(
        report.report_category,
        report.report_scope,
        ref_date=local_d,
    )
    notif = ReportNotification.objects.create(
        scheduled_report=report,
        title=f"📊 {report.title} ({report.get_report_scope_display()})",
        summary_text=summary_text,
        payload_json=payload,
        is_read=False,
        triggered_at=when_dt,
    )
    targets = list(report.target_users.all())
    if targets:
        notif.target_users.set(targets)
    report.last_run_at = when_dt
    if advance_schedule:
        if report.report_scope == ReportScope.ONE_TIME:
            report.is_active = False
        else:
            nxt = report.next_run_at
            while nxt is not None and nxt <= when_dt:
                nxt = _advance_next_run(nxt, report.report_scope)
            if nxt is not None:
                report.next_run_at = nxt
    report.save(update_fields=["last_run_at", "next_run_at", "is_active", "updated_at"])
    return notif


def evaluate_due_scheduled_reports() -> list[ReportNotification]:
    """Trigger notifications for all active ScheduledReports whose next_run_at has arrived."""
    now = timezone.now()
    if not ScheduledReport.objects.filter(is_active=True, next_run_at__lte=now).exists():
        return []

    def _tx():
        now_tx = timezone.now()
        due_reports = list(
            ScheduledReport.objects.filter(is_active=True, next_run_at__lte=now_tx).order_by("next_run_at", "id")
        )
        created = []
        for rep in due_reports:
            created.append(_issue_notification_in_tx(rep, when_dt=now_tx, advance_schedule=True))
        return created

    return run_in_immediate_tx(_tx)


def trigger_scheduled_report_now(report: ScheduledReport) -> ReportNotification:
    def _tx():
        current = ScheduledReport.objects.get(pk=report.pk)
        return _issue_notification_in_tx(current, when_dt=timezone.now(), advance_schedule=False)

    return run_in_immediate_tx(_tx)


def toggle_scheduled_report_active(report: ScheduledReport) -> ScheduledReport:
    def _tx():
        current = ScheduledReport.objects.get(pk=report.pk)
        current.is_active = not current.is_active
        current.save(update_fields=["is_active", "updated_at"])
        return current

    return run_in_immediate_tx(_tx)


def delete_scheduled_report(report: ScheduledReport) -> None:
    def _tx():
        ScheduledReport.objects.filter(pk=report.pk).delete()

    return run_in_immediate_tx(_tx)


def filter_scheduled_reports_for_user(qs, user):
    if user is None or not getattr(user, "is_authenticated", False):
        return qs
    return qs.filter(Q(target_users__isnull=True) | Q(target_users=user) | Q(created_by=user)).distinct()


def filter_notifications_for_user(qs, user):
    if user is None or not getattr(user, "is_authenticated", False):
        return qs
    return qs.filter(Q(target_users__isnull=True) | Q(target_users=user)).distinct()


def is_notification_read_for_user(notif: ReportNotification, user) -> bool:
    if notif.is_read:
        return True
    if user is not None and getattr(user, "is_authenticated", False):
        return notif.read_by.filter(pk=user.pk).exists()
    return False


def mark_report_notification_read(notif_id: int | None = None, *, user=None) -> int:
    def _tx():
        now = timezone.now()
        qs = filter_notifications_for_user(ReportNotification.objects.all(), user)
        if notif_id is not None:
            qs = qs.filter(pk=notif_id)
        notifs = list(qs.prefetch_related("target_users", "read_by"))
        updated_cnt = 0
        for notif in notifs:
            changed = False
            if user is not None and getattr(user, "is_authenticated", False):
                if not notif.read_by.filter(pk=user.pk).exists():
                    notif.read_by.add(user)
                    changed = True
            target_ids = set(notif.target_users.values_list("pk", flat=True))
            if not target_ids:
                if not notif.is_read:
                    notif.is_read = True
                    notif.read_at = now
                    notif.save(update_fields=["is_read", "read_at"])
                    changed = True
            else:
                read_ids = set(notif.read_by.values_list("pk", flat=True))
                if target_ids.issubset(read_ids) and not notif.is_read:
                    notif.is_read = True
                    notif.read_at = now
                    notif.save(update_fields=["is_read", "read_at"])
                    changed = True
            if changed:
                updated_cnt += 1
        return updated_cnt

    return run_in_immediate_tx(_tx)
