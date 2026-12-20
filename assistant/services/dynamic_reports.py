"""Reusable AI Dynamic Report Engine for FishFactory ERP.

Strictly independent of legacy `core.ScheduledReport` / `core.ReportNotification`.
Translates natural-language report requests into a validated declarative `spec_json`,
executes whitelisted read-only Django ORM builders, persists a `DynamicReport`,
and produces structured tables for UI preview, Excel (.xlsx), and PDF exports.

Security & Integrity Invariants:
- NO raw SQL, NO arbitrary attribute traversal, NO write operations on business tables.
- NEVER confuses `Product.selling_price` with `Product.purchase_price` or invoice history.
- Explicitly marks missing selling prices ("سعر البيع غير محدد").
- Distinguishes `AVAILABLE`, `QUARANTINE`, `BLOCKED`, and total physical stock.
- Never silently mixes different currencies when summing monetary totals.
"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from django.db.models import Count, Q, Sum
from django.utils import timezone

from assistant.models import DynamicReport
from assistant.services.db_queries import _collect_location_descendant_ids
from assistant.services.sanitizer import sanitize_db_text

_COLD_TYPES = ("FREEZER", "COLD_ROOM", "ROW", "RACK", "SHELF", "POSITION")


def _fmt(val, places: int = 3) -> str:
    d = val if isinstance(val, Decimal) else Decimal(str(val or 0))
    return f"{d:,.{places}f}"


def plan_dynamic_report(raw_text: str, norm: str, entities: dict | None = None, lang: str = "ar") -> dict | None:
    """Infer a validated declarative ReportSpec from a user's natural-language request."""
    ent = entities or {}
    has_cold = any(k in norm for k in ("تلاجه", "تلاجات", "ثلاجه", "ثلاجات", "فريزر", "فريزرات", "غرفه التبريد", "غرف التبريد", "تبريد", "cold room", "cold storage", "freezer", "refrigerator", "fridge"))
    has_inv = any(k in norm for k in ("مخزون", "رصيد", "بالته", "بالتات", "لوط", "مجمد", "inventory", "stock", "pallet", "lot"))
    has_sell_price = any(k in norm for k in ("سعر بيع", "سعر البيع", "سعر بيعه", "اسعار البيع", "بكام", "بكم", "سعره", "selling price", "sale price", "price"))
    has_hist_price = any(k in norm for k in ("تاريخ الاسعار", "سجل الاسعار", "السعر التاريخي", "historical price", "price history"))
    has_occ = any(k in norm for k in ("اشغال", "سعه", "مساحه فاضيه", "قربت تتملي", "occupancy", "capacity"))
    has_mov = any(k in norm for k in ("حركه مخزون", "حركات المخزون", "سجل الحركات", "تحويل", "movement", "movements", "transfer"))
    has_rcv = any(k in norm for k in ("استلام", "جوده", "فرز", "مرفوض", "receiving", "quality", "inspection"))
    has_prod = any(k in norm for k in ("انتاج", "تعبئه", "تشغيل", "دفعه انتاج", "production", "batch"))
    has_sales = any(k in norm for k in ("مبيعات", "فواتير البيع", "اداء المبيعات", "sales", "invoice"))
    has_parties = any(k in norm for k in ("عملاء", "موردين", "شركات الهارس", "شركات التجميد", "customer", "supplier"))
    has_hr = any(k in norm for k in ("موظف", "عمال", "حضور", "غياب", "رواتب", "موارد بشريه", "employee", "attendance", "payroll", "hr"))

    filters = {
        "location_id": ent.get("location_id"),
        "location_name": ent.get("location_name"),
        "species_id": ent.get("species_id"),
        "species_name": ent.get("species_name"),
        "date_from": ent.get("date_from"),
        "date_to": ent.get("date_to"),
    }

    has_profit = any(k in norm for k in ("ارباح", "ربح", "الربح", "مكسب", "نقطه التعادل", "هامش ربح", "خطه مبيعات", "profit", "profitability", "breakeven", "margin"))
    if has_profit:
        return {
            "builder": "profitability",
            "title": "تقرير تحليل الربحية والتوقع وخطة البيع" if lang == "ar" else "Profitability, Forecast & Sales Plan Report",
            "description": "تحليل الربحية الفعلي، الربح المتوقع من المخزون المتاح، وسيناريوهات التسعير ونقطة التعادل." if lang == "ar" else "Actual profitability, available-stock profit forecast, and break-even/margin sales scenarios.",
            "filters": filters,
            "options": {},
        }

    if (has_sell_price or has_hist_price or any(k in norm for k in ("اسعار", "الاسعار", "سعر", "prices", "price"))) and not has_cold and not has_inv:
        pt = "historical" if has_hist_price else ("purchase" if any(k in norm for k in ("شراء", "الشراء", "مورد", "purchase")) else "selling")
        titles = {
            "selling": "تقرير أسعار بيع السمك الحالية",
            "purchase": "تقرير أسعار شراء السمك من الموردين",
            "historical": "تقرير أسعار البيع التاريخية",
        }
        return {
            "builder": "product_prices",
            "title": titles[pt] if lang == "ar" else f"Fish Prices Report ({pt})",
            "description": "أسعار المنتجات المعتمدة من قاعدة البيانات." if lang == "ar" else "Configured product prices from the database.",
            "filters": filters,
            "options": {"price_type": pt},
        }

    if has_occ and (has_cold or has_inv):
        return {
            "builder": "cold_storage_occupancy",
            "title": "تقرير إشغال وسعة غرف التبريد والفريزرات" if lang == "ar" else "Cold Storage Occupancy Report",
            "description": "عرض الأرصدة المخزّنة وعدد البالتات في كل موقع تبريد وتجميد." if lang == "ar" else "Stored balances and pallet counts per cold storage location.",
            "filters": filters,
            "options": {},
        }

    if has_cold or (has_inv and (has_sell_price or has_hist_price)) or (has_inv and not has_mov):
        title_ar = "تقرير محتوى غرف التبريد وأسعار البيع" if (has_sell_price or has_hist_price) else "تقرير المخزون ومواقع التبريد والتجميد"
        desc_ar = (
            "تفصيل البالتات والأصناف داخل غرف التبريد والفريزرات مع الكميات المتاحة وسعر البيع المعتمد (Product.selling_price) وإجماليات حسب الغرفة والمنتج."
            if (has_sell_price or has_hist_price)
            else "تفصيل البالتات والأرصدة الفعلية داخل مواقع التبريد والتجميد موزّعة حسب الغرفة والمنتج والحالة."
        )
        return {
            "builder": "inventory_balances",
            "title": title_ar if lang == "ar" else "Cold Storage Inventory & Selling Prices Report",
            "description": desc_ar if lang == "ar" else "Detailed pallet balances, available quantities, configured selling prices, and subtotals by room and product.",
            "filters": filters,
            "options": {
                "cold_only": has_cold or True,
                "include_selling_price": bool(has_sell_price or has_cold or has_hist_price),
                "include_historical_price": bool(has_hist_price),
            },
        }

    if has_mov:
        return {
            "builder": "stock_movements",
            "title": "تقرير حركات المخزون" if lang == "ar" else "Stock Movements Report",
            "description": "ملخص وتفصيل سجل حركات المخزون غير القابل للحذف." if lang == "ar" else "Summary and details of immutable stock movements.",
            "filters": filters,
            "options": {},
        }

    if has_rcv:
        return {
            "builder": "receiving_quality",
            "title": "تقرير الاستلام وفحص الجودة" if lang == "ar" else "Receiving & Quality Inspection Report",
            "description": "الكميات المستلمة والمقبولة والمرفوضة والهالكة عبر دفعات الاستلام." if lang == "ar" else "Received, accepted, rejected, and waste quantities across batches.",
            "filters": filters,
            "options": {},
        }

    if has_prod:
        return {
            "builder": "production_batches",
            "title": "تقرير الإنتاج والتعبئة" if lang == "ar" else "Production & Packing Report",
            "description": "ملخص تشغيلات الإنتاج، المدخلات المستهلكة، البالتات المنتجة، والهالك." if lang == "ar" else "Production batches, consumed inputs, pallets produced, and waste.",
            "filters": filters,
            "options": {},
        }

    if has_sales:
        return {
            "builder": "sales_performance",
            "title": "تقرير أداء المبيعات والفواتير" if lang == "ar" else "Sales Performance Report",
            "description": "فواتير البيع مجمّعة حسب العملة دون خلط العملات المختلفة." if lang == "ar" else "Sales invoices grouped per currency without mixing currencies.",
            "filters": filters,
            "options": {},
        }

    if has_parties:
        return {
            "builder": "parties_summary",
            "title": "تقرير العملاء والموردين" if lang == "ar" else "Customers & Suppliers Report",
            "description": "توزيع العملاء (محلي/دولي، هارس، تجميد) والموردين." if lang == "ar" else "Customers by segment and suppliers by source type.",
            "filters": filters,
            "options": {},
        }

    if has_hr:
        return {
            "builder": "hr_overview",
            "title": "تقرير الموارد البشرية والحضور" if lang == "ar" else "HR & Attendance Report",
            "description": "توزيع الموظفين على الأقسام وملخص الحضور المسجل." if lang == "ar" else "Employees per department and recorded attendance summary.",
            "filters": filters,
            "options": {},
        }

    return None


