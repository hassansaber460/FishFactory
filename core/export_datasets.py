"""Shared dataset builders for universal XLSX/PDF exports and structured XLSX imports."""

from __future__ import annotations

from datetime import datetime, time, timedelta
from decimal import Decimal, InvalidOperation

from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import Http404
from django.utils import timezone
from django.utils.dateparse import parse_date

from catalog.models import Currency, ExchangeRate, Product, StorageLocation
from core.models import ReportNotification, ScheduledReport, UserActivityLog
from core.reports_service import compute_products_analytics
from inventory.models import ProductionBatch, ProductionBatchInput, StockBalance, StockLot, StockMovement
from parties.models import Customer, CustomerType, Supplier, SupplierSourceType
from receiving.models import QualityInspectionItem, ReceivingBatch
from sales.models import InvoiceStatus, SalesInvoice, SalesInvoiceItem


def _fmt_dt(dt) -> str:
    if not dt:
        return "—"
    return timezone.localtime(dt).strftime("%Y-%m-%d %H:%M")


def _parse_date_range(request):
    """Parse optional ?date_from=YYYY-MM-DD&date_to=YYYY-MM-DD into (d_from, d_to, start_dt, end_dt, label)."""
    raw_from = (request.GET.get("date_from") or "").strip()
    raw_to = (request.GET.get("date_to") or "").strip()
    d_from = parse_date(raw_from) if raw_from else None
    d_to = parse_date(raw_to) if raw_to else None
    tz = timezone.get_current_timezone()
    start_dt = timezone.make_aware(datetime.combine(d_from, time.min), tz) if d_from else None
    end_dt = timezone.make_aware(datetime.combine(d_to + timedelta(days=1), time.min), tz) if d_to else None
    if d_from or d_to:
        label = f"الفترة: من {d_from.isoformat() if d_from else 'البداية'} إلى {d_to.isoformat() if d_to else 'الآن'}"
    else:
        label = "كل الفترات"
    return d_from, d_to, start_dt, end_dt, label


def _filter_dt(qs, field: str, start_dt, end_dt):
    if start_dt is not None:
        qs = qs.filter(**{f"{field}__gte": start_dt})
    if end_dt is not None:
        qs = qs.filter(**{f"{field}__lt": end_dt})
    return qs


