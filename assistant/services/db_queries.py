"""Strictly READ-ONLY controlled Django ORM query services for FishFactory AI Assistant.

Security invariants:
- NO raw SQL.
- NO create/update/delete calls.
- NO exposure of passwords, secret keys, sessions, or other users' private conversations.
- All outputs include `as_of` timestamp and `calculation_notes`.
"""

from __future__ import annotations

from datetime import date, datetime, time
from decimal import Decimal

from django.db.models import Count, Q, Sum
from django.utils import timezone

from assistant.services.sanitizer import sanitize_db_text


def _now_str() -> str:
    return timezone.localtime().strftime("%Y-%m-%d %H:%M")


def _parse_range(entities: dict) -> tuple[date | None, date | None, datetime | None, datetime | None, str]:
    df = date.fromisoformat(entities["date_from"]) if entities.get("date_from") else None
    dt = date.fromisoformat(entities["date_to"]) if entities.get("date_to") else None
    tz = timezone.get_current_timezone()
    s_dt = timezone.make_aware(datetime.combine(df, time.min), tz) if df else None
    e_dt = timezone.make_aware(datetime.combine(dt, time.max), tz) if dt else None
    label = entities.get("date_label") or ("كل الفترات" if not df else f"{df} → {dt}")
    return df, dt, s_dt, e_dt, label


def _fmt_kg(val) -> str:
    return f"{(val or Decimal('0')):,.3f}"


def _fmt_money(val) -> str:
    return f"{(val or Decimal('0')):,.3f}"


def run_db_query(query_key: str, entities: dict, lang: str, user) -> dict:
    """Dispatch a whitelisted read-only query key to its ORM handler."""
    handlers = {
        "employees_detail": _employees_detail,
        "attendance_detail": _attendance_detail,
        "payroll_detail": _payroll_detail,
        "inventory_summary": _inventory_summary,
        "frozen_stock": _frozen_stock,
        "available_for_sale": _available_for_sale,
        "reserved_lots": _reserved_lots,
        "stock_by_species": _stock_by_species,
        "locations_summary": _locations_summary,
        "cold_storage_stock_prices": _cold_storage_stock_prices,
        "product_prices": _product_prices,
        "catalog_summary": _catalog_summary,
        "receiving_summary": _receiving_summary,
        "quality_summary": _quality_summary,
        "production_summary": _production_summary,
        "movements_summary": _movements_summary,
        "sales_summary": _sales_summary,
        "unpaid_invoices": _unpaid_invoices,
        "special_companies_summary": _special_companies_summary,
        "party_invoices_account": _party_invoices_account,
        "suppliers_summary": _suppliers_summary,
        "suppliers_detail": _suppliers_detail,
        "customers_summary": _customers_summary,
        "hr_summary": _hr_summary,
        "costs_summary": _costs_summary,
        "profitability_analysis": _profitability_analysis,
        "accounting_guidance": _accounting_guidance,
        "reports_list": _reports_list,
    }
    handler = handlers.get(query_key, _inventory_summary)
    res = handler(entities, lang)
    res["as_of"] = _now_str()
    res["query_key"] = query_key
    return res


def _employees_detail(entities: dict, lang: str) -> dict:
    from hr.models import Department, Employee, SalaryMode

    qs = Employee.objects.select_related("department")
    if entities.get("department_id"):
        qs = qs.filter(department_id=entities["department_id"])
    if entities.get("active_filter") is True:
        qs = qs.filter(is_active=True)
    elif entities.get("active_filter") is False:
        qs = qs.filter(is_active=False)

    total = qs.count()
    active = qs.filter(is_active=True).count()
    inactive = qs.filter(is_active=False).count()

    dept_qs = Department.objects.annotate(
        active_cnt=Count("employees", filter=Q(employees__is_active=True)),
        total_cnt=Count("employees"),
    ).order_by("-active_cnt", "name")
    if entities.get("department_id"):
        dept_qs = dept_qs.filter(pk=entities["department_id"])

    dept_lines = "\n".join(
        f"- {sanitize_db_text(d.name)}: **{d.active_cnt}** نشط (من إجمالي {d.total_cnt})"
        for d in dept_qs
    ) if lang == "ar" else "\n".join(
        f"- {sanitize_db_text(d.name)}: **{d.active_cnt}** active (of {d.total_cnt})"
        for d in dept_qs
    )
    if not dept_lines:
        dept_lines = "- لا توجد أقسام مسجلة بعد." if lang == "ar" else "- No departments registered yet."

    by_mode = {
        row["salary_mode"]: row["cnt"]
        for row in qs.filter(is_active=True).values("salary_mode").annotate(cnt=Count("id"))
    }
    rec_cnt = by_mode.get(SalaryMode.RECEIVING_SHARE, 0)
    fix_cnt = by_mode.get(SalaryMode.FIXED, 0)
    both_cnt = by_mode.get(SalaryMode.BOTH, 0)
    scope = f" — {entities['department_name']}" if entities.get("department_name") else ""

    if lang == "en":
        text = (
            f"We currently have **{total}** registered employees{scope} — **{active}** active and **{inactive}** inactive."
            + (f"\n\nBy department:\n{dept_lines}" if (entities.get("group_by") == "department" or dept_qs.count() > 0) else "")
        )
    else:
        text = (
            f"عندنا حالياً **{total}** موظف وعامل مسجلين{scope} — منهم **{active}** نشطين حالياً في الشغل و**{inactive}** موقوفين."
            + (f"\n\nتوزيعهم على الأقسام:\n{dept_lines}" if (entities.get("group_by") == "department" or dept_qs.count() > 0) else "")
        )
    return {
        "answer": text,
        "calculation_notes": "استعلام مباشر للقراءة فقط من `hr.Employee` و`hr.Department` مع التجميع حسب القسم ونظام الراتب.",
        "facts": {"total": total, "active": active, "inactive": inactive, "receiving_share": rec_cnt, "fixed": fix_cnt, "both": both_cnt},
        "context_update": {"topic": "employees_detail", "department_id": entities.get("department_id"), "department_name": entities.get("department_name")},
    }


def _attendance_detail(entities: dict, lang: str) -> dict:
    from hr.models import AttendanceRecord, AttendanceStatus, Employee

    df, dt, _s_dt, _e_dt, label = _parse_range(entities)
    if not df:
        today = timezone.localdate()
        df = dt = today
        label = f"اليوم ({today})"

    qs = AttendanceRecord.objects.filter(date__gte=df, date__lte=dt).select_related("employee", "employee__department")
    if entities.get("department_id"):
        qs = qs.filter(employee__department_id=entities["department_id"])

    present = qs.filter(status=AttendanceStatus.PRESENT).count()
    late = qs.filter(status=AttendanceStatus.LATE).count()
    absent = qs.filter(status=AttendanceStatus.ABSENT).count()
    leave = qs.filter(status=AttendanceStatus.LEAVE).count()
    total_rec = present + late + absent + leave
    attended = present + late
    rate_pct = round((attended / total_rec) * 100) if total_rec > 0 else 0
    active_emp = Employee.objects.filter(is_active=True).count()

    if lang == "en":
        if total_rec == 0:
            text = f"No attendance records have been logged yet for **{label}** (out of **{active_emp}** active employees)."
        else:
            text = (
                f"For **{label}**, **{attended}** employee(s) showed up (**{present}** on time, **{late}** late), "
                f"**{absent}** absent, and **{leave}** on leave — that's a **{rate_pct}%** attendance rate out of **{total_rec}** recorded."
            )
    else:
        if total_rec == 0:
            text = f"لسه ما اتسجلش حضور لـ **{label}** لحد دلوقتي (من إجمالي **{active_emp}** موظف نشط بالمصنع)."
        else:
            text = (
                f"بالنسبة لـ **{label}**: حضر **{attended}** (منهم **{present}** في الميعاد و**{late}** متأخر)، "
                f"وغاب **{absent}**، وإجازة **{leave}** — بنسبة التزام **{rate_pct}%** من إجمالي **{total_rec}** سجل."
            )
    return {
        "answer": text,
        "calculation_notes": "تحليل سجلات `hr.AttendanceRecord` للفترة المحددة وحساب نسبة الحضور من إجمالي السجلات.",
        "facts": {"present": present, "late": late, "absent": absent, "leave": leave, "rate_pct": rate_pct, "active_employees": active_emp},
        "context_update": {"topic": "attendance_detail", "date_from": df.isoformat(), "date_to": dt.isoformat(), "date_label": label},
    }


def _payroll_detail(entities: dict, lang: str) -> dict:
    from hr.models import AdjustmentType, EmployeeAdjustment, PayrollRun
    from hr.services import get_payroll_config

    cfg = get_payroll_config()
    last_run = PayrollRun.objects.order_by("-id").first()
    df, dt, _s_dt, _e_dt, label = _parse_range(entities)
    adj_qs = EmployeeAdjustment.objects.all()
    if df:
        adj_qs = adj_qs.filter(date__gte=df)
    if dt:
        adj_qs = adj_qs.filter(date__lte=dt)

    comm = adj_qs.filter(adjustment_type=AdjustmentType.COMMISSION).aggregate(s=Sum("amount"))["s"] or Decimal("0")
    adv = adj_qs.filter(adjustment_type=AdjustmentType.ADVANCE).aggregate(s=Sum("amount"))["s"] or Decimal("0")
    pay = adj_qs.filter(adjustment_type=AdjustmentType.SALARY_PAYMENT).aggregate(s=Sum("amount"))["s"] or Decimal("0")
    ded = adj_qs.filter(adjustment_type=AdjustmentType.DEDUCTION).aggregate(s=Sum("amount"))["s"] or Decimal("0")

    if last_run:
        lines_cnt = last_run.lines.count()
        avg_net = (last_run.total_payroll_net / Decimal(lines_cnt)) if lines_cnt > 0 else Decimal("0")
        run_info_ar = f"**{sanitize_db_text(last_run.title)}** ({last_run.date_from} → {last_run.date_to}) — الصافي: **{_fmt_money(last_run.total_payroll_net)}** | حصة الاستلام: **{_fmt_money(last_run.total_receiving_pool)}** | متوسط راتب الموظف: **{_fmt_money(avg_net)}**"
        run_info_en = f"**{sanitize_db_text(last_run.title)}** ({last_run.date_from} → {last_run.date_to}) — Net: **{_fmt_money(last_run.total_payroll_net)}** | Pool: **{_fmt_money(last_run.total_receiving_pool)}** | Avg/employee: **{_fmt_money(avg_net)}**"
    else:
        run_info_ar = "لا يوجد كشف رواتب معتمد حتى الآن."
        run_info_en = "No approved payroll run yet."

    if lang == "en":
        text = (
            f"**Payroll & Adjustments Summary ({label})** (as of `{_now_str()}`)\n\n"
            f"- Current receiving formula: **{cfg.kg_per_unit:,.0f} kg = {cfg.rate_per_unit:.4f}**\n"
            f"- Latest approved run: {run_info_en}\n"
            f"- Commissions: **+{_fmt_money(comm)}** | Advances: **-{_fmt_money(adv)}** | Payments on account: **-{_fmt_money(pay)}** | Deductions: **-{_fmt_money(ded)}**"
        )
    else:
        text = (
            f"**ملخص الرواتب والسلف والكومشن ({label})** (حتى `{_now_str()}`)\n\n"
            f"- معادلة الاستلام الحالية: كل **{cfg.kg_per_unit:,.0f} كجم = {cfg.rate_per_unit:.4f}**\n"
            f"- آخر كشف رواتب معتمد: {run_info_ar}\n"
            f"- الكومشن والحوافز: **+{_fmt_money(comm)}** | السلف: **-{_fmt_money(adv)}** | دفعات تحت الحساب: **-{_fmt_money(pay)}** | الخصومات: **-{_fmt_money(ded)}**"
        )
    return {
        "answer": text,
        "calculation_notes": "تجميع `hr.HRPayrollConfig` و`hr.PayrollRun` و`hr.EmployeeAdjustment` حسب النوع.",
        "facts": {"commissions": str(comm), "advances": str(adv), "salary_payments": str(pay), "deductions": str(ded)},
        "context_update": {"topic": "payroll_detail"},
    }


