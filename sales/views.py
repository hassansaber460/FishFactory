from decimal import Decimal, ROUND_HALF_UP

from django.contrib import messages
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST
from django.views.generic import DetailView, ListView, TemplateView

from catalog.models import Currency
from core.auth import ManagerRequiredMixin, manager_required
from inventory.models import MovementType, StockBalance, StockLotStatus, StockMovement
from inventory.services import InventoryValidationError, post_sale_issue
from parties.models import Customer
from sales.forms import (
    DeliveryTermForm,
    ExpenseTypeForm,
    SalesAdditionalExpenseForm,
    SalesInvoiceCancelForm,
    SalesInvoiceForm,
    SalesInvoiceItemForm,
    SalesInvoicePaymentForm,
    SalesItemDispatchForm,
)
from sales.models import (
    DeliveryTerm,
    ExpenseType,
    InvoiceStatus,
    SaleType,
    SalesAdditionalExpense,
    SalesInvoice,
    SalesInvoiceItem,
)
from sales.services import (
    SalesProtectedError,
    SalesValidationError,
    add_invoice_expense,
    add_invoice_item,
    approve_sales_invoice,
    cancel_sales_invoice,
    create_delivery_term,
    create_expense_type,
    create_sales_invoice,
    delete_delivery_term,
    delete_expense_type,
    delete_sales_invoice,
    get_invoice_item_dispatch_stats,
    get_invoice_net_dispatched,
    get_product_realtime_availability,
    remove_invoice_expense,
    remove_invoice_item,
    resolve_exchange_rate_info,
    set_delivery_term_active,
    set_expense_type_active,
    update_delivery_term,
    update_expense_type,
    update_invoice_expense,
    update_invoice_item,
    update_invoice_payment,
    update_sales_invoice,
)

PAGE_SIZE = 20


def _build_product_availability_map(products, *, exclude_item_pk=None) -> dict:
    """Serialize real-time refrigerator & lot stock availability for the invoice item UI."""
    payload = {}
    for prod in products:
        avail = get_product_realtime_availability(prod, exclude_item_pk=exclude_item_pk)
        payload[str(prod.pk)] = {
            "product_code": prod.code,
            "selling_price": str(prod.selling_price),
            "std_box_weight": str(prod.net_weight_per_box),
            "min_box_weight": str(prod.min_box_weight) if prod.min_box_weight is not None else "",
            "max_box_weight": str(prod.max_box_weight) if prod.max_box_weight is not None else "",
            "total_physical": str(avail["total_physical"]),
            "total_reserved": str(avail["total_reserved"]),
            "unallocated_reserved": str(avail["unallocated_reserved"]),
            "net_available": str(avail["net_available"]),
            "fridge_summary": [
                {
                    "fridge_id": f["fridge_id"],
                    "fridge_code": f["fridge_code"],
                    "fridge_name": f["fridge_name"],
                    "physical_qty": str(f["physical_qty"]),
                    "reserved_qty": str(f["reserved_qty"]),
                    "net_qty": str(f["net_qty"]),
                }
                for f in avail["fridge_summary"]
            ],
            "rows": [
                {
                    "stock_lot_id": r["stock_lot_id"],
                    "lot_code": r["lot_code"],
                    "batch_code": r["batch_code"],
                    "produced_at": r["produced_at"],
                    "expiry_date": r["expiry_date"],
                    "storage_location_id": r["storage_location_id"],
                    "location_code": r["location_code"],
                    "location_path": r["location_path"],
                    "fridge_id": r["fridge_id"],
                    "fridge_code": r["fridge_code"],
                    "fridge_name": r["fridge_name"],
                    "physical_qty": str(r["physical_qty"]),
                    "reserved_qty": str(r["reserved_qty"]),
                    "net_qty": str(r["net_qty"]),
                    "notes": r["notes"],
                }
                for r in avail["rows"]
            ],
        }
    return payload


def _build_querystring_without_page(request):
    params = request.GET.copy()
    params.pop("page", None)
    return params.urlencode()


class SalesListMixin(ManagerRequiredMixin):
    paginate_by = PAGE_SIZE

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["filter_querystring"] = _build_querystring_without_page(self.request)
        context["q"] = (self.request.GET.get("q") or "").strip()
        return context


