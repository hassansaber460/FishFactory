from datetime import datetime, timedelta
from decimal import Decimal

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from django.views.decorators.http import require_POST
from django.views.generic import TemplateView

from catalog.models import Currency
from core.auth import ManagerRequiredMixin, manager_required
from core.db import run_in_immediate_tx
from core.models import (
    FactoryCostCategory,
    FactoryCostEntry,
    FactoryCostGroup,
    FactoryCostPaymentStatus,
)

DEFAULT_COST_CATEGORIES = [
    ("أثاث وتجهيزات المصنع", FactoryCostGroup.ASSETS),
    ("معدات وآلات وثلاجات", FactoryCostGroup.ASSETS),
    ("فواتير الكهرباء", FactoryCostGroup.MONTHLY),
    ("فواتير المياه والاتصالات", FactoryCostGroup.MONTHLY),
    ("إيجارات ورسوم حكومية", FactoryCostGroup.MONTHLY),
    ("سولار ووقود ومولدات", FactoryCostGroup.DAILY),
    ("صيانة وإصلاحات يومية", FactoryCostGroup.DAILY),
    ("نقل ومناولة وتشغيل يومي", FactoryCostGroup.DAILY),
    ("شراء صناديق وكراتين سمك", FactoryCostGroup.MATERIALS),
    ("شراء ثلج ومواد تغليف وخامات", FactoryCostGroup.MATERIALS),
]


def ensure_default_cost_categories():
    if not FactoryCostCategory.objects.exists():
        FactoryCostCategory.objects.bulk_create(
            [FactoryCostCategory(name=name, cost_group=grp, is_active=True) for name, grp in DEFAULT_COST_CATEGORIES]
        )


def _parse_dt(raw: str | None, *, default_now: bool = True):
    val = (raw or "").strip()
    if not val:
        return timezone.now() if default_now else None
    dt = parse_datetime(val)
    if dt is None:
        d_only = parse_date(val)
        if d_only is not None:
            dt = datetime.combine(d_only, timezone.localtime().time().replace(microsecond=0))
    if dt is None:
        return timezone.now() if default_now else None
    return timezone.make_aware(dt, timezone.get_current_timezone()) if timezone.is_naive(dt) else dt