def _inventory_summary(entities: dict, lang: str) -> dict:
    from inventory.models import StockBalance, StockLot, StockLotStatus

    qs = StockBalance.objects.filter(quantity_on_hand__gt=0)
    if entities.get("location_id"):
        qs = qs.filter(storage_location_id=entities["location_id"])

    total_kg = qs.aggregate(s=Sum("quantity_on_hand"))["s"] or Decimal("0.000")
    by_status = {
        row["stock_lot__status"]: row["total"] or Decimal("0.000")
        for row in qs.values("stock_lot__status").annotate(total=Sum("quantity_on_hand"))
    }
    avail = by_status.get(StockLotStatus.AVAILABLE, Decimal("0.000"))
    quar = by_status.get(StockLotStatus.QUARANTINE, Decimal("0.000"))
    blocked = by_status.get(StockLotStatus.BLOCKED, Decimal("0.000"))
    lots_count = StockLot.objects.filter(balances__quantity_on_hand__gt=0).distinct().count()

    top_species = list(
        qs.values("stock_lot__product__fish_size__fish_species__name_ar")
        .annotate(total=Sum("quantity_on_hand"))
        .order_by("-total")[:5]
    )
    sp_lines = "\n".join(
        f"- {sanitize_db_text(r['stock_lot__product__fish_size__fish_species__name_ar'])}: **{_fmt_kg(r['total'])} كجم**"
        for r in top_species
    ) or ("- لا يوجد رصيد مخزون حالياً." if lang == "ar" else "- No active stock balances.")

    if lang == "en":
        if entities.get("group_by") == "species":
            text = f"Here's the current inventory (**{_fmt_kg(total_kg)} kg** across **{lots_count}** pallets) broken down by fish species:\n\n{sp_lines}"
        else:
            text = (
                f"Right now we have **{_fmt_kg(total_kg)} kg** across **{lots_count}** active pallets.\n"
                f"Out of that: **{_fmt_kg(avail)} kg** available for sale, **{_fmt_kg(quar)} kg** in quarantine, and **{_fmt_kg(blocked)} kg** blocked."
            )
            if top_species:
                text += f"\n\nTop species right now:\n{sp_lines}"
        calc = "Summed `StockBalance.quantity_on_hand > 0` grouped by `StockLot.status` and fish species."
    else:
        if entities.get("group_by") == "species":
            text = f"ده توزيع المخزون الحالي (**{_fmt_kg(total_kg)} كجم** على **{lots_count}** بالتة) حسب نوع السمك:\n\n{sp_lines}"
        else:
            text = (
                f"عندنا حالياً في المخزون **{_fmt_kg(total_kg)} كجم** متوزعين على **{lots_count}** بالتة نشطة.\n"
                f"منهم **{_fmt_kg(avail)} كجم** متاح للبيع، و**{_fmt_kg(quar)} كجم** تحت الحجر، و**{_fmt_kg(blocked)} كجم** محظور."
            )
            if top_species:
                text += f"\n\nأكتر الأنواع موجودة دلوقتي:\n{sp_lines}"
        calc = "مجموع `StockBalance.quantity_on_hand` أكبر من صفر موزعة حسب حالة البالتة (`StockLot.status`) ونوع السمك."

    return {
        "answer": text,
        "calculation_notes": calc,
        "facts": {"total_kg": str(total_kg), "available_kg": str(avail), "quarantine_kg": str(quar), "blocked_kg": str(blocked), "lots_count": lots_count},
        "context_update": {"topic": "inventory_summary", "mentions_frozen": False},
    }


def _frozen_stock(entities: dict, lang: str) -> dict:
    from inventory.models import LocationType, StockBalance, StockLotStatus

    qs = StockBalance.objects.filter(
        quantity_on_hand__gt=0,
        storage_location__location_type__in=[
            LocationType.FREEZER,
            LocationType.COLD_ROOM,
            LocationType.ROW,
            LocationType.RACK,
            LocationType.SHELF,
            LocationType.POSITION,
        ],
    )
    if entities.get("species_id"):
        qs = qs.filter(stock_lot__product__fish_size__fish_species_id=entities["species_id"])
    if entities.get("location_id"):
        qs = qs.filter(storage_location_id=entities["location_id"])

    total_kg = qs.aggregate(s=Sum("quantity_on_hand"))["s"] or Decimal("0.000")
    avail_kg = qs.filter(stock_lot__status=StockLotStatus.AVAILABLE).aggregate(s=Sum("quantity_on_hand"))["s"] or Decimal("0.000")
    quar_kg = qs.filter(stock_lot__status=StockLotStatus.QUARANTINE).aggregate(s=Sum("quantity_on_hand"))["s"] or Decimal("0.000")
    lots_count = qs.values("stock_lot_id").distinct().count()

    if lang == "en":
        text = (
            f"Inside our freezers and cold rooms, we currently have **{_fmt_kg(total_kg)} kg** across **{lots_count}** pallets — "
            f"**{_fmt_kg(avail_kg)} kg** available and **{_fmt_kg(quar_kg)} kg** in quarantine."
        )
        calc = "Filtered `StockBalance.quantity_on_hand > 0` across cold storage / freezer locations and grouped by `StockLot.status`."
    else:
        text = (
            f"جوه الفريزرات وغرف التبريد عندنا دلوقتي **{_fmt_kg(total_kg)} كجم** على **{lots_count}** بالتة — "
            f"منهم **{_fmt_kg(avail_kg)} كجم** متاح للبيع و**{_fmt_kg(quar_kg)} كجم** تحت الحجر."
        )
        calc = "مجموع `StockBalance.quantity_on_hand > 0` في مواقع التجميد والتبريد ومصنفة حسب حالة البالتة."

    return {
        "answer": text,
        "calculation_notes": calc,
        "facts": {"total_kg": str(total_kg), "available_kg": str(avail_kg), "quarantine_kg": str(quar_kg), "lots_count": lots_count},
        "context_update": {"topic": "frozen_stock", "mentions_frozen": True},
    }


def _available_for_sale(entities: dict, lang: str) -> dict:
    from inventory.models import StockBalance, StockLotStatus
    from sales.models import InvoiceStatus, SalesInvoiceItem

    qs = StockBalance.objects.filter(
        quantity_on_hand__gt=0,
        stock_lot__status=StockLotStatus.AVAILABLE,
    )
    if entities.get("species_id"):
        qs = qs.filter(stock_lot__product__fish_size__fish_species_id=entities["species_id"])
    if entities.get("location_id"):
        qs = qs.filter(storage_location_id=entities["location_id"])

    physical_avail = qs.aggregate(s=Sum("quantity_on_hand"))["s"] or Decimal("0.000")

    # Approved invoice items not yet dispatched
    item_qs = SalesInvoiceItem.objects.filter(sales_invoice__status=InvoiceStatus.APPROVED)
    if entities.get("species_id"):
        item_qs = item_qs.filter(product__fish_size__fish_species_id=entities["species_id"])
    reserved_total = Decimal("0.000")
    for it in item_qs.annotate(disp=Sum("stock_movements__quantity")):
        rem = (it.quantity or Decimal("0.000")) - (it.disp or Decimal("0.000"))
        if rem > 0:
            reserved_total += rem

    net_free = max(physical_avail - reserved_total, Decimal("0.000"))
    scope = f" ({entities['species_name']})" if entities.get("species_name") else ""

    breakdown_txt = ""
    if entities.get("group_by") == "species":
        by_sp = list(
            qs.values("stock_lot__product__fish_size__fish_species__name_ar")
            .annotate(total=Sum("quantity_on_hand"))
            .order_by("-total")[:10]
        )
        if by_sp:
            lines = "\n".join(
                f"- {sanitize_db_text(r['stock_lot__product__fish_size__fish_species__name_ar'])}: **{_fmt_kg(r['total'])} كجم**"
                for r in by_sp
            )
            breakdown_txt = ("\n\n**Breakdown by species:**\n" if lang == "en" else "\n\n**توزيع المتاح حسب نوع السمك:**\n") + lines

    if lang == "en":
        text = (
            f"Right now, we have **{_fmt_kg(physical_avail)} kg** physically marked available{scope}.\n"
            f"Out of that, **{_fmt_kg(reserved_total)} kg** is reserved on approved (undispatched) invoices, "
            f"leaving **{_fmt_kg(net_free)} kg** free for new sales.{breakdown_txt}"
        )
        calc = "Physical AVAILABLE stock minus undispatched quantities on approved sales invoices."
    else:
        text = (
            f"المتاح حالياً للبيع فعلياً{scope}: عندنا **{_fmt_kg(physical_avail)} كجم** في المخزن بحالة متاح، "
            f"منهم **{_fmt_kg(reserved_total)} كجم** محجوزين على فواتير معتمدة لسه ما اتصرفتش، "
            f"يعني الصافي الحر الجاهز للبيع الجديد هو **{_fmt_kg(net_free)} كجم**.{breakdown_txt}"
        )
        calc = "الرصيد الفعلي بحالة متاح مطروحاً منه الكميات غير المصروفة على فواتير البيع المعتمدة."

    return {
        "answer": text,
        "calculation_notes": calc,
        "facts": {"physical_available_kg": str(physical_avail), "reserved_kg": str(reserved_total), "net_free_kg": str(net_free)},
        "context_update": {"topic": "available_for_sale", "mentions_frozen": entities.get("mentions_frozen", False)},
    }