class SalesDashboardView(ManagerRequiredMixin, TemplateView):
    template_name = "sales/dashboard.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        approved_items = list(
            SalesInvoiceItem.objects.filter(sales_invoice__status=InvoiceStatus.APPROVED)
            .select_related("sales_invoice__customer", "product")
            .order_by("-sales_invoice__invoice_date", "id")
        )
        pending_dispatch_items = []
        for item in approved_items:
            stats = get_invoice_item_dispatch_stats(item)
            if stats["remaining"] > Decimal("0.000"):
                item.net_dispatched = stats["net_dispatched"]
                item.remaining_to_dispatch = stats["remaining"]
                pending_dispatch_items.append(item)

        context.update(
            {
                "customers_count": Customer.objects.filter(is_active=True).count(),
                "invoices_total": SalesInvoice.objects.count(),
                "invoices_draft": SalesInvoice.objects.filter(status=InvoiceStatus.DRAFT).count(),
                "invoices_approved": SalesInvoice.objects.filter(status=InvoiceStatus.APPROVED).count(),
                "invoices_cancelled": SalesInvoice.objects.filter(status=InvoiceStatus.CANCELLED).count(),
                "expense_types_count": ExpenseType.objects.filter(is_active=True).count(),
                "sale_issues_count": StockMovement.objects.filter(movement_type=MovementType.SALE_ISSUE).count(),
                "pending_dispatch_items": pending_dispatch_items[:10],
                "pending_dispatch_count": len(pending_dispatch_items),
            }
        )
        return context


# ---------------------------------------------------------------------------
# ExpenseType
# ---------------------------------------------------------------------------
class ExpenseTypeListView(SalesListMixin, ListView):
    model = ExpenseType
    template_name = "sales/expense_type_list.html"
    context_object_name = "expense_types"

    def get_queryset(self):
        qs = ExpenseType.objects.annotate(usage_count=Count("additional_expenses")).order_by("code")
        q = (self.request.GET.get("q") or "").strip()
        if q:
            qs = qs.filter(Q(code__icontains=q) | Q(name_ar__icontains=q))
        is_active = self.request.GET.get("is_active")
        if is_active == "1":
            qs = qs.filter(is_active=True)
        elif is_active == "0":
            qs = qs.filter(is_active=False)
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["selected_active"] = self.request.GET.get("is_active", "")
        return context


class ExpenseTypeDetailView(ManagerRequiredMixin, DetailView):
    model = ExpenseType
    template_name = "sales/expense_type_detail.html"
    context_object_name = "expense_type"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["is_referenced"] = self.object.additional_expenses.exists()
        context["recent_expenses"] = list(
            self.object.additional_expenses.select_related("sales_invoice__customer", "sales_invoice__currency")
            .order_by("-id")[:10]
        )
        return context


@manager_required
def expense_type_create_view(request):
    if request.method == "POST":
        form = ExpenseTypeForm(request.POST)
        if form.is_valid():
            try:
                exp = create_expense_type(**form.cleaned_data)
            except SalesValidationError as exc:
                form.add_error(exc.field, exc.message)
            else:
                messages.success(request, "تم إضافة نوع المصروف بنجاح.")
                return redirect("sales:expense_type_detail", pk=exp.pk)
    else:
        form = ExpenseTypeForm()
    return render(request, "sales/expense_type_form.html", {"form": form, "is_create": True})


@manager_required
def expense_type_update_view(request, pk):
    exp = get_object_or_404(ExpenseType, pk=pk)
    if request.method == "POST":
        form = ExpenseTypeForm(request.POST, instance=exp)
        if form.is_valid():
            try:
                update_expense_type(exp, **form.cleaned_data)
            except SalesValidationError as exc:
                form.add_error(exc.field, exc.message)
            else:
                messages.success(request, "تم تحديث نوع المصروف بنجاح.")
                return redirect("sales:expense_type_detail", pk=exp.pk)
    else:
        form = ExpenseTypeForm(instance=exp)
    return render(
        request,
        "sales/expense_type_form.html",
        {"form": form, "expense_type": exp, "is_create": False},
    )


@manager_required
@require_POST
def expense_type_toggle_active_view(request, pk):
    exp = get_object_or_404(ExpenseType, pk=pk)
    updated = set_expense_type_active(exp, not exp.is_active)
    state_text = "تفعيل" if updated.is_active else "تعطيل"
    messages.success(request, f"تم {state_text} نوع المصروف '{updated.name_ar}' بنجاح.")
    return redirect("sales:expense_type_detail", pk=exp.pk)


@manager_required
def expense_type_delete_view(request, pk):
    exp = get_object_or_404(ExpenseType, pk=pk)
    is_referenced = exp.additional_expenses.exists()
    if request.method == "POST":
        try:
            delete_expense_type(exp)
        except SalesProtectedError as exc:
            messages.error(request, str(exc))
            return redirect("sales:expense_type_detail", pk=exp.pk)
        messages.success(request, "تم حذف نوع المصروف بنجاح.")
        return redirect("sales:expense_type_list")
    return render(
        request,
        "sales/expense_type_confirm_delete.html",
        {"expense_type": exp, "is_referenced": is_referenced},
    )