def _inventory_sheets(start_dt=None, end_dt=None) -> list[tuple[str, list[str], list[list]]]:
    balances = _filter_dt(
        StockBalance.objects.filter(quantity_on_hand__gt=0),
        "stock_lot__produced_at",
        start_dt,
        end_dt,
    ).select_related(
            "stock_lot",
            "stock_lot__product",
            "stock_lot__product__fish_grade",
            "stock_lot__product__fish_size__fish_species",
            "stock_lot__product__fish_size__size",
            "storage_location",
            "storage_location__parent",
        ).order_by("storage_location__name", "stock_lot__lot_code")
    balance_rows = []
    for bal in balances:
        lot = bal.stock_lot
        prod = lot.product
        prod_name = f"{prod.fish_size.fish_species.name_ar} — {prod.fish_size.size.name_ar} — {prod.fish_grade.name_ar}"
        loc = bal.storage_location
        loc_name = f"{loc.parent.name} / {loc.name}" if loc.parent_id else loc.name
        balance_rows.append(
            [
                lot.lot_code,
                prod_name,
                prod.code,
                loc_name,
                float(bal.quantity_on_hand or 0),
                lot.get_status_display(),
                _fmt_dt(lot.produced_at),
                lot.expiry_date.isoformat() if lot.expiry_date else "—",
            ]
        )

    lots = _filter_dt(
        StockLot.objects.select_related(
            "production_batch",
            "product",
            "product__fish_grade",
            "product__fish_size__fish_species",
            "product__fish_size__size",
        ),
        "produced_at",
        start_dt,
        end_dt,
    ).order_by("-produced_at", "-id")[:1000]
    lot_rows = []
    for lot in lots:
        prod = lot.product
        prod_name = f"{prod.fish_size.fish_species.name_ar} — {prod.fish_size.size.name_ar} — {prod.fish_grade.name_ar}"
        lot_rows.append(
            [
                lot.lot_code,
                lot.production_batch.batch_code if lot.production_batch_id else "—",
                prod_name,
                float(lot.quantity_produced or 0),
                int(lot.box_count or 0),
                lot.get_status_display(),
                _fmt_dt(lot.produced_at),
                lot.expiry_date.isoformat() if lot.expiry_date else "—",
            ]
        )

    movements = _filter_dt(
        StockMovement.objects.select_related("stock_lot", "from_location", "to_location", "performed_by"),
        "occurred_at",
        start_dt,
        end_dt,
    ).order_by("-occurred_at", "-id")[:1000]
    mv_rows = [
        [
            _fmt_dt(mv.occurred_at),
            mv.stock_lot.lot_code if mv.stock_lot_id else "—",
            mv.get_movement_type_display(),
            mv.from_location.name if mv.from_location_id else "—",
            mv.to_location.name if mv.to_location_id else "—",
            float(mv.quantity or 0),
            (mv.performed_by.full_name or mv.performed_by.username) if mv.performed_by_id else "—",
            mv.notes or "",
        ]
        for mv in movements
    ]

    return [
        (
            "الأرصدة المتاحة",
            ["كود البالتة", "المنتج", "كود المنتج", "موقع التخزين", "الكمية المتاحة (كجم)", "الحالة", "تاريخ الإنتاج", "تاريخ الصلاحية"],
            balance_rows,
        ),
        (
            "بالتات المخزون",
            ["كود البالتة", "دفعة الإنتاج", "المنتج", "الكمية المنتجة (كجم)", "عدد الصناديق", "الحالة", "تاريخ الإنتاج", "تاريخ الصلاحية"],
            lot_rows,
        ),
        (
            "حركات المخزون",
            ["التاريخ", "كود البالتة", "نوع الحركة", "من موقع", "إلى موقع", "الكمية (كجم)", "المنفذ", "ملاحظات"],
            mv_rows,
        ),
    ]


def _production_sheets(start_dt=None, end_dt=None) -> list[tuple[str, list[str], list[list]]]:
    batches = _filter_dt(
        ProductionBatch.objects.select_related("freezing_location"),
        "started_at",
        start_dt,
        end_dt,
    ).order_by("-started_at", "-id")[:1000]
    batch_rows = [
        [
            b.batch_code,
            b.get_status_display(),
            b.freezing_location.name if b.freezing_location_id else "—",
            _fmt_dt(b.started_at),
            _fmt_dt(b.expected_freezing_ended_at),
            _fmt_dt(b.ended_at),
            float(b.waste_quantity or 0),
            b.notes or "",
        ]
        for b in batches
    ]
    inputs = _filter_dt(
        ProductionBatchInput.objects.select_related(
            "production_batch",
            "quality_inspection_item__fish_species",
            "quality_inspection_item__quality_inspection__receiving_batch",
        ),
        "production_batch__started_at",
        start_dt,
        end_dt,
    ).order_by("-id")[:1000]
    input_rows = [
        [
            inp.production_batch.batch_code,
            inp.quality_inspection_item.quality_inspection.receiving_batch.batch_code,
            inp.quality_inspection_item.fish_species.name_ar,
            float(inp.quantity_used or 0),
        ]
        for inp in inputs
    ]
    return [
        (
            "دفعات الإنتاج",
            ["كود الدفعة", "الحالة", "موقع التجميد", "وقت البدء", "الانتهاء المتوقع", "وقت الانتهاء", "الهالك (كجم)", "ملاحظات"],
            batch_rows,
        ),
        (
            "مدخلات الإنتاج",
            ["دفعة الإنتاج", "دفعة الاستلام", "نوع السمك", "الكمية المستخدمة (كجم)"],
            input_rows,
        ),
    ]


