from django.contrib import messages
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from django.views.generic import DetailView, ListView

from core.auth import ManagerRequiredMixin, manager_required
from parties.forms import CustomerForm, SupplierForm
from parties.models import Customer, CustomerSegment, CustomerType, Supplier, SupplierSourceType
from parties.services import (
    PartiesProtectedError,
    PartiesValidationError,
    create_customer,
    create_supplier,
    delete_customer,
    delete_supplier,
    set_customer_active,
    set_supplier_active,
    update_customer,
    update_supplier,
)

PAGE_SIZE = 20


def _build_querystring_without_page(request):
    params = request.GET.copy()
    params.pop("page", None)
    return params.urlencode()


# ---------------------------------------------------------------------------
# Customer
# ---------------------------------------------------------------------------
class CustomerListView(ManagerRequiredMixin, ListView):
    model = Customer
    template_name = "parties/customer_list.html"
    context_object_name = "customers"
    paginate_by = PAGE_SIZE

    def get_queryset(self):
        qs = (
            Customer.objects.select_related("default_currency")
            .annotate(invoices_count=Count("sales_invoices"))
            .order_by("name", "code")
        )
        q = (self.request.GET.get("q") or "").strip()
        if q:
            qs = qs.filter(
                Q(code__icontains=q)
                | Q(name__icontains=q)
                | Q(country__icontains=q)
                | Q(phone__icontains=q)
            )
        customer_type = (self.request.GET.get("customer_type") or "").strip()
        if customer_type in CustomerType.values:
            qs = qs.filter(customer_type=customer_type)
        segment = (self.request.GET.get("segment") or "").strip()
        if segment in CustomerSegment.values:
            qs = qs.filter(customer_segment=segment)
        is_active = self.request.GET.get("is_active")
        if is_active == "1":
            qs = qs.filter(is_active=True)
        elif is_active == "0":
            qs = qs.filter(is_active=False)
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["filter_querystring"] = _build_querystring_without_page(self.request)
        context["q"] = (self.request.GET.get("q") or "").strip()
        context["customer_types"] = CustomerType.choices
        context["selected_type"] = self.request.GET.get("customer_type", "")
        context["selected_active"] = self.request.GET.get("is_active", "")
        return context


class CustomerDetailView(ManagerRequiredMixin, DetailView):
    model = Customer
    template_name = "parties/customer_detail.html"
    context_object_name = "customer"

    def get_queryset(self):
        return Customer.objects.select_related("default_currency")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        invoices = list(
            self.object.sales_invoices.select_related("currency").order_by("-invoice_date", "-id")
        )
        context["invoices"] = invoices
        context["is_referenced"] = len(invoices) > 0
        return context