# ---------------------------------------------------------------------------
# DeliveryTerm (Optional multi-select invoice terms)
# ---------------------------------------------------------------------------
class DeliveryTermListView(SalesListMixin, ListView):
    model = DeliveryTerm
    template_name = "sales/delivery_term_list.html"
    context_object_name = "terms"

    def get_queryset(self):
        qs = DeliveryTerm.objects.order_by("sort_order", "name_ar")
        q = (self.request.GET.get("q") or "").strip()
        if q:
            qs = qs.filter(Q(code__icontains=q) | Q(name_ar__icontains=q))
        is_active = self.request.GET.get("is_active")
        if is_active in ("1", "true", "True"):
            qs = qs.filter(is_active=True)
        elif is_active in ("0", "false", "False"):
            qs = qs.filter(is_active=False)
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["selected_active"] = self.request.GET.get("is_active", "")
        return context


@manager_required
def delivery_term_create_view(request):
    if request.method == "POST":
        form = DeliveryTermForm(request.POST)
        if form.is_valid():
            try:
                create_delivery_term(**form.cleaned_data)
            except SalesValidationError as exc:
                form.add_error(exc.field, exc.message)
            else:
                messages.success(request, "تمت إضافة شرط التسليم بنجاح.")
                return redirect("sales:delivery_term_list")
    else:
        form = DeliveryTermForm()
    return render(request, "sales/delivery_term_form.html", {"form": form, "is_create": True})


@manager_required
def delivery_term_update_view(request, pk):
    term = get_object_or_404(DeliveryTerm, pk=pk)
    if request.method == "POST":
        form = DeliveryTermForm(request.POST, instance=term)
        if form.is_valid():
            try:
                update_delivery_term(term, **form.cleaned_data)
            except SalesValidationError as exc:
                form.add_error(exc.field, exc.message)
            else:
                messages.success(request, "تم تحديث شرط التسليم بنجاح.")
                return redirect("sales:delivery_term_list")
    else:
        form = DeliveryTermForm(instance=term)
    return render(
        request,
        "sales/delivery_term_form.html",
        {"form": form, "term": term, "is_create": False},
    )


@manager_required
@require_POST
def delivery_term_toggle_active_view(request, pk):
    term = get_object_or_404(DeliveryTerm, pk=pk)
    updated = set_delivery_term_active(term, not term.is_active)
    messages.success(
        request,
        f"تم {'تفعيل' if updated.is_active else 'تعطيل'} شرط التسليم '{updated.name_ar}' بنجاح.",
    )
    return redirect("sales:delivery_term_list")


@manager_required
def delivery_term_delete_view(request, pk):
    term = get_object_or_404(DeliveryTerm, pk=pk)
    is_referenced = term.sales_invoices.exists()
    if request.method == "POST":
        try:
            delete_delivery_term(term)
        except SalesProtectedError as exc:
            messages.error(request, str(exc))
            return redirect("sales:delivery_term_list")
        messages.success(request, "تم حذف شرط التسليم بنجاح.")
        return redirect("sales:delivery_term_list")
    return render(
        request,
        "sales/delivery_term_confirm_delete.html",
        {"term": term, "is_referenced": is_referenced},
    )


# ---------------------------------------------------------------------------
# SalesInvoice
# ---------------------------------------------------------------------------
class SalesInvoiceListView(SalesListMixin, ListView):
    model = SalesInvoice
    template_name = "sales/invoice_list.html"
    context_object_name = "invoices"

    def get_queryset(self):
        qs = (
            SalesInvoice.objects.select_related("customer", "currency", "approved_by")
            .annotate(items_count=Count("items", distinct=True))
            .order_by("-invoice_date", "-id")
        )
        q = (self.request.GET.get("q") or "").strip()
        if q:
            qs = qs.filter(
                Q(invoice_number__icontains=q)
                | Q(customer__name__icontains=q)
                | Q(customer__code__icontains=q)
                | Q(container_number__icontains=q)
                | Q(destination_country__icontains=q)
            )
        status = (self.request.GET.get("status") or "").strip()
        if status in InvoiceStatus.values:
            qs = qs.filter(status=status)
        sale_type = (self.request.GET.get("sale_type") or "").strip()
        if sale_type in SaleType.values:
            qs = qs.filter(sale_type=sale_type)
        customer_id = self.request.GET.get("customer")
        if customer_id and customer_id.isdigit():
            qs = qs.filter(customer_id=int(customer_id))
        currency_id = self.request.GET.get("currency")
        if currency_id and currency_id.isdigit():
            qs = qs.filter(currency_id=int(currency_id))
        date_from = parse_date(self.request.GET.get("date_from") or "")
        date_to = parse_date(self.request.GET.get("date_to") or "")
        if date_from:
            qs = qs.filter(invoice_date__date__gte=date_from)
        if date_to:
            qs = qs.filter(invoice_date__date__lte=date_to)
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["status_choices"] = InvoiceStatus.choices
        context["sale_type_choices"] = SaleType.choices
        context["customer_options"] = Customer.objects.order_by("name")
        context["currency_options"] = Currency.objects.order_by("-is_base_currency", "code")
        context["selected_status"] = self.request.GET.get("status", "")
        context["selected_sale_type"] = self.request.GET.get("sale_type", "")
        context["selected_customer"] = self.request.GET.get("customer", "")
        context["selected_currency"] = self.request.GET.get("currency", "")
        context["date_from"] = self.request.GET.get("date_from", "")
        context["date_to"] = self.request.GET.get("date_to", "")
        return context