class FactoryCostsDashboardView(ManagerRequiredMixin, TemplateView):
    template_name = "core/factory_costs.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        ensure_default_cost_categories()

        base_cur = Currency.objects.filter(is_base_currency=True).first()
        base_code = base_cur.code if base_cur else ""

        now_local = timezone.localtime()
        today_start = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
        month_start = today_start.replace(day=1)
        year_start = today_start.replace(month=1, day=1)

        period = (self.request.GET.get("period") or "all").strip()
        date_from_raw = (self.request.GET.get("date_from") or "").strip()
        date_to_raw = (self.request.GET.get("date_to") or "").strip()
        group_filter = (self.request.GET.get("group") or "all").strip()

        all_entries = list(
            FactoryCostEntry.objects.select_related("category", "created_by")
            .order_by("-incurred_at", "-id")
        )

        # Period totals (always computed over all entries for top gauges)
        day_total = Decimal("0.000")
        month_total = Decimal("0.000")
        year_total = Decimal("0.000")
        for e in all_entries:
            eloc = timezone.localtime(e.incurred_at)
            if eloc >= today_start:
                day_total += e.amount
            if eloc >= month_start:
                month_total += e.amount
            if eloc >= year_start:
                year_total += e.amount

        # Filtered entries
        d_from = parse_date(date_from_raw) if date_from_raw else None
        d_to = parse_date(date_to_raw) if date_to_raw else None
        filtered = []
        for e in all_entries:
            eloc = timezone.localtime(e.incurred_at)
            edate = eloc.date()
            if d_from and edate < d_from:
                continue
            if d_to and edate > d_to:
                continue
            if not d_from and not d_to:
                if period == "day" and eloc < today_start:
                    continue
                if period == "month" and eloc < month_start:
                    continue
                if period == "year" and eloc < year_start:
                    continue
            if group_filter in FactoryCostGroup.values and e.cost_group != group_filter:
                continue
            filtered.append(e)

        grand_total = sum((e.amount for e in filtered), Decimal("0.000")).quantize(Decimal("0.001"))
        grand_paid = sum((e.paid_amount for e in filtered), Decimal("0.000")).quantize(Decimal("0.001"))
        grand_rem = sum((e.remaining_amount for e in filtered), Decimal("0.000")).quantize(Decimal("0.001"))
        paid_pct = int(round((grand_paid / grand_total) * 100)) if grand_total > 0 else 100

        # Group breakdown
        group_map = {
            g: {"key": g, "label": lbl, "total": Decimal("0.000"), "paid": Decimal("0.000"), "remaining": Decimal("0.000"), "count": 0}
            for g, lbl in FactoryCostGroup.choices
        }
        cat_map = {}
        for e in filtered:
            gm = group_map.get(e.cost_group)
            if gm:
                gm["total"] += e.amount
                gm["paid"] += e.paid_amount
                gm["remaining"] += e.remaining_amount
                gm["count"] += 1
            cid = e.category_id
            if cid not in cat_map:
                cat_map[cid] = {
                    "category_id": cid,
                    "name": e.category.name,
                    "group_label": e.category.get_cost_group_display(),
                    "group_key": e.cost_group,
                    "count": 0,
                    "total": Decimal("0.000"),
                    "paid": Decimal("0.000"),
                    "remaining": Decimal("0.000"),
                }
            cm = cat_map[cid]
            cm["count"] += 1
            cm["total"] += e.amount
            cm["paid"] += e.paid_amount
            cm["remaining"] += e.remaining_amount

        by_group = []
        for g, _ in FactoryCostGroup.choices:
            gm = group_map[g]
            gm["total"] = gm["total"].quantize(Decimal("0.001"))
            gm["paid"] = gm["paid"].quantize(Decimal("0.001"))
            gm["remaining"] = gm["remaining"].quantize(Decimal("0.001"))
            by_group.append(gm)

        by_category = sorted(cat_map.values(), key=lambda x: (-x["total"], x["name"]))
        for idx, c in enumerate(by_category, start=1):
            c["rank"] = idx
            c["total"] = c["total"].quantize(Decimal("0.001"))
            c["paid"] = c["paid"].quantize(Decimal("0.001"))
            c["remaining"] = c["remaining"].quantize(Decimal("0.001"))
            c["share_pct"] = round(float((c["total"] / grand_total) * 100), 1) if grand_total > 0 else 0.0

        categories = list(FactoryCostCategory.objects.filter(is_active=True).order_by("cost_group", "name"))

        context.update(
            {
                "base_code": base_code,
                "entries": filtered,
                "categories": categories,
                "cost_groups": FactoryCostGroup.choices,
                "period": period,
                "date_from": date_from_raw,
                "date_to": date_to_raw,
                "group_filter": group_filter,
                "day_total": day_total.quantize(Decimal("0.001")),
                "month_total": month_total.quantize(Decimal("0.001")),
                "year_total": year_total.quantize(Decimal("0.001")),
                "grand_total": grand_total,
                "grand_paid": grand_paid,
                "grand_remaining": grand_rem,
                "paid_pct": paid_pct,
                "assets_total": group_map[FactoryCostGroup.ASSETS]["total"],
                "daily_group_total": group_map[FactoryCostGroup.DAILY]["total"],
                "monthly_group_total": group_map[FactoryCostGroup.MONTHLY]["total"],
                "materials_total": group_map[FactoryCostGroup.MATERIALS]["total"],
                "by_group": by_group,
                "by_category": by_category,
            }
        )
        return context


