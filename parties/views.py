from django.contrib import messages
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from django.views.generic import DetailView, ListView

from core.auth import ManagerRequiredMixin, manager_required
from parties.forms import CustomerForm, SupplierForm
from parties.models import Customer, CustomerType, Supplier, SupplierSourceType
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
        form = CustomerForm()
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