class SalesInvoiceDetailView(ManagerRequiredMixin, DetailView):
    model = SalesInvoice
    template_name = "sales/invoice_detail.html"
    context_object_name = "invoice"

    def get_queryset(self):
        return SalesInvoice.objects.select_related("customer", "currency", "approved_by", "created_by")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        inv = self.object
        items = list(
            inv.items.select_related(
                "product__fish_size__fish_species",
                "product__fish_size__size",
                "product__fish_grade",
                "stock_lot__production_batch",
                "storage_location",
            ).order_by("id")
        )
        delivery_terms_list = list(inv.delivery_terms.order_by("sort_order", "name_ar"))
        total_ordered_qty = Decimal("0.000")
        total_net_dispatched = Decimal("0.000")
        for item in items:
            stats = get_invoice_item_dispatch_stats(item)
            item.issued_qty = stats["issued"]
            item.reversed_qty = stats["reversed"]
            item.net_dispatched = stats["net_dispatched"]
            item.remaining_to_dispatch = stats["remaining"]
            total_ordered_qty += item.quantity
            total_net_dispatched += stats["net_dispatched"]

        expenses = list(inv.additional_expenses.select_related("expense_type").order_by("id"))
        movements = list(
            StockMovement.objects.filter(sales_invoice_item__sales_invoice=inv)
            .select_related(
                "stock_lot__production_batch",
                "stock_lot__product",
                "from_location",
                "to_location",
                "sales_invoice_item",
                "reversal_of",
                "performed_by",
            )
            .order_by("-occurred_at", "-id")
        )
        reversed_ids = set(
            StockMovement.objects.filter(
                reversal_of__in=[m.pk for m in movements]
            ).values_list("reversal_of_id", flat=True)
        )
        for mov in movements:
            mov.can_reverse = mov.movement_type != MovementType.REVERSAL and mov.pk not in reversed_ids

        base_currency = Currency.objects.filter(is_base_currency=True).first()
        base_equivalent = None
        if base_currency is not None:
            if inv.currency_id == base_currency.pk:
                base_equivalent = inv.total_amount
            else:
                places = min(max(int(base_currency.decimal_places), 0), Currency.MAX_DECIMAL_PLACES)
                quantum = Decimal("1") if places == 0 else Decimal(f"1e-{places}")
                base_equivalent = (inv.total_amount * inv.exchange_rate).quantize(
                    quantum, rounding=ROUND_HALF_UP
                )

        is_draft = inv.status == InvoiceStatus.DRAFT
        is_approved = inv.status == InvoiceStatus.APPROVED
        context.update(
            {
                "items": items,
                "expenses": expenses,
                "movements": movements,
                "is_draft": is_draft,
                "is_approved": is_approved,
                "is_cancelled": inv.status == InvoiceStatus.CANCELLED,
                "can_delete": is_draft,
                "can_approve": is_draft and len(items) > 0,
                "can_cancel": inv.status != InvoiceStatus.CANCELLED and total_net_dispatched == Decimal("0.000"),
                "total_ordered_qty": total_ordered_qty,
                "total_net_dispatched": total_net_dispatched,
                "total_remaining_qty": (total_ordered_qty - total_net_dispatched).quantize(Decimal("0.001")),
                "base_currency": base_currency,
                "base_equivalent": base_equivalent,
                "delivery_terms_list": delivery_terms_list,
                "payment_form": SalesInvoicePaymentForm(
                    initial={"payment_type": inv.payment_type, "paid_amount": inv.paid_amount}
                ),
            }
        )
        return context


@manager_required
def invoice_print_view(request, pk):
    inv = get_object_or_404(
        SalesInvoice.objects.select_related("customer", "currency", "approved_by", "created_by"),
        pk=pk,
    )
    items = list(
        inv.items.select_related(
            "product__fish_size__fish_species",
            "product__fish_size__size",
            "product__fish_grade",
            "stock_lot__production_batch",
            "storage_location",
        ).order_by("id")
    )
    expenses = list(inv.additional_expenses.select_related("expense_type").order_by("id"))
    delivery_terms_list = list(inv.delivery_terms.order_by("sort_order", "name_ar"))
    return render(
        request,
        "sales/invoice_print.html",
        {
            "invoice": inv,
            "items": items,
            "expenses": expenses,
            "delivery_terms_list": delivery_terms_list,
            "qr_url": request.build_absolute_uri(reverse("sales:invoice_detail", args=[inv.pk])),
        },
    )