class CustomerAccountView(ManagerRequiredMixin, DetailView):
    """Dedicated per-customer financial statement page separating base and foreign currencies."""

    model = Customer
    template_name = "parties/customer_account.html"
    context_object_name = "customer"

    def get_queryset(self):
        return Customer.objects.select_related("default_currency")

    def get_context_data(self, **kwargs):
        from decimal import Decimal
        from catalog.models import Product
        from sales.models import InvoiceStatus, ManualCompanyInvoice, ManualCompanyInvoicePayment, SalesInvoicePayment
        from sales.services import build_customer_accounts_snapshot

        context = super().get_context_data(**kwargs)
        snap = build_customer_accounts_snapshot(customer_id=self.object.pk)
        account = snap["customer_accounts"][0]
        cancelled_invoices = list(
            self.object.sales_invoices.filter(status=InvoiceStatus.CANCELLED)
            .select_related("currency")
            .order_by("-invoice_date", "-id")
        )
        all_payment_logs = list(
            SalesInvoicePayment.objects.filter(sales_invoice__customer_id=self.object.pk)
            .select_related("sales_invoice", "sales_invoice__currency", "created_by")
            .order_by("-paid_at", "-id")
        )
        manual_invoices = list(
            ManualCompanyInvoice.objects.filter(customer_id=self.object.pk)
            .select_related("currency", "product", "product__fish_size__fish_species")
            .prefetch_related("items", "items__product")
            .order_by("-invoice_date", "-id")
        )
        manual_payment_logs = list(
            ManualCompanyInvoicePayment.objects.filter(manual_invoice__customer_id=self.object.pk)
            .select_related("manual_invoice", "manual_invoice__currency", "created_by")
            .order_by("-paid_at", "-id")
        )
        m_tot = sum((mi.total_amount for mi in manual_invoices), Decimal("0.0000"))
        m_paid = sum((mi.paid_amount for mi in manual_invoices), Decimal("0.0000"))
        m_rem = sum((mi.remaining_amount for mi in manual_invoices), Decimal("0.0000"))
        m_kg = sum((mi.quantity_kg for mi in manual_invoices), Decimal("0.000"))
        paid_pct = int(round((m_paid / m_tot) * 100)) if m_tot > 0 else 100
        context["account"] = account
        context["base_currency_code"] = snap["base_currency_code"]
        context["base_currency_name"] = snap["base_currency_name"]
        context["base_invoices"] = account["base_invoices"]
        context["foreign_invoices"] = account["foreign_invoices"]
        context["foreign_totals_by_currency"] = account["foreign_totals_by_currency"]
        context["base_totals"] = account["base_currency_totals"]
        context["cancelled_invoices"] = cancelled_invoices
        context["all_payment_logs"] = all_payment_logs
        context["manual_invoices"] = manual_invoices
        context["manual_payment_logs"] = manual_payment_logs
        context["is_waste_company"] = self.object.customer_segment == CustomerSegment.WASTE_BUYER
        context["is_freezing_company"] = self.object.customer_segment == CustomerSegment.FREEZING_CO
        context["active_products"] = list(
            Product.objects.filter(is_active=True)
            .select_related("fish_size__fish_species", "fish_size__size", "fish_grade")
            .order_by("code")
        )
        context["manual_totals"] = {
            "count": len(manual_invoices),
            "kg": m_kg.quantize(Decimal("0.001")),
            "total": m_tot.quantize(Decimal("0.001")),
            "paid": m_paid.quantize(Decimal("0.001")),
            "remaining": m_rem.quantize(Decimal("0.001")),
            "paid_pct": paid_pct,
        }
        return context


@manager_required
@require_POST
def customer_bulk_payment_view(request, pk):
    from datetime import datetime
    from django.utils import timezone
    from django.utils.dateparse import parse_date, parse_datetime
    from sales.services.sales_service import SalesValidationError, distribute_customer_payment

    customer = get_object_or_404(Customer, pk=pk)
    currency_code = (request.POST.get("currency_code") or "").strip()
    amount = (request.POST.get("amount") or "").strip()
    notes = (request.POST.get("payment_notes") or "").strip()
    raw_paid_at = (request.POST.get("paid_at") or "").strip()
    parsed_paid_at = None
    if raw_paid_at:
        dt = parse_datetime(raw_paid_at)
        if dt is None:
            d_only = parse_date(raw_paid_at)
            if d_only is not None:
                dt = datetime.combine(d_only, timezone.localtime().time().replace(microsecond=0))
        if dt is not None:
            parsed_paid_at = timezone.make_aware(dt, timezone.get_current_timezone()) if timezone.is_naive(dt) else dt

    try:
        allocs = distribute_customer_payment(
            customer,
            currency_code=currency_code,
            amount=amount,
            paid_at=parsed_paid_at,
            notes=notes,
            recorded_by=request.user,
        )
    except SalesValidationError as exc:
        messages.error(request, exc.message)
    else:
        summary = "، ".join(f"{a['invoice_number']} (+{a['applied']})" for a in allocs)
        messages.success(
            request,
            f"تم توزيع المبلغ ({amount} {currency_code}) تلقائياً على {len(allocs)} فاتورة: {summary}.",
        )
    return redirect("parties:customer_account", pk=customer.pk)


@manager_required
def customer_create_view(request):
    if request.method == "POST":
        form = CustomerForm(request.POST)
        if form.is_valid():
            try:
                customer = create_customer(**form.cleaned_data)
            except PartiesValidationError as exc:
                form.add_error(exc.field, exc.message)
            else:
                messages.success(request, "تم تسجيل العميل بنجاح.")
                return redirect("parties:customer_detail", pk=customer.pk)
    else:
        init_seg = (request.GET.get("segment") or "").strip()
        initial = {}
        if init_seg in CustomerSegment.values:
            initial["customer_segment"] = init_seg
            if init_seg in (CustomerSegment.WASTE_BUYER, CustomerSegment.FREEZING_CO):
                initial["customer_type"] = CustomerType.LOCAL
        form = CustomerForm(initial=initial)
    return render(request, "parties/customer_form.html", {"form": form, "is_create": True})