def _build_inventory_balances(spec: dict) -> tuple[list[dict], dict]:
    from catalog.models import Currency, ProductSellingPriceHistory
    from inventory.models import StockBalance, StockLotStatus

    opts = spec.get("options") or {}
    flt = spec.get("filters") or {}
    include_price = bool(opts.get("include_selling_price", True))
    include_hist = bool(opts.get("include_historical_price", False))

    qs = (
        StockBalance.objects.filter(quantity_on_hand__gt=0)
        .select_related(
            "stock_lot",
            "stock_lot__product",
            "stock_lot__product__fish_size__fish_species",
            "stock_lot__product__fish_size__size",
            "stock_lot__product__fish_grade",
            "storage_location",
            "storage_location__parent",
        )
        .order_by("storage_location__name", "stock_lot__lot_code")
    )
    if opts.get("cold_only", True):
        qs = qs.filter(storage_location__location_type__in=_COLD_TYPES)
    if flt.get("location_id"):
        qs = qs.filter(storage_location_id__in=_collect_location_descendant_ids(int(flt["location_id"])))
    if flt.get("species_id"):
        qs = qs.filter(stock_lot__product__fish_size__fish_species_id=flt["species_id"])

    balances = list(qs)
    base_cur = Currency.objects.filter(is_base_currency=True).first()
    cur_code = base_cur.code if base_cur else "—"

    hist_map: dict[int, Decimal] = {}
    if include_hist and balances:
        pids = {b.stock_lot.product_id for b in balances}
        for row in ProductSellingPriceHistory.objects.filter(product_id__in=pids).order_by("product_id", "-recorded_at", "-id"):
            hist_map.setdefault(row.product_id, row.price)

    cols = ["نوع السمك", "المقاس", "الدرجة", "غرفة التخزين / الموقع", "البالتة", "الحالة", "الكمية (كجم)", "المتاح للبيع (كجم)", "الوحدة"]
    if include_price:
        cols += ["سعر البيع", "العملة"]
    if include_hist:
        cols += ["آخر سعر تاريخي"]

    detail_rows: list[list] = []
    by_room: dict[str, list[Decimal]] = defaultdict(lambda: [Decimal("0"), Decimal("0"), Decimal("0")])
    by_product: dict[str, list[Decimal]] = defaultdict(lambda: [Decimal("0"), Decimal("0"), Decimal("0")])

    total_phys = Decimal("0")
    total_avail = Decimal("0")
    total_quar = Decimal("0")
    total_blocked = Decimal("0")
    unpriced_rows = 0

    for bal in balances:
        lot = bal.stock_lot
        prod = lot.product
        sp = sanitize_db_text(prod.fish_size.fish_species.name_ar)
        sz = sanitize_db_text(prod.fish_size.size.name_ar)
        gr = sanitize_db_text(prod.fish_grade.name_ar)
        loc = bal.storage_location
        room_lbl = sanitize_db_text(f"{loc.parent.name} / {loc.name}" if loc.parent_id else loc.name)
        prod_lbl = f"{sp} — {sz} — {gr}"
        qty = bal.quantity_on_hand or Decimal("0")
        is_avail = lot.status == StockLotStatus.AVAILABLE
        avail_q = qty if is_avail else Decimal("0")

        total_phys += qty
        if is_avail:
            total_avail += qty
        elif lot.status == StockLotStatus.QUARANTINE:
            total_quar += qty
        elif lot.status == StockLotStatus.BLOCKED:
            total_blocked += qty

        by_room[room_lbl][0] += qty
        by_room[room_lbl][1] += avail_q
        by_room[room_lbl][2] += Decimal("1")
        by_product[prod_lbl][0] += qty
        by_product[prod_lbl][1] += avail_q
        by_product[prod_lbl][2] += Decimal("1")

        row = [sp, sz, gr, room_lbl, sanitize_db_text(lot.lot_code), lot.get_status_display(), _fmt(qty), _fmt(avail_q), "كجم"]
        if include_price:
            p = prod.selling_price or Decimal("0")
            if p > 0:
                row += [_fmt(p, 3), cur_code]
            else:
                unpriced_rows += 1
                row += ["سعر البيع غير محدد", "—"]
        if include_hist:
            hp = hist_map.get(prod.pk)
            row += [_fmt(hp, 3) if hp is not None else "—"]
        detail_rows.append(row)

    tables = [
        {"title": "تفصيل البالتات والأرصدة وأسعار البيع", "columns": cols, "rows": detail_rows},
        {
            "title": "تجميع المخزون حسب غرفة التخزين",
            "columns": ["غرفة التخزين / الموقع", "عدد السجلات", "إجمالي فعلي (كجم)", "المتاح للبيع (كجم)"],
            "rows": [[k, int(v[2]), _fmt(v[0]), _fmt(v[1])] for k, v in sorted(by_room.items(), key=lambda x: -x[1][0])],
        },
        {
            "title": "تجميع المخزون حسب المنتج",
            "columns": ["المنتج", "عدد السجلات", "إجمالي فعلي (كجم)", "المتاح للبيع (كجم)"],
            "rows": [[k, int(v[2]), _fmt(v[0]), _fmt(v[1])] for k, v in sorted(by_product.items(), key=lambda x: -x[1][0])],
        },
    ]
    summary = {
        "عدد السجلات": len(detail_rows),
        "إجمالي المخزون الفعلي (كجم)": _fmt(total_phys),
        "المتاح للبيع (كجم)": _fmt(total_avail),
        "تحت الحجر (كجم)": _fmt(total_quar),
        "المحظور (كجم)": _fmt(total_blocked),
        "العملة الأساسية": cur_code,
    }
    if include_price and unpriced_rows:
        summary["صفوف بدون سعر بيع محدد"] = unpriced_rows
    return tables, summary