def _build_currency_rate_map() -> dict:
    rate_map = {}
    for cur in Currency.objects.order_by("-is_base_currency", "code"):
        info = resolve_exchange_rate_info(cur)
        rate = info["rate"]
        rate_map[str(cur.pk)] = {
            "code": cur.code,
            "name": cur.name,
            "is_base": cur.is_base_currency,
            "rate": str(rate.normalize()) if rate is not None else "",
            "updated_date": info["updated_date"],
            "updated_datetime": info["updated_datetime"],
            "is_today": info["is_today"],
            "base_code": info["base_currency_code"],
            "base_name": info["base_currency_name"],
        }
    return rate_map


@manager_required
def invoice_create_view(request):
    preselected_customer = None
    if (request.GET.get("customer") or "").isdigit():
        preselected_customer = Customer.objects.filter(
            pk=int(request.GET["customer"]), is_active=True
        ).select_related("default_currency").first()

    if request.method == "POST":
        initial = {"customer": preselected_customer} if preselected_customer is not None else None
        form = SalesInvoiceForm(
            request.POST,
            initial=initial,
            locked_customer=preselected_customer,
        )
        if form.is_valid():
            try:
                invoice = create_sales_invoice(
                    **form.cleaned_data,
                    created_by=request.user,
                )
            except SalesValidationError as exc:
                form.add_error(exc.field, exc.message)
            else:
                if request.FILES.get("attachment"):
                    invoice.attachment = request.FILES["attachment"]
                    invoice.save(update_fields=["attachment"])
                messages.success(request, "تم إنشاء مسودة فاتورة البيع بنجاح. يمكنك الآن إضافة البنود والمصروفات.")
                return redirect("sales:invoice_detail", pk=invoice.pk)
    else:
        now = timezone.localtime()
        initial = {"invoice_date": now.strftime("%Y-%m-%dT%H:%M")}
        default_currency = None
        if preselected_customer is not None:
            initial["customer"] = preselected_customer
            initial["sale_type"] = preselected_customer.customer_type
            default_currency = preselected_customer.default_currency
            if preselected_customer.country:
                initial["destination_country"] = preselected_customer.country
        else:
            default_currency = Currency.objects.filter(is_base_currency=True).first()
        if default_currency is not None:
            initial["currency"] = default_currency
        form = SalesInvoiceForm(initial=initial, locked_customer=preselected_customer)

    return render(
        request,
        "sales/invoice_form.html",
        {
            "form": form,
            "is_create": True,
            "currency_rate_map": _build_currency_rate_map(),
        },
    )


@manager_required
def invoice_update_view(request, pk):
    invoice = get_object_or_404(SalesInvoice, pk=pk)
    if invoice.status != InvoiceStatus.DRAFT:
        messages.error(request, "لا يمكن تعديل فاتورة بيع معتمدة أو ملغاة.")
        return redirect("sales:invoice_detail", pk=invoice.pk)

    if request.method == "POST":
        form = SalesInvoiceForm(request.POST, instance=invoice)
        if form.is_valid():
            try:
                update_sales_invoice(invoice, **form.cleaned_data)
            except SalesValidationError as exc:
                form.add_error(exc.field, exc.message)
            else:
                if request.FILES.get("attachment"):
                    invoice.attachment = request.FILES["attachment"]
                    invoice.save(update_fields=["attachment"])
                messages.success(request, "تم تحديث بيانات مسودة الفاتورة بنجاح.")
                return redirect("sales:invoice_detail", pk=invoice.pk)
    else:
        form = SalesInvoiceForm(instance=invoice)

    return render(
        request,
        "sales/invoice_form.html",
        {
            "form": form,
            "invoice": invoice,
            "is_create": False,
            "currency_rate_map": _build_currency_rate_map(),
        },
    )


@manager_required
def invoice_delete_view(request, pk):
    invoice = get_object_or_404(SalesInvoice.objects.select_related("customer", "currency"), pk=pk)
    is_protected = invoice.status != InvoiceStatus.DRAFT
    items_count = invoice.items.count()
    expenses_count = invoice.additional_expenses.count()
    if request.method == "POST":
        try:
            delete_sales_invoice(invoice)
        except SalesProtectedError as exc:
            messages.error(request, str(exc))
            return redirect("sales:invoice_detail", pk=invoice.pk)
        messages.success(request, "تم حذف مسودة فاتورة البيع وجميع بنودها ومصروفاتها بنجاح.")
        return redirect("sales:invoice_list")

    return render(
        request,
        "sales/invoice_confirm_delete.html",
        {
            "invoice": invoice,
            "is_protected": is_protected,
            "items_count": items_count,
            "expenses_count": expenses_count,
        },
    )


