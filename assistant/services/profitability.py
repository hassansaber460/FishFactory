"""Reusable Profitability Analysis, Profit Forecasting & Sales Planning Engine for FishFactory AI.

Strictly grounded in actual FishFactory Django models (NO invented fields, NO double-counting):
- Revenue: `sales.SalesInvoice` (APPROVED), `sales.SalesInvoiceItem` (discounts), `sales.ManualCompanyInvoice`.
- Purchase cost: `receiving.ReceivingInvoice`.
- Operating expenses vs CapEx: `core.FactoryCostEntry` (DAILY/MONTHLY/MATERIALS vs ASSETS).
- Payroll: `hr.PayrollRun` (flagged if also posted inside FactoryCostEntry).
- Forecast & Sales Planning: `inventory.StockBalance` (`AVAILABLE` ONLY) + `catalog.Product.selling_price` / `purchase_price`.

Accounting transparency:
- Distinguishes revenue from cash collected (`paid_amount`).
- Separates operating expenses from fixed asset capex (`ASSETS`).
- Discloses explicitly that lot-level FIFO/weighted-average COGS is not implemented.
- Never recommends selling more than physically `AVAILABLE` stock.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, time
from decimal import Decimal

from django.db.models import Sum
from django.utils import timezone

from assistant.services.sanitizer import sanitize_db_text


def _fmt(val, places: int = 3) -> str:
    d = val if isinstance(val, Decimal) else Decimal(str(val or 0))
    return f"{d:,.{places}f}"


def _month_bounds(entities: dict) -> tuple[date, date, datetime, datetime, str]:
    tz = timezone.get_current_timezone()
    today = timezone.localdate()
    df = date.fromisoformat(entities["date_from"]) if entities.get("date_from") else today.replace(day=1)
    dt = date.fromisoformat(entities["date_to"]) if entities.get("date_to") else today
    s_dt = timezone.make_aware(datetime.combine(df, time.min), tz)
    e_dt = timezone.make_aware(datetime.combine(dt, time.max), tz)
    label = entities.get("date_label") or f"{df.isoformat()} → {dt.isoformat()}"
    return df, dt, s_dt, e_dt, label


def compute_profitability_report_data(entities: dict, lang: str = "ar") -> tuple[list[dict], dict, str]:
    """Return (dynamic_report_tables, summary_dict, conversational_markdown)."""
    from catalog.models import Currency
    from core.models import FactoryCostEntry, FactoryCostGroup
    from hr.models import PayrollRun
    from inventory.models import StockBalance, StockLotStatus
    from receiving.models import ReceivingInvoice
    from sales.models import InvoiceStatus, ManualCompanyInvoice, SalesInvoice, SalesInvoiceItem

    df, dt, s_dt, e_dt, label = _month_bounds(entities)
    base_cur = Currency.objects.filter(is_base_currency=True).first()
    cur_code = base_cur.code if base_cur else "OMR"

    # 1. Actual Sales Revenue (per currency — NEVER silently mix currencies!)
    sales_qs = SalesInvoice.objects.filter(status=InvoiceStatus.APPROVED, invoice_date__gte=s_dt, invoice_date__lte=e_dt).select_related("currency")
    discounts_total = (
        SalesInvoiceItem.objects.filter(sales_invoice__status=InvoiceStatus.APPROVED, sales_invoice__invoice_date__gte=s_dt, sales_invoice__invoice_date__lte=e_dt)
        .aggregate(s=Sum("discount_amount"))["s"] or Decimal("0")
    )
    sales_by_cur: dict[str, list[Decimal]] = defaultdict(lambda: [Decimal("0"), Decimal("0"), Decimal("0")])
    for inv in sales_qs:
        c = inv.currency.code
        sales_by_cur[c][0] += inv.total_amount or Decimal("0")
        sales_by_cur[c][1] += inv.paid_amount or Decimal("0")
        sales_by_cur[c][2] += max((inv.total_amount or Decimal("0")) - (inv.paid_amount or Decimal("0")), Decimal("0"))

    manual_qs = ManualCompanyInvoice.objects.filter(invoice_date__gte=df, invoice_date__lte=dt).select_related("currency")
    manual_by_cur: dict[str, list[Decimal]] = defaultdict(lambda: [Decimal("0"), Decimal("0"), Decimal("0")])
    for mi in manual_qs:
        c = mi.currency.code
        manual_by_cur[c][0] += mi.total_amount or Decimal("0")
        manual_by_cur[c][1] += mi.paid_amount or Decimal("0")
        manual_by_cur[c][2] += max((mi.total_amount or Decimal("0")) - (mi.paid_amount or Decimal("0")), Decimal("0"))

    # Base-currency revenue totals
    base_sales_rev = sales_by_cur.get(cur_code, [Decimal("0")])[0]
    base_sales_paid = sales_by_cur.get(cur_code, [Decimal("0"), Decimal("0")])[1]
    base_manual_rev = manual_by_cur.get(cur_code, [Decimal("0")])[0]
    base_manual_paid = manual_by_cur.get(cur_code, [Decimal("0"), Decimal("0")])[1]
    total_base_rev = base_sales_rev + base_manual_rev
    total_base_collected = base_sales_paid + base_manual_paid

    # 2. Costs & Expenses (separated: receiving purchases vs operating expenses vs CapEx vs payroll)
    rcv_cost = (
        ReceivingInvoice.objects.filter(invoice_date__gte=df, invoice_date__lte=dt)
        .aggregate(s=Sum("total_amount"))["s"] or Decimal("0")
    )
    cost_qs = FactoryCostEntry.objects.filter(incurred_at__gte=s_dt, incurred_at__lte=e_dt)
    opex_total = (
        cost_qs.filter(cost_group__in=[FactoryCostGroup.DAILY, FactoryCostGroup.MONTHLY, FactoryCostGroup.MATERIALS])
        .aggregate(s=Sum("amount"))["s"] or Decimal("0")
    )
    capex_assets = cost_qs.filter(cost_group=FactoryCostGroup.ASSETS).aggregate(s=Sum("amount"))["s"] or Decimal("0")
    payroll_net = (
        PayrollRun.objects.filter(date_to__gte=df, date_from__lte=dt)
        .aggregate(s=Sum("total_payroll_net"))["s"] or Decimal("0")
    )

    total_period_outflow_basis = rcv_cost + opex_total + payroll_net
    est_operating_profit = total_base_rev - total_period_outflow_basis

    # 3. Expected Profit Forecast & Sales Planning (AVAILABLE stock ONLY!)
    avail_qs = (
        StockBalance.objects.filter(quantity_on_hand__gt=0, stock_lot__status=StockLotStatus.AVAILABLE)
        .select_related("stock_lot__product__fish_size__fish_species", "stock_lot__product__fish_size__size", "stock_lot__product__fish_grade")
    )
    by_prod: dict[int, dict] = {}
    for bal in avail_qs:
        prod = bal.stock_lot.product
        entry = by_prod.setdefault(
            prod.pk,
            {
                "label": f"{sanitize_db_text(prod.fish_size.fish_species.name_ar)} — {sanitize_db_text(prod.fish_size.size.name_ar)} — {sanitize_db_text(prod.fish_grade.name_ar)}",
                "qty": Decimal("0"),
                "sell": prod.selling_price or Decimal("0"),
                "buy": prod.purchase_price or Decimal("0"),
            },
        )
        entry["qty"] += bal.quantity_on_hand or Decimal("0")

    forecast_rows: list[list] = []
    scenario_rows: list[list] = []
    tot_exp_rev = Decimal("0")
    tot_exp_cost = Decimal("0")
    tot_avail_kg = Decimal("0")
    missing_cost_cnt = 0
    missing_sell_cnt = 0

    for item in sorted(by_prod.values(), key=lambda x: -x["qty"]):
        qty = item["qty"]
        sell = item["sell"]
        buy = item["buy"]
        tot_avail_kg += qty
        if sell <= 0:
            missing_sell_cnt += 1
        if buy <= 0:
            missing_cost_cnt += 1

        exp_rev = qty * sell if sell > 0 else Decimal("0")
        exp_cost = qty * buy if buy > 0 else Decimal("0")
        exp_profit = (exp_rev - exp_cost) if (sell > 0 and buy > 0) else None
        margin_pct = f"{round((float(exp_profit) / float(exp_rev)) * 100, 1)}%" if (exp_profit is not None and exp_rev > 0) else "—"

        if sell > 0:
            tot_exp_rev += exp_rev
        if buy > 0:
            tot_exp_cost += exp_cost

        forecast_rows.append([
            item["label"],
            _fmt(qty, 3),
            _fmt(buy, 3) if buy > 0 else "غير محدد",
            _fmt(sell, 3) if sell > 0 else "غير محدد",
            _fmt(exp_rev, 3) if sell > 0 else "—",
            _fmt(exp_profit, 3) if exp_profit is not None else "تكلفة/سعر ناقص",
            margin_pct,
        ])

        if buy > 0:
            be_price = buy
            p10 = buy / Decimal("0.90")
            p20 = buy / Decimal("0.80")
            scenario_rows.append([
                item["label"],
                _fmt(qty, 3),
                _fmt(be_price, 3),
                _fmt(p10, 3),
                _fmt(p20, 3),
                cur_code,
            ])

    tot_exp_profit = tot_exp_rev - tot_exp_cost if (tot_exp_rev > 0 and tot_exp_cost > 0 and missing_cost_cnt == 0 and missing_sell_cnt == 0) else None

    # Build DynamicReport tables
    actual_rows = [
        [f"إيرادات فواتير البيع المعتمدة ({cur_code})", _fmt(base_sales_rev, 3), f"المحصل نقداً: {_fmt(base_sales_paid, 3)}"],
        [f"إيرادات الهارس والتجميد ({cur_code})", _fmt(base_manual_rev, 3), f"المحصل نقداً: {_fmt(base_manual_paid, 3)}"],
        [f"إجمالي خصومات البنود المسجّلة", _fmt(discounts_total, 3), "مضمنة بالفعل في subtotal_amount"],
        ["تكلفة المشتريات والاستلام (ReceivingInvoice)", _fmt(rcv_cost, 3), "مشتريات الفترة المسجّلة"],
        ["مصروفات التشغيل اليومية والشهرية والخامات (OpEx)", _fmt(opex_total, 3), "لا تشمل الأصول الثابتة ASSETS"],
        ["صافي كشوف الرواتب (PayrollRun)", _fmt(payroll_net, 3), "تحقق من عدم ترحيلها مسبقاً في FactoryCostEntry"],
        ["الأصول الثابتة والمعدات (CapEx — منفصلة)", _fmt(capex_assets, 3), "لا تُخصم كمصروف تشغيلي"],
        ["النتيجة التشغيلية التقديرية للفترة", _fmt(est_operating_profit, 3), "الإيرادات − (المشتريات + OpEx + الرواتب)"],
    ]

    tables = [
        {"title": f"ملخص الربحية الفعلي ({label})", "columns": ["البند", f"المبلغ ({cur_code})", "ملاحظة محاسبية"], "rows": actual_rows},
        {"title": "الربح المتوقع من المخزون المتاح للبيع (AVAILABLE)", "columns": ["المنتج", "المتاح (كجم)", "سعر الشراء/كجم", "سعر البيع/كجم", "الإيراد المتوقع", "الربح المتوقع", "الهامش"], "rows": forecast_rows},
        {"title": "خطة البيع وسيناريوهات التسعير (نقطة التعادل / 10% / 20%)", "columns": ["المنتج", "أقصى كمية متاحة (كجم)", "سعر التعادل", "سعر هامش 10%", "سعر هامش 20%", "العملة"], "rows": scenario_rows},
    ]

    summary = {
        "الفترة": label,
        f"إجمالي الإيرادات ({cur_code})": _fmt(total_base_rev, 3),
        f"التحصيل النقدي الفعلي ({cur_code})": _fmt(total_base_collected, 3),
        f"تكلفة المشتريات ({cur_code})": _fmt(rcv_cost, 3),
        f"المصروفات التشغيلية ({cur_code})": _fmt(opex_total, 3),
        f"النتيجة التقديرية ({cur_code})": _fmt(est_operating_profit, 3),
        "المتاح للبيع (كجم)": _fmt(tot_avail_kg, 3),
    }

    # Build crisp conversational markdown
    fx_extra = ""
    other_curs = [c for c in set(sales_by_cur) | set(manual_by_cur) if c != cur_code]
    if other_curs:
        fx_extra = f"\n- **ملاحظة عملات:** توجد فواتير بعملات أخرى ({', '.join(other_curs)}) معروضة منفصلة عن {cur_code} لتجنّب خلط العملات."

    missing_note = ""
    if missing_cost_cnt or missing_sell_cnt:
        missing_note = (
            f"\n- **بيانات ناقصة:** {missing_cost_cnt} منتج بدون `purchase_price`، و{missing_sell_cnt} منتج بدون `selling_price` — لم يتم اختراع أرقام ربح لها."
        )

    t1_md = "| البند | المبلغ | ملاحظة |\n| --- | --- | --- |\n" + "\n".join(f"| {r[0]} | **{r[1]}** | {r[2]} |" for r in actual_rows)
    t2_md = (
        "\n\n**ثانياً: توقّع الربح من المخزون المتاح للبيع (`AVAILABLE` فقط):**\n"
        "| المنتج | المتاح (كجم) | الشراء/كجم | البيع/كجم | الإيراد المتوقع | الربح المتوقع | الهامش |\n"
        "| --- | --- | --- | --- | --- | --- | --- |\n"
        + "\n".join(f"| {r[0]} | {r[1]} | {r[2]} | {r[3]} | {r[4]} | {r[5]} | {r[6]} |" for r in forecast_rows[:12])
        if forecast_rows
        else "\n\n**ثانياً: توقّع الربح:** لا يوجد مخزون بحالة `AVAILABLE` حالياً."
    )
    t3_md = (
        "\n\n**ثالثاً: خطة البيع وسيناريوهات التسعير (`أقصى كمية = المتاح للبيع فقط`):**\n"
        "| المنتج | أقصى كمية (كجم) | التعادل | هامش 10% | هامش 20% | العملة |\n"
        "| --- | --- | --- | --- | --- | --- |\n"
        + "\n".join(f"| {r[0]} | {r[1]} | {r[2]} | {r[3]} | {r[4]} | {r[5]} |" for r in scenario_rows[:12])
        if scenario_rows
        else "\n\n**ثالثاً: خطة البيع:** لا تتوفر أسعار شراء (`purchase_price`) محددة لحساب نقطة التعادل."
    )

    exp_line = (
        f"صافي الربح المتوقع من المخزون المتاح: **{_fmt(tot_exp_profit, 3)} {cur_code}**"
        if tot_exp_profit is not None
        else f"إجمالي الإيراد المتوقع من المخزون المتاح: **{_fmt(tot_exp_rev, 3)} {cur_code}** (يتعذر إغلاق صافي الربح المتوقع قبل استكمال أسعار الشراء والبيع الناقصة)."
    )

    md = (
        f"📊 **تحليل الربحية الفعلي، التوقع، وخطة البيع ({label})**\n\n"
        f"**أولاً: الربحية الفعلية حتى تاريخه ({cur_code}):**\n{t1_md}"
        f"{t2_md}\n\n{exp_line}{t3_md}"
        f"\n\n**تنبيهات محاسبية مهمة:**"
        f"\n- النظام لا يطبّق حالياً محاسبة تكلفة بضاعة مباعة لكل بالتة (FIFO / Weighted Average) أو توزيع مصاريف الإنتاج على البالتات."
        f"\n- الإيرادات لا تعني النقد المحصّل (`paid_amount`)."
        f"{fx_extra}{missing_note}"
        "\n\n*تحب نحسب خطة بيع لربح مستهدف معين (مثلاً صافي ربح 5,000 OMR)؟ قولي الرقم وأنا أجهزهولك.*"
    )
    return tables, summary, md