def _build_cold_storage_occupancy(spec: dict) -> tuple[list[dict], dict]:
    from catalog.models import StorageLocation
    from inventory.models import StockBalance

    locs = (
        StorageLocation.objects.filter(location_type__in=_COLD_TYPES)
        .select_related("parent")
        .annotate(
            total_kg=Sum("balances__quantity_on_hand", filter=Q(balances__quantity_on_hand__gt=0)),
            pallets=Count("balances__stock_lot", filter=Q(balances__quantity_on_hand__gt=0), distinct=True),
        )
        .order_by("name")
    )
    rows = []
    tot_kg = Decimal("0")
    tot_pal = 0
    for loc in locs:
        kg = loc.total_kg or Decimal("0")
        pal = int(loc.pallets or 0)
        tot_kg += kg
        tot_pal += pal
        lbl = sanitize_db_text(f"{loc.parent.name} / {loc.name}" if loc.parent_id else loc.name)
        rows.append([lbl, sanitize_db_text(loc.code), loc.get_location_type_display(), pal, _fmt(kg), "غير محددة بالنظام"])
    tables = [
        {
            "title": "إشغال غرف التبريد والفريزرات",
            "columns": ["الموقع", "الكود", "النوع", "عدد البالتات", "إجمالي المخزون (كجم)", "السعة القصوى"],
            "rows": rows,
        }
    ]
    summary = {
        "عدد مواقع التبريد": len(rows),
        "إجمالي البالتات": tot_pal,
        "إجمالي المخزون (كجم)": _fmt(tot_kg),
        "ملاحظة السعة": "لا توجد سعة قصوى مسجلة رقمياً لكل موقع؛ يُعرض المخزون الفعلي فقط دون اختراع نسب إشغال.",
    }
    return tables, summary