@manager_required
def customer_update_view(request, pk):
    customer = get_object_or_404(Customer, pk=pk)
    if request.method == "POST":
        form = CustomerForm(request.POST, instance=customer)
        if form.is_valid():
            try:
                update_customer(customer, **form.cleaned_data)
            except PartiesValidationError as exc:
                form.add_error(exc.field, exc.message)
            else:
                messages.success(request, "تم تحديث بيانات العميل بنجاح.")
                return redirect("parties:customer_detail", pk=customer.pk)
    else:
        form = CustomerForm(instance=customer)
    return render(
        request,
        "parties/customer_form.html",
        {"form": form, "customer": customer, "is_create": False},
    )


@manager_required
@require_POST
def customer_toggle_active_view(request, pk):
    customer = get_object_or_404(Customer, pk=pk)
    updated = set_customer_active(customer, not customer.is_active)
    state_text = "تفعيل" if updated.is_active else "تعطيل"
    messages.success(request, f"تم {state_text} العميل '{updated.name}' بنجاح.")
    return redirect("parties:customer_detail", pk=customer.pk)


@manager_required
def customer_delete_view(request, pk):
    customer = get_object_or_404(Customer.objects.select_related("default_currency"), pk=pk)
    is_referenced = customer.sales_invoices.exists()
    if request.method == "POST":
        try:
            delete_customer(customer)
        except PartiesProtectedError as exc:
            messages.error(request, str(exc))
            return redirect("parties:customer_detail", pk=customer.pk)
        messages.success(request, "تم حذف العميل بنجاح.")
        return redirect("parties:customer_list")

    return render(
        request,
        "parties/customer_confirm_delete.html",
        {"customer": customer, "is_referenced": is_referenced},
    )


# ---------------------------------------------------------------------------
# Supplier
# ---------------------------------------------------------------------------
class SupplierListView(ManagerRequiredMixin, ListView):
    model = Supplier
    template_name = "parties/supplier_list.html"
    context_object_name = "suppliers"
    paginate_by = PAGE_SIZE

    def get_queryset(self):
        qs = Supplier.objects.annotate(batches_count=Count("receiving_batches")).order_by("name", "code")
        q = (self.request.GET.get("q") or "").strip()
        if q:
            qs = qs.filter(
                Q(code__icontains=q)
                | Q(name__icontains=q)
                | Q(phone__icontains=q)
            )
        source_type = (self.request.GET.get("source_type") or "").strip()
        if source_type in SupplierSourceType.values:
            qs = qs.filter(source_type=source_type)
        is_active = self.request.GET.get("is_active")
        if is_active == "1":
            qs = qs.filter(is_active=True)
        elif is_active == "0":
            qs = qs.filter(is_active=False)
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["filter_querystring"] = _build_querystring_without_page(self.request)
        context["q"] = (self.request.GET.get("q") or "").strip()
        context["source_types"] = SupplierSourceType.choices
        context["selected_source_type"] = self.request.GET.get("source_type", "")
        context["selected_active"] = self.request.GET.get("is_active", "")
        return context


class SupplierDetailView(ManagerRequiredMixin, DetailView):
    model = Supplier
    template_name = "parties/supplier_detail.html"
    context_object_name = "supplier"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        batches = list(
            self.object.receiving_batches.select_related("created_by")
            .annotate(inspections_count=Count("quality_inspections"))
            .order_by("-received_at", "-id")
        )
        context["batches"] = batches
        context["is_referenced"] = len(batches) > 0
        return context


@manager_required
def supplier_create_view(request):
    if request.method == "POST":
        form = SupplierForm(request.POST)
        if form.is_valid():
            try:
                supplier = create_supplier(**form.cleaned_data)
            except PartiesValidationError as exc:
                form.add_error(exc.field, exc.message)
            else:
                messages.success(request, "تم تسجيل المورّد بنجاح.")
                return redirect("parties:supplier_detail", pk=supplier.pk)
    else:
        form = SupplierForm()
    return render(request, "parties/supplier_form.html", {"form": form, "is_create": True})