@manager_required
def invoice_approve_view(request, pk):
    invoice = get_object_or_404(SalesInvoice.objects.select_related("customer", "currency"), pk=pk)
    if invoice.status != InvoiceStatus.DRAFT:
        messages.error(request, "لا يمكن اعتماد إلا فاتورة بيع في حالة مسودة.")
        return redirect("sales:invoice_detail", pk=invoice.pk)

    if request.method == "POST":
        try:
            approve_sales_invoice(invoice, approved_by=request.user)
        except SalesValidationError as exc:
            messages.error(request, exc.message)
            return redirect("sales:invoice_detail", pk=invoice.pk)
        else:
            messages.success(
                request,
                "تم اعتماد فاتورة البيع بنجاح. لم يُخصم أي مخزون بعد؛ يمكنك الآن صرف البضاعة من المخزون.",
            )
            return redirect("sales:invoice_detail", pk=invoice.pk)

    return render(
        request,
        "sales/invoice_confirm_approve.html",
        {"invoice": invoice, "items_count": invoice.items.count()},
    )


@manager_required
def invoice_cancel_view(request, pk):
    invoice = get_object_or_404(SalesInvoice.objects.select_related("customer", "currency"), pk=pk)
    net_dispatched = get_invoice_net_dispatched(invoice)
    if invoice.status == InvoiceStatus.CANCELLED:
        messages.error(request, "هذه الفاتورة ملغاة بالفعل.")
        return redirect("sales:invoice_detail", pk=invoice.pk)

    if request.method == "POST":
        form = SalesInvoiceCancelForm(request.POST)
        if form.is_valid():
            try:
                cancel_sales_invoice(invoice, notes=form.cleaned_data.get("notes"))
            except SalesValidationError as exc:
                messages.error(request, exc.message)
            else:
                messages.success(request, "تم إلغاء فاتورة البيع بنجاح.")
            return redirect("sales:invoice_detail", pk=invoice.pk)
    else:
        form = SalesInvoiceCancelForm()

    return render(
        request,
        "sales/invoice_confirm_cancel.html",
        {"invoice": invoice, "form": form, "net_dispatched": net_dispatched},
    )


@manager_required
@require_POST
def invoice_payment_update_view(request, pk):
    from django.utils.dateparse import parse_date, parse_datetime
    from django.utils import timezone

    invoice = get_object_or_404(SalesInvoice.objects.select_related("currency"), pk=pk)
    next_url = (request.POST.get("next") or "").strip()
    redirect_target = (
        next_url
        if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure())
        else None
    )
    form = SalesInvoicePaymentForm(request.POST)
    if not form.is_valid():
        for field_errs in form.errors.values():
            for err in field_errs:
                messages.error(request, err)
        return redirect(redirect_target) if redirect_target else redirect("sales:invoice_detail", pk=invoice.pk)

    add_installment = (request.POST.get("add_installment") or "").strip() or None
    payment_notes = (request.POST.get("payment_notes") or "").strip()
    raw_paid_at = (request.POST.get("paid_at") or "").strip()
    parsed_paid_at = None
    if raw_paid_at:
        dt = parse_datetime(raw_paid_at)
        if dt is None:
            d_only = parse_date(raw_paid_at)
            if d_only is not None:
                from datetime import datetime, time
                dt = datetime.combine(d_only, timezone.localtime().time().replace(microsecond=0))
        if dt is not None:
            parsed_paid_at = timezone.make_aware(dt, timezone.get_current_timezone()) if timezone.is_naive(dt) else dt

    try:
        updated = update_invoice_payment(
            invoice,
            payment_type=form.cleaned_data["payment_type"],
            paid_amount=form.cleaned_data.get("paid_amount"),
            add_installment=add_installment,
            paid_at=parsed_paid_at,
            notes=payment_notes,
            recorded_by=request.user,
        )
    except SalesValidationError as exc:
        messages.error(request, exc.message)
    else:
        messages.success(
            request,
            f"تم تحديث سداد الفاتورة ({updated.get_payment_type_display()}) — المسدد: {updated.paid_amount} والمتبقي: {updated.remaining_amount}.",
        )
    return redirect(redirect_target) if redirect_target else redirect("sales:invoice_detail", pk=invoice.pk)


# ---------------------------------------------------------------------------
# SalesInvoiceItem
# ---------------------------------------------------------------------------
@manager_required
def invoice_item_create_view(request, invoice_pk):
    invoice = get_object_or_404(SalesInvoice.objects.select_related("currency"), pk=invoice_pk)
    if invoice.status != InvoiceStatus.DRAFT:
        messages.error(request, "لا يمكن إضافة بنود إلا لفاتورة بيع في حالة مسودة.")
        return redirect("sales:invoice_detail", pk=invoice.pk)

    if request.method == "POST":
        form = SalesInvoiceItemForm(request.POST, invoice=invoice)
        if form.is_valid():
            try:
                add_invoice_item(
                    invoice,
                    **form.cleaned_data,
                    created_by=request.user,
                )
            except SalesValidationError as exc:
                form.add_error(exc.field, exc.message)
            else:
                messages.success(request, "تمت إضافة بند الفاتورة وتحديث الإجماليات بنجاح.")
                return redirect("sales:invoice_detail", pk=invoice.pk)
    else:
        form = SalesInvoiceItemForm(invoice=invoice)

    avail_map = _build_product_availability_map(form.fields["product"].queryset)
    return render(
        request,
        "sales/invoice_item_form.html",
        {
            "form": form,
            "invoice": invoice,
            "is_create": True,
            "product_availability_map": avail_map,
        },
    )