def _receiving_sheets(start_dt=None, end_dt=None) -> list[tuple[str, list[str], list[list]]]:
    batches = _filter_dt(
        ReceivingBatch.objects.select_related("supplier"),
        "received_at",
        start_dt,
        end_dt,
    ).order_by("-received_at", "-id")[:1000]
    batch_rows = [
        [
            b.batch_code,
            b.supplier.name if b.supplier_id else "—",
            b.trip_reference or "—",
            b.delivery_note_no or "—",
            b.vehicle_number or "—",
            _fmt_dt(b.received_at),
            b.get_status_display(),
            _fmt_dt(b.completed_at),
        ]
        for b in batches
    ]
    qc_items = _filter_dt(
        QualityInspectionItem.objects.select_related(
            "quality_inspection",
            "quality_inspection__receiving_batch",
            "fish_species",
        ),
        "quality_inspection__inspection_date",
        start_dt,
        end_dt,
    ).order_by("-id")[:1000]
    qc_rows = [
        [
            it.quality_inspection.receiving_batch.batch_code,
            _fmt_dt(it.quality_inspection.inspection_date),
            it.fish_species.name_ar if it.fish_species_id else "—",
            float(it.received_quantity or 0),
            float(it.accepted_quantity or 0),
            float(it.rejected_quantity or 0),
            float(it.waste_quantity or 0),
        ]
        for it in qc_items
    ]
    return [
        (
            "دفعات الاستلام",
            ["رقم الدفعة", "المورّد", "رحلة الصيد", "إذن التسليم", "رقم العربية", "تاريخ الاستلام", "الحالة", "تاريخ الإتمام"],
            batch_rows,
        ),
        (
            "بنود الفحص",
            ["دفعة الاستلام", "تاريخ الفحص", "نوع السمك", "المستلم (كجم)", "المقبول (كجم)", "المرفوض (كجم)", "الهالك (كجم)"],
            qc_rows,
        ),
    ]


def _sales_sheets(start_dt=None, end_dt=None) -> list[tuple[str, list[str], list[list]]]:
    invoices = _filter_dt(
        SalesInvoice.objects.select_related("customer", "currency"),
        "invoice_date",
        start_dt,
        end_dt,
    ).order_by("-invoice_date", "-id")[:1000]
    inv_rows = []
    cust_agg: dict[int, dict] = {}
    for inv in invoices:
        rem = inv.remaining_amount
        inv_rows.append(
            [
                inv.invoice_number,
                inv.customer.name if inv.customer_id else "—",
                inv.get_sale_type_display(),
                inv.get_status_display(),
                inv.get_payment_type_display(),
                _fmt_dt(inv.invoice_date),
                inv.currency.code if inv.currency_id else "—",
                float(inv.exchange_rate or 1),
                float(inv.subtotal_amount or 0),
                float(inv.additional_expense_total or 0),
                float(inv.total_amount or 0),
                float(inv.paid_amount or 0),
                float(rem),
                inv.destination_country or "—",
                inv.container_number or "—",
                inv.incoterm or "—",
            ]
        )
        if inv.status == InvoiceStatus.APPROVED and inv.customer_id:
            cid = inv.customer_id
            rate = inv.exchange_rate or Decimal("1")
            if cid not in cust_agg:
                cust_agg[cid] = {
                    "name": inv.customer.name,
                    "country": inv.customer.country or "—",
                    "count": 0,
                    "total": Decimal("0"),
                    "paid": Decimal("0"),
                    "rem": Decimal("0"),
                }
            cust_agg[cid]["count"] += 1
            cust_agg[cid]["total"] += (inv.total_amount or Decimal("0")) * rate
            cust_agg[cid]["paid"] += (inv.paid_amount or Decimal("0")) * rate
            cust_agg[cid]["rem"] += rem * rate

    items = _filter_dt(
        SalesInvoiceItem.objects.select_related(
            "sales_invoice",
            "product",
            "product__fish_grade",
            "product__fish_size__fish_species",
            "product__fish_size__size",
            "stock_lot",
            "storage_location",
        ),
        "sales_invoice__invoice_date",
        start_dt,
        end_dt,
    ).order_by("-id")[:1500]
    item_rows = [
        [
            it.sales_invoice.invoice_number,
            f"{it.product.fish_size.fish_species.name_ar} — {it.product.fish_size.size.name_ar} — {it.product.fish_grade.name_ar}",
            it.stock_lot.lot_code if it.stock_lot_id else "—",
            it.storage_location.name if it.storage_location_id else "—",
            float(it.quantity or 0),
            float(it.unit_price or 0),
            float(it.discount_amount or 0),
            float(it.line_total or 0),
        ]
        for it in items
    ]

    cust_rows = [
        [
            c["name"],
            c["country"],
            c["count"],
            float(round(c["total"], 3)),
            float(round(c["paid"], 3)),
            float(round(c["rem"], 3)),
        ]
        for c in sorted(cust_agg.values(), key=lambda x: -x["total"])
    ]
    return [
        (
            "فواتير البيع",
            [
                "رقم الفاتورة", "العميل", "نوع البيع", "الحالة", "نوع السداد",
                "تاريخ الفاتورة", "العملة", "سعر الصرف", "الإجمالي الفرعي",
                "المصروفات الإضافية", "الإجمالي", "المسدد", "المتبقي",
                "بلد الوجهة", "رقم الحاوية", "إنكوترمز",
            ],
            inv_rows,
        ),
        (
            "بنود الفواتير",
            ["رقم الفاتورة", "المنتج", "البالتة", "الموقع", "الكمية (كجم)", "سعر الوحدة", "الخصم", "الإجمالي"],
            item_rows,
        ),
        (
            "حسابات العملاء",
            ["العميل", "الدولة", "عدد الفواتير", "إجمالي المشتريات", "إجمالي المسدد", "إجمالي المتبقي"],
            cust_rows,
        ),
    ]