@manager_required
def supplier_update_view(request, pk):
    supplier = get_object_or_404(Supplier, pk=pk)
    if request.method == "POST":
        form = SupplierForm(request.POST, instance=supplier)
        if form.is_valid():
            try:
                update_supplier(supplier, **form.cleaned_data)
            except PartiesValidationError as exc:
                form.add_error(exc.field, exc.message)
            else:
                messages.success(request, "تم تحديث بيانات المورّد بنجاح.")
                return redirect("parties:supplier_detail", pk=supplier.pk)
    else:
        form = SupplierForm(instance=supplier)
    return render(
        request,
        "parties/supplier_form.html",
        {"form": form, "supplier": supplier, "is_create": False},
    )


@manager_required
@require_POST
def supplier_toggle_active_view(request, pk):
    supplier = get_object_or_404(Supplier, pk=pk)
    updated = set_supplier_active(supplier, not supplier.is_active)
    state_text = "تفعيل" if updated.is_active else "تعطيل"
    messages.success(request, f"تم {state_text} المورّد '{updated.name}' بنجاح.")
    return redirect("parties:supplier_detail", pk=supplier.pk)


@manager_required
def supplier_delete_view(request, pk):
    supplier = get_object_or_404(Supplier, pk=pk)
    is_referenced = supplier.receiving_batches.exists()
    if request.method == "POST":
        try:
            delete_supplier(supplier)
        except PartiesProtectedError as exc:
            messages.error(request, str(exc))
            return redirect("parties:supplier_detail", pk=supplier.pk)
        messages.success(request, "تم حذف المورّد بنجاح.")
        return redirect("parties:supplier_list")

    return render(
        request,
        "parties/supplier_confirm_delete.html",
        {"supplier": supplier, "is_referenced": is_referenced},
    )