@manager_required
def invoice_item_update_view(request, invoice_pk, pk):
    invoice = get_object_or_404(SalesInvoice.objects.select_related("currency"), pk=invoice_pk)
    item = get_object_or_404(SalesInvoiceItem, pk=pk, sales_invoice=invoice)
    if invoice.status != InvoiceStatus.DRAFT:
        messages.error(request, "لا يمكن تعديل بنود فاتورة بيع معتمدة أو ملغاة.")
        return redirect("sales:invoice_detail", pk=invoice.pk)

    if request.method == "POST":
        form = SalesInvoiceItemForm(request.POST, instance=item, invoice=invoice)
        if form.is_valid():
            try:
                update_invoice_item(item, **form.cleaned_data)
            except SalesValidationError as exc:
                form.add_error(exc.field, exc.message)
            else:
                messages.success(request, "تم تحديث بند الفاتورة وتحديث الإجماليات بنجاح.")
                return redirect("sales:invoice_detail", pk=invoice.pk)
    else:
        form = SalesInvoiceItemForm(instance=item, invoice=invoice)

    avail_map = _build_product_availability_map(
        form.fields["product"].queryset,
        exclude_item_pk=item.pk,
    )
    return render(
        request,
        "sales/invoice_item_form.html",
        {
            "form": form,
            "invoice": invoice,
            "item": item,
            "is_create": False,
            "product_availability_map": avail_map,
        },
    )


@manager_required
def invoice_item_delete_view(request, invoice_pk, pk):
    invoice = get_object_or_404(SalesInvoice, pk=invoice_pk)
    item = get_object_or_404(SalesInvoiceItem.objects.select_related("product"), pk=pk, sales_invoice=invoice)
    if invoice.status != InvoiceStatus.DRAFT:
        messages.error(request, "لا يمكن حذف بنود فاتورة بيع معتمدة أو ملغاة.")
        return redirect("sales:invoice_detail", pk=invoice.pk)

    if request.method == "POST":
        try:
            remove_invoice_item(item)
        except SalesProtectedError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "تم حذف بند الفاتورة وتحديث الإجماليات بنجاح.")
        return redirect("sales:invoice_detail", pk=invoice.pk)

    return render(
        request,
        "sales/invoice_item_confirm_delete.html",
        {"invoice": invoice, "item": item},
    )


# ---------------------------------------------------------------------------
# SalesAdditionalExpense
# ---------------------------------------------------------------------------
@manager_required
def invoice_expense_create_view(request, invoice_pk):
    invoice = get_object_or_404(SalesInvoice.objects.select_related("currency"), pk=invoice_pk)
    if invoice.status != InvoiceStatus.DRAFT:
        messages.error(request, "لا يمكن إضافة مصروفات إلا لفاتورة بيع في حالة مسودة.")
        return redirect("sales:invoice_detail", pk=invoice.pk)

    if request.method == "POST":
        form = SalesAdditionalExpenseForm(request.POST)
        if form.is_valid():
            try:
                add_invoice_expense(
                    invoice,
                    **form.cleaned_data,
                    created_by=request.user,
                )
            except SalesValidationError as exc:
                form.add_error(exc.field, exc.message)
            else:
                messages.success(request, "تمت إضافة المصروف الإضافي وتحديث الإجمالي بنجاح.")
                return redirect("sales:invoice_detail", pk=invoice.pk)
    else:
        form = SalesAdditionalExpenseForm()

    exp_price_map = {
        str(et.pk): str(et.default_unit_price.normalize())
        for et in ExpenseType.objects.filter(is_active=True)
    }
    return render(
        request,
        "sales/invoice_expense_form.html",
        {"form": form, "invoice": invoice, "is_create": True, "expense_price_map": exp_price_map},
    )