def _reserved_lots(entities: dict, lang: str) -> dict:
    from django.urls import reverse
    from sales.models import InvoiceStatus, SalesInvoiceItem

    item_qs = (
        SalesInvoiceItem.objects.filter(sales_invoice__status=InvoiceStatus.APPROVED)
        .select_related("sales_invoice", "sales_invoice__customer", "product__fish_size__fish_species", "stock_lot")
        .annotate(disp=Sum("stock_movements__quantity"))
    )
    reserved_rows = []
    total_reserved = Decimal("0.000")
    for it in item_qs:
        rem = (it.quantity or Decimal("0.000")) - (it.disp or Decimal("0.000"))
        if rem > 0:
            total_reserved += rem
            lot_code = sanitize_db_text(it.stock_lot.lot_code) if it.stock_lot else "غير محددة"
            sp_name = sanitize_db_text(it.product.fish_size.fish_species.name_ar)
            cust = sanitize_db_text(it.sales_invoice.customer.name)
            inv_no = sanitize_db_text(it.sales_invoice.invoice_number)
            reserved_rows.append(f"- بالتة `{lot_code}` ({sp_name}) — محجوز **{rem:,.3f} كجم** للعميل {cust} (فاتورة `{inv_no}`)")

    inv_url = reverse("sales:invoice_list")
    if reserved_rows:
        body = "\n".join(reserved_rows[:10])
        if lang == "en":
            text = f"There are currently **{len(reserved_rows)}** reserved pallet/invoice items totaling **{_fmt_kg(total_reserved)} kg**:\n\n{body}\n\n[Open Sales Invoices]({inv_url})"
        else:
            text = f"عندنا حالياً **{len(reserved_rows)}** بند/بالتة محجوزين بإجمالي **{_fmt_kg(total_reserved)} كجم** على فواتير معتمدة لسه ما اتصرفتش:\n\n{body}\n\n[فتح فواتير البيع لمتابعة الصرف]({inv_url})"
    else:
        text = (
            f"حالياً ما فيش أي بالتات أو كميات محجوزة على فواتير بيع معتمدة بانتظار الصرف.\n\n[فتح فواتير البيع]({inv_url})"
            if lang == "ar"
            else f"There are currently no reserved pallets or pending undispatched quantities on approved sales invoices.\n\n[Open Sales Invoices]({inv_url})"
        )

    return {
        "answer": text,
        "calculation_notes": "بنود فواتير البيع المعتمدة التي لم تُصرف بالكامل من المخزون بعد.",
        "facts": {"reserved_items": len(reserved_rows), "total_reserved_kg": str(total_reserved)},
        "context_update": {"topic": "reserved_lots"},
    }


def _stock_by_species(entities: dict, lang: str) -> dict:
    from inventory.models import StockBalance, StockLotStatus

    sp_id = entities.get("species_id")
    sp_name = entities.get("species_name") or "المحدد"
    qs = StockBalance.objects.filter(quantity_on_hand__gt=0, stock_lot__product__fish_size__fish_species_id=sp_id)
    total_kg = qs.aggregate(s=Sum("quantity_on_hand"))["s"] or Decimal("0.000")
    avail_kg = qs.filter(stock_lot__status=StockLotStatus.AVAILABLE).aggregate(s=Sum("quantity_on_hand"))["s"] or Decimal("0.000")
    lots_count = qs.values("stock_lot_id").distinct().count()

    if lang == "en":
        text = (
            f"**Stock for {sp_name}** (as of `{_now_str()}`)\n\n"
            f"- Total on-hand: **{_fmt_kg(total_kg)} kg**\n"
            f"- Available (`AVAILABLE`): **{_fmt_kg(avail_kg)} kg**\n"
            f"- Active pallets: **{lots_count}**"
        )
        calc = f"Filtered `StockBalance.quantity_on_hand > 0` for species ID {sp_id}."
    else:
        text = (
            f"**رصيد المخزون للصنف: {sp_name}** (حتى `{_now_str()}`)\n\n"
            f"- إجمالي الكمية المتاحة بالمخزن: **{_fmt_kg(total_kg)} كجم**\n"
            f"- المتاح للبيع (`AVAILABLE`): **{_fmt_kg(avail_kg)} كجم**\n"
            f"- عدد البالتات: **{lots_count}**"
        )
        calc = f"تجميع أرصدة `StockBalance` لنوع السمك ({sp_name})."

    return {
        "answer": text,
        "calculation_notes": calc,
        "facts": {"species": sp_name, "total_kg": str(total_kg), "available_kg": str(avail_kg), "lots_count": lots_count},
        "context_update": {"topic": "stock_by_species", "species_id": sp_id, "species_name": sp_name},
    }


def _locations_summary(entities: dict, lang: str) -> dict:
    from catalog.models import StorageLocation
    from inventory.models import StockBalance

    locs = StorageLocation.objects.annotate(
        total_kg=Sum("balances__quantity_on_hand", filter=Q(balances__quantity_on_hand__gt=0))
    ).order_by("name")[:12]
    lines = "\n".join(
        f"- {sanitize_db_text(l.name)} (`{sanitize_db_text(l.code)}`): **{_fmt_kg(l.total_kg)} كجم**"
        for l in locs
    ) or ("- لا توجد مواقع تخزين مسجلة." if lang == "ar" else "- No storage locations found.")
    total_locs = StorageLocation.objects.count()
    active_locs = StorageLocation.objects.filter(is_active=True).count()
    total_kg = StockBalance.objects.filter(quantity_on_hand__gt=0).aggregate(s=Sum("quantity_on_hand"))["s"] or Decimal("0.000")

    if lang == "en":
        text = (
            f"**Cold Rooms & Storage Locations** (as of `{_now_str()}`)\n\n"
            f"- Total locations: **{total_locs}** (Active: **{active_locs}**)\n"
            f"- Total stored stock: **{_fmt_kg(total_kg)} kg**\n\n{lines}"
        )
    else:
        text = (
            f"**ملخص الفريزرات وغرف التبريد ومواقع التخزين** (حتى `{_now_str()}`)\n\n"
            f"- إجمالي المواقع: **{total_locs}** (النشط منها: **{active_locs}**)\n"
            f"- إجمالي المخزون الكلي: **{_fmt_kg(total_kg)} كجم**\n\n{lines}"
        )
    return {
        "answer": text,
        "calculation_notes": "Aggregated `StockBalance.quantity_on_hand > 0` per `StorageLocation`.",
        "facts": {"total_locations": total_locs, "active_locations": active_locs, "total_kg": str(total_kg)},
        "context_update": {"topic": "locations_summary"},
    }


def _collect_location_descendant_ids(root_id: int) -> set[int]:
    from catalog.models import StorageLocation

    all_locs = list(StorageLocation.objects.values_list("id", "parent_id"))
    children_map: dict[int, list[int]] = {}
    for loc_id, parent_id in all_locs:
        if parent_id is not None:
            children_map.setdefault(parent_id, []).append(loc_id)
    found = {root_id}
    stack = [root_id]
    while stack:
        cur = stack.pop()
        for child_id in children_map.get(cur, ()):
            if child_id not in found:
                found.add(child_id)
                stack.append(child_id)
    return found