def _catalog_sheets(start_dt=None, end_dt=None) -> list[tuple[str, list[str], list[list]]]:
    products = Product.objects.select_related("fish_size__fish_species", "fish_size__size", "fish_grade").order_by("code")
    prod_rows = [
        [
            p.code,
            p.fish_size.fish_species.name_ar,
            p.fish_size.size.name_ar,
            p.fish_grade.name_ar,
            float(p.net_weight_per_box or 0),
            float(p.selling_price or 0),
            float(p.purchase_price or 0),
            "نشط" if p.is_active else "معطل",
        ]
        for p in products
    ]
    locs = StorageLocation.objects.select_related("parent").order_by("code")
    loc_rows = [
        [
            loc.code,
            loc.name,
            loc.get_location_type_display(),
            loc.parent.name if loc.parent_id else "رئيسي",
            float(loc.capacity_kg or 0),
            "نشط" if loc.is_active else "معطل",
        ]
        for loc in locs
    ]
    rates = _filter_dt(
        ExchangeRate.objects.select_related("from_currency", "to_currency"),
        "effective_at",
        start_dt,
        end_dt,
    ).order_by("-effective_at", "-id")[:200]
    rate_rows = [
        [
            r.from_currency.code,
            r.to_currency.code,
            float(r.rate),
            _fmt_dt(r.effective_at),
            r.source or "—",
        ]
        for r in rates
    ]
    return [
        ("المنتجات والأسعار", ["الكود", "نوع السمك", "المقاس", "الدرجة", "وزن الصندوق (كجم)", "سعر البيع", "سعر الشراء", "الحالة"], prod_rows),
        ("مواقع التخزين", ["الكود", "الاسم", "النوع", "الموقع الأب", "السعة (كجم)", "الحالة"], loc_rows),
        ("أسعار الصرف", ["من عملة", "إلى عملة", "السعر", "التاريخ", "المصدر"], rate_rows),
    ]