@manager_required
def invoice_expense_update_view(request, invoice_pk, pk):
    invoice = get_object_or_404(SalesInvoice.objects.select_related("currency"), pk=invoice_pk)
    expense = get_object_or_404(SalesAdditionalExpense, pk=pk, sales_invoice=invoice)
    if invoice.status != InvoiceStatus.DRAFT:
        messages.error(request, "لا يمكن تعديل مصروفات فاتورة بيع معتمدة أو ملغاة.")
        return redirect("sales:invoice_detail", pk=invoice.pk)

    if request.method == "POST":
        form = SalesAdditionalExpenseForm(request.POST, instance=expense)
        if form.is_valid():
            try:
                update_invoice_expense(expense, **form.cleaned_data)
            except SalesValidationError as exc:
                form.add_error(exc.field, exc.message)
            else:
                messages.success(request, "تم تحديث المصروف الإضافي وتحديث الإجمالي بنجاح.")
                return redirect("sales:invoice_detail", pk=invoice.pk)
    else:
        form = SalesAdditionalExpenseForm(instance=expense)

    exp_price_map = {
        str(et.pk): str(et.default_unit_price.normalize())
        for et in ExpenseType.objects.filter(is_active=True)
    }
    return render(
        request,
        "sales/invoice_expense_form.html",
        {
            "form": form,
            "invoice": invoice,
            "expense": expense,
            "is_create": False,
            "expense_price_map": exp_price_map,
        },
    )


@manager_required
def invoice_expense_delete_view(request, invoice_pk, pk):
    invoice = get_object_or_404(SalesInvoice, pk=invoice_pk)
    expense = get_object_or_404(
        SalesAdditionalExpense.objects.select_related("expense_type"),
        pk=pk,
        sales_invoice=invoice,
    )
    if invoice.status != InvoiceStatus.DRAFT:
        messages.error(request, "لا يمكن حذف مصروفات فاتورة بيع معتمدة أو ملغاة.")
        return redirect("sales:invoice_detail", pk=invoice.pk)

    if request.method == "POST":
        try:
            remove_invoice_expense(expense)
        except SalesProtectedError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "تم حذف المصروف الإضافي وتحديث الإجمالي بنجاح.")
        return redirect("sales:invoice_detail", pk=invoice.pk)

    return render(
        request,
        "sales/invoice_expense_confirm_delete.html",
        {"invoice": invoice, "expense": expense},
    )


# ---------------------------------------------------------------------------
# Sales Stock Dispatch (reuses inventory.services.post_sale_issue)
# ---------------------------------------------------------------------------
@manager_required
def invoice_item_dispatch_view(request, invoice_pk, item_pk):
    invoice = get_object_or_404(SalesInvoice.objects.select_related("customer", "currency"), pk=invoice_pk)
    item = get_object_or_404(
        SalesInvoiceItem.objects.select_related(
            "product__fish_size__fish_species",
            "product__fish_size__size",
            "product__fish_grade",
        ),
        pk=item_pk,
        sales_invoice=invoice,
    )
    if invoice.status != InvoiceStatus.APPROVED:
        messages.error(request, "لا يمكن صرف المخزون إلا لفاتورة بيع معتمدة (APPROVED).")
        return redirect("sales:invoice_detail", pk=invoice.pk)

    stats = get_invoice_item_dispatch_stats(item)
    if stats["remaining"] <= Decimal("0.000"):
        messages.info(request, "تم صرف كامل كمية هذا البند بالفعل.")
        return redirect("sales:invoice_detail", pk=invoice.pk)

    if request.method == "POST":
        form = SalesItemDispatchForm(request.POST, invoice_item=item)
        if form.is_valid():
            try:
                movement = post_sale_issue(
                    stock_lot=form.cleaned_data["stock_lot"],
                    from_location=form.cleaned_data["from_location"],
                    sales_invoice_item=item,
                    quantity=form.cleaned_data["quantity"],
                    occurred_at=form.cleaned_data.get("occurred_at"),
                    notes=form.cleaned_data.get("notes"),
                    performed_by=request.user,
                )
            except InventoryValidationError as exc:
                form.add_error(exc.field, exc.message)
            else:
                messages.success(
                    request,
                    f"تم صرف {movement.quantity} كجم من البالتة {movement.stock_lot.lot_code} وتحديث رصيد المخزون.",
                )
                return redirect("sales:invoice_detail", pk=invoice.pk)
    else:
        dispatch_initial = {"quantity": stats["remaining"]}
        if item.stock_lot_id:
            dispatch_initial["stock_lot"] = item.stock_lot_id
        if item.storage_location_id:
            if item.stock_lot_id and StockBalance.objects.filter(
                stock_lot_id=item.stock_lot_id,
                storage_location_id=item.storage_location_id,
                quantity_on_hand__gt=0,
            ).exists():
                dispatch_initial["from_location"] = item.storage_location_id
        form = SalesItemDispatchForm(
            invoice_item=item,
            initial=dispatch_initial,
        )

    available_balances = list(
        StockBalance.objects.filter(
            quantity_on_hand__gt=Decimal("0.000"),
            stock_lot__product_id=item.product_id,
            stock_lot__status=StockLotStatus.AVAILABLE,
        )
        .select_related("stock_lot__production_batch", "storage_location")
        .order_by("stock_lot__expiry_date", "stock_lot__lot_code", "storage_location__code")
    )

    return render(
        request,
        "sales/invoice_item_dispatch.html",
        {
            "invoice": invoice,
            "item": item,
            "stats": stats,
            "form": form,
            "available_balances": available_balances,
        },
    )