def _build_receiving_quality(spec: dict) -> tuple[list[dict], dict]:
    from receiving.models import QualityInspectionItem

    qs = QualityInspectionItem.objects.select_related(
        "quality_inspection__receiving_batch",
        "quality_inspection__receiving_batch__supplier",
    ).order_by("-id")[:100]
    rows = []
    t_rec = t_acc = t_rej = t_wst = Decimal("0")
    for item in qs:
        rb = item.quality_inspection.receiving_batch
        rec = item.received_quantity or Decimal("0")
        acc = item.accepted_quantity or Decimal("0")
        rej = item.rejected_quantity or Decimal("0")
        wst = item.waste_quantity or Decimal("0")
        t_rec += rec
        t_acc += acc
        t_rej += rej
        t_wst += wst
        rows.append([sanitize_db_text(rb.batch_code), sanitize_db_text(rb.supplier.name), _fmt(rec), _fmt(acc), _fmt(rej), _fmt(wst)])
    tables = [{"title": "ملخص الاستلام وفحص الجودة", "columns": ["رقم الدفعة", "المورّد", "مستلم (كجم)", "مقبول (كجم)", "مرفوض (كجم)", "هالك (كجم)"], "rows": rows}]
    summary = {"عدد البنود": len(rows), "إجمالي المستلم (كجم)": _fmt(t_rec), "إجمالي المقبول (كجم)": _fmt(t_acc), "إجمالي المرفوض (كجم)": _fmt(t_rej), "إجمالي الهالك (كجم)": _fmt(t_wst)}
    return tables, summary