def _parties_sheets() -> list[tuple[str, list[str], list[list]]]:
    customers = Customer.objects.select_related("default_currency").order_by("name")
    cust_rows = [
        [
            c.code,
            c.name,
            c.get_customer_type_display(),
            c.country or "—",
            c.default_currency.code if c.default_currency_id else "—",
            c.phone or "—",
            c.address or "—",
            "نشط" if c.is_active else "معطل",
        ]
        for c in customers
    ]
    suppliers = Supplier.objects.order_by("name")
    sup_rows = [
        [
            s.code,
            s.name,
            s.get_source_type_display(),
            s.phone or "—",
            "نشط" if s.is_active else "معطل",
        ]
        for s in suppliers
    ]
    return [
        ("العملاء", ["الكود", "الاسم", "النوع", "الدولة", "العملة الافتراضية", "الهاتف", "العنوان", "الحالة"], cust_rows),
        ("الموردون", ["الكود", "الاسم", "نوع المصدر", "الهاتف", "الحالة"], sup_rows),
    ]


def _products_report_sheets(request, d_from=None, d_to=None) -> list[tuple[str, list[str], list[list]]]:
    mode = (request.GET.get("mode") or "all").strip().lower()
    if mode not in ("day", "month", "year", "all"):
        mode = "all"
    raw_date = (request.GET.get("date") or "").strip()
    ref_date = parse_date(raw_date) if raw_date else None
    report = compute_products_analytics(mode, ref_date=ref_date, date_from=d_from, date_to=d_to)
    prod_rows = [
        [
            r["product_code"],
            r["product_label"],
            r["species_name"],
            r["size_name"],
            r["grade_name"],
            float(r["species_received_kg"]),
            float(r["species_accepted_kg"]),
            float(r["produced_kg"]),
            float(r["on_hand_kg"]),
            float(r["sold_qty_kg"]),
            float(r["sold_base_amount"]),
            int(r["sold_invoices_count"]),
            r["top_country"],
            float(r["top_country_kg"]),
            int(r["top_country_pct"]),
        ]
        for r in report.get("products", [])
    ]
    country_rows = [
        [
            c["country"],
            float(c["total_qty_kg"]),
            float(c["total_base_amount"]),
            int(c["invoices_count"]),
            int(c["share_pct"]),
            c.get("top_product") or "—",
        ]
        for c in report.get("countries", [])
    ]
    return [
        (
            "تقرير المنتجات",
            [
                "كود المنتج", "المنتج", "نوع السمك", "المقاس", "الدرجة",
                "استلام النوع (كجم)", "مقبول النوع (كجم)", "المنتج المصنع (كجم)",
                "المتاح بالثلاجة (كجم)", "المباع (كجم)", "قيمة المبيعات",
                "عدد الفواتير", "أكثر دولة استهلاكًا", "كمية الدولة (كجم)", "نسبة الدولة %",
            ],
            prod_rows,
        ),
        (
            "الدول الأكثر استهلاكًا",
            ["الدولة", "إجمالي الكمية (كجم)", "إجمالي القيمة", "عدد الفواتير", "النسبة %", "أكثر منتج"],
            country_rows,
        ),
    ]


def _reports_sheets(start_dt=None, end_dt=None) -> list[tuple[str, list[str], list[list]]]:
    scheduled = _filter_dt(ScheduledReport.objects, "next_run_at", start_dt, end_dt).order_by("-created_at")
    sched_rows = [
        [
            r.title,
            r.get_report_category_display(),
            r.get_report_scope_display(),
            _fmt_dt(r.next_run_at),
            "نشط" if r.is_active else "متوقف",
            _fmt_dt(r.last_run_at),
            r.notes or "",
        ]
        for r in scheduled
    ]
    notifs = _filter_dt(
        ReportNotification.objects.select_related("scheduled_report"),
        "triggered_at",
        start_dt,
        end_dt,
    ).order_by("-triggered_at")[:500]
    notif_rows = [
        [
            n.title,
            n.scheduled_report.get_report_category_display() if n.scheduled_report_id else "—",
            _fmt_dt(n.triggered_at),
            "مقروء" if n.is_read else "جديد",
            n.summary_text[:250],
        ]
        for n in notifs
    ]
    return [
        ("التقارير المجدولة", ["العنوان", "التصنيف", "النطاق", "الموعد", "الحالة", "آخر تشغيل", "ملاحظات"], sched_rows),
        ("إشعارات التقارير", ["العنوان", "التصنيف", "وقت الإصدار", "الحالة", "الملخص"], notif_rows),
    ]