@manager_required
@require_POST
def factory_cost_create_view(request):
    ensure_default_cost_categories()
    cat_id = request.POST.get("category")
    cat = get_object_or_404(FactoryCostCategory, pk=cat_id)
    title = (request.POST.get("title") or "").strip()
    if not title:
        messages.error(request, "بيان التكلفة / البند مطلوب.")
        return redirect("core:factory_costs")

    vendor = (request.POST.get("vendor_name") or "").strip()
    ref_num = (request.POST.get("reference_number") or "").strip()
    notes = (request.POST.get("notes") or "").strip()

    try:
        qty = Decimal(str(request.POST.get("quantity") or "1")).quantize(Decimal("0.001"))
        ucost = Decimal(str(request.POST.get("unit_cost") or "0")).quantize(Decimal("0.0001"))
        raw_amt = (request.POST.get("amount") or "").strip()
        amount = Decimal(raw_amt).quantize(Decimal("0.0001")) if raw_amt else (qty * ucost).quantize(Decimal("0.0001"))
        if qty <= 0 or amount <= 0:
            raise ValueError("invalid")
    except Exception:
        messages.error(request, "يرجى إدخال كمية وإجمالي تكلفة صالح أكبر من صفر.")
        return redirect("core:factory_costs")

    pstatus = (request.POST.get("payment_status") or FactoryCostPaymentStatus.PAID).strip()
    if pstatus not in FactoryCostPaymentStatus.values:
        pstatus = FactoryCostPaymentStatus.PAID
    try:
        paid = amount if pstatus == FactoryCostPaymentStatus.PAID else Decimal(str(request.POST.get("paid_amount") or "0")).quantize(Decimal("0.0001"))
        if paid < 0 or paid > amount:
            raise ValueError("bad paid")
    except Exception:
        messages.error(request, "المبلغ المسدد غير صالح.")
        return redirect("core:factory_costs")

    if paid >= amount:
        paid = amount
        pstatus = FactoryCostPaymentStatus.PAID

    incurred_at = _parse_dt(request.POST.get("incurred_at"))

    def _tx():
        return FactoryCostEntry.objects.create(
            category=cat,
            cost_group=cat.cost_group,
            title=title,
            vendor_name=vendor,
            reference_number=ref_num,
            quantity=qty,
            unit_cost=ucost,
            amount=amount,
            paid_amount=paid,
            payment_status=pstatus,
            incurred_at=incurred_at,
            notes=notes,
            created_by=request.user,
        )

    run_in_immediate_tx(_tx)
    messages.success(request, f"تم تسجيل التكلفة '{title}' بقيمة {amount.quantize(Decimal('0.001'))} بنجاح.")
    return redirect("core:factory_costs")


@manager_required
@require_POST
def factory_cost_settle_view(request, pk):
    entry = get_object_or_404(FactoryCostEntry, pk=pk)
    try:
        add_amt = Decimal(str(request.POST.get("add_amount") or "0")).quantize(Decimal("0.0001"))
    except Exception:
        messages.error(request, "قيمة السداد غير صالحة.")
        return redirect("core:factory_costs")
    if add_amt <= 0 or add_amt > entry.remaining_amount:
        messages.error(request, "يجب أن يكون مبلغ السداد أكبر من صفر ولا يتجاوز المتبقي.")
        return redirect("core:factory_costs")

    def _tx():
        entry.paid_amount = (entry.paid_amount + add_amt).quantize(Decimal("0.0001"))
        if entry.paid_amount >= entry.amount:
            entry.paid_amount = entry.amount
            entry.payment_status = FactoryCostPaymentStatus.PAID
        entry.save(update_fields=["paid_amount", "payment_status"])

    run_in_immediate_tx(_tx)
    messages.success(request, f"تم سداد {add_amt.quantize(Decimal('0.001'))} على بند '{entry.title}'.")
    return redirect("core:factory_costs")


@manager_required
@require_POST
def factory_cost_delete_view(request, pk):
    entry = get_object_or_404(FactoryCostEntry, pk=pk)
    title = entry.title
    entry.delete()
    messages.success(request, f"تم حذف بند التكلفة '{title}'.")
    return redirect("core:factory_costs")


@manager_required
@require_POST
def factory_cost_category_create_view(request):
    name = (request.POST.get("name") or "").strip()
    grp = (request.POST.get("cost_group") or FactoryCostGroup.DAILY).strip()
    if not name:
        messages.error(request, "اسم التصنيف مطلوب.")
        return redirect("core:factory_costs")
    if grp not in FactoryCostGroup.values:
        grp = FactoryCostGroup.DAILY
    if FactoryCostCategory.objects.filter(name__iexact=name).exists():
        messages.error(request, "يوجد تصنيف مسجل بنفس الاسم بالفعل.")
        return redirect("core:factory_costs")

    FactoryCostCategory.objects.create(name=name, cost_group=grp, is_active=True)
    messages.success(request, f"تمت إضافة تصنيف '{name}' بنجاح.")
    return redirect("core:factory_costs")