def _build_production_batches(spec: dict) -> tuple[list[dict], dict]:
    from inventory.models import ProductionBatch

    qs = ProductionBatch.objects.annotate(
        pallets_cnt=Count("stock_lots", distinct=True),
        produced_kg=Sum("stock_lots__quantity_produced"),
    ).order_by("-started_at", "-id")[:100]
    rows = []
    t_prod = t_waste = Decimal("0")
    for pb in qs:
        pkg = pb.produced_kg or Decimal("0")
        wkg = pb.waste_quantity or Decimal("0")
        t_prod += pkg
        t_waste += wkg
        rows.append([sanitize_db_text(pb.batch_code), pb.get_status_display(), int(pb.pallets_cnt or 0), _fmt(pkg), _fmt(wkg)])
    tables = [{"title": "تفصيل دفعات الإنتاج والتعبئة", "columns": ["رقم التشغيلة", "الحالة", "عدد البالتات", "الكمية المنتجة (كجم)", "الهالك (كجم)"], "rows": rows}]
    summary = {"عدد التشغيلات": len(rows), "إجمالي المنتج (كجم)": _fmt(t_prod), "إجمالي الهالك (كجم)": _fmt(t_waste)}
    return tables, summary


def _build_stock_movements(spec: dict) -> tuple[list[dict], dict]:
    from inventory.models import StockMovement

    grouped = list(
        StockMovement.objects.values("movement_type")
        .annotate(cnt=Count("id"), total_kg=Sum("quantity"))
        .order_by("-cnt")
    )
    rows = [[g["movement_type"], int(g["cnt"]), _fmt(g["total_kg"] or 0)] for g in grouped]
    tables = [{"title": "ملخص حركات المخزون حسب النوع", "columns": ["نوع الحركة", "العدد", "إجمالي الكمية (كجم)"], "rows": rows}]
    summary = {"عدد أنواع الحركات": len(rows), "إجمالي الحركات": sum(int(g["cnt"]) for g in grouped)}
    return tables, summary