def _activity_logs_sheets(request, start_dt=None, end_dt=None) -> list[tuple[str, list[str], list[list]]]:
    if not request.user.is_superuser:
        raise PermissionDenied("تصدير سجل النشاط متاح للمشرف العام فقط.")
    qs = _filter_dt(UserActivityLog.objects.select_related("user"), "created_at", start_dt, end_dt).order_by("-created_at", "-id")
    action = (request.GET.get("action") or "").strip().upper()
    country = (request.GET.get("country") or "").strip()
    device = (request.GET.get("device") or "").strip()
    q = (request.GET.get("q") or "").strip()
    if action:
        qs = qs.filter(action_type=action)
    if country:
        qs = qs.filter(country=country)
    if device:
        qs = qs.filter(device_type=device)
    if q:
        qs = qs.filter(Q(username_snapshot__icontains=q) | Q(path__icontains=q) | Q(summary__icontains=q))
    rows = [
        [
            _fmt_dt(log.created_at),
            log.username_snapshot or "زائر",
            log.action_type,
            log.method,
            log.path,
            int(log.status_code),
            log.ip_address or "—",
            log.country or "Unknown",
            log.device_type or "Desktop",
            log.browser or "Other",
            log.summary,
            log.error_detail or "",
        ]
        for log in qs[:1500]
    ]
    return [
        (
            "سجل النشاط",
            ["الوقت", "المستخدم", "الإجراء", "الطريقة", "المسار", "الحالة", "IP", "الدولة", "الجهاز", "المتصفح", "الملخص", "تفاصيل الخطأ"],
            rows,
        )
    ]