def _cold_storage_stock_prices(entities: dict, lang: str) -> dict:
    """Combined inventory + configured selling price query across cold storage rooms/freezers.

    Strict data integrity rules:
    - Uses ONLY `catalog.Product.selling_price` (NEVER `purchase_price` or invoice history).
    - Explicitly displays "سعر البيع غير محدد" / "Not set" when selling_price <= 0.
    - Separates AVAILABLE quantities from QUARANTINE / BLOCKED balances.
    """
    from catalog.models import Currency
    from inventory.models import LocationType, StockBalance, StockLotStatus

    cold_types = [
        LocationType.FREEZER,
        LocationType.COLD_ROOM,
        LocationType.ROW,
        LocationType.RACK,
        LocationType.SHELF,
        LocationType.POSITION,
    ]
    qs = (
        StockBalance.objects.filter(quantity_on_hand__gt=0, storage_location__location_type__in=cold_types)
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
    if entities.get("location_id"):
        loc_ids = _collect_location_descendant_ids(int(entities["location_id"]))
        qs = qs.filter(storage_location_id__in=loc_ids)
    if entities.get("species_id"):
        qs = qs.filter(stock_lot__product__fish_size__fish_species_id=entities["species_id"])

    base_cur = Currency.objects.filter(is_base_currency=True).first()
    cur_code = base_cur.code if base_cur else ("غير محددة" if lang == "ar" else "N/A")

    balances = list(qs[:50])
    total_qty = Decimal("0.000")
    avail_qty = Decimal("0.000")
    unpriced_count = 0
    rows_md: list[str] = []

    for bal in balances:
        lot = bal.stock_lot
        prod = lot.product
        sp = sanitize_db_text(prod.fish_size.fish_species.name_ar)
        sz = sanitize_db_text(prod.fish_size.size.name_ar)
        gr = sanitize_db_text(prod.fish_grade.name_ar)
        loc = bal.storage_location
        loc_lbl = sanitize_db_text(f"{loc.parent.name} / {loc.name}" if loc.parent_id else loc.name)
        qty = bal.quantity_on_hand or Decimal("0.000")
        total_qty += qty
        is_avail = lot.status == StockLotStatus.AVAILABLE
        if is_avail:
            avail_qty += qty
        status_note = "" if is_avail else (f" ({lot.get_status_display()})" if lang == "ar" else f" ({lot.status})")

        sell_price = prod.selling_price or Decimal("0.0000")
        if sell_price > 0:
            price_str = f"{sell_price:,.3f}"
            cur_str = cur_code
        else:
            unpriced_count += 1
            price_str = "سعر البيع غير محدد" if lang == "ar" else "Not set"
            cur_str = "—"

        rows_md.append(
            f"| {sp} | {sz} | {gr} | {loc_lbl} | `{sanitize_db_text(lot.lot_code)}` | "
            f"{qty:,.3f}{status_note} | {'كجم' if lang == 'ar' else 'kg'} | {price_str} | {cur_str} |"
        )

    scope_ar = f" في **{entities['location_name']}**" if entities.get("location_name") else " داخل **غرف التبريد والفريزرات**"
    scope_en = f" in **{entities['location_name']}**" if entities.get("location_name") else " inside **cold rooms & freezers**"

    if not rows_md:
        text = (
            f"حالياً لا توجد أي بالتات برصيد فعلي{scope_ar}."
            if lang == "ar"
            else f"There are currently no pallets with stock balance{scope_en}."
        )
    else:
        if lang == "en":
            hdr = "| Species | Size | Grade | Room / Location | Pallet | Available Qty | Unit | Selling Price | Currency |\n| --- | --- | --- | --- | --- | --- | --- | --- | --- |"
            table = hdr + "\n" + "\n".join(rows_md)
            unpriced_note = f"\n\nNote: **{unpriced_count}** row(s) have no selling price configured on the product yet." if unpriced_count else ""
            text = (
                f"Here's what's currently stored{scope_en} along with each product's configured selling price (`Product.selling_price`):\n\n"
                f"{table}\n\n"
                f"**Total on hand:** **{total_qty:,.3f} kg** | **Available (`AVAILABLE`):** **{avail_qty:,.3f} kg**{unpriced_note}"
            )
        else:
            hdr = "| النوع | المقاس | الدرجة | الغرفة / الموقع | البالتة | الكمية المتاحة | الوحدة | سعر البيع | العملة |\n| --- | --- | --- | --- | --- | --- | --- | --- | --- |"
            table = hdr + "\n" + "\n".join(rows_md)
            unpriced_note = (
                f"\n\nملاحظة: فيه **{unpriced_count}** صنف/بالتة مش متسجل ليها سعر بيع حالياً على كارت المنتج."
                if unpriced_count
                else ""
            )
            text = (
                f"ده اللي موجود فعلياً{scope_ar} مع سعر البيع المعتمد لكل منتج:\n\n"
                f"{table}\n\n"
                f"**الإجمالي الفعلي:** **{total_qty:,.3f} كجم** | **المتاح للبيع (`AVAILABLE`):** **{avail_qty:,.3f} كجم**{unpriced_note}"
            )

    return {
        "answer": text,
        "calculation_notes": "ربط مباشر بين `StockBalance` (مواقع التبريد والتجميد) و`StockLot` و`catalog.Product.selling_price` بعملة النظام الأساسية بدون استخدام `purchase_price`.",
        "facts": {
            "rows": len(rows_md),
            "total_kg": str(total_qty),
            "available_kg": str(avail_qty),
            "unpriced_rows": unpriced_count,
            "currency": cur_code,
        },
        "context_update": {"topic": "cold_storage_stock_prices", "mentions_frozen": True},
    }


def _product_prices(entities: dict, lang: str) -> dict:
    """Strictly read-only pricing query supporting selling, purchase, or historical selling prices."""
    from catalog.models import Currency, Product, ProductSellingPriceHistory

    price_type = entities.get("price_type") or "selling"
    sp_id = entities.get("species_id")
    sp_name = entities.get("species_name")

    qs = (
        Product.objects.filter(is_active=True)
        .select_related("fish_size__fish_species", "fish_size__size", "fish_grade")
        .order_by("fish_size__fish_species__name_ar", "fish_size__size__name_ar", "fish_grade__name_ar")
    )
    if sp_id:
        qs = qs.filter(fish_size__fish_species_id=sp_id)
    products = list(qs[:40])

    base_cur = Currency.objects.filter(is_base_currency=True).first()
    cur_code = base_cur.code if base_cur else ("غير محددة" if lang == "ar" else "N/A")

    hist_map: dict[int, tuple[Decimal, str]] = {}
    if price_type == "historical" and products:
        pids = [p.pk for p in products]
        for h in ProductSellingPriceHistory.objects.filter(product_id__in=pids).order_by("product_id", "-recorded_at", "-id"):
            if h.product_id not in hist_map:
                dt_str = timezone.localtime(h.recorded_at).strftime("%Y-%m-%d")
                hist_map[h.product_id] = (h.price, dt_str)

    rows_md: list[str] = []
    unpriced = 0
    for prod in products:
        sp = sanitize_db_text(prod.fish_size.fish_species.name_ar)
        sz = sanitize_db_text(prod.fish_size.size.name_ar)
        gr = sanitize_db_text(prod.fish_grade.name_ar)

        if price_type == "purchase":
            val = prod.purchase_price or Decimal("0")
            if val > 0:
                price_str, cur_str = f"{val:,.3f}", cur_code
            else:
                unpriced += 1
                price_str, cur_str = ("غير محدد" if lang == "ar" else "Not set"), "—"
            rows_md.append(f"| {sp} | {sz} | {gr} | {price_str} | {cur_str} |")
        elif price_type == "historical":
            info = hist_map.get(prod.pk)
            if info:
                price_str, dt_str, cur_str = f"{info[0]:,.3f}", info[1], cur_code
            else:
                unpriced += 1
                price_str, dt_str, cur_str = ("لا يوجد سجل" if lang == "ar" else "No history"), "—", "—"
            rows_md.append(f"| {sp} | {sz} | {gr} | {price_str} | {cur_str} | {dt_str} |")
        else:
            val = prod.selling_price or Decimal("0")
            if val > 0:
                price_str, cur_str = f"{val:,.3f}", cur_code
            else:
                unpriced += 1
                price_str, cur_str = ("سعر البيع غير محدد" if lang == "ar" else "Not set"), "—"
            rows_md.append(f"| {sp} | {sz} | {gr} | {price_str} | {cur_str} |")

    scope_ar = f" للصنف **{sp_name}**" if sp_name else " لجميع الأصناف النشطة"
    scope_en = f" for **{sp_name}**" if sp_name else " for all active products"

    if not rows_md:
        text = (
            f"لا توجد منتجات نشطة مسجلة حالياً{scope_ar}."
            if lang == "ar"
            else f"No active products found{scope_en}."
        )
    elif price_type == "historical":
        if lang == "en":
            hdr = "| Species | Size | Grade | Last Recorded Selling Price | Currency | Date |\n| --- | --- | --- | --- | --- | --- |"
            text = f"Here are the latest recorded historical selling prices{scope_en}:\n\n{hdr}\n" + "\n".join(rows_md)
        else:
            hdr = "| النوع | المقاس | الدرجة | آخر سعر بيع مسجل | العملة | التاريخ |\n| --- | --- | --- | --- | --- | --- |"
            text = f"دي آخر أسعار البيع التاريخية المسجلة{scope_ar}:\n\n{hdr}\n" + "\n".join(rows_md)
    elif price_type == "purchase":
        if lang == "en":
            hdr = "| Species | Size | Grade | Purchase Price | Currency |\n| --- | --- | --- | --- | --- |"
            text = f"Here are the configured purchase prices from suppliers{scope_en}:\n\n{hdr}\n" + "\n".join(rows_md)
        else:
            hdr = "| النوع | المقاس | الدرجة | سعر الشراء | العملة |\n| --- | --- | --- | --- | --- |"
            text = f"دي أسعار الشراء المعتمدة من الموردين{scope_ar}:\n\n{hdr}\n" + "\n".join(rows_md)
    else:
        if lang == "en":
            hdr = "| Species | Size | Grade | Selling Price | Currency |\n| --- | --- | --- | --- | --- |"
            text = f"Here are the current configured selling prices for customers{scope_en}:\n\n{hdr}\n" + "\n".join(rows_md)
        else:
            hdr = "| النوع | المقاس | الدرجة | سعر البيع | العملة |\n| --- | --- | --- | --- | --- |"
            text = f"دي أسعار البيع الحالية للعملاء{scope_ar}:\n\n{hdr}\n" + "\n".join(rows_md)

    return {
        "answer": text,
        "calculation_notes": f"استعلام أسعار ({price_type}) مباشرة من `catalog.Product` / `ProductSellingPriceHistory` دون خلط بين أسعار البيع والشراء.",
        "facts": {"price_type": price_type, "rows": len(rows_md), "unpriced": unpriced, "currency": cur_code},
        "context_update": {"topic": "product_prices", "price_type": price_type},
    }


def _catalog_summary(entities: dict, lang: str) -> dict:
    from catalog.models import FishGrade, FishSpecies, Product, Size

    sp_c = FishSpecies.objects.count()
    sz_c = Size.objects.count()
    gr_c = FishGrade.objects.count()
    pr_c = Product.objects.count()
    active_pr = Product.objects.filter(is_active=True).count()
    species_names = ", ".join(sanitize_db_text(s.name_ar) for s in FishSpecies.objects.filter(is_active=True)[:10])

    if lang == "en":
        text = (
            f"**Catalog Summary** (as of `{_now_str()}`)\n\n"
            f"- Fish species: **{sp_c}** ({species_names or 'none'})\n"
            f"- Sizes: **{sz_c}** | Grades: **{gr_c}**\n"
            f"- Products: **{pr_c}** (Active: **{active_pr}**)"
        )
    else:
        text = (
            f"**ملخص دليل المنتجات وأنواع الأسماك** (حتى `{_now_str()}`)\n\n"
            f"- أنواع الأسماك: **{sp_c}** ({species_names or 'لا يوجد'})\n"
            f"- الأحجام: **{sz_c}** | درجات الجودة: **{gr_c}**\n"
            f"- المنتجات النهائية: **{pr_c}** (النشط: **{active_pr}**)"
        )
    return {
        "answer": text,
        "calculation_notes": "Live counts from `FishSpecies`, `Size`, `FishGrade`, and `Product`.",
        "facts": {"species": sp_c, "sizes": sz_c, "grades": gr_c, "products": pr_c},
        "context_update": {"topic": "catalog_summary"},
    }


def _receiving_summary(entities: dict, lang: str) -> dict:
    from receiving.models import ReceivingBatch

    _df, _dt, s_dt, e_dt, label = _parse_range(entities)
    qs = ReceivingBatch.objects.all()
    if s_dt:
        qs = qs.filter(received_at__gte=s_dt)
    if e_dt:
        qs = qs.filter(received_at__lte=e_dt)

    cnt = qs.count()
    tot_kg = qs.aggregate(s=Sum("received_weight_kg"))["s"] or Decimal("0.000")
    tot_boxes = qs.aggregate(s=Sum("box_count"))["s"] or 0
    avg_kg = (tot_kg / Decimal(cnt)) if cnt > 0 else Decimal("0.000")

    if lang == "en":
        text = (
            f"**Receiving Summary — {label}** (as of `{_now_str()}`)\n\n"
            f"- Receiving records: **{cnt}**\n"
            f"- Total boxes: **{tot_boxes}**\n"
            f"- Total received weight: **{_fmt_kg(tot_kg)} kg**\n"
            f"- Average per shipment: **{_fmt_kg(avg_kg)} kg**"
        )
    else:
        text = (
            f"**ملخص الاستلام والكميات المستلمة — {label}** (حتى `{_now_str()}`)\n\n"
            f"- عدد عمليات الاستلام: **{cnt}**\n"
            f"- إجمالي الصناديق (BOXs): **{tot_boxes}**\n"
            f"- إجمالي الوزن المستلم: **{_fmt_kg(tot_kg)} كجم**\n"
            f"- متوسط الوزن للعملية: **{_fmt_kg(avg_kg)} كجم**"
        )
    return {
        "answer": text,
        "calculation_notes": "Summed `ReceivingBatch.received_weight_kg` and `box_count` for the selected period.",
        "facts": {"count": cnt, "boxes": tot_boxes, "received_kg": str(tot_kg), "period": label},
        "context_update": {"topic": "receiving_summary", "date_from": entities.get("date_from"), "date_to": entities.get("date_to"), "date_label": label},
    }


def _quality_summary(entities: dict, lang: str) -> dict:
    from receiving.models import QualityInspection, QualityInspectionItem

    _df, _dt, s_dt, e_dt, label = _parse_range(entities)
    insp_qs = QualityInspection.objects.all()
    item_qs = QualityInspectionItem.objects.all()
    if s_dt:
        insp_qs = insp_qs.filter(inspection_date__gte=s_dt)
        item_qs = item_qs.filter(quality_inspection__inspection_date__gte=s_dt)
    if e_dt:
        insp_qs = insp_qs.filter(inspection_date__lte=e_dt)
        item_qs = item_qs.filter(quality_inspection__inspection_date__lte=e_dt)

    ag = item_qs.aggregate(
        rec=Sum("received_quantity"),
        acc=Sum("accepted_quantity"),
        rej=Sum("rejected_quantity"),
        wst=Sum("waste_quantity"),
    )
    insp_count = insp_qs.count()
    if lang == "en":
        text = (
            f"**Quality Inspection Summary — {label}** (as of `{_now_str()}`)\n\n"
            f"- Inspections count: **{insp_count}**\n"
            f"- Received: **{_fmt_kg(ag['rec'])} kg**\n"
            f"- Accepted: **{_fmt_kg(ag['acc'])} kg**\n"
            f"- Rejected: **{_fmt_kg(ag['rej'])} kg**\n"
            f"- Waste: **{_fmt_kg(ag['wst'])} kg**"
        )
    else:
        text = (
            f"**ملخص فحوصات الجودة والفرز — {label}** (حتى `{_now_str()}`)\n\n"
            f"- عدد الفحوصات: **{insp_count}**\n"
            f"- الكمية المستلمة للفحص: **{_fmt_kg(ag['rec'])} كجم**\n"
            f"- المقبول: **{_fmt_kg(ag['acc'])} كجم**\n"
            f"- المرفوض: **{_fmt_kg(ag['rej'])} كجم**\n"
            f"- الهالك: **{_fmt_kg(ag['wst'])} كجم**"
        )
    return {
        "answer": text,
        "calculation_notes": "Aggregated `QualityInspectionItem` quantities (`accepted`, `rejected`, `waste`).",
        "facts": {"inspections": insp_count, "accepted_kg": str(ag["acc"] or 0), "rejected_kg": str(ag["rej"] or 0), "waste_kg": str(ag["wst"] or 0)},
        "context_update": {"topic": "quality_summary"},
    }


def _production_summary(entities: dict, lang: str) -> dict:
    from inventory.models import ProductionBatch, ProductionBatchStatus, StockLot

    _df, _dt, s_dt, e_dt, label = _parse_range(entities)
    b_qs = ProductionBatch.objects.all()
    l_qs = StockLot.objects.all()
    if s_dt:
        b_qs = b_qs.filter(created_at__gte=s_dt)
        l_qs = l_qs.filter(produced_at__gte=s_dt)
    if e_dt:
        b_qs = b_qs.filter(created_at__lte=e_dt)
        l_qs = l_qs.filter(produced_at__lte=e_dt)

    in_prog = b_qs.filter(status=ProductionBatchStatus.IN_PROGRESS).count()
    completed = b_qs.filter(status=ProductionBatchStatus.COMPLETED).count()
    cancelled = b_qs.filter(status=ProductionBatchStatus.CANCELLED).count()
    prod_kg = l_qs.aggregate(s=Sum("quantity_produced"))["s"] or Decimal("0.000")
    lot_cnt = l_qs.count()

    if lang == "en":
        text = (
            f"**Production & Freezing Summary — {label}** (as of `{_now_str()}`)\n\n"
            f"- Production batches: In Progress **{in_prog}**, Completed **{completed}**, Cancelled **{cancelled}**\n"
            f"- Pallets produced: **{lot_cnt}**\n"
            f"- Total produced weight: **{_fmt_kg(prod_kg)} kg**"
        )
    else:
        text = (
            f"**ملخص الإنتاج والتجميد — {label}** (حتى `{_now_str()}`)\n\n"
            f"- دفعات الإنتاج: قيد التنفيذ **{in_prog}** | مكتملة **{completed}** | ملغاة **{cancelled}**\n"
            f"- عدد البالتات المنتجة: **{lot_cnt}**\n"
            f"- إجمالي الكمية المنتجة: **{_fmt_kg(prod_kg)} كجم**"
        )
    return {
        "answer": text,
        "calculation_notes": "Aggregated `ProductionBatch` counts by status and `StockLot.quantity_produced`.",
        "facts": {"in_progress": in_prog, "completed": completed, "lots_produced": lot_cnt, "produced_kg": str(prod_kg)},
        "context_update": {"topic": "production_summary"},
    }


def _movements_summary(entities: dict, lang: str) -> dict:
    from inventory.models import StockMovement

    _df, _dt, s_dt, e_dt, label = _parse_range(entities)
    qs = StockMovement.objects.all()
    if s_dt:
        qs = qs.filter(occurred_at__gte=s_dt)
    if e_dt:
        qs = qs.filter(occurred_at__lte=e_dt)

    by_type = list(qs.values("movement_type").annotate(cnt=Count("id"), qty=Sum("quantity")).order_by("-cnt"))
    total_cnt = qs.count()
    lines = "\n".join(f"- `{r['movement_type']}`: **{r['cnt']}** حركة بإجمالي **{_fmt_kg(r['qty'])} كجم**" for r in by_type) or "- لا توجد حركات."
    if lang == "en":
        text = f"**Inventory Movements — {label}** (as of `{_now_str()}`)\n\n- Total movements: **{total_cnt}**\n{lines}"
    else:
        text = f"**ملخص حركات المخزون — {label}** (حتى `{_now_str()}`)\n\n- إجمالي الحركات: **{total_cnt}**\n{lines}"
    return {
        "answer": text,
        "calculation_notes": "Grouped `StockMovement` immutable ledger by `movement_type`.",
        "facts": {"total_movements": total_cnt},
        "context_update": {"topic": "movements_summary"},
    }


def _sales_summary(entities: dict, lang: str) -> dict:
    from sales.models import InvoiceStatus, SalesInvoice

    _df, _dt, s_dt, e_dt, label = _parse_range(entities)
    qs = SalesInvoice.objects.all()
    if s_dt:
        qs = qs.filter(invoice_date__gte=s_dt)
    if e_dt:
        qs = qs.filter(invoice_date__lte=e_dt)

    cnt = qs.count()
    approved = qs.filter(status=InvoiceStatus.APPROVED)
    app_cnt = approved.count()
    tot_amt = approved.aggregate(s=Sum("total_amount"))["s"] or Decimal("0.0000")
    tot_paid = approved.aggregate(s=Sum("paid_amount"))["s"] or Decimal("0.0000")
    tot_rem = max(tot_amt - tot_paid, Decimal("0.0000"))
    avg_amt = (tot_amt / Decimal(app_cnt)) if app_cnt > 0 else Decimal("0.0000")

    if entities.get("group_by") == "customer":
        by_cust = list(
            approved.values("customer__name", "currency__code")
            .annotate(inv_cnt=Count("id"), total=Sum("total_amount"), paid=Sum("paid_amount"))
            .order_by("-total")[:15]
        )
        c_lines = "\n".join(
            f"| {sanitize_db_text(r['customer__name'])} | {r['currency__code']} | {r['inv_cnt']} | {_fmt_money(r['total'])} | {_fmt_money(r['paid'])} | {_fmt_money(max((r['total'] or Decimal('0')) - (r['paid'] or Decimal('0')), Decimal('0')))} |"
            for r in by_cust
        )
        if lang == "en":
            hdr = "| Customer | Currency | Invoices | Total | Paid | Remaining |\n| --- | --- | --- | --- | --- | --- |"
            text = f"Sales breakdown by customer — **{label}**:\n\n{hdr}\n{c_lines}" if c_lines else f"No approved sales invoices for **{label}**."
        else:
            hdr = "| العميل | العملة | الفواتير | الإجمالي | المسدد | المتبقي |\n| --- | --- | --- | --- | --- | --- |"
            text = f"توزيع المبيعات حسب العميل — **{label}**:\n\n{hdr}\n{c_lines}" if c_lines else f"لا توجد فواتير بيع معتمدة خلال **{label}**."
        return {
            "answer": text,
            "calculation_notes": "تجميع فواتير البيع المعتمدة حسب العميل والعملة.",
            "facts": {"invoices_count": cnt, "approved_count": app_cnt, "grouped_by": "customer"},
            "context_update": {"topic": "sales_summary", "date_from": entities.get("date_from"), "date_to": entities.get("date_to"), "date_label": label},
        }

    if lang == "en":
        text = (
            f"**Sales Invoices Summary — {label}** (as of `{_now_str()}`)\n\n"
            f"- Total invoices: **{cnt}** (Approved: **{app_cnt}**)\n"
            f"- Approved total: **{_fmt_money(tot_amt)}** | Average invoice: **{_fmt_money(avg_amt)}**\n"
            f"- Paid amount: **{_fmt_money(tot_paid)}**\n"
            f"- Remaining (credit): **{_fmt_money(tot_rem)}**"
        )
    else:
        text = (
            f"**ملخص فواتير البيع والتصدير — {label}** (حتى `{_now_str()}`)\n\n"
            f"- إجمالي الفواتير: **{cnt}** (المعتمدة: **{app_cnt}**)\n"
            f"- إجمالي المعتمد: **{_fmt_money(tot_amt)}** | متوسط الفاتورة: **{_fmt_money(avg_amt)}**\n"
            f"- إجمالي المسدد: **{_fmt_money(tot_paid)}**\n"
            f"- المتبقي (آجل): **{_fmt_money(tot_rem)}**"
        )
    return {
        "answer": text,
        "calculation_notes": "Summed `total_amount` and `paid_amount` for `APPROVED` `SalesInvoice` records (mixed currencies are reported at face value; check individual invoice currency).",
        "facts": {"invoices_count": cnt, "approved_count": approved.count(), "approved_total": str(tot_amt), "paid": str(tot_paid), "remaining": str(tot_rem)},
        "context_update": {"topic": "sales_summary"},
    }


def _unpaid_invoices(entities: dict, lang: str) -> dict:
    from sales.models import InvoiceStatus, ManualCompanyInvoice, SalesInvoice

    unpaid_sales = [inv for inv in SalesInvoice.objects.filter(status=InvoiceStatus.APPROVED).select_related("customer", "currency") if inv.remaining_amount > 0]
    unpaid_manual = [mi for mi in ManualCompanyInvoice.objects.select_related("customer", "currency") if mi.remaining_amount > 0]

    s_lines = "\n".join(
        f"- `{sanitize_db_text(inv.invoice_number)}` — {sanitize_db_text(inv.customer.name)}: متبقي **{_fmt_money(inv.remaining_amount)} {inv.currency.code}**"
        for inv in unpaid_sales[:8]
    ) or "- لا توجد فواتير بيع آجلة متبقية."
    m_lines = "\n".join(
        f"- `{sanitize_db_text(mi.invoice_number)}` — {sanitize_db_text(mi.customer.name)}: متبقي **{_fmt_money(mi.remaining_amount)} {mi.currency.code}**"
        for mi in unpaid_manual[:8]
    ) or "- لا توجد فواتير هارس/تجميد آجلة متبقية."

    if lang == "en":
        text = (
            f"**Unpaid / Credit Invoices** (as of `{_now_str()}`)\n\n"
            f"- Approved Sales invoices with balance: **{len(unpaid_sales)}**\n{s_lines}\n\n"
            f"- Waste/Freezing manual invoices with balance: **{len(unpaid_manual)}**\n{m_lines}"
        )
    else:
        text = (
            f"**الفواتير الآجلة ذات رصيد متبقٍ** (حتى `{_now_str()}`)\n\n"
            f"- فواتير البيع المعتمدة المتبقي عليها سداد: **{len(unpaid_sales)}**\n{s_lines}\n\n"
            f"- فواتير شركات الهارس والتجميد المتبقي عليها سداد: **{len(unpaid_manual)}**\n{m_lines}"
        )
    return {
        "answer": text,
        "calculation_notes": "Filtered `SalesInvoice` (`APPROVED`) and `ManualCompanyInvoice` where `total_amount - paid_amount > 0`.",
        "facts": {"unpaid_sales_count": len(unpaid_sales), "unpaid_manual_count": len(unpaid_manual)},
        "context_update": {"topic": "unpaid_invoices"},
    }


def _special_companies_summary(entities: dict, lang: str) -> dict:
    from parties.models import CustomerSegment
    from sales.models import ManualCompanyInvoice

    waste_qs = ManualCompanyInvoice.objects.filter(customer__customer_segment=CustomerSegment.WASTE_BUYER)
    frz_qs = ManualCompanyInvoice.objects.filter(customer__customer_segment=CustomerSegment.FREEZING_CO)
    w_tot = waste_qs.aggregate(s=Sum("total_amount"))["s"] or Decimal("0")
    w_paid = waste_qs.aggregate(s=Sum("paid_amount"))["s"] or Decimal("0")
    w_rem = max(w_tot - w_paid, Decimal("0"))
    f_tot = frz_qs.aggregate(s=Sum("total_amount"))["s"] or Decimal("0")
    f_paid = frz_qs.aggregate(s=Sum("paid_amount"))["s"] or Decimal("0")
    f_rem = max(f_tot - f_paid, Decimal("0"))

    if lang == "en":
        text = (
            f"Here's the current standing for waste buyers & freezing companies:\n\n"
            f"- **Al-Haris (Waste buyers):** **{waste_qs.count()}** invoice(s) — total **{_fmt_money(w_tot)}**, paid **{_fmt_money(w_paid)}**, remaining **{_fmt_money(w_rem)}**\n"
            f"- **Freezing companies:** **{frz_qs.count()}** invoice(s) — total **{_fmt_money(f_tot)}**, paid **{_fmt_money(f_paid)}**, remaining **{_fmt_money(f_rem)}**"
        )
    else:
        text = (
            f"ده موقف **شركات الهارس والتجميد** دلوقتي:\n\n"
            f"- **شركات الهارس:** **{waste_qs.count()}** فاتورة — الإجمالي **{_fmt_money(w_tot)}**، المسدد **{_fmt_money(w_paid)}**، المتبقي **{_fmt_money(w_rem)}**\n"
            f"- **شركات التجميد:** **{frz_qs.count()}** فاتورة — الإجمالي **{_fmt_money(f_tot)}**، المسدد **{_fmt_money(f_paid)}**، المتبقي **{_fmt_money(f_rem)}**"
        )
    return {
        "answer": text,
        "calculation_notes": "Aggregated `ManualCompanyInvoice` grouped by `Customer.customer_segment`.",
        "facts": {"waste_invoices": waste_qs.count(), "freezing_invoices": frz_qs.count()},
        "context_update": {"topic": "special_companies_summary"},
    }


def _party_invoices_account(entities: dict, lang: str) -> dict:
    """Complete invoices & account statement for a specific Customer or Supplier across all invoice tables."""
    from collections import defaultdict
    from django.urls import reverse
    from receiving.models import ReceivingInvoice
    from sales.models import ManualCompanyInvoice, SalesInvoice

    cust_id = entities.get("customer_id")
    cust_name = entities.get("customer_name")
    sup_id = entities.get("supplier_id")
    sup_name = entities.get("supplier_name")

    party_name = sanitize_db_text(cust_name or sup_name or "الجهة المحددة")
    rows_md: list[str] = []
    totals_by_cur: dict[str, list[Decimal]] = defaultdict(lambda: [Decimal("0"), Decimal("0"), Decimal("0"), Decimal("0")])
    inv_count = 0
    account_link = ""

    if cust_id:
        for inv in SalesInvoice.objects.filter(customer_id=cust_id).select_related("currency").order_by("-invoice_date", "-id")[:30]:
            cur = inv.currency.code
            tot = inv.total_amount or Decimal("0")
            paid = inv.paid_amount or Decimal("0")
            rem = max(tot - paid, Decimal("0"))
            totals_by_cur[cur][0] += tot
            totals_by_cur[cur][1] += paid
            totals_by_cur[cur][2] += rem
            totals_by_cur[cur][3] += Decimal("1")
            inv_count += 1
            det = reverse("sales:invoice_detail", args=[inv.pk])
            dt_s = timezone.localtime(inv.invoice_date).strftime("%Y-%m-%d")
            rows_md.append(
                f"| `{sanitize_db_text(inv.invoice_number)}` | بيع ({inv.get_status_display()}) | {dt_s} | {_fmt_money(tot)} | {_fmt_money(paid)} | {_fmt_money(rem)} | {cur} | [عرض]({det}) |"
            )

        for mi in ManualCompanyInvoice.objects.filter(customer_id=cust_id).select_related("currency").order_by("-invoice_date", "-id")[:30]:
            cur = mi.currency.code
            tot = mi.total_amount or Decimal("0")
            paid = mi.paid_amount or Decimal("0")
            rem = max(tot - paid, Decimal("0"))
            totals_by_cur[cur][0] += tot
            totals_by_cur[cur][1] += paid
            totals_by_cur[cur][2] += rem
            totals_by_cur[cur][3] += Decimal("1")
            inv_count += 1
            det = reverse("parties:manual_invoice_detail", args=[mi.pk])
            dt_s = mi.invoice_date.strftime("%Y-%m-%d") if hasattr(mi.invoice_date, "strftime") else str(mi.invoice_date)
            rows_md.append(
                f"| `{sanitize_db_text(mi.invoice_number)}` | هارس/تجميد | {dt_s} | {_fmt_money(tot)} | {_fmt_money(paid)} | {_fmt_money(rem)} | {cur} | [عرض]({det}) |"
            )

        try:
            account_link = reverse("parties:customer_account", args=[cust_id])
        except Exception:
            account_link = ""

    elif sup_id:
        for ri in ReceivingInvoice.objects.filter(supplier_id=sup_id).order_by("-invoice_date", "-id")[:30]:
            tot = ri.total_amount or Decimal("0")
            paid = getattr(ri, "paid_amount", Decimal("0")) or Decimal("0")
            rem = max(tot - paid, Decimal("0"))
            totals_by_cur["OMR"][0] += tot
            totals_by_cur["OMR"][1] += paid
            totals_by_cur["OMR"][2] += rem
            totals_by_cur["OMR"][3] += Decimal("1")
            inv_count += 1
            prt = reverse("receiving:invoice_print", args=[ri.pk])
            dt_s = ri.invoice_date.strftime("%Y-%m-%d") if hasattr(ri.invoice_date, "strftime") else str(ri.invoice_date)
            rows_md.append(
                f"| `{sanitize_db_text(ri.invoice_number)}` | استلام | {dt_s} | {_fmt_money(tot)} | {_fmt_money(paid)} | {_fmt_money(rem)} | OMR | [طباعة]({prt}) |"
            )

    if not rows_md:
        text = (
            f"لا توجد فواتير مسجلة حالياً باسم **{party_name}**."
            if lang == "ar"
            else f"No invoices found for **{party_name}**."
        )
    else:
        sum_lines = []
        for cur, vals in totals_by_cur.items():
            sum_lines.append(
                f"- **{cur}** ({int(vals[3])} فاتورة): الإجمالي **{_fmt_money(vals[0])}** | المسدد **{_fmt_money(vals[1])}** | المتبقي (آجل) **{_fmt_money(vals[2])}**"
            )
        hdr = (
            "| رقم الفاتورة | النوع | التاريخ | الإجمالي | المسدد | المتبقي | العملة | رابط |\n| --- | --- | --- | --- | --- | --- | --- | --- |"
            if lang == "ar"
            else "| Invoice # | Type | Date | Total | Paid | Remaining | Currency | Link |\n| --- | --- | --- | --- | --- | --- | --- | --- |"
        )
        link_txt = f"\n\n[📒 فتح صفحة كشف حساب {party_name}]({account_link})" if account_link else ""
        text = (
            f"ده كشف فواتير وحساب **{party_name}** (**{inv_count}** فاتورة):\n\n"
            + "\n".join(sum_lines)
            + f"\n\n{hdr}\n"
            + "\n".join(rows_md)
            + link_txt
        )

    return {
        "answer": text,
        "calculation_notes": f"بحث شامل ومباشر في فواتير `{party_name}` (فواتير البيع، الفواتير اليدوية للهارس/التجميد، وفواتير الاستلام) مع حساب الإجمالي والمسدد والمتبقي لكل عملة.",
        "facts": {"party": party_name, "invoices_count": inv_count},
        "context_update": {
            "topic": "party_invoices_account",
            "customer_id": cust_id,
            "customer_name": cust_name,
            "supplier_id": sup_id,
            "supplier_name": sup_name,
        },
    }


def _suppliers_summary(entities: dict, lang: str) -> dict:
    from parties.models import Supplier, SupplierSourceType

    # If caller passed a specific source_type or supplier_ids filter, return detailed records directly
    if entities.get("supplier_source_type") or entities.get("supplier_ids"):
        return _suppliers_detail(entities, lang)

    total = Supplier.objects.count()
    active = Supplier.objects.filter(is_active=True).count()
    owner_ids = list(Supplier.objects.filter(source_type=SupplierSourceType.FISHING_TRIP).values_list("id", flat=True))
    ext_ids = list(Supplier.objects.filter(source_type=SupplierSourceType.SUPPLIER).values_list("id", flat=True))
    owner_fleet = len(owner_ids)
    external = len(ext_ids)

    answer_entities = [
        {
            "entity_type": "supplier_source_type",
            "name": "سيارات الحج سعيد الغلاني",
            "related_model": "parties.Supplier",
            "aliases": ["سيارات الحج سعيد", "الحج سعيد", "الغلاني", "اسطول", "owner fleet", "fishing trip"],
            "filter_key": "supplier_source_type",
            "filter_value": str(SupplierSourceType.FISHING_TRIP.value),
            "count": owner_fleet,
            "ids": owner_ids,
            "target_query": "suppliers_detail",
        },
        {
            "entity_type": "supplier_source_type",
            "name": "مورّد من الخارج",
            "related_model": "parties.Supplier",
            "aliases": ["مورد خارجي", "مورد من الخارج", "الخارج", "خارجي", "external", "external suppliers"],
            "filter_key": "supplier_source_type",
            "filter_value": str(SupplierSourceType.SUPPLIER.value),
            "count": external,
            "ids": ext_ids,
            "target_query": "suppliers_detail",
        },
    ]

    if lang == "en":
        text = (
            f"**Suppliers Summary** (as of `{_now_str()}`)\n\n"
            f"- Total suppliers: **{total}** (Active: **{active}**)\n"
            f"- Owner fleet (`FISHING_TRIP`): **{owner_fleet}**\n"
            f"- External suppliers (`SUPPLIER`): **{external}**"
        )
    else:
        text = (
            f"**ملخص الموردين** (حتى `{_now_str()}`)\n\n"
            f"- إجمالي الموردين: **{total}** (النشط: **{active}**)\n"
            f"- سيارات الحج سعيد الغلاني: **{owner_fleet}**\n"
            f"- مورّد من الخارج: **{external}**"
        )
    return {
        "answer": text,
        "calculation_notes": "Counted `Supplier` records grouped by `source_type` and retained structured group references for follow-up queries.",
        "facts": {"total": total, "active": active, "owner_fleet": owner_fleet, "external": external},
        "context_update": {
            "topic": "suppliers_summary",
            "last_answer_entities": answer_entities,
        },
    }


def _suppliers_detail(entities: dict, lang: str) -> dict:
    """Detailed supplier records filtered by `supplier_source_type` or `supplier_ids` (using actual Supplier fields only)."""
    from parties.models import Supplier, SupplierSourceType

    qs = Supplier.objects.annotate(batches_cnt=Count("receiving_batches")).order_by("source_type", "name")
    src_type = entities.get("supplier_source_type")
    sup_ids = entities.get("supplier_ids")
    scope_lbl = "جميع الموردين" if lang == "ar" else "All Suppliers"

    if sup_ids:
        qs = qs.filter(id__in=sup_ids)
    if src_type:
        qs = qs.filter(source_type=src_type)
        scope_lbl = dict(SupplierSourceType.choices).get(src_type, src_type)

    rows = list(qs[:50])
    if not rows:
        text = (
            f"لا يوجد موردون مسجّلون حالياً ضمن تصنيف **{scope_lbl}**."
            if lang == "ar"
            else f"No suppliers found under **{scope_lbl}**."
        )
    else:
        md_rows = []
        for s in rows:
            status_lbl = ("نشط" if s.is_active else "موقوف") if lang == "ar" else ("Active" if s.is_active else "Inactive")
            phone_lbl = sanitize_db_text(s.phone) if s.phone else "—"
            md_rows.append(
                f"| `{sanitize_db_text(s.code)}` | {sanitize_db_text(s.name)} | {s.get_source_type_display()} | {phone_lbl} | {status_lbl} | {int(s.batches_cnt or 0)} |"
            )
        hdr = (
            "| الكود | الاسم | التصنيف | الهاتف | الحالة | دفعات الاستلام |\n| --- | --- | --- | --- | --- | --- |"
            if lang == "ar"
            else "| Code | Name | Source Type | Phone | Status | Receiving Batches |\n| --- | --- | --- | --- | --- | --- |"
        )
        note_ar = "\n\n*ملاحظة: جدول الموردين (`parties.Supplier`) يخزن الكود والاسم ونوع المصدر والهاتف والحالة وعدد دفعات الاستلام (لا يوجد حقل عنوان في النموذج الحالي).*"
        note_en = "\n\n*Note: `parties.Supplier` stores code, name, source type, phone, active status, and receiving batches count (no address field exists on this model).*"
        text = (
            (f"تفاصيل الموردين ضمن **{scope_lbl}** (**{len(rows)}** مورّد):\n\n{hdr}\n" + "\n".join(md_rows) + note_ar)
            if lang == "ar"
            else (f"Supplier details for **{scope_lbl}** (**{len(rows)}** suppliers):\n\n{hdr}\n" + "\n".join(md_rows) + note_en)
        )

    return {
        "answer": text,
        "calculation_notes": f"استعلام تفصيلي من `parties.Supplier` (مع حساب `receiving_batches`) لنطاق `{scope_lbl}`.",
        "facts": {"count": len(rows), "scope": scope_lbl, "supplier_source_type": src_type or ""},
        "context_update": {
            "topic": "suppliers_detail",
            "supplier_source_type": src_type,
        },
    }


def _customers_summary(entities: dict, lang: str) -> dict:
    from parties.models import Customer, CustomerSegment

    total = Customer.objects.count()
    general = Customer.objects.filter(customer_segment=CustomerSegment.GENERAL).count()
    waste = Customer.objects.filter(customer_segment=CustomerSegment.WASTE_BUYER).count()
    frz = Customer.objects.filter(customer_segment=CustomerSegment.FREEZING_CO).count()
    if lang == "en":
        text = (
            f"**Customers Summary** (as of `{_now_str()}`)\n\n"
            f"- Total customers: **{total}**\n"
            f"- Sales (Local/Export): **{general}** | Waste Buyers: **{waste}** | Freezing Co.: **{frz}**"
        )
    else:
        text = (
            f"**ملخص العملاء والشركات** (حتى `{_now_str()}`)\n\n"
            f"- إجمالي العملاء: **{total}**\n"
            f"- عملاء المبيعات (محلي/دولي): **{general}** | شركات الهارس: **{waste}** | شركات التجميد: **{frz}**"
        )
    return {
        "answer": text,
        "calculation_notes": "Counted `Customer` records grouped by `customer_segment`.",
        "facts": {"total": total, "general": general, "waste": waste, "freezing": frz},
        "context_update": {"topic": "customers_summary"},
    }


def _hr_summary(entities: dict, lang: str) -> dict:
    from hr.models import AttendanceRecord, AttendanceStatus, Department, Employee, PayrollRun

    today = timezone.localdate()
    active_emp = Employee.objects.filter(is_active=True).count()
    depts = Department.objects.filter(is_active=True).count()
    att = AttendanceRecord.objects.filter(date=today)
    present = att.filter(status__in=[AttendanceStatus.PRESENT, AttendanceStatus.LATE]).count()
    absent = att.filter(status=AttendanceStatus.ABSENT).count()
    last_run = PayrollRun.objects.order_by("-id").first()
    run_txt = f"{sanitize_db_text(last_run.title)} ({_fmt_money(last_run.total_payroll_net)})" if last_run else ("لا يوجد كشف معتمد بعد" if lang == "ar" else "None yet")

    if lang == "en":
        text = (
            f"**HR & Today's Attendance** (as of `{_now_str()}`)\n\n"
            f"- Active employees: **{active_emp}** across **{depts}** departments\n"
            f"- Present today ({today}): **{present}** | Absent: **{absent}**\n"
            f"- Latest payroll run: **{run_txt}**"
        )
    else:
        text = (
            f"**ملخص الموارد البشرية وحضور اليوم ({today})** (حتى `{_now_str()}`)\n\n"
            f"- الموظفون النشطون: **{active_emp}** في **{depts}** أقسام\n"
            f"- الحضور اليوم (شامل المتأخر): **{present}** | الغياب: **{absent}**\n"
            f"- آخر كشف رواتب معتمد: **{run_txt}**"
        )
    return {
        "answer": text,
        "calculation_notes": "Queried active `Employee`, today's `AttendanceRecord`, and latest `PayrollRun`.",
        "facts": {"active_employees": active_emp, "present_today": present, "absent_today": absent},
        "context_update": {"topic": "hr_summary"},
    }


def _costs_summary(entities: dict, lang: str) -> dict:
    from catalog.models import Currency
    from core.models import FactoryCostCategory, FactoryCostEntry, FactoryCostGroup

    _df, _dt, s_dt, e_dt, label = _parse_range(entities)
    qs = FactoryCostEntry.objects.select_related("category").order_by("-incurred_at", "-id")
    if s_dt:
        qs = qs.filter(incurred_at__gte=s_dt)
    if e_dt:
        qs = qs.filter(incurred_at__lte=e_dt)

    cat_id = entities.get("cost_category_id")
    cat_name = entities.get("cost_category_name")
    group_flt = entities.get("cost_group_filter")
    item_terms = entities.get("cost_item_terms") or []
    is_specific = bool(cat_id or item_terms or group_flt)

    scope_parts: list[str] = []
    asks_full_assets_group = (
        group_flt == "ASSETS"
        and any(k in (entities.get("_raw_norm") or "") for k in ("اصول", "أصول", "assets", "asset"))
    )
    if cat_id:
        qs = qs.filter(category_id=cat_id)
        scope_parts.append(f"التصنيف: {cat_name}")
    elif asks_full_assets_group:
        qs = qs.filter(cost_group="ASSETS")
        scope_parts.append("أصول وأثاث ومعدات المصنع (ASSETS)")
    elif item_terms:
        q_obj = Q()
        for term in item_terms:
            norm_term = term.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ة", "ه")
            q_obj |= (
                Q(category__name__icontains=term)
                | Q(category__name__icontains=norm_term)
                | Q(title__icontains=term)
                | Q(title__icontains=norm_term)
                | Q(notes__icontains=term)
            )
        qs = qs.filter(q_obj)
        scope_parts.append(" / ".join(item_terms))
    elif group_flt:
        qs = qs.filter(cost_group=group_flt)
        grp_lbl = dict(FactoryCostGroup.choices).get(group_flt, group_flt)
        scope_parts.append(grp_lbl)

    scope_lbl = " — ".join(scope_parts) if scope_parts else "إجمالي كل التكاليف والأصول"
    sources_note_ar = (
        "\n\n*المصادر التي تم فحصها:* `core.FactoryCostEntry` و`core.FactoryCostCategory` "
        "(ملاحظة: لا يوجد حالياً سجل أصول ثابتة مستقل أو جدول إهلاك منفصل في قاعدة البيانات)."
    )
    sources_note_en = (
        "\n\n*Sources searched:* `core.FactoryCostEntry` and `core.FactoryCostCategory` "
        "(note: no standalone Fixed Asset Register or Depreciation table is currently implemented)."
    )
    base_cur = Currency.objects.filter(is_base_currency=True).first()
    cur_code = base_cur.code if base_cur else ("—" if lang == "ar" else "N/A")

    entries = list(qs[:30])
    if is_specific and not entries:
        existing_cats = list(
            FactoryCostCategory.objects.filter(entries__isnull=False)
            .distinct()
            .values_list("name", flat=True)[:8]
        )
        assets_cnt = FactoryCostEntry.objects.filter(cost_group="ASSETS").count()
        cats_hint_ar = (
            f"\n\n- سجلات مجموعة الأصول والمعدات (`ASSETS`): **{assets_cnt}**"
            f"\n- التصنيفات المسجّلة فعلياً حالياً: **{', '.join(existing_cats)}**"
            f"{sources_note_ar}"
            if existing_cats
            else f"\n\nلا توجد أي بنود مسجلة حالياً في `core.FactoryCostEntry`.{sources_note_ar}"
        )
        cats_hint_en = (
            f"\n\n- Records in `ASSETS` group: **{assets_cnt}**"
            f"\n- Existing categories with records: **{', '.join(existing_cats)}**"
            f"{sources_note_en}"
            if existing_cats
            else f"\n\nNo entries are recorded yet in `core.FactoryCostEntry`.{sources_note_en}"
        )
        text = (
            f"لا توجد سجلات مطابقة لنطاق **{scope_lbl}** داخل البيانات المتاحة حالياً — ولم أستبدلها بإجمالي مصروفات أخرى.{cats_hint_ar}"
            if lang == "ar"
            else f"No matching records found for **{scope_lbl}** in the implemented data sources — I did not substitute unrelated expense totals.{cats_hint_en}"
        )
        return {
            "answer": text,
            "calculation_notes": f"تصفية دقيقة على `core.FactoryCostEntry` ({scope_lbl})؛ لا يوجد موديل أصول ثابتة مستقل أو إهلاك.",
            "facts": {"count": 0, "scope": scope_lbl, "assets_group_count": assets_cnt, "total": "0"},
            "context_update": {"topic": "costs_summary"},
        }

    tot = sum((e.amount or Decimal("0")) for e in entries)
    paid = sum((e.paid_amount or Decimal("0")) for e in entries)
    rem = max(tot - paid, Decimal("0"))
    rows_md = []
    for e in entries:
        dt_s = timezone.localtime(e.incurred_at).strftime("%Y-%m-%d")
        rows_md.append(
            f"| {sanitize_db_text(e.title)} | {sanitize_db_text(e.category.name)} | {e.get_cost_group_display()} | "
            f"{e.quantity:,.3f} | {_fmt_money(e.amount)} | {_fmt_money(e.paid_amount)} | {_fmt_money(e.remaining_amount)} | {cur_code} | {dt_s} |"
        )

    hdr = (
        "| البند | التصنيف | المجموعة | الكمية | التكلفة الأصلية | المسدد | المتبقي | العملة | التاريخ |\n"
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"
        if lang == "ar"
        else "| Item | Category | Group | Qty | Original Cost | Paid | Remaining | Currency | Date |\n"
             "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"
    )
    if lang == "en":
        text = (
            f"**Factory Costs — {scope_lbl} ({label})**\n\n"
            f"- Matching entries: **{len(entries)}** | Total: **{_fmt_money(tot)} {cur_code}** | "
            f"Paid: **{_fmt_money(paid)} {cur_code}** | Remaining: **{_fmt_money(rem)} {cur_code}**"
            + (f"\n\n{hdr}\n" + "\n".join(rows_md) if rows_md else "")
            + sources_note_en
        )
    else:
        text = (
            f"نتائج حصر التكاليف لنطاق **{scope_lbl}** ({label}):\n\n"
            f"- عدد البنود المطابقة: **{len(entries)}** | التكلفة الأصلية: **{_fmt_money(tot)} {cur_code}** | "
            f"المسدد: **{_fmt_money(paid)} {cur_code}** | المتبقي: **{_fmt_money(rem)} {cur_code}**"
            + (f"\n\n{hdr}\n" + "\n".join(rows_md) if rows_md else "")
            + sources_note_ar
        )
    return {
        "answer": text,
        "calculation_notes": f"تصفية دقيقة على `FactoryCostEntry` لنطاق ({scope_lbl}) قبل حساب الإجماليات.",
        "facts": {"count": len(entries), "scope": scope_lbl, "total": str(tot), "paid": str(paid), "remaining": str(rem), "currency": cur_code},
        "context_update": {"topic": "costs_summary"},
    }


def _profitability_analysis(entities: dict, lang: str) -> dict:
    from assistant.services.accounting_engine import compute_target_profit_plan, parse_target_profit_amount
    from assistant.services.profitability import compute_profitability_report_data

    raw_q = entities.get("_raw_norm") or ""
    target_amt = parse_target_profit_amount(raw_q)
    if target_amt:
        return compute_target_profit_plan(target_amt, lang=lang)

    tables, summary, md = compute_profitability_report_data(entities, lang=lang)
    return {
        "answer": md,
        "calculation_notes": "تحليل ربحي متكامل يربط `SalesInvoice` و`ManualCompanyInvoice` و`ReceivingInvoice` و`FactoryCostEntry` و`PayrollRun` و`StockBalance(AVAILABLE)` و`Product` دون خلط العملات أو تكرار الحساب.",
        "facts": {"summary": summary, "tables_count": len(tables)},
        "context_update": {
            "topic": "profitability_analysis",
            "date_from": entities.get("date_from"),
            "date_to": entities.get("date_to"),
            "date_label": entities.get("date_label"),
        },
    }


def _accounting_guidance(entities: dict, lang: str) -> dict:
    from assistant.services.accounting_engine import (
        compute_inventory_valuation_ias2,
        render_accounting_guidance,
    )

    q = entities.get("_raw_norm") or ""
    if any(k in q for k in ("قيمه المخزون", "القيمه الحقيقيه للمخزون", "تقييم المخزون", "inventory valuation", "ias 2", "nrv")):
        return compute_inventory_valuation_ias2(lang=lang)
    return render_accounting_guidance(q, lang=lang)


def _reports_list(entities: dict, lang: str) -> dict:
    if lang == "en":
        text = (
            "**Available Reports & Exports in FishFactory:**\n"
            "- Products & Consumption Report (`/reports/products/`)\n"
            "- Export/Import Center (`/data-exchange/`) — XLSX & PDF exports for Inventory, Production, Receiving, Sales, Factory Costs, HR Payroll, and HR Attendance\n"
            "- HR Analytics & Attendance Report (`/hr/reports/`)\n"
            "- Waste Buyer & Freezing Company Registries with charts"
        )
    else:
        text = (
            "**التقارير والتصدير المتوفرة في النظام:**\n"
            "- تقرير المنتجات والاستهلاك (`/reports/products/`)\n"
            "- مركز التصدير والاستيراد (`/data-exchange/`) — تصدير `XLSX` و`PDF` لـ: المخزون، الإنتاج، الاستلام، المبيعات، تكاليف المصنع، كشف رواتب الموارد البشرية، وسجل الحضور\n"
            "- تقارير الموارد البشرية الدقيقة (`/hr/reports/`)\n"
            "- سجل وتقارير شركات الهارس والتجميد"
        )
    return {
        "answer": text,
        "calculation_notes": "Listed verified report routes registered in `core/urls.py` and `hr/urls.py`.",
        "facts": {},
        "context_update": {"topic": "reports_list"},
    }