def _build_sales_performance(spec: dict) -> tuple[list[dict], dict]:
    from sales.models import InvoiceStatus, SalesInvoice

    grouped = list(
        SalesInvoice.objects.filter(status=InvoiceStatus.APPROVED)
        .values("currency__code")
        .annotate(cnt=Count("id"), tot=Sum("total_amount"), paid=Sum("paid_amount"))
        .order_by("currency__code")
    )
    rows = []
    for g in grouped:
        tot = g["tot"] or Decimal("0")
        paid = g["paid"] or Decimal("0")
        rem = max(tot - paid, Decimal("0"))
        rows.append([g["currency__code"], int(g["cnt"]), _fmt(tot, 3), _fmt(paid, 3), _fmt(rem, 3)])
    tables = [{"title": "أداء المبيعات المعتمدة حسب العملة", "columns": ["العملة", "عدد الفواتير", "الإجمالي", "المسدد", "المتبقي (آجل)"], "rows": rows}]
    summary = {"عدد العملات": len(rows), "إجمالي الفواتير المعتمدة": sum(int(g["cnt"]) for g in grouped)}
    return tables, summary


def _build_parties_summary(spec: dict) -> tuple[list[dict], dict]:
    from parties.models import Customer, Supplier

    custs = list(Customer.objects.values("customer_segment").annotate(cnt=Count("id")).order_by("customer_segment"))
    sups = list(Supplier.objects.values("source_type").annotate(cnt=Count("id")).order_by("source_type"))
    tables = [
        {"title": "العملاء حسب التصنيف", "columns": ["التصنيف", "العدد"], "rows": [[c["customer_segment"], int(c["cnt"])] for c in custs]},
        {"title": "الموردون حسب نوع المصدر", "columns": ["نوع المصدر", "العدد"], "rows": [[s["source_type"], int(s["cnt"])] for s in sups]},
    ]
    summary = {"إجمالي العملاء": sum(int(c["cnt"]) for c in custs), "إجمالي الموردين": sum(int(s["cnt"]) for s in sups)}
    return tables, summary


def _build_hr_overview(spec: dict) -> tuple[list[dict], dict]:
    from hr.models import AttendanceRecord, Department

    depts = list(
        Department.objects.annotate(
            active_cnt=Count("employees", filter=Q(employees__is_active=True)),
            total_cnt=Count("employees"),
        ).order_by("-active_cnt", "name")
    )
    today = timezone.localdate()
    att_today = list(AttendanceRecord.objects.filter(date=today).values("status").annotate(cnt=Count("id")))
    tables = [
        {"title": "توزيع الموظفين على الأقسام", "columns": ["القسم", "النشطون", "الإجمالي"], "rows": [[sanitize_db_text(d.name), d.active_cnt, d.total_cnt] for d in depts]},
        {"title": f"ملخص حضور اليوم ({today})", "columns": ["الحالة", "العدد"], "rows": [[a["status"], int(a["cnt"])] for a in att_today]},
    ]
    summary = {"عدد الأقسام": len(depts), "إجمالي الموظفين النشطين": sum(d.active_cnt for d in depts)}
    return tables, summary