def build_dataset_sheets(request, dataset: str) -> tuple[str, str, list[tuple[str, list[str], list[list]]]]:
    """Return (title, subtitle, sheets) for any supported factory dataset with optional date_from/date_to filtering."""
    key = (dataset or "").strip().lower()
    d_from, d_to, start_dt, end_dt, range_label = _parse_date_range(request)

    if key == "inventory":
        return "تقرير المخزون والأرصدة والبالتات", f"الأرصدة المتاحة وبالتات المخزون وحركات الصرف والتحويل • {range_label}", _inventory_sheets(start_dt, end_dt)
    if key == "production":
        return "تقرير الإنتاج والتجميد", f"دفعات الإنتاج ومدخلات التصنيع • {range_label}", _production_sheets(start_dt, end_dt)
    if key == "receiving":
        return "تقرير الاستلام وفحص الجودة", f"دفعات الاستلام ونتائج فحص الجودة • {range_label}", _receiving_sheets(start_dt, end_dt)
    if key == "sales":
        return "تقرير المبيعات والفواتير والحسابات", f"فواتير البيع وبنودها وحسابات العملاء • {range_label}", _sales_sheets(start_dt, end_dt)
    if key == "catalog":
        return "تقرير المنتجات والأسعار والمواقع", f"المنتجات وأسعار البيع والشراء ومواقع التخزين وأسعار الصرف • {range_label}", _catalog_sheets(start_dt, end_dt)
    if key == "parties":
        return "تقرير العملاء والموردين", f"بيانات العملاء والموردين المسجلين • {range_label}", _parties_sheets()
    if key == "products_report":
        return "تقرير المنتجات والدول الأكثر استهلاكًا", f"تحليل الاستلام والإنتاج والمخزون والمبيعات والدول • {range_label}", _products_report_sheets(request, d_from, d_to)
    if key == "reports":
        return "تقرير التقارير المجدولة والإشعارات", f"سجل التقارير المجدولة والإشعارات الصادرة • {range_label}", _reports_sheets(start_dt, end_dt)
    if key == "all":
        all_sheets = (
            _inventory_sheets(start_dt, end_dt)[:2]
            + _production_sheets(start_dt, end_dt)[:1]
            + _receiving_sheets(start_dt, end_dt)[:1]
            + _sales_sheets(start_dt, end_dt)[:1]
            + _sales_sheets(start_dt, end_dt)[2:3]
            + _catalog_sheets(start_dt, end_dt)[:1]
            + _parties_sheets()
            + _products_report_sheets(request, d_from, d_to)[:1]
            + _reports_sheets(start_dt, end_dt)[:1]
        )
        return "التصدير الشامل لبيانات المصنع", f"كافة الجداول التشغيلية والمالية في ملف واحد • {range_label}", all_sheets
    if key == "activity_logs":
        return "سجل نشاط المستخدمين", f"مراقبة النظام للمشرف العام • {range_label}", _activity_logs_sheets(request, start_dt, end_dt)
    if key == "factory_costs":
        from core.models import FactoryCostEntry
        qs = FactoryCostEntry.objects.select_related("category").order_by("-incurred_at", "-id")
        if start_dt:
            qs = qs.filter(incurred_at__gte=start_dt)
        if end_dt:
            qs = qs.filter(incurred_at__lte=end_dt)
        headers = ["التاريخ", "البيان", "التصنيف", "المجموعة", "الجهة / المورّد", "المرجع", "الكمية", "الإجمالي", "المسدد", "المتبقي", "الحالة"]
        rows = []
        for e in qs:
            rows.append([
                timezone.localtime(e.incurred_at).strftime("%Y-%m-%d"),
                e.title,
                e.category.name,
                e.get_cost_group_display(),
                e.vendor_name or "",
                e.reference_number or "",
                str(e.quantity),
                str(e.amount),
                str(e.paid_amount),
                str(e.remaining_amount),
                e.get_payment_status_display(),
            ])
        return "حصر تكاليف وأصول المصنع", f"سجل التكاليف والأصول (بدون الموارد البشرية) • {range_label}", [("تكاليف وأصول المصنع", headers, rows)]
    if key == "hr_payroll":
        from hr.models import PayrollRun
        from hr.services import calculate_payroll_preview

        run_id = request.GET.get("run_id")
        headers = ["الرقم الوظيفي", "الموظف", "القسم", "أيام الحضور", "الراتب الثابت", "حصة الاستلام", "الكومشن", "الخصومات", "السلف", "دفعات تحت الحساب", "الصافي المستحق"]
        rows = []
        if run_id:
            run = PayrollRun.objects.filter(pk=run_id).first()
            if not run:
                raise Http404("كشف الرواتب غير موجود.")
            for ln in run.lines.select_related("employee", "employee__department").all():
                rows.append([
                    ln.employee.code,
                    ln.employee.full_name,
                    ln.employee.department.name,
                    ln.days_present,
                    str(ln.base_salary),
                    str(ln.receiving_share),
                    str(ln.commissions_total),
                    str(ln.deductions_total),
                    str(ln.advances_total),
                    str(ln.salary_payments_total),
                    str(ln.net_salary),
                ])
            return f"كشف رواتب: {run.title}", f"{run.date_from} → {run.date_to}", [("كشف الرواتب", headers, rows)]

        today = timezone.localdate()
        preview = calculate_payroll_preview(d_from or today.replace(day=1), d_to or today)
        for ln in preview["lines"]:
            emp = ln["employee"]
            rows.append([
                emp.code,
                emp.full_name,
                emp.department.name,
                ln["days_present"],
                str(ln["base_salary"]),
                str(ln["receiving_share"]),
                str(ln["commissions"]),
                str(ln["deductions"]),
                str(ln["advances"]),
                str(ln["salary_payments"]),
                str(ln["net_salary"]),
            ])
        return "كشف رواتب الموارد البشرية", f"{preview['date_from']} → {preview['date_to']}", [("كشف الرواتب", headers, rows)]
    if key == "hr_attendance_report":
        from hr.models import AttendanceRecord
        today = timezone.localdate()
        df = d_from or today.replace(day=1)
        dt = d_to or today
        headers = ["التاريخ", "الرقم الوظيفي", "الموظف", "القسم", "الحالة", "وقت الحضور", "وقت الانصراف", "ملاحظات"]
        rows = []
        for ar in AttendanceRecord.objects.filter(date__gte=df, date__lte=dt).select_related("employee", "employee__department").order_by("-date", "employee__full_name"):
            rows.append([
                str(ar.date),
                ar.employee.code,
                ar.employee.full_name,
                ar.employee.department.name,
                ar.get_status_display(),
                ar.check_in.strftime("%H:%M") if ar.check_in else "—",
                ar.check_out.strftime("%H:%M") if ar.check_out else "—",
                ar.notes or "",
            ])
        return "تقرير الحضور والانصراف التفصيلي", f"{df} → {dt}", [("سجل الحضور والانصراف", headers, rows)]
    raise Http404("نوع التصدير غير مدعوم.")