class SpecialCompanyRegistryView(ManagerRequiredMixin, ListView):
    """Dedicated registry for Waste Buyer companies or Freezing companies (independent of freezers)."""
    model = Customer
    template_name = "parties/special_company_registry.html"
    context_object_name = "companies"
    segment = CustomerSegment.WASTE_BUYER

    def get_queryset(self):
        return (
            Customer.objects.filter(customer_segment=self.segment)
            .select_related("default_currency")
            .order_by("name")
        )

    def get_context_data(self, **kwargs):
        from decimal import Decimal
        from django.utils import timezone
        from catalog.models import Currency, Product
        from sales.models import ManualCompanyInvoice

        context = super().get_context_data(**kwargs)
        companies = list(context["companies"])
        invoices = list(
            ManualCompanyInvoice.objects.filter(customer__customer_segment=self.segment)
            .select_related("customer", "currency", "product", "product__fish_size__fish_species")
            .prefetch_related("items", "items__product")
            .order_by("-invoice_date", "-id")
        )
        comp_stats = {
            c.pk: {"count": 0, "kg": Decimal("0.000"), "total": Decimal("0.000"), "paid": Decimal("0.000"), "remaining": Decimal("0.000")}
            for c in companies
        }
        for inv in invoices:
            st = comp_stats.get(inv.customer_id)
            if st is not None:
                st["count"] += 1
                st["kg"] += inv.quantity_kg
                st["total"] += inv.total_amount
                st["paid"] += inv.paid_amount
                st["remaining"] += inv.remaining_amount

        grand_total = sum((st["total"] for st in comp_stats.values()), Decimal("0.000"))
        company_rows = [
            {
                "customer": c,
                "count": comp_stats[c.pk]["count"],
                "kg": comp_stats[c.pk]["kg"].quantize(Decimal("0.001")),
                "total": comp_stats[c.pk]["total"].quantize(Decimal("0.001")),
                "paid": comp_stats[c.pk]["paid"].quantize(Decimal("0.001")),
                "remaining": comp_stats[c.pk]["remaining"].quantize(Decimal("0.001")),
            }
            for c in companies
        ]
        company_rows.sort(key=lambda r: (-r["total"], -r["kg"], r["customer"].name))
        for idx, r in enumerate(company_rows, start=1):
            share_pct = float((r["total"] / grand_total) * 100) if grand_total > 0 else 0.0
            r["rank"] = idx
            r["share_pct"] = round(share_pct, 1)
            if r["total"] <= 0:
                r["tier_key"] = "none"
                r["tier_label"] = "بدون فواتير"
            elif share_pct >= 20 or (idx == 1 and r["total"] > 0):
                r["tier_key"] = "gold"
                r["tier_label"] = "🥇 ذهبي"
            elif share_pct >= 8:
                r["tier_key"] = "silver"
                r["tier_label"] = "🥈 ممتاز"
            else:
                r["tier_key"] = "active"
                r["tier_label"] = "🥉 نشط"

        is_waste = self.segment == CustomerSegment.WASTE_BUYER
        prefix = "هارس" if is_waste else "تجميد"
        context["segment"] = self.segment
        context["is_waste"] = is_waste
        context["page_title"] = "سجل شركات الهارس" if is_waste else "سجل شركات التجميد"
        context["page_subtitle"] = (
            "إدارة شركات الهارس وسحب السمك الهالك وفواتيرها اليدوية بإحصائيات وتصنيف مستقل عن الثلاجات"
            if is_waste
            else "إدارة شركات التجميد المحلية وفواتير المنتجات اليدوية بإحصائيات وتصنيف مستقل عن البالتات والثلاجات"
        )
        context["company_rows"] = company_rows
        context["manual_invoices"] = invoices
        context["currencies"] = list(Currency.objects.order_by("-is_base_currency", "code"))
        context["active_products"] = list(
            Product.objects.filter(is_active=True)
            .select_related("fish_size__fish_species", "fish_size__size", "fish_grade")
            .order_by("code")
        )
        context["suggested_invoice_number"] = f"{prefix}-{timezone.localtime().strftime('%y%m%d-%H%M%S')}"
        context["grand_kg"] = sum((r["kg"] for r in company_rows), Decimal("0.000")).quantize(Decimal("0.001"))
        context["grand_total"] = grand_total.quantize(Decimal("0.001"))
        context["grand_paid"] = sum((r["paid"] for r in company_rows), Decimal("0.000")).quantize(Decimal("0.001"))
        context["grand_remaining"] = sum((r["remaining"] for r in company_rows), Decimal("0.000")).quantize(Decimal("0.001"))
        return context