def _build_product_prices(spec: dict) -> tuple[list[dict], dict]:
    from catalog.models import Currency, Product, ProductSellingPriceHistory

    flt = spec.get("filters") or {}
    price_type = (spec.get("options") or {}).get("price_type") or "selling"
    qs = (
        Product.objects.filter(is_active=True)
        .select_related("fish_size__fish_species", "fish_size__size", "fish_grade")
        .order_by("fish_size__fish_species__name_ar", "fish_size__size__name_ar", "fish_grade__name_ar")
    )
    if flt.get("species_id"):
        qs = qs.filter(fish_size__fish_species_id=flt["species_id"])
    products = list(qs)
    base_cur = Currency.objects.filter(is_base_currency=True).first()
    cur_code = base_cur.code if base_cur else "—"

    hist_map: dict[int, tuple[Decimal, str]] = {}
    if price_type == "historical" and products:
        for h in ProductSellingPriceHistory.objects.filter(product_id__in=[p.pk for p in products]).order_by("product_id", "-recorded_at", "-id"):
            if h.product_id not in hist_map:
                hist_map[h.product_id] = (h.price, timezone.localtime(h.recorded_at).strftime("%Y-%m-%d"))

    rows = []
    unpriced = 0
    for p in products:
        sp = sanitize_db_text(p.fish_size.fish_species.name_ar)
        sz = sanitize_db_text(p.fish_size.size.name_ar)
        gr = sanitize_db_text(p.fish_grade.name_ar)
        if price_type == "purchase":
            v = p.purchase_price or Decimal("0")
            if v > 0:
                rows.append([sp, sz, gr, _fmt(v, 3), cur_code])
            else:
                unpriced += 1
                rows.append([sp, sz, gr, "غير محدد", "—"])
        elif price_type == "historical":
            info = hist_map.get(p.pk)
            if info:
                rows.append([sp, sz, gr, _fmt(info[0], 3), cur_code, info[1]])
            else:
                unpriced += 1
                rows.append([sp, sz, gr, "لا يوجد سجل", "—", "—"])
        else:
            v = p.selling_price or Decimal("0")
            if v > 0:
                rows.append([sp, sz, gr, _fmt(v, 3), cur_code])
            else:
                unpriced += 1
                rows.append([sp, sz, gr, "سعر البيع غير محدد", "—"])

    if price_type == "historical":
        cols = ["نوع السمك", "المقاس", "الدرجة", "آخر سعر بيع مسجل", "العملة", "التاريخ"]
        t_title = "سجل أسعار البيع التاريخية"
    elif price_type == "purchase":
        cols = ["نوع السمك", "المقاس", "الدرجة", "سعر الشراء", "العملة"]
        t_title = "أسعار الشراء من الموردين"
    else:
        cols = ["نوع السمك", "المقاس", "الدرجة", "سعر البيع", "العملة"]
        t_title = "أسعار البيع الحالية للعملاء"

    tables = [{"title": t_title, "columns": cols, "rows": rows}]
    summary = {"عدد المنتجات": len(rows), "نوع السعر": t_title, "العملة الأساسية": cur_code}
    if unpriced:
        summary["منتجات بدون سعر محدد"] = unpriced
    return tables, summary


def _build_profitability(spec: dict) -> tuple[list[dict], dict]:
    from assistant.services.profitability import compute_profitability_report_data
    tables, summary, _md = compute_profitability_report_data(spec.get("filters") or {}, lang="ar")
    return tables, summary


_BUILDERS = {
    "inventory_balances": _build_inventory_balances,
    "cold_storage_occupancy": _build_cold_storage_occupancy,
    "product_prices": _build_product_prices,
    "profitability": _build_profitability,
    "receiving_quality": _build_receiving_quality,
    "production_batches": _build_production_batches,
    "stock_movements": _build_stock_movements,
    "sales_performance": _build_sales_performance,
    "parties_summary": _build_parties_summary,
    "hr_overview": _build_hr_overview,
}