def apply_xlsx_import(sheets: list[dict], import_target: str) -> str:
    """Optionally import structured rows from the first sheet into Customers, Suppliers, or Product Prices."""
    target = (import_target or "archive").strip().lower()
    if target == "archive" or not sheets:
        return "تم حفظ الملف ومعاينته بنجاح."

    rows = sheets[0].get("rows") or []
    if len(rows) < 2:
        return "الملف لا يحتوي على صفوف بيانات للاستيراد (يحتاج صف عناوين وصف بيانات واحد على الأقل)."

    data_rows = rows[1:]
    if target == "customers":
        default_cur = Currency.objects.filter(is_base_currency=True).first() or Currency.objects.first()
        if default_cur is None:
            default_cur = Currency.objects.create(
                code="OMR", name="الريال العماني", symbol="ر.ع", decimal_places=3, is_base_currency=True
            )
        created, updated = 0, 0
        for r in data_rows:
            code = (r[0] if len(r) > 0 else "").strip()
            name = (r[1] if len(r) > 1 else "").strip()
            if not code or not name:
                continue
            country = (r[2] if len(r) > 2 else "").strip()
            phone = (r[3] if len(r) > 3 else "").strip()
            _, was_created = Customer.objects.update_or_create(
                code=code[:40],
                defaults={
                    "name": name[:150],
                    "customer_type": CustomerType.EXPORT if country and country not in ("عمان", "Oman") else CustomerType.LOCAL,
                    "country": country[:100] or None,
                    "phone": phone[:40] or None,
                    "default_currency": default_cur,
                    "is_active": True,
                },
            )
            created += 1 if was_created else 0
            updated += 0 if was_created else 1
        return f"استيراد العملاء: تم إضافة {created} وتحديث {updated}."

    if target == "suppliers":
        created, updated = 0, 0
        for r in data_rows:
            code = (r[0] if len(r) > 0 else "").strip()
            name = (r[1] if len(r) > 1 else "").strip()
            if not code or not name:
                continue
            phone = (r[2] if len(r) > 2 else "").strip()
            _, was_created = Supplier.objects.update_or_create(
                code=code[:40],
                defaults={
                    "name": name[:150],
                    "source_type": SupplierSourceType.SUPPLIER,
                    "phone": phone[:40] or None,
                    "is_active": True,
                },
            )
            created += 1 if was_created else 0
            updated += 0 if was_created else 1
        return f"استيراد الموردين: تم إضافة {created} وتحديث {updated}."

    if target == "product_prices":
        updated = 0
        for r in data_rows:
            code = (r[0] if len(r) > 0 else "").strip()
            if not code:
                continue
            prod = Product.objects.filter(code=code).first()
            if not prod:
                continue
            changed = False
            for idx, attr in ((1, "selling_price"), (2, "purchase_price")):
                raw_val = (r[idx] if len(r) > idx else "").strip()
                if raw_val:
                    try:
                        setattr(prod, attr, Decimal(raw_val))
                        changed = True
                    except (InvalidOperation, ValueError):
                        pass
            if changed:
                prod.save()
                updated += 1
        return f"تحديث أسعار المنتجات: تم تحديث {updated} منتج."

    return "تم حفظ الملف ومعاينته بنجاح."