@manager_required
@require_POST
def manual_company_invoice_create_view(request):
    from datetime import datetime
    from decimal import Decimal
    from django.utils import timezone
    from django.utils.dateparse import parse_date, parse_datetime
    from catalog.models import Currency, Product
    from core.db import run_in_immediate_tx
    from sales.models import ManualCompanyInvoice, ManualCompanyInvoiceItem, ManualCompanyInvoicePayment, PaymentType

    cust_id = request.POST.get("customer")
    customer = get_object_or_404(Customer, pk=cust_id)
    inv_num = (request.POST.get("invoice_number") or "").strip()
    next_url = (request.POST.get("next") or "").strip()
    fallback = "parties:waste_company_list" if customer.customer_segment == CustomerSegment.WASTE_BUYER else "parties:freezing_company_list"

    def _go_back():
        return redirect(next_url) if next_url else redirect(fallback)

    if not inv_num:
        messages.error(request, "رقم الفاتورة مطلوب.")
        return _go_back()
    if ManualCompanyInvoice.objects.filter(invoice_number__iexact=inv_num).exists():
        messages.error(request, "يوجد فاتورة يدوية مسجلة بنفس الرقم بالفعل.")
        return _go_back()

    cur_id = request.POST.get("currency")
    currency = Currency.objects.filter(pk=cur_id).first() or customer.default_currency

    item_prods = request.POST.getlist("item_product")
    item_descs = request.POST.getlist("item_description")
    item_boxes = request.POST.getlist("item_box_count")
    item_box_weights = request.POST.getlist("item_box_weight")
    item_qtys = request.POST.getlist("item_qty")
    item_prices = request.POST.getlist("item_price")

    parsed_items = []
    if item_descs or item_qtys or item_prods:
        max_len = max(len(item_prods), len(item_descs), len(item_qtys), len(item_prices), len(item_boxes))
        prod_ids = [int(p) for p in item_prods if str(p).isdigit()]
        prod_map = {
            p.pk: p
            for p in Product.objects.select_related("fish_size__fish_species", "fish_size__size", "fish_grade").filter(pk__in=prod_ids)
        }
        for i in range(max_len):
            pid_raw = item_prods[i] if i < len(item_prods) else ""
            p_obj = prod_map.get(int(pid_raw)) if str(pid_raw).isdigit() else None
            d_txt = (item_descs[i] if i < len(item_descs) else "").strip()
            if not d_txt and p_obj is not None:
                d_txt = f"{p_obj.fish_size.fish_species.name_ar} ({p_obj.fish_size.size.name_ar} / {p_obj.fish_grade.name_ar})"
            try:
                bx_raw = (item_boxes[i] if i < len(item_boxes) else "0") or "0"
                bx_val = max(0, int(float(bx_raw)))
                bw_raw = (item_box_weights[i] if i < len(item_box_weights) else "55") or "55"
                bw_val = max(Decimal("0.000"), Decimal(str(bw_raw)).quantize(Decimal("0.001")))
                q_val = Decimal(str(item_qtys[i] if i < len(item_qtys) else "0") or "0").quantize(Decimal("0.001"))
                if q_val <= 0 and bx_val > 0 and bw_val > 0:
                    q_val = (Decimal(bx_val) * bw_val).quantize(Decimal("0.001"))
                pr_val = Decimal(str(item_prices[i] if i < len(item_prices) else "0") or "0").quantize(Decimal("0.0001"))
            except Exception:
                continue
            if not d_txt and q_val <= 0:
                continue
            if q_val <= 0 or pr_val < 0 or not d_txt:
                messages.error(request, "يرجى التأكد من إدخال البيان والكمية (> 0) والسعر لكل صنف في الفاتورة.")
                return _go_back()
            lt_val = (q_val * pr_val).quantize(Decimal("0.0001"))
            parsed_items.append({
                "product": p_obj,
                "description": d_txt[:255],
                "box_count": bx_val,
                "box_weight_kg": bw_val,
                "quantity_kg": q_val,
                "unit_price": pr_val,
                "line_total": lt_val,
            })

    if parsed_items:
        prod_obj = parsed_items[0]["product"]
        box_count_total = sum(it["box_count"] for it in parsed_items)
        box_weight_val = parsed_items[0]["box_weight_kg"]
        qty = sum((it["quantity_kg"] for it in parsed_items), Decimal("0.000")).quantize(Decimal("0.001"))
        total = sum((it["line_total"] for it in parsed_items), Decimal("0.0000")).quantize(Decimal("0.0001"))
        price = (total / qty).quantize(Decimal("0.0001")) if qty > 0 else Decimal("0.0000")
        desc_parts = [it["description"] for it in parsed_items[:3]]
        desc = " + ".join(desc_parts) + (f" (+{len(parsed_items) - 3})" if len(parsed_items) > 3 else "")
        desc = desc[:255]
        if total <= 0:
            messages.error(request, "يجب أن يكون إجمالي الفاتورة أكبر من صفر.")
            return _go_back()
    else:
        prod_id = (request.POST.get("product") or "").strip()
        prod_obj = Product.objects.select_related("fish_size__fish_species", "fish_size__size", "fish_grade").filter(pk=prod_id).first() if prod_id.isdigit() else None
        desc = (request.POST.get("description") or "").strip()
        if not desc and prod_obj is not None:
            desc = f"{prod_obj.fish_size.fish_species.name_ar} ({prod_obj.fish_size.size.name_ar} / {prod_obj.fish_grade.name_ar})"
        if not desc:
            messages.error(request, "البيان أو الصنف مطلوب.")
            return _go_back()
        try:
            box_count_total = max(0, int(float(request.POST.get("box_count") or "0")))
            box_weight_val = max(Decimal("0.000"), Decimal(str(request.POST.get("box_weight_kg") or "55")).quantize(Decimal("0.001")))
            qty = Decimal(str(request.POST.get("quantity_kg") or "0")).quantize(Decimal("0.001"))
            if qty <= 0 and box_count_total > 0 and box_weight_val > 0:
                qty = (Decimal(box_count_total) * box_weight_val).quantize(Decimal("0.001"))
            price = Decimal(str(request.POST.get("unit_price") or "0")).quantize(Decimal("0.0001"))
            raw_total = (request.POST.get("total_amount") or "").strip()
            total = Decimal(raw_total).quantize(Decimal("0.0001")) if raw_total else (qty * price).quantize(Decimal("0.0001"))
            if total <= 0:
                raise ValueError("total <= 0")
        except Exception:
            messages.error(request, "يرجى إدخال كمية وسعر وإجمالي صالح أكبر من صفر.")
            return _go_back()

    pay_type = (request.POST.get("payment_type") or PaymentType.CREDIT).strip()
    if pay_type not in (PaymentType.CREDIT, PaymentType.PAID):
        pay_type = PaymentType.CREDIT
    try:
        paid = total if pay_type == PaymentType.PAID else Decimal(str(request.POST.get("paid_amount") or "0")).quantize(Decimal("0.0001"))
        if paid < 0 or paid > total:
            raise ValueError("bad paid")
    except Exception:
        messages.error(request, "المبلغ المسدد غير صالح.")
        return _go_back()
    if paid >= total:
        paid = total
        pay_type = PaymentType.PAID

    raw_dt = (request.POST.get("invoice_date") or "").strip()
    inv_dt = timezone.now()
    if raw_dt:
        dt = parse_datetime(raw_dt)
        if dt is None:
            d_only = parse_date(raw_dt)
            if d_only is not None:
                dt = datetime.combine(d_only, timezone.localtime().time().replace(microsecond=0))
        if dt is not None:
            inv_dt = timezone.make_aware(dt, timezone.get_current_timezone()) if timezone.is_naive(dt) else dt

    notes = (request.POST.get("notes") or "").strip() or None
    attachment = request.FILES.get("attachment")

    def _tx():
        mi = ManualCompanyInvoice.objects.create(
            customer=customer,
            invoice_number=inv_num,
            invoice_date=inv_dt,
            currency=currency,
            product=prod_obj,
            description=desc,
            box_count=box_count_total,
            box_weight_kg=box_weight_val,
            quantity_kg=qty,
            unit_price=price,
            total_amount=total,
            payment_type=pay_type,
            paid_amount=paid,
            notes=notes,
            attachment=attachment,
            created_by=request.user,
        )
        for it in parsed_items:
            ManualCompanyInvoiceItem.objects.create(
                manual_invoice=mi,
                product=it["product"],
                description=it["description"],
                box_count=it["box_count"],
                box_weight_kg=it["box_weight_kg"],
                quantity_kg=it["quantity_kg"],
                unit_price=it["unit_price"],
                line_total=it["line_total"],
            )
        if paid > 0:
            ManualCompanyInvoicePayment.objects.create(
                manual_invoice=mi,
                amount=paid,
                total_paid_after=paid,
                remaining_after=max(total - paid, Decimal("0.0000")),
                payment_type=pay_type,
                paid_at=inv_dt,
                notes="دفعة عند تسجيل الفاتورة",
                created_by=request.user,
            )
        return mi

    run_in_immediate_tx(_tx)
    messages.success(request, f"تم تسجيل الفاتورة اليدوية '{inv_num}' للشركة '{customer.name}' بنجاح.")
    return _go_back()