def build_spec_for_topic(topic: str, prev_context: dict | None = None, lang: str = "ar") -> dict | None:
    """Map an active conversation topic into a reproducible DynamicReport spec (for follow-up 'اعمل تقرير' / 'صدره Excel')."""
    ctx = prev_context or {}
    filters = {
        "location_id": ctx.get("location_id"),
        "location_name": ctx.get("location_name"),
        "species_id": ctx.get("species_id"),
        "species_name": ctx.get("species_name"),
        "date_from": ctx.get("date_from"),
        "date_to": ctx.get("date_to"),
    }
    if topic == "product_prices":
        pt = ctx.get("price_type") or "selling"
        titles = {
            "selling": "تقرير أسعار بيع السمك الحالية",
            "purchase": "تقرير أسعار شراء السمك من الموردين",
            "historical": "تقرير أسعار البيع التاريخية",
        }
        return {
            "builder": "product_prices",
            "title": titles.get(pt, "تقرير أسعار السمك") if lang == "ar" else f"Fish Prices Report ({pt})",
            "description": "تقرير ديناميكي مولّد بناءً على موضوع المحادثة السابق." if lang == "ar" else "Dynamic report generated from the active conversation context.",
            "filters": filters,
            "options": {"price_type": pt},
        }
    if topic in ("inventory_summary", "frozen_stock", "available_for_sale", "cold_storage_stock_prices", "stock_by_species"):
        return {
            "builder": "inventory_balances",
            "title": "تقرير المخزون ومواقع التبريد وأسعار البيع" if lang == "ar" else "Cold Storage Inventory & Prices Report",
            "description": "تقرير ديناميكي مولّد بناءً على موضوع المحادثة السابق." if lang == "ar" else "Dynamic report generated from the active conversation context.",
            "filters": filters,
            "options": {"cold_only": True, "include_selling_price": True, "include_historical_price": False},
        }
    topic_map = {
        "locations_summary": ("cold_storage_occupancy", "تقرير إشغال غرف التبريد والفريزرات"),
        "receiving_summary": ("receiving_quality", "تقرير الاستلام وفحص الجودة"),
        "quality_summary": ("receiving_quality", "تقرير الاستلام وفحص الجودة"),
        "production_summary": ("production_batches", "تقرير الإنتاج والتعبئة"),
        "movements_summary": ("stock_movements", "تقرير حركات المخزون"),
        "sales_summary": ("sales_performance", "تقرير أداء المبيعات"),
        "customers_summary": ("parties_summary", "تقرير العملاء والموردين"),
        "suppliers_summary": ("parties_summary", "تقرير العملاء والموردين"),
        "employees_detail": ("hr_overview", "تقرير الموارد البشرية والحضور"),
        "attendance_detail": ("hr_overview", "تقرير الموارد البشرية والحضور"),
        "profitability_analysis": ("profitability", "تقرير تحليل الربحية والتوقع وخطة البيع"),
    }
    if topic in topic_map:
        builder, title_ar = topic_map[topic]
        return {
            "builder": builder,
            "title": title_ar if lang == "ar" else title_ar,
            "description": "تقرير ديناميكي مولّد بناءً على موضوع المحادثة السابق.",
            "filters": filters,
            "options": {},
        }
    return None


def generate_dynamic_report(spec: dict, raw_text: str, user) -> DynamicReport:
    """Execute the validated builder, persist a DynamicReport, and return it."""
    builder_fn = _BUILDERS.get(spec.get("builder", ""))
    if builder_fn is None:
        raise ValueError("نوع التقرير الديناميكي المطلوب غير مدعوم حالياً.")

    tables, summary = builder_fn(spec)
    return DynamicReport.objects.create(
        title=spec["title"][:200],
        description=spec.get("description", ""),
        source_request=(raw_text or "")[:1000],
        spec_json=spec,
        tables_json=tables,
        summary_json=summary,
        created_by=user if getattr(user, "is_authenticated", False) else None,
    )


def render_dynamic_report_preview_md(report: DynamicReport, *, max_rows: int = 12) -> str:
    """Build a crisp conversational markdown preview for the chat bubble."""
    lines = [f"📊 **{report.title}**"]
    if report.description:
        lines.append(report.description)

    if report.tables_json:
        t0 = report.tables_json[0]
        cols = t0.get("columns") or []
        rows = (t0.get("rows") or [])[:max_rows]
        if cols and rows:
            lines.append("")
            lines.append("| " + " | ".join(str(c) for c in cols) + " |")
            lines.append("| " + " | ".join("---" for _ in cols) + " |")
            for r in rows:
                lines.append("| " + " | ".join(str(c) for c in r) + " |")
            extra = len(t0.get("rows") or []) - len(rows)
            if extra > 0:
                lines.append(f"\n*(يُعرض أول {len(rows)} صف من أصل {len(t0.get('rows') or [])} — باقي الصفوف والجداول الفرعية داخل صفحة التقرير والتصدير.)*")
        elif cols:
            lines.append("\nلا توجد بيانات مطابقة حالياً في قاعدة البيانات لهذا التقرير.")

    if report.summary_json:
        lines.append("")
        summary_bits = [f"**{k}:** {v}" for k, v in report.summary_json.items()]
        lines.append(" • ".join(summary_bits[:5]))

    return "\n".join(lines)