@manager_required
def manual_company_invoice_detail_view(request, pk):
    from django.urls import reverse
    from sales.models import ManualCompanyInvoice

    mi = get_object_or_404(
        ManualCompanyInvoice.objects.select_related("customer", "currency", "product", "created_by")
        .prefetch_related("items", "items__product", "payment_logs", "payment_logs__created_by"),
        pk=pk,
    )
    if request.method == "POST" and request.FILES.get("attachment"):
        mi.attachment = request.FILES["attachment"]
        mi.save(update_fields=["attachment"])
        messages.success(request, "تم رفع صورة / مرفق الفاتورة بنجاح.")
        return redirect("parties:manual_invoice_detail", pk=mi.pk)
    items = list(mi.items.all())
    if not items:
        items = [
            {
                "description": mi.description,
                "quantity_kg": mi.quantity_kg,
                "unit_price": mi.unit_price,
                "line_total": mi.total_amount,
                "product": mi.product,
            }
        ]
    return render(
        request,
        "parties/manual_invoice_detail.html",
        {
            "invoice": mi,
            "items": items,
            "payment_logs": list(mi.payment_logs.all()),
            "qr_url": request.build_absolute_uri(reverse("parties:manual_invoice_detail", args=[mi.pk])),
        },
    )


@manager_required
def manual_company_invoice_print_view(request, pk):
    from django.urls import reverse
    from sales.models import ManualCompanyInvoice

    mi = get_object_or_404(
        ManualCompanyInvoice.objects.select_related("customer", "currency", "product", "created_by")
        .prefetch_related("items", "items__product"),
        pk=pk,
    )
    items = list(mi.items.all())
    if not items:
        items = [
            {
                "description": mi.description,
                "quantity_kg": mi.quantity_kg,
                "unit_price": mi.unit_price,
                "line_total": mi.total_amount,
                "product": mi.product,
            }
        ]
    return render(
        request,
        "parties/manual_invoice_print.html",
        {
            "invoice": mi,
            "items": items,
            "qr_url": request.build_absolute_uri(reverse("parties:manual_invoice_detail", args=[mi.pk])),
        },
    )


@manager_required
@require_POST
def manual_company_invoice_payment_view(request, pk):
    from datetime import datetime
    from decimal import Decimal
    from django.utils import timezone
    from django.utils.dateparse import parse_date, parse_datetime
    from core.db import run_in_immediate_tx
    from sales.models import ManualCompanyInvoice, ManualCompanyInvoicePayment, PaymentType

    mi = get_object_or_404(ManualCompanyInvoice.objects.select_related("customer", "currency"), pk=pk)
    next_url = (request.POST.get("next") or "").strip()

    def _go_back():
        return redirect(next_url) if next_url else redirect("parties:customer_account", pk=mi.customer_id)

    pay_type = (request.POST.get("payment_type") or mi.payment_type).strip()
    try:
        add_inst = Decimal(str(request.POST.get("add_installment") or "0")).quantize(Decimal("0.0001"))
    except Exception:
        messages.error(request, "صيغة مبلغ الدفعة غير صالحة.")
        return _go_back()

    if pay_type == PaymentType.PAID and add_inst <= 0:
        add_inst = mi.remaining_amount
    if add_inst <= 0 or add_inst > mi.remaining_amount:
        messages.error(request, "يجب أن يكون مبلغ الدفعة أكبر من صفر ولا يتجاوز المتبقي.")
        return _go_back()

    raw_paid_at = (request.POST.get("paid_at") or "").strip()
    paid_at = timezone.now()
    if raw_paid_at:
        dt = parse_datetime(raw_paid_at)
        if dt is None:
            d_only = parse_date(raw_paid_at)
            if d_only is not None:
                dt = datetime.combine(d_only, timezone.localtime().time().replace(microsecond=0))
        if dt is not None:
            paid_at = timezone.make_aware(dt, timezone.get_current_timezone()) if timezone.is_naive(dt) else dt

    notes = (request.POST.get("payment_notes") or "").strip()

    def _tx():
        new_paid = (mi.paid_amount + add_inst).quantize(Decimal("0.0001"))
        new_rem = max(mi.total_amount - new_paid, Decimal("0.0000")).quantize(Decimal("0.0001"))
        eff_type = PaymentType.PAID if new_rem <= Decimal("0.0000") else PaymentType.CREDIT
        mi.paid_amount = new_paid
        mi.payment_type = eff_type
        mi.save(update_fields=["paid_amount", "payment_type", "updated_at"])
        ManualCompanyInvoicePayment.objects.create(
            manual_invoice=mi,
            amount=add_inst,
            total_paid_after=new_paid,
            remaining_after=new_rem,
            payment_type=eff_type,
            paid_at=paid_at,
            notes=notes[:255],
            created_by=request.user,
        )

    run_in_immediate_tx(_tx)
    messages.success(request, f"تم تسجيل دفعة (+{add_inst}) على الفاتورة {mi.invoice_number} بنجاح.")
    return _go_back()
